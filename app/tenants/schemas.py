from pydantic import BaseModel, EmailStr, Field

from app.tenants.models import UserRole


class UserCreateRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=255)
    role: UserRole = UserRole.VIEWER


class UserRoleUpdate(BaseModel):
    role: UserRole
