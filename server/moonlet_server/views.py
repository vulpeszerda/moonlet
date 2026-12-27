"""ORM 객체 → 응답 스키마 변환."""

from sqlalchemy.orm import object_session

from . import tf
from .catalog import ALL_FEATURES, GROUP_TITLES, OWNER_FEATURES, TF_FEATURE
from .models import User
from .schemas import MenuOut, MeOut, RoleRef, UserOut
from .ui.compat import FILES_RENDERER, LIBRARY_RENDERER, NOVEL_RENDERER, USAGE_RENDERER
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


def shown_keys(user: User, ui_version: int) -> set[str]:
    """메뉴 목록에 그릴 키(/api/me·'전체'). 권한은 granted_keys 그대로다 — 'Claude'(admin.claude)는 'AI 사용량' 안 화면을 아는
    앱(렌더러 USAGE_RENDERER)에서만 목록에서 빠진다(UP-262). 옛 앱에는 남겨 맥 Claude 로그인 길이 사라지지 않게 한다."""
    return granted_keys(user) - hidden_keys(ui_version)


def hidden_keys(ui_version: int) -> set[str]:
    """권한이 있어도 이 렌더러 앱의 메뉴 목록에 안 그리는 키. 이용 요약도 지금 앱(가장 높은 렌더러)에서 빠지는 메뉴를
    '안 쓰는 기능'으로 세지 않으려고 같은 기준을 쓴다(LEADER-1193)."""
    out = set()
    if ui_version >= USAGE_RENDERER:
        out.add("admin.claude")
    if ui_version < FILES_RENDERER:
        out.add("files")  # 네이티브 '파일' 화면이 없는 옛 앱(AR-51)
    if ui_version < LIBRARY_RENDERER:
        out.add("library")  # 네이티브 '서재' 화면이 없는 옛 앱(UX-304)
    if ui_version < NOVEL_RENDERER:
        out.add("novel")  # 이어 읽는 뷰어가 없는 옛 앱(LEADER-1507)
    return out


def me_out(user: User, ui_version: int = 0) -> MeOut:
    granted = granted_keys(user)
    shown = shown_keys(user, ui_version)
    menus = [
        MenuOut(
            key=f.key, title=f.title, group=f.group, group_title=GROUP_TITLES[f.group], order=f.order, icon=f.icon, icon_path=ICON_PATHS[f.icon],
            icon_path_outlined=OUTLINED_ICON_PATHS.get(f.icon), pin=f.pin,
        )
        for f in ALL_FEATURES
        if f.key in shown
    ]
    return MeOut(user=user_out(user), permissions=sorted(granted), menus=menus)
