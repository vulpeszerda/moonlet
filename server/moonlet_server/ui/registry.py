"""SDUI 화면·액션 등록.

route는 "<메뉴 키>" 또는 "<메뉴 키>/<하위 화면>"이고, 권한은 앞부분(메뉴 키)으로 검사한다.

    @ui_screen("checklist")
    def checklist(ctx: UiContext) -> dict: return screen("체크리스트", ...)

    @ui_action("checklist", "add")
    def add(ctx: UiContext): ...   # None이면 같은 화면을 다시 그려 돌려준다. 화면 dict나 명령 리스트를 돌려도 된다.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from ..models import User

ScreenFn = Callable[["UiContext"], dict[str, Any]]
ActionFn = Callable[["UiContext"], dict[str, Any] | list[dict[str, Any]] | None]

SCREENS: dict[str, ScreenFn] = {}
ACTIONS: dict[tuple[str, str], ActionFn] = {}


class UiError(Exception):
    """사용자에게 그대로 보여 줄 오류(입력 검증 실패 등). 400으로 응답한다."""


@dataclass
class UiContext:
    user: User
    session: Session
    route: str
    params: dict[str, str]
    form: dict[str, Any] = field(default_factory=dict)
    args: dict[str, Any] = field(default_factory=dict)
    # 앱 렌더러 버전(X-Moonlet-UI). 새 노드 타입을 쓸 때 구버전 앱에는 다른 화면을 줄 수 있다.
    client_version: int = 1
    # 이 기기 앱: 기기 플랫폼(X-Moonlet-Client의 android|desktop|ios|web)·versionCode·릴리스 플랫폼(X-Moonlet-Release —
    # 데스크톱은 기기 플랫폼이 desktop 하나라 macOS("desktop")·Windows("windows")를 이걸로 가린다). 없으면 None.
    device_platform: str | None = None
    device_version_code: int | None = None
    release_platform: str | None = None
    # 앱 설치 번호(X-Moonlet-Client 세 번째 칸). 헤더는 꾸밀 수 있어 본인 증거로 쓰지 않는다(주식 지문 확인은 서명을 함께 본다).
    device_id: str | None = None
    app: Any = None
    invalidated: set[str] = field(default_factory=set)
    # 액션이 끝난 뒤 이벤트 루프에서 할 일(웹소켓으로 보내기 등). 액션은 스레드에서 돈다.
    after: list[Callable[[], Awaitable[Any]]] = field(default_factory=list)
    # 가족을 자기 기사 토론 노바 대화 길에 들였다(nova_guest.admit만 켠다, LEADER-1177). 켜지면 ui.screens.cc._member_only가 지나간다
    nova_guest: bool = False

    @property
    def feature(self) -> str:
        return self.route.split("/", 1)[0]

    @property
    def user_label(self) -> str:
        return self.user.display_name or self.user.email

    def can(self, permission: str) -> bool:
        return permission in self.user.role.permission_keys

    def invalidate(self, *topics: str) -> None:
        """이 주제를 보고 있는 모든 기기가 화면을 다시 불러오게 한다(액션이 끝난 뒤 웹소켓으로 알림)."""
        self.invalidated.update(topics or (self.feature,))

    def text(self, key: str, default: str = "") -> str:
        """폼 값(입력 칸)을 문자열로. 앞뒤 공백은 뺀다."""
        value = self.form.get(key, default)
        return str(value if value is not None else default).strip()

    def arg(self, key: str, default: Any = None) -> Any:
        return self.args.get(key, default)

    def int_arg(self, key: str) -> int:
        try:
            return int(self.args[key])
        except (KeyError, TypeError, ValueError):
            raise UiError("잘못된 요청입니다") from None


def ui_screen(route: str) -> Callable[[ScreenFn], ScreenFn]:
    def register(fn: ScreenFn) -> ScreenFn:
        if route in SCREENS:
            raise ValueError(f"화면 중복 등록: {route}")
        SCREENS[route] = fn
        return fn

    return register


def ui_action(route: str, name: str) -> Callable[[ActionFn], ActionFn]:
    def register(fn: ActionFn) -> ActionFn:
        if (route, name) in ACTIONS:
            raise ValueError(f"액션 중복 등록: {route} {name}")
        ACTIONS[(route, name)] = fn
        return fn

    return register
