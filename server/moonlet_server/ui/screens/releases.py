"""업데이트 기록(home/releases): 지난 앱 업데이트의 변경 내용을 최신순으로(집주인 지시 LEADER-418).
배포 상태(home/deploy): 이 기기 버전 비교, 그리고 플랫폼(Android·Mac·Windows)마다 묶음 하나 — 마지막 게시 버전·시각,
배포 중·실패(배포 스크립트가 남긴 status.json), 그 플랫폼에 아직 안 나간 변경, 집주인만 보는 '지금 배포'·'다시 시도'와
'강제 업데이트로 배포' 스위치(집주인 지시 LEADER-533·551). 버튼은 그 플랫폼만 30분 묶음을 기다리지 않고 배포하라는 지시를
moonlet tf에 보낼 뿐이다 — 배포는 moonlet tf(DV)가 늘 하던 절차·잠금으로 한다. 강제 업데이트는 집주인이 스위치를 켜고
확인 창까지 눌렀을 때만 지시에 담긴다(그 배포에 대한 사람 승인, 층 규칙 2절).

둘 다 '전체' 화면 맨 아래 '앱' 묶음에서 연다. 권한은 home으로 검사한다(누구나 보는 앱 소식).
업데이트 기록은 날짜별 묶음 머리 + 카드 안 줄(변경 내용 · 플랫폼 버전) — '전체' 화면 메뉴 목록과 같은 모양이다.
같은 날 같은 문구로 낸 Android·데스크톱은 한 줄로 합친다.
"""

import time
from datetime import datetime, timedelta, timezone

from ... import tf
from ...release_history import PAST_RELEASES
from ...releases import PLATFORMS, DeployStatus, ReleaseStore
from ..nodes import button, call, card, empty_state, list_item, screen, section, status, switch, text, toast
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
FLUSH_SECONDS = 30 * 60  # 그 플랫폼 '지금 배포'를 누른 뒤 이만큼은 다시 보내지 않는다(그사이 moonlet tf가 배포를 시작한다)
STALE_SECONDS = 90 * 60  # '배포 중' 기록이 이만큼 그대로면 끊긴 배포로 본다(데스크톱 빌드·게시도 보통 30분 안)


def flush_confirm(platform: str, mandatory: bool) -> str:
    label = DEPLOY_LABELS[platform]
    if mandatory:
        return (f"{label} 앱을 강제 업데이트로 배포할까요? 기기에 강제 업데이트가 걸려요"
                "(이 버전이 꼭 받아야 하는 업데이트로 표시돼요).")
    return f"{label} 앱을 지금 배포할까요? 기기마다 업데이트 알림이 가요(강제 업데이트는 아니에요)."


def flush_text(platform: str, mandatory: bool, failed: DeployStatus | None, changes: list) -> str:
    """moonlet tf에 보내는 지시. Leader가 이걸 DV ops release_app(target = 이 플랫폼, mandatory)으로 옮긴다."""
    head = (f"[배포 상태 화면 '지금 배포'] {DEPLOY_LABELS[platform]}만 30분 묶음을 기다리지 않고 지금 배포해 주세요"
            f"(DV ops release_app, target \"{platform}\" — 다른 플랫폼은 그대로).\n")
    force = ("강제 업데이트(--mandatory): 예 — 집주인이 배포 상태 화면에서 '강제 업데이트로 배포'를 켜고 확인 창까지 눌렀어요"
             "(이 배포에 대한 사람 승인, 층 규칙 2절·LEADER-551). 이미 머지·확인된 변경만.\n"
             if mandatory else
             "강제 업데이트(--mandatory): 아니요 — 층 규칙 2절 앱 배포 상시 승인(이미 머지·확인된 변경만).\n")
    retry = f"다시 시도예요. 지난 배포 {failed.version_name} 실패: {failed.reason or '이유 기록 없음'}\n" if failed else ""
    lines = "\n".join(f"- {c.sha[:7]} {c.subject}" for c in changes[:MAX_WAITING]) or "- (없음)"
    return head + force + retry + "지금 보이는 대기 변경:\n" + lines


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


def _ts(at: str) -> float:
    return datetime.fromisoformat(at).timestamp()


