"""세션이 앱의 어느 메뉴에 보이나(집주인 지시 LEADER-1210 정정, 설계 AR-64 A — 엔진 DB는 그대로).

롤플레이 레포(레포 git 설정 `ikran.nova = rp`, rpdesk와 같은 표시)의 griffin 소속 세션은 그리핀이 아니라 '롤플레이' 메뉴에 보인다.
실행은 그리핀 세션 그대로다(rp turn·grok·노바 팩 `rp:<번호>`). 바뀌는 것은 목록에 어디 보이나뿐:
  - `GET /v1/repos`·`GET /v1/sessions`는 기본(griffin)으로 롤플레이를 빼고, `menu=roleplay`일 때만 그것만 준다.
  - 세션 요약·이벤트 줄에 `menu: "roleplay"`를 싣는다 — 서버가 그리핀 목록·알림 대신 롤플레이 목록·알림으로 보낸다.
레포마다 git을 띄우지 않게 레포 경로별로 60초 기억한다(서버 cc_view._REPO_NOVA와 같은 꼴, #684).
"""

import threading
import time

from .store import GRIFFIN
from .workspace import _git_sync

NOVA_KEY = "ikran.nova"  # rpdesk.NOVA_KEY와 같은 레포 표시
RP = "rp"
ROLEPLAY = "roleplay"  # 앱 메뉴 키(서버 catalog "roleplay")
GRIFFIN_MENU = "griffin"
ALL = "all"  # 거르지 않음 — 엔진 안쪽·시험용
MENUS = (GRIFFIN_MENU, ROLEPLAY, ALL)
TTL = 60.0

_seen: dict[str, tuple[float, bool]] = {}
_lock = threading.Lock()


def is_rp_path(path: str | None) -> bool:
    """그 레포 폴더가 롤플레이 레포인가(`git config ikran.nova` = rp). 못 읽으면 아니다."""
    path = str(path or "")
    if not path:
        return False
    now = time.monotonic()
    with _lock:
        hit = _seen.get(path)
    if hit and now - hit[0] < TTL:
        return hit[1]
    code, out = _git_sync(path, "config", "--get", NOVA_KEY)
    rp = code == 0 and out == RP
    with _lock:
        _seen[path] = (now, rp)
    return rp


def rp_repos(store) -> frozenset[int]:
    """롤플레이 레포 번호들."""
    return frozenset(r["id"] for r in store.repos() if is_rp_path(r["path"]))


def menu_of(s: dict, rp: frozenset[int]) -> str:
    """세션(store 줄)이 보일 메뉴: griffin 소속이고 롤플레이 레포면 roleplay, 아니면 griffin(노바·tf 모듈 대화는 제 소속 길로 따로 보인다)."""
    if (s.get("scope") or GRIFFIN) == GRIFFIN and s.get("repo_id") in rp:
        return ROLEPLAY
    return GRIFFIN_MENU


def filter_repos(rows: list[dict], menu: str) -> list[dict]:
    if menu == ALL:
        return rows
    want = menu == ROLEPLAY
    return [r for r in rows if is_rp_path(r["path"]) == want]
