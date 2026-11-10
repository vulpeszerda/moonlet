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
    group_title: str  # 묶음 제목(catalog.GROUPS). 데스크톱 사이드바가 묶음 머리로 쓴다. 'home' 묶음은 ""(머리 없음)
    order: int
    icon: str  # 아이콘 이름(ui/icons.py)
    icon_path: str  # 아이콘 경로 데이터 — 앱이 그대로 그려서 새 아이콘도 앱 배포 없이 쓴다
    icon_path_outlined: str | None = None  # 하단 막대의 안 고른 칸에 그리는 윤곽 모양. 없으면 icon_path를 쓴다
    pin: int | None = None  # 폰 하단 막대 순서. 없으면 막대에 두지 않는다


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