def _phase(ctx: UiContext, platform: str, store: ReleaseStore) -> tuple[str, tuple | DeployStatus | None]:
    """그 플랫폼의 지금 단계: requested(눌렀고 아직 시작 전) · building · stale(배포 중 기록이 끊김) · failed · idle.
    요청은 FLUSH_SECONDS가 지나거나, 그 뒤 배포가 시작(status)·게시(latest)되면 끝난 것으로 본다."""
    st, latest = store.status(platform), store.latest(platform)
    req = ctx.app.state.release_queue.requested.get(platform)
    if req and time.time() - req[0] < FLUSH_SECONDS and not any(
            at and _ts(at) >= req[0] for at in (st and st.at, latest and latest.published_at)):
        return "requested", req
    if st and st.state == "building":
        return ("building" if time.time() - _ts(st.at) < STALE_SECONDS else "stale"), st
    if st and st.state == "failed":
        return "failed", st
    return "idle", None


def _phase_row(phase: str, info) -> dict | None:
    if phase == "requested":
        at, ticket, forced = info
        return list_item("배포를 요청했어요", supporting=f"{_ago(at)} · {ticket}{' · 강제 업데이트' if forced else ''} — moonlet tf가 곧 시작해요",
                         trailing=status("요청함", "idle"))
    if phase == "building":
        return list_item(f"{info.version_name} 배포 중", supporting=f"{_ago(_ts(info.at))} 시작 — 빌드·게시까지 보통 10~30분 걸려요",
                         trailing=status("배포 중", "live"))
    if phase == "stale":
        return list_item(f"{info.version_name} 배포가 끊긴 것 같아요", supporting=f"{_ago(_ts(info.at))} 시작한 뒤 끝났다는 기록이 없어요",
                         trailing=status("멈춤", "blocked"))
    if phase == "failed":
        return list_item(f"{info.version_name} 배포 실패", overline=_ago(_ts(info.at)), supporting=info.reason or "실패 이유를 남기지 못했어요",
                         trailing=status("실패", "blocked"))
    return None


def _platform(ctx: UiContext, platform: str, store: ReleaseStore, latest, mine: str | None, pending) -> list:
    """한 플랫폼 묶음: 머리(마지막 게시 버전·시각) · 지금 단계 · 이 플랫폼에 아직 안 나간 변경 · 집주인 버튼."""
    label, q = DEPLOY_LABELS[platform], ctx.app.state.release_queue
    head = list_item(f"{label} {latest.version_name}" if latest else label,
                     overline=_when(latest.published_at) if latest else None,
                     supporting=(latest.notes.strip() or "변경 내용 없음") if latest else "아직 배포된 버전이 없어요",
                     trailing=status("이 기기", "live", style="dot_text") if platform == mine else None)
    phase, info = _phase(ctx, platform, store)
    out = [section(label), card(head, _phase_row(phase, info), padding="none", spacing="none")]
    if pending is None:
        if q.repo is not None:
            out.append(text("배포를 기다리는 변경을 읽지 못했어요 — 잠시 뒤 다시 열어 주세요", style="body_small", color="text_muted"))
        return out
    changes = q.of(pending, platform)
    if changes:
        rows = [list_item(c.subject, overline=f"{_ago(c.merged_at)} 머지") for c in changes[:MAX_WAITING]]
        if len(changes) > MAX_WAITING:
            rows.append(list_item(f"그 밖에 {len(changes) - MAX_WAITING}개 더"))
        out += [text(f"{label}에 아직 안 나간 변경 {len(changes)}개", style="body_small", color="text_muted"),
                card(*rows, padding="none", spacing="none")]
    else:
        out.append(text(f"{label}에 배포를 기다리는 변경이 없어요", style="body_small", color="text_muted"))
    if ctx.user.is_owner and phase in ("idle", "failed", "stale") and (changes or phase != "idle"):
        forced = platform in q.forced
        out += [switch(f"force_{platform}", forced, label="강제 업데이트(--mandatory)로 배포", action=call("force", platform=platform)),
                button("다시 시도" if phase != "idle" else "지금 배포",
                       call("flush", confirm=flush_confirm(platform, forced), platform=platform),
                       icon="send")]
    return out


