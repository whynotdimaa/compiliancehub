import uuid

import pytest
from httpx import AsyncClient

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
PASSWORD = "/api/v1/auth/password"
USERS = "/api/v1/users"

TENANT_PAYLOAD = {
    "tenant_name": "Acme Corp",
    "tenant_slug": "acme",
    "admin_email": "admin@acme.com",
    "admin_password": "secret-password-1",
    "admin_full_name": "Admin",
}
AUDITOR = {"email": "Auditor@acme.com", "password": "auditor-password-1", "role": "auditor"}


async def _login(client: AsyncClient, email: str, password: str):
    return await client.post(
        LOGIN, json={"tenant_slug": "acme", "email": email, "password": password}
    )


async def _headers(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await _login(client, email, password)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
async def admin(client: AsyncClient) -> dict[str, str]:
    await client.post(REGISTER, json=TENANT_PAYLOAD)
    return await _headers(client, "admin@acme.com", "secret-password-1")


async def test_create_list_and_login(client: AsyncClient, admin):
    created = await client.post(USERS, json=AUDITOR, headers=admin)
    assert created.status_code == 201, created.text
    assert created.json()["email"] == "auditor@acme.com"
    assert created.json()["role"] == "auditor"
    assert "password" not in created.text

    listed = await client.get(USERS, headers=admin)
    assert {u["email"] for u in listed.json()} == {"admin@acme.com", "auditor@acme.com"}

    auditor = await _headers(client, "auditor@acme.com", "auditor-password-1")
    assert (await client.get(ME, headers=auditor)).json()["role"] == "auditor"


async def test_duplicate_email_conflict(client: AsyncClient, admin):
    await client.post(USERS, json=AUDITOR, headers=admin)
    duplicate = await client.post(
        USERS, json={**AUDITOR, "email": "auditor@acme.com"}, headers=admin
    )
    assert duplicate.status_code == 409
    assert len((await client.get(USERS, headers=admin)).json()) == 2


async def test_non_admins_cannot_manage_users(client: AsyncClient, admin):
    user_id = (await client.post(USERS, json=AUDITOR, headers=admin)).json()["id"]
    auditor = await _headers(client, "auditor@acme.com", "auditor-password-1")

    responses = [
        await client.get(USERS, headers=auditor),
        await client.post(USERS, json={**AUDITOR, "email": "x@acme.com"}, headers=auditor),
        await client.patch(f"{USERS}/{user_id}", json={"role": "admin"}, headers=auditor),
        await client.delete(f"{USERS}/{user_id}", headers=auditor),
    ]
    assert [r.status_code for r in responses] == [403] * 4
    assert (await client.get(USERS)).status_code == 401


async def test_role_change_applies_to_existing_tokens(client: AsyncClient, admin):
    user_id = (await client.post(USERS, json=AUDITOR, headers=admin)).json()["id"]
    auditor = await _headers(client, "auditor@acme.com", "auditor-password-1")

    resp = await client.patch(f"{USERS}/{user_id}", json={"role": "viewer"}, headers=admin)
    assert resp.status_code == 200
    assert (await client.get(ME, headers=auditor)).json()["role"] == "viewer"


async def test_removed_user_loses_access(client: AsyncClient, admin):
    user_id = (await client.post(USERS, json=AUDITOR, headers=admin)).json()["id"]
    auditor = await _headers(client, "auditor@acme.com", "auditor-password-1")

    assert (await client.delete(f"{USERS}/{user_id}", headers=admin)).status_code == 204
    assert (await client.get(ME, headers=auditor)).status_code == 401
    assert (await _login(client, "auditor@acme.com", "auditor-password-1")).status_code == 401


async def test_admin_cannot_lock_themselves_out(client: AsyncClient, admin):
    own_id = (await client.get(ME, headers=admin)).json()["id"]
    demote = await client.patch(f"{USERS}/{own_id}", json={"role": "viewer"}, headers=admin)
    remove = await client.delete(f"{USERS}/{own_id}", headers=admin)
    assert (demote.status_code, remove.status_code) == (409, 409)


async def test_unknown_user_404(client: AsyncClient, admin):
    resp = await client.delete(f"{USERS}/{uuid.uuid4()}", headers=admin)
    assert resp.status_code == 404


async def test_change_password(client: AsyncClient, admin):
    wrong = await client.post(
        PASSWORD, json={"current_password": "nope", "new_password": "new-password-1"}, headers=admin
    )
    assert wrong.status_code == 400

    changed = await client.post(
        PASSWORD,
        json={"current_password": "secret-password-1", "new_password": "new-password-1"},
        headers=admin,
    )
    assert changed.status_code == 204
    assert (await _login(client, "admin@acme.com", "secret-password-1")).status_code == 401
    assert (await _login(client, "admin@acme.com", "new-password-1")).status_code == 200
