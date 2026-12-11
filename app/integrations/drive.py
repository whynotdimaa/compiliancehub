"""Remote document import: any HTTPS URL, with Google Drive share links
normalized to direct-download form.

Scope note: this covers publicly shared Drive files (uc?export=download) —
the demo-honest subset. Private Drive access would need OAuth/service-account
credentials and lives behind the same `download_remote` seam when that day
comes.

SSRF: the URL comes from a user but the request leaves from inside our network,
where MinIO, Neo4j or a cloud metadata endpoint are one hop away. So every hop
(redirects included) must resolve to public addresses only, and the connection
is pinned to the address that was checked — resolving again at connect time
would let a DNS-rebinding host swap in a private one.
"""
import asyncio
import ipaddress
import re
import socket

import httpx

_DRIVE_PATTERNS = [
    re.compile(r"drive\.google\.com/file/d/([\w-]+)"),
    re.compile(r"drive\.google\.com/open\?.*?id=([\w-]+)"),
    re.compile(r"drive\.google\.com/uc\?.*?id=([\w-]+)"),
]

_CONTENT_DISPOSITION_FILENAME = re.compile(r'filename="?([^";]+)"?', re.I)


class RemoteDownloadError(Exception):
    pass


class RemoteFileTooLargeError(Exception):
    pass


class BlockedUrlError(Exception):
    """The URL points somewhere the server must not fetch from."""


_MAX_REDIRECTS = 5


async def _resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise RemoteDownloadError(f"Cannot resolve host '{host}'") from exc
    return [info[4][0] for info in infos]


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 reaches the IPv4 loopback
    return ip.is_global and not ip.is_multicast


async def _public_address(url: httpx.URL) -> str:
    """The address to connect to; raises unless every resolved one is public."""
    if url.scheme not in ("http", "https") or not url.host:
        raise BlockedUrlError("Only http(s) URLs can be imported")
    port = url.port or (443 if url.scheme == "https" else 80)
    addresses = await _resolve(url.host, port)
    if not addresses or not all(_is_public(address) for address in addresses):
        raise BlockedUrlError("The URL points to a private or reserved address")
    # IPv4 first: containers often resolve AAAA records without an IPv6 route
    return next((a for a in addresses if ":" not in a), addresses[0])


def normalize_url(url: str) -> str:
    """Google Drive share link -> direct download URL; anything else untouched."""
    for pattern in _DRIVE_PATTERNS:
        match = pattern.search(url)
        if match:
            return f"https://drive.google.com/uc?export=download&id={match.group(1)}"
    return url


def filename_from_headers(headers: httpx.Headers) -> str | None:
    disposition = headers.get("content-disposition", "")
    match = _CONTENT_DISPOSITION_FILENAME.search(disposition)
    return match.group(1).strip() if match else None


async def download_remote(url: str, *, max_bytes: int) -> tuple[bytes, str | None]:
    """Returns (content, filename-from-headers-or-path). Size is enforced
    while streaming — a huge remote file aborts early instead of buffering."""
    target = httpx.URL(normalize_url(url))
    try:
        # trust_env=False: a proxy from the environment would do its own DNS
        # lookup and bypass the pinned address. Redirects are followed by hand
        # because each hop needs its own check.
        async with httpx.AsyncClient(
            follow_redirects=False, trust_env=False, timeout=30.0
        ) as client:
            for _ in range(_MAX_REDIRECTS + 1):
                address = await _public_address(target)
                async with client.stream(
                    "GET",
                    target.copy_with(host=address),
                    headers={"Host": target.netloc.decode("ascii")},
                    # TLS still verifies the certificate against the real host
                    extensions={"sni_hostname": target.raw_host.decode("ascii")},
                ) as response:
                    if response.has_redirect_location:
                        target = target.join(response.headers["location"])
                        continue
                    if not response.is_success:
                        raise RemoteDownloadError(
                            f"Download failed: the server returned {response.status_code}"
                        )
                    buffer = bytearray()
                    async for part in response.aiter_bytes():
                        buffer.extend(part)
                        if len(buffer) > max_bytes:
                            raise RemoteFileTooLargeError(
                                f"Remote file exceeds {max_bytes} bytes"
                            )
                    filename = filename_from_headers(response.headers)
                    return bytes(buffer), filename or target.path.rsplit("/", 1)[-1] or None
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise RemoteDownloadError(f"Download failed: {exc}") from exc
    raise RemoteDownloadError("Download failed: too many redirects")