@ui_screen("home/deploy")
def deploy(ctx: UiContext) -> dict:
    """배포 상태(집주인 지시 LEADER-533·551): 이 기기 버전 비교, 그리고 플랫폼마다 마지막 게시(latest.json)·배포 중·실패(status.json)·
    그 플랫폼에 아직 안 나간 변경, 집주인만 버튼. 화면은 읽기만 하고, 버튼은 moonlet tf에 지시를 보낼 뿐이다."""
    store = _store(ctx)
    latest = {p: store.latest(p) for p in DEPLOY_LABELS}
    mine, device = this_device(ctx, latest)
    q = ctx.app.state.release_queue
    pending = q.pending() if q.repo is not None else None
    body = [n for p in DEPLOY_LABELS for n in _platform(ctx, p, store, latest[p], mine, pending)]
    if pending is not None and not pending.fetched:
        body.append(text("GitHub에서 최신 목록을 받지 못해 서버가 마지막으로 아는 내용이에요", style="body_small", color="text_muted"))
    if pending is not None and pending.changes:
        body.append(text("머지가 끝나고 30분 동안 다른 머지가 없으면 moonlet tf가 모아서 배포해요(3시간 넘게 기다리면 바로).",
                         style="body_small", color="text_muted"))
    return screen("배포 상태", *device, *body, topics=["home"], bg="bg_grouped")


def _owner_platform(ctx: UiContext) -> str:
    if not ctx.user.is_owner:
        raise UiError("집주인만 배포를 요청할 수 있어요")
    platform = str(ctx.arg("platform") or "")
    if platform not in DEPLOY_LABELS:
        raise UiError("잘못된 요청입니다")
    return platform


@ui_action("home/deploy", "force")
def force(ctx: UiContext):
    """집주인만: 그 플랫폼 '강제 업데이트로 배포' 스위치. 다시 그려 버튼의 확인 창 문구를 바꾼다."""
    platform = _owner_platform(ctx)
    forced = ctx.app.state.release_queue.forced
    if ctx.form.get(f"force_{platform}") in (True, "true", "True", "1", 1):
        forced.add(platform)
    else:
        forced.discard(platform)
    ctx.invalidate("home")
    return []


@ui_action("home/deploy", "flush")
def flush(ctx: UiContext):
    """집주인만: 그 플랫폼만 30분 묶음을 기다리지 않고 배포하라는 지시(강제 업데이트 여부 포함)를
    moonlet tf(cc_tf_node — 그리핀과 같은 moonlet tf 루트)에 보낸다. 실패했으면 같은 버튼이 '다시 시도'다.
    두 번 돌지 않게: 플랫폼마다 요청 뒤 FLUSH_SECONDS 안·배포 중에는 다시 보내지 않고, moonlet tf 쪽도 배포 잠금으로 한 번에 하나만 돈다."""
    platform = _owner_platform(ctx)
    store, q = _store(ctx), ctx.app.state.release_queue
    phase, info = _phase(ctx, platform, store)
    if phase == "requested":
        raise UiError(f"이미 {DEPLOY_LABELS[platform]} 배포를 요청했어요. moonlet tf가 곧 시작해요")
    if phase == "building":
        raise UiError(f"{DEPLOY_LABELS[platform]}는 지금 배포 중이에요")
    pending = q.pending()
    changes = q.of(pending, platform) if pending else []
    if not changes and phase == "idle":
        raise UiError(f"{DEPLOY_LABELS[platform]}에 배포를 기다리는 변경이 없어요")
    node_id = ctx.app.state.settings.cc_tf_node
    node = next((n for n in tf.load_nodes(ctx.app.state.settings) if n.id == node_id), None)
    if node is None:
        raise UiError("moonlet tf를 찾지 못했어요")
    forced = platform in q.forced
    try:
        sent = ctx.app.state.tf.send(node, ctx.user, flush_text(platform, forced, info if phase != "idle" else None, changes), "P1", [])
    except tf.TfError as e:
        raise UiError(str(e)) from None
    q.requested[platform] = (time.time(), str(sent.get("id") or "요청함"), forced)
    q.forced.discard(platform)
    ctx.invalidate("home")
    return [toast(f"{DEPLOY_LABELS[platform]} 배포를 요청했어요({q.requested[platform][1]})")]


@ui_screen("home/releases")
def releases(ctx: UiContext) -> dict:
    rows = _rows(entries(_store(ctx)))
    return screen(
        "업데이트 기록",
        *(rows or [empty_state("history", "아직 업데이트 기록이 없어요")]),
        topics=["home"],
        bg="bg_grouped",
    )
