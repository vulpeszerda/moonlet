"""ORM 객체 → 응답 스키마 변환."""

from .catalog import FEATURES, OWNER_FEATURES
from .models import User
from .schemas import MenuOut, MeOut, RoleRef, UserOut


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        picture_url=user.picture_url,
        role=RoleRef(key=user.role.key, name=user.role.name),
        status=user.status,
        is_owner=user.is_owner,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


def me_out(user: User) -> MeOut:
    granted = set(user.role.permission_keys)
    if user.is_owner:
        granted |= {f.key for f in OWNER_FEATURES}
    menus = [
        MenuOut(key=f.key, title=f.title, group=f.group, order=f.order)
        for f in sorted(FEATURES + OWNER_FEATURES, key=lambda f: f.order)
        if f.key in granted
    ]
    return MeOut(user=user_out(user), permissions=sorted(granted), menus=menus)
