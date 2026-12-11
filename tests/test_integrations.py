import httpx
import pytest

from app.core.config import settings
from app.integrations import drive, slack
from app.integrations.drive import (
    BlockedUrlError,
    RemoteDownloadError,
    RemoteFileTooLargeError,
    download_remote,
    filename_from_headers,
    normalize_url,
)

# --- Slack -------------------------------------------------------------------


def test_slack_skipped_without_webhook():
    assert slack.send_slack_message("hello") is False


def test_slack_posts_when_configured(monkeypatch):
    sent: list[tuple[str, dict]] = []

    def fake_post(url, json=None, timeout=None):
        sent.append((url, json))
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(settings, "slack_webhook_url", "https://hooks.slack.test/T/B/x")
    monkeypatch.setattr(slack.httpx, "post", fake_post)

    assert slack.send_slack_message("document ready") is True
    assert sent == [("https://hooks.slack.test/T/B/x", {"text": "document ready"})]


def test_slack_swallows_http_errors(monkeypatch):
    def failing_post(url, json=None, timeout=None):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(settings, "slack_webhook_url", "https://hooks.slack.test/T/B/x")
    monkeypatch.setattr(slack.httpx, "post", failing_post)

    assert slack.send_slack_message("text") is False


# --- Google Drive URL normalization -----------------------------------------


def test_drive_file_link_normalized():
    url = "https://drive.google.com/file/d/1AbC-xyz_123/view?usp=sharing"
    assert normalize_url(url) == "https://drive.google.com/uc?export=download&id=1AbC-xyz_123"


def test_drive_open_link_normalized():
    url = "https://drive.google.com/open?id=1AbC-xyz_123"
    assert normalize_url(url) == "https://drive.google.com/uc?export=download&id=1AbC-xyz_123"


def test_drive_uc_link_normalized():
    url = "https://drive.google.com/uc?export=view&id=1AbC-xyz_123"
    assert normalize_url(url) == "https://drive.google.com/uc?export=download&id=1AbC-xyz_123"


def test_non_drive_url_untouched():
    url = "https://example.com/files/policy.pdf"
    assert normalize_url(url) == url


def test_filename_from_content_disposition():
    headers = httpx.Headers({"content-disposition": 'attachment; filename="policy.pdf"'})
    assert filename_from_headers(headers) == "policy.pdf"
    assert filename_from_headers(httpx.Headers({})) is None


# --- Remote download: SSRF protection ---------------------------------------


PUBLIC_IP = "93.184.216.34"


@pytest.fixture
def remote(monkeypatch):
    """Fake DNS + transport. Records the requests that would hit the network."""
    state = {"dns": {}, "routes": {}, "requests": []}

    async def fake_resolve(host, port):
        return state["dns"].get(host, [PUBLIC_IP])

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        return state["routes"][(request.headers["host"], request.url.path)]

    real_client = httpx.AsyncClient
    monkeypatch.setattr(drive, "_resolve", fake_resolve)
    monkeypatch.setattr(
        drive.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return state


async def test_download_pins_checked_address(remote):
    remote["routes"][("example.com", "/a/policy.pdf")] = httpx.Response(200, content=b"pdf")

    content, name = await download_remote("https://example.com/a/policy.pdf?v=2", max_bytes=100)

    assert (content, name) == (b"pdf", "policy.pdf")
    (request,) = remote["requests"]
    assert request.url.host == PUBLIC_IP
    assert request.url.query == b"v=2"
    assert request.extensions["sni_hostname"] == "example.com"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.18.0.3",
        "192.168.1.1",
        "169.254.169.254",
        "0.0.0.0",
        "::1",
        "fd00::1",
        "::ffff:127.0.0.1",
    ],
)
async def test_download_blocks_non_public_addresses(remote, address):
    remote["dns"]["evil.test"] = [address]
    with pytest.raises(BlockedUrlError):
        await download_remote("http://evil.test/a.pdf", max_bytes=100)
    assert remote["requests"] == []


async def test_download_blocks_when_any_address_is_private(remote):
    remote["dns"]["mixed.test"] = [PUBLIC_IP, "10.0.0.5"]
    with pytest.raises(BlockedUrlError):
        await download_remote("http://mixed.test/a.pdf", max_bytes=100)


async def test_download_blocks_redirect_to_private_address(remote):
    remote["dns"]["minio"] = ["172.18.0.3"]
    remote["routes"][("example.com", "/a.pdf")] = httpx.Response(
        302, headers={"location": "http://minio:9000/documents/secret.pdf"}
    )
    with pytest.raises(BlockedUrlError):
        await download_remote("https://example.com/a.pdf", max_bytes=100)
    assert len(remote["requests"]) == 1  # the redirect target was never contacted


async def test_download_follows_public_redirects(remote):
    remote["routes"][("example.com", "/a")] = httpx.Response(302, headers={"location": "/b.md"})
    remote["routes"][("example.com", "/b.md")] = httpx.Response(200, content=b"# Policy")
    assert await download_remote("https://example.com/a", max_bytes=100) == (b"# Policy", "b.md")


async def test_download_redirect_loop_gives_up(remote):
    remote["routes"][("example.com", "/a")] = httpx.Response(302, headers={"location": "/a"})
    with pytest.raises(RemoteDownloadError, match="redirects"):
        await download_remote("https://example.com/a", max_bytes=100)


async def test_download_errors(remote):
    remote["routes"][("example.com", "/missing.pdf")] = httpx.Response(404)
    remote["routes"][("example.com", "/big.pdf")] = httpx.Response(200, content=b"x" * 101)
    with pytest.raises(RemoteDownloadError, match="404"):
        await download_remote("https://example.com/missing.pdf", max_bytes=100)
    with pytest.raises(RemoteFileTooLargeError):
        await download_remote("https://example.com/big.pdf", max_bytes=100)
