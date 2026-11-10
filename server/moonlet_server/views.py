"""ORM 객체 → 응답 스키마 변환."""

from sqlalchemy.orm import object_session

from . import tf
from .catalog import ALL_FEATURES, GROUP_TITLES, OWNER_FEATURES, TF_FEATURE
from .models import User
from .schemas import MenuOut, MeOut, RoleRef, UserOut
from .ui.icons import ICON_PATHS, OUTLINED_ICON_PATHS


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


def granted_keys(user: User) -> set[str]:
    """역할 권한 + 집주인 전용 메뉴 + 사람마다 주는 메뉴(tf)."""
    granted = set(user.role.permission_keys)
    if user.is_owner:
        granted |= {f.key for f in OWNER_FEATURES}
    session = object_session(user)
    if session is not None and tf.has_access(session, user):
        granted.add(TF_FEATURE.key)
    return granted


def me_out(user: User) -> MeOut:
    granted = granted_keys(user)
    menus = [
        MenuOut(
            key=f.key, title=f.title, group=f.group, group_title=GROUP_TITLES[f.group], order=f.order, icon=f.icon, icon_path=ICON_PATHS[f.icon],
            icon_path_outlined=OUTLINED_ICON_PATHS.get(f.icon), pin=f.pin,
        )
        for f in ALL_FEATURES
        if f.key in granted
    ]
    return MeOut(user=user_out(user), permissions=sorted(granted), menus=menus)
