import uuid

from fastapi import APIRouter, HTTPException, status
from jose import JWTError

from app.auth.deps import CurrentUser, PublicSession, TenantSession
from app.auth.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    RefreshRequest,
    TenantOut,
    TenantRegisterRequest,
    TokenPair,
    UserOut,
)
from app.auth.service import (
    AuthService,
    InvalidCredentialsError,
    TenantAlreadyExistsError,
)
from app.core.security import decode_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
async def register_tenant(data: TenantRegisterRequest, session: PublicSession) -> TenantOut:
    try:
        tenant, _ = await AuthService(session).register_tenant(data)
    except TenantAlreadyExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return TenantOut.model_validate(tenant)


@router.post("/login", response_model=TokenPair)
async def login(data: LoginRequest, session: PublicSession) -> TokenPair:
    try:
        return await AuthService(session).login(data)
    except InvalidCredentialsError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc


@router.post("/refresh", response_model=TokenPair)
async def refresh(data: RefreshRequest, session: PublicSession) -> TokenPair:
    try:
        payload = decode_token(data.refresh_token, expected_type="refresh")
        user_id = uuid.UUID(payload["sub"])
        tenant_id = uuid.UUID(payload["tenant_id"])
    except (JWTError, KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token") from exc
    try:
        return await AuthService(session).refresh(user_id, tenant_id)
    except InvalidCredentialsError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    data: PasswordChangeRequest, user: CurrentUser, session: TenantSession
) -> None:
    """Lets invited users replace the password their admin set for them."""
    # 400, not 401: the token is fine, and clients treat 401 as "signed out"
    if not verify_password(data.current_password, user.hashed_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.hashed_password = hash_password(data.new_password)
    await session.flush()
