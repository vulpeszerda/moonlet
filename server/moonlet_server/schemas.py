from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from .models import UserStatus


class GoogleLoginRequest(BaseModel):
    id_token: str


class DevLoginRequest(BaseModel):
    email: str


class MenuOut(BaseModel):
    key: str
    title: str
    group: str
    order: int


class RoleRef(BaseModel):
    key: str
    name: str


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str | None
    picture_url: str | None
    role: RoleRef
    status: UserStatus
    is_owner: bool
    created_at: datetime
    last_login_at: datetime | None


class MeOut(BaseModel):
    user: UserOut
    permissions: list[str]
    menus: list[MenuOut]


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    me: MeOut


class InviteRequest(BaseModel):
    email: EmailStr
    role_key: str


class MemberUpdateRequest(BaseModel):
    role_key: str | None = None
    status: UserStatus | None = None


class PermissionOut(BaseModel):
    key: str
    title: str
    group: str


class RoleOut(BaseModel):
    key: str
    name: str
    is_system: bool
    editable: bool
    permissions: list[str]
    member_count: int


class RoleCreateRequest(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,31}$")
    name: str = Field(min_length=1, max_length=64)
    permissions: list[str] = []


class RoleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    permissions: list[str] | None = None


class FeatureContentOut(BaseModel):
    key: str
    title: str
    body: str
