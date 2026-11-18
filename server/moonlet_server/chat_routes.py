"""공통 대화 화면 경로의 새 이름 `chat/…`(집주인 지시 LEADER-936 2단계, docs/chat-core.md "경로·주제 이름").

그리핀·tf 모듈 대화·노바가 같은 대화 화면을 쓰는데, 서버 화면 이름은 그리핀 메뉴 키 `admin.cc` 아래에 등록돼 있다.
노바·tf 모듈 대화가 그리핀 경로를 빌리지 않게 새 이름을 둔다:
  - 받기: 새 이름은 늘 받는다 — 같은 화면·같은 권한(등록된 이름 `admin.cc/…`로 풀어서 본다). 옛 이름도 그대로 받는다.
  - 보내기: 노바·tf 모듈 대화가 내보내는 경로는 렌더러 31(CHAT_NAMES_RENDERER) 이상 앱에만 새 이름, 30 이하 앱에는 옛 이름.
    그리핀은 자기 메뉴 키 `admin.cc/…`를 그대로 쓴다(그리핀이 그 위의 플러그인이다).
  - 이용 기록은 풀린 이름(`admin.cc/…`)으로 남는다 — 집계가 끊기지 않는다.
그리핀만 쓰는 화면(`admin.cc/repo`·`repos`·`schedule*`)은 새 이름이 없다. 앱 쪽 같은 표는 ui/chat ChatRoutes.kt CHAT_ROUTE_ALIASES.
"""

from typing import Any

from .ui.compat import CHAT_NAMES_RENDERER

# 새 이름 → 서버에 등록된 이름
ALIASES: dict[str, str] = {
    "chat": "admin.cc",
    "chat/archive": "admin.cc/archive",
    "chat/new": "admin.cc/new",
    "chat/session": "admin.cc/session",
    "chat/session/tickets": "admin.cc/session/tickets",
    "chat/rename": "admin.cc/rename",
    "chat/close": "admin.cc/close",
    "chat/menu": "admin.cc/menu",
    "chat/options": "admin.cc/options",
    "chat/models": "admin.cc/models",
}
NEW_NAMES = {old: new for new, old in ALIASES.items()}
# 새 이름을 내보내는 소속 — tf_chat.SCOPE·nova.SCOPE(test_chat_routes가 맞댄다. 그 모듈이 화면 모듈을 써서 여기서 import하지 않는다)
SCOPED = frozenset({"tf_module", "nova"})


def incoming(route: str) -> str:
    """받은 경로 → 등록된 이름(새 이름이면 옛 이름, 아니면 그대로)."""
    return ALIASES.get(route, route)


def outgoing(route: str, version: int) -> str:
    """내보낼 경로 — 새 이름을 아는 앱이면 새 이름."""
    return NEW_NAMES.get(route, route) if version >= CHAT_NAMES_RENDERER else route


def retarget(data: Any, version: int) -> Any:
    """화면 데이터·명령 안의 모든 경로(`"route"` 칸)를 새 이름으로 바꾼 사본. 새 이름을 모르는 앱이면 그대로 돌려준다.
    메뉴 키 칸(`menu`)과 params(소속 target = 메뉴 키 `admin.cc` 등)는 경로가 아니라 바꾸지 않는다."""
    if version < CHAT_NAMES_RENDERER:
        return data
    return _walk(data)


def _walk(x: Any) -> Any:
    if isinstance(x, dict):
        out = {k: _walk(v) for k, v in x.items()}
        if isinstance(r := out.get("route"), str) and r in NEW_NAMES:
            out["route"] = NEW_NAMES[r]
        return out
    if isinstance(x, list):
        return [_walk(v) for v in x]
    return x
