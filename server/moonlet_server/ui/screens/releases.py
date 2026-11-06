"""업데이트 기록(home/releases): 지난 앱 업데이트의 변경 내용을 최신순으로(집주인 지시 LEADER-418).
배포 상태(home/deploy): 플랫폼별 지금 배포된 최신 버전과 이 기기 버전 비교(집주인 지시 LEADER-533).

둘 다 '전체' 화면 맨 아래 '앱' 묶음에서 연다. 권한은 home으로 검사한다(누구나 보는 앱 소식).
업데이트 기록은 날짜별 묶음 머리 + 카드 안 줄(변경 내용 · 플랫폼 버전) — '전체' 화면 메뉴 목록과 같은 모양이다.
같은 날 같은 문구로 낸 Android·데스크톱은 한 줄로 합친다.
"""

from datetime import datetime, timedelta, timezone

from ...release_history import PAST_RELEASES
from ...releases import PLATFORMS, ReleaseStore
from ..nodes import card, empty_state, list_item, screen, section, status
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


DEPLOY_LABELS = {"android": "Android", "desktop": "데스크톱(Mac)", "windows": "데스크톱(Windows)"}


def _store(ctx: UiContext) -> ReleaseStore:
    return ReleaseStore(ctx.app.state.settings.releases_dir)


def _when(at: str) -> str:
    t = datetime.fromisoformat(at).astimezone(KST)
    return f"{t.month}월 {t.day}일 {t.hour:02d}:{t.minute:02d} 배포"


def this_device(ctx: UiContext, latest: dict) -> tuple[str | None, list]:
    """이 기기가 따라가는 릴리스 플랫폼(모르면 None)과 '이 기기' 묶음.

    Android는 기기 플랫폼으로 안다. 데스크톱은 X-Moonlet-Release로 Mac·Windows를 가리고, 그 헤더 전 앱은
    두 쪽 최신 이상일 때만 '최신'이라 말한다(어느 쪽 앱인지 몰라 한쪽으로 잘못 비교하지 않는다).
    """
    code, wire = ctx.device_version_code, ctx.device_platform
    platform = ctx.release_platform or ("android" if wire == "android" else None)
    if code is None or wire not in ("android", "desktop"):
        return None, [section("이 기기"), card(list_item("이 기기는 앱 안 업데이트를 쓰지 않아요",
                                                       supporting="Android·데스크톱 앱에서 이 기기 버전과 비교해 보여요"),
                                             padding="none", spacing="none")]
    candidates = [platform] if platform else ["desktop", "windows"]
    names = {r.version_code: r.version_name for p in candidates for r in _store(ctx).history(p)}
    name = names.get(code, f"versionCode {code}")
    newest = [latest[p] for p in candidates if latest.get(p)]
    label = DEPLOY_LABELS[platform] if platform else "데스크톱"
    if newest and all(code >= r.version_code for r in newest):
        line, tone, word = "가장 최근에 배포된 버전이에요", "done", "최신"
    elif platform and newest:
        line, tone, word = f"새 버전({newest[0].version_name})이 나와 있어요", "human", "업데이트 있음"
    elif newest:
        line, tone, word = "Mac·Windows 중 어느 앱인지 몰라 비교하지 못했어요 — 다음 업데이트부터 보여요", "idle", "확인 못 함"
    else:
        line, tone, word = "아직 배포된 버전이 없어요", "idle", "확인 못 함"
    return platform, [section("이 기기"), card(list_item(f"{label} {name}", supporting=line, trailing=status(word, tone)),
                                              padding="none", spacing="none")]


@ui_screen("home/deploy")
def deploy(ctx: UiContext) -> dict:
    """배포 상태(집주인 지시 LEADER-533): 플랫폼마다 지금 배포된 최신 버전(latest.json)과 이 기기 버전 비교. 읽기만 한다."""
    store = _store(ctx)
    latest = {p: store.latest(p) for p in DEPLOY_LABELS}
    mine, device = this_device(ctx, latest)
    rows = [
        list_item(f"{DEPLOY_LABELS[p]} {r.version_name}" if r else DEPLOY_LABELS[p],
                  overline=_when(r.published_at) if r else None,
                  supporting=(r.notes.strip() or "변경 내용 없음") if r else "아직 배포된 버전이 없어요",
                  trailing=status("이 기기", "live", style="dot_text") if p == mine else None)
        for p, r in latest.items()
    ]
    return screen(
        "배포 상태",
        *device,
        section("플랫폼별 최신 버전"),
        card(*rows, padding="none", spacing="none"),
        topics=["home"],
        bg="bg_grouped",
    )


@ui_screen("home/releases")
def releases(ctx: UiContext) -> dict:
    rows = _rows(entries(_store(ctx)))
    return screen(
        "업데이트 기록",
        *(rows or [empty_state("history", "아직 업데이트 기록이 없어요")]),
        topics=["home"],
        bg="bg_grouped",
    )
