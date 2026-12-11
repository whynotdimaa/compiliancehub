"""Workspace members: admins add auditors and viewers, change roles, remove.

Runs in a tenant-bound session, so RLS scopes every lookup: another tenant's
user id is simply not found.

An admin cannot demote or remove themselves. That one rule also guarantees a
workspace always keeps an admin — whoever makes the change still is one.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth.deps import TenantSession, require_role
from app.auth.schemas import UserOut
from app.core.security import hash_password
from app.tenants.models import User, UserRole
from app.tenants.schemas import UserCreateRequest, UserRoleUpdate

router = APIRouter(prefix="/users", tags=["users"])

Admin = Annotated[User, Depends(require_role(UserRole.ADMIN))]


async def _get_other_user(user_id: uuid.UUID, admin: User, session: TenantSession) -> User:
    if user_id == admin.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You cannot change your own role or remove yourself"
        )
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")
    return user


@router.get("", response_model=list[UserOut])
async def list_users(admin: Admin, session: TenantSession) -> list[UserOut]:
    users = await session.scalars(select(User).order_by(User.created_at, User.email))
    return [UserOut.model_validate(u) for u in users]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(data: UserCreateRequest, admin: Admin, session: TenantSession) -> UserOut:
    user = User(
        tenant_id=admin.tenant_id,
        email=data.email.lower(),
        hashed_password=hash_password(data.password),
        full_name=data.full_name,
        role=data.role,
    )
    try:
        async with session.begin_nested():
            session.add(user)
    except IntegrityError as exc:  # uq_users_tenant_email
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"User '{data.email}' already exists"
        ) from exc
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
async def update_role(
    user_id: uuid.UUID, data: UserRoleUpdate, admin: Admin, session: TenantSession
) -> UserOut:
    user = await _get_other_user(user_id, admin, session)
    user.role = data.role
    await session.flush()
    return UserOut.model_validate(user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: uuid.UUID, admin: Admin, session: TenantSession) -> None:
    await session.delete(await _get_other_user(user_id, admin, session))
    await session.flush()
