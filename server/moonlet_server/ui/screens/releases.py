"""업데이트 기록(home/releases): 지난 앱 업데이트의 변경 내용을 최신순으로(집주인 지시 LEADER-418).
배포 상태(home/deploy): 플랫폼별 지금 배포된 최신 버전과 이 기기 버전 비교, 머지됐지만 아직 배포 안 된 앱 변경,
집주인만 보는 '지금 배포'(집주인 지시 LEADER-533). '지금 배포'는 30분 묶음을 기다리지 않고 배포하라는 지시를
moonlet tf에 보낼 뿐이다 — 배포는 moonlet tf(DV)가 늘 하던 절차·잠금으로 하고, 강제 업데이트는 걸지 않는다.

둘 다 '전체' 화면 맨 아래 '앱' 묶음에서 연다. 권한은 home으로 검사한다(누구나 보는 앱 소식).
업데이트 기록은 날짜별 묶음 머리 + 카드 안 줄(변경 내용 · 플랫폼 버전) — '전체' 화면 메뉴 목록과 같은 모양이다.
같은 날 같은 문구로 낸 Android·데스크톱은 한 줄로 합친다.
"""

import time
from datetime import datetime, timedelta, timezone

from ... import tf
from ...release_history import PAST_RELEASES
from ...release_queue import APPS
from ...releases import PLATFORMS, ReleaseStore
from ..nodes import button, call, card, empty_state, list_item, screen, section, status, text, toast
from ..registry import UiContext, UiError, ui_action, ui_screen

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
MAX_WAITING = 20
FLUSH_SECONDS = 30 * 60  # '지금 배포'를 누른 뒤 이만큼은 다시 보내지 않는다(그사이 moonlet tf가 배포한다)
FLUSH_CONFIRM = "배포를 기다리는 앱 변경을 지금 배포할까요? 기기마다 업데이트 알림이 가요(강제 업데이트는 아니에요)."
FLUSH_TEXT = (
    "[배포 상태 화면 '지금 배포'] 배포를 기다리는 앱 변경을 30분 묶음을 기다리지 않고 지금 배포해 주세요"
    "(DV ops release_app, 층 규칙 2절 앱 배포 상시 승인 — 이미 머지·확인된 변경만, 강제 업데이트(--mandatory) 아님).\n"
    "지금 보이는 대기 변경:\n"
)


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


def _ago(ts: float) -> str:
    sec = time.time() - ts
    if sec < 3600:
        return f"{max(1, int(sec // 60))}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    return datetime.fromtimestamp(ts, KST).strftime("%-m월 %-d일")


def _requested(ctx: UiContext) -> tuple[float, str] | None:
    """FLUSH_SECONDS 안에 누가 '지금 배포'를 눌렀으면 (그 시각, 티켓) — 그동안 버튼 대신 요청했다고 보인다."""
    req = ctx.app.state.release_queue.requested
    return req if req and time.time() - req[0] < FLUSH_SECONDS else None


def _waiting(ctx: UiContext) -> list:
    """'배포를 기다리는 변경' 묶음. 저장소를 안 정한 서버(개발)는 묶음 자체가 없다."""
    q = ctx.app.state.release_queue
    if q.repo is None:
        return []
    pending = q.pending()
    if pending is None:
        return [section("배포를 기다리는 변경"), card(list_item("변경 목록을 읽지 못했어요", supporting="잠시 뒤 다시 열어 주세요"),
                                                padding="none", spacing="none")]
    if not pending.changes:
        rows = [list_item("배포를 기다리는 변경이 없어요", supporting="머지된 앱 변경은 모두 배포됐어요")]
    else:
        rows = [list_item(c.subject, overline=f"{_ago(c.merged_at)} 머지 · {' · '.join(APPS[a] for a in c.apps)}")
                for c in pending.changes[:MAX_WAITING]]
        if len(pending.changes) > MAX_WAITING:
            rows.append(list_item(f"그 밖에 {len(pending.changes) - MAX_WAITING}개 더"))
    out = [section("배포를 기다리는 변경"), card(*rows, padding="none", spacing="none")]
    if not pending.fetched:
        out.append(text("GitHub에서 최신 목록을 받지 못해 서버가 마지막으로 아는 내용이에요", style="body_small", color="text_muted"))
    if pending.changes:
        out.append(text("머지가 끝나고 30분 동안 다른 머지가 없으면 moonlet tf가 모아서 배포해요(3시간 넘게 기다리면 바로).",
                         style="body_small", color="text_muted"))
    if ctx.user.is_owner and pending.changes:
        if req := _requested(ctx):
            out.append(text(f"{_ago(req[0])}에 배포를 요청했어요({req[1]}) — moonlet tf가 배포하면 위 목록이 비어요",
                            style="body_medium", color="accent"))
        else:
            out.append(button("지금 배포", call("flush", confirm=FLUSH_CONFIRM), icon="send"))
    return out


@ui_screen("home/deploy")
def deploy(ctx: UiContext) -> dict:
    """배포 상태(집주인 지시 LEADER-533): 플랫폼마다 지금 배포된 최신 버전(latest.json)과 이 기기 버전 비교,
    배포를 기다리는 앱 변경, 집주인만 '지금 배포'. 화면은 읽기만 하고, 버튼은 moonlet tf에 지시를 보낼 뿐이다."""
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
        *_waiting(ctx),
        topics=["home"],
        bg="bg_grouped",
    )


@ui_action("home/deploy", "flush")
def flush(ctx: UiContext):
    """집주인만: 30분 묶음을 기다리지 않고 지금 배포하라는 지시를 moonlet tf(cc_tf_node — 그리핀과 같은 moonlet tf 루트)에 보낸다.
    두 번 돌지 않게: 이 서버는 FLUSH_SECONDS 안에 다시 보내지 않고, moonlet tf 쪽도 배포 잠금으로 한 번에 하나만 돈다."""
    if not ctx.user.is_owner:
        raise UiError("집주인만 배포를 요청할 수 있어요")
    if _requested(ctx):
        raise UiError("이미 배포를 요청했어요. moonlet tf가 배포하면 목록이 비어요")
    q = ctx.app.state.release_queue
    pending = q.pending()
    if not pending or not pending.changes:
        raise UiError("배포를 기다리는 변경이 없어요")
    node_id = ctx.app.state.settings.cc_tf_node
    node = next((n for n in tf.load_nodes(ctx.app.state.settings) if n.id == node_id), None)
    if node is None:
        raise UiError("moonlet tf를 찾지 못했어요")
    lines = "\n".join(f"- {c.sha[:7]} {c.subject}" for c in pending.changes[:MAX_WAITING])
    try:
        sent = ctx.app.state.tf.send(node, ctx.user, FLUSH_TEXT + lines, "P1", [])
    except tf.TfError as e:
        raise UiError(str(e)) from None
    q.requested = (time.time(), str(sent.get("id") or "요청함"))
    ctx.invalidate("home")
    return [toast(f"배포를 요청했어요({q.requested[1]})")]


@ui_screen("home/releases")
def releases(ctx: UiContext) -> dict:
    rows = _rows(entries(_store(ctx)))
    return screen(
        "업데이트 기록",
        *(rows or [empty_state("history", "아직 업데이트 기록이 없어요")]),
        topics=["home"],
        bg="bg_grouped",
    )
