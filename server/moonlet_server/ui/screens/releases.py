"""업데이트 기록(home/releases): 지난 앱 업데이트의 변경 내용을 최신순으로(집주인 지시 LEADER-418).

'전체' 화면 맨 아래 '앱' 묶음에서 연다. 권한은 home으로 검사한다(누구나 보는 앱 소식).
날짜별 묶음 머리 + 카드 안 줄(변경 내용 · 플랫폼 버전) — '전체' 화면 메뉴 목록과 같은 모양이다.
같은 날 같은 문구로 낸 Android·데스크톱은 한 줄로 합친다.
"""

from datetime import datetime, timedelta, timezone

from ...release_history import PAST_RELEASES
from ...releases import PLATFORMS, ReleaseStore
from ..nodes import card, empty_state, list_item, screen, section
from ..registry import UiContext, ui_screen

KST = timezone(timedelta(hours=9))
# windows는 desktop(macOS)과 같은 빌드·버전·문구로 내므로 '데스크톱' 하나로 보인다.
LABELS = {"android": "Android", "desktop": "데스크톱", "windows": "데스크톱"}


def entries(store: ReleaseStore) -> list[tuple[datetime, str, str, str]]:
    """(게시 시각, 플랫폼 이름, 버전, 변경 내용) 최신순. 게시 서버 기록이 같은 버전의 옛 기록보다 앞선다."""
    seen: dict[tuple[str, str], tuple[datetime, str, str, str]] = {}
    recorded = [(r.platform, r.version_name, r.published_at, r.notes) for p in PLATFORMS for r in store.history(p)]
    for platform, version, at, notes in recorded + list(PAST_RELEASES):
        key = (LABELS[platform], version)
        if notes.strip() and key not in seen:
            seen[key] = (datetime.fromisoformat(at).astimezone(KST), *key, notes.strip())
    return sorted(seen.values(), key=lambda e: e[0], reverse=True)


def _rows(items: list[tuple[datetime, str, str, str]]) -> list:
    """날짜 묶음 → 같은 문구끼리 한 줄(플랫폼 버전을 · 로 잇는다)."""
    out, day, lines = [], None, {}
    def flush():
        if lines:
            out.extend([section(f"{day.month}월 {day.day}일"),
                        card(*[list_item(n, supporting=" · ".join(v)) for n, v in lines.items()], padding="none", spacing="none")])
    for at, label, version, notes in items:
        if day is None or at.date() != day:
            flush()
            day, lines = at.date(), {}
        lines.setdefault(notes, []).append(f"{label} {version}")
    flush()
    return out


@ui_screen("home/releases")
def releases(ctx: UiContext) -> dict:
    rows = _rows(entries(ReleaseStore(ctx.app.state.settings.releases_dir)))
    return screen(
        "업데이트 기록",
        *(rows or [empty_state("history", "아직 업데이트 기록이 없어요")]),
        topics=["home"],
        bg="bg_grouped",
    )
