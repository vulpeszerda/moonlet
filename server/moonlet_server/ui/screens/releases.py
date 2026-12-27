"""업데이트 기록(home/releases): 지난 앱 업데이트의 변경 내용을 최신순으로(집주인 지시 LEADER-418).
배포 상태(home/deploy): 이 기기 버전 비교, 그리고 플랫폼(Android·Mac·Windows)마다 묶음 하나 — 마지막 게시 버전·시각,
배포 중·실패(배포 스크립트가 남긴 status.json), 그 플랫폼에 아직 안 나간 변경, 집주인만 보는 '지금 배포'·'다시 시도'와
'강제 업데이트로 배포' 스위치(집주인 지시 LEADER-533·551). 버튼은 그 플랫폼만 30분 묶음을 기다리지 않고 맥에서 바로 배포를
띄운다(scripts/release-now.sh — tf 티켓을 거치지 않는다, LEADER-617). 겹침은 플랫폼별 배포 잠금(release_lock.py)이 막는다 —
moonlet tf의 묶음 배포도 같은 잠금을 쓴다. 강제 업데이트는 집주인이 스위치를 켜고 확인 창까지 눌렀을 때만 붙는다
(그 배포에 대한 사람 승인, 층 규칙 2절).

둘 다 '전체' 화면 맨 아래 '앱' 묶음에서 연다. 권한은 home으로 검사한다(누구나 보는 앱 소식).
업데이트 기록은 날짜별 묶음 머리 + 카드 안 줄(변경 내용 · 플랫폼 버전) — '전체' 화면 메뉴 목록과 같은 모양이다.
같은 날 같은 문구로 낸 Android·데스크톱은 한 줄로 합친다.
업데이트 기록 줄과 배포 상태의 플랫폼 줄을 누르면 버전 상세(home/releases/version)에서 변경 내용 전문을 본다(LEADER-752).
"""

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ... import release_lock
from ...release_history import PAST_RELEASES
from ...releases import PLATFORMS, DeployStatus, ReleaseStore
from ..nodes import button, call, card, empty_state, icon, list_item, navigate, screen, section, status, switch, text, text_field, toast
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
# windows는 desktop(macOS)과 같은 빌드·버전·문구로 내므로 '데스크톱' 하나로 보인다.
LABELS = {"android": "Android", "desktop": "데스크톱", "windows": "데스크톱"}


def entries(store: ReleaseStore) -> list[tuple[datetime, str, str, str, str]]:
    """(게시 시각, 플랫폼 키, 플랫폼 이름, 버전, 변경 내용) 최신순. 게시 서버 기록이 같은 버전의 옛 기록보다 앞선다.
    플랫폼 키는 버전 상세(home/releases/version)로 넘길 값이다."""
    seen: dict[tuple[str, str], tuple[datetime, str, str, str, str]] = {}
    recorded = [(r.platform, r.version_name, r.published_at, r.notes) for p in PLATFORMS for r in store.history(p)]
    for platform, version, at, notes in recorded + list(PAST_RELEASES):
        key = (LABELS[platform], version)
        if notes.strip() and key not in seen:
            seen[key] = (datetime.fromisoformat(at).astimezone(KST), platform, *key, notes.strip())
    return sorted(seen.values(), key=lambda e: e[0], reverse=True)


def _rows(items: list[tuple[datetime, str, str, str, str]]) -> list:
    """날짜 묶음 → 같은 문구끼리 한 줄(플랫폼 버전을 · 로 잇는다). 줄을 누르면 그 줄 첫 버전의 상세로 간다 —
    상세가 함께 낸 버전을 모두 보여 준다(LEADER-752)."""
    out, day, lines = [], None, {}
    def flush():
        if lines:
            out.extend([section(f"{day.month}월 {day.day}일"),
                        card(*[list_item(n, supporting=" · ".join(v), trailing=icon("chevron_right", color="text_muted"),
                                         action=navigate("home/releases/version", platform=first[0], version=first[1]))
                               for n, (first, v) in lines.items()], padding="none", spacing="none")])
    for at, platform, label, version, notes in items:
        if day is None or at.date() != day:
            flush()
            day, lines = at.date(), {}
        lines.setdefault(notes, ((platform, version), []))[1].append(f"{label} {version}")
    flush()
    return out


DEPLOY_LABELS = {"android": "Android", "desktop": "데스크톱(Mac)", "windows": "데스크톱(Windows)"}
MAX_WAITING = 20
DEFAULT_NOTES = "작은 개선과 수정이 있어요"  # 문구를 비운 '지금 배포' — 머지 제목이 기기 알림·업데이트 기록으로 나가지 않게(UX-494)
FLUSH_SECONDS = 10 * 60  # '지금 배포'를 누른 뒤 배포 기록(status.json)이 생기기 전까지 이만큼은 '시작함'으로 보고 다시 띄우지 않는다
STALE_SECONDS = 90 * 60  # '배포 중' 기록이 이만큼 그대로면 끊긴 배포로 본다(데스크톱 빌드·게시도 보통 30분 안)


def flush_confirm(platform: str, mandatory: bool) -> str:
    label = DEPLOY_LABELS[platform]
    if mandatory:
        return (f"{label} 앱을 강제 업데이트로 배포할까요? 기기에 강제 업데이트가 걸려요"
                "(이 버전이 꼭 받아야 하는 업데이트로 표시돼요).")
    return f"{label} 앱을 지금 배포할까요? 기기마다 업데이트 알림이 가요(강제 업데이트는 아니에요)."


def _store(ctx: UiContext) -> ReleaseStore:
    return ReleaseStore(ctx.app.state.settings.releases_dir)


def _when(at: str | datetime) -> str:
    t = (at if isinstance(at, datetime) else datetime.fromisoformat(at)).astimezone(KST)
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
    요청은 FLUSH_SECONDS가 지나거나, 그 뒤 배포가 시작(status)·게시(latest)되면 끝난 것으로 본다.
    배포 잠금이 쥐어져 있으면 기록이 없어도 배포 중이다(moonlet tf 묶음 배포가 빌드 전 확인을 하는 중 등)."""
    st, latest = store.status(platform), store.latest(platform)
    req = ctx.app.state.release_queue.requested.get(platform)
    if req and time.time() - req[0] < FLUSH_SECONDS and not any(
            at and _ts(at) >= req[0] for at in (st and st.at, latest and latest.published_at)):
        return "requested", req
    building = st if st and st.state == "building" else None
    if release_lock.busy(ctx.app.state.settings.release_lock_dir, platform):
        return "building", building
    if building:
        return ("building" if time.time() - _ts(st.at) < STALE_SECONDS else "stale"), st
    if st and st.state == "failed":
        return "failed", st
    return "idle", None


def _phase_row(phase: str, info) -> dict | None:
    if phase == "requested":
        at, forced = info
        return list_item("배포를 시작했어요", supporting=f"{_ago(at)}{' · 강제 업데이트' if forced else ''} — 맥에서 준비 중이에요. 곧 '배포 중'으로 바뀌어요",
                         trailing=status("시작함", "idle"))
    if phase == "building" and info is None:
        return list_item("배포 중", supporting="다른 배포가 돌고 있어요 — 끝나면 이 화면에 결과가 보여요", trailing=status("배포 중", "live"))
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


def _platform(ctx: UiContext, platform: str, latest, mine: str | None, pending, phase: str, info) -> list:
    """한 플랫폼 묶음: 머리(마지막 게시 버전·시각) · 지금 단계 · 이 플랫폼에 아직 안 나간 변경 · 집주인 버튼."""
    label, q = DEPLOY_LABELS[platform], ctx.app.state.release_queue
    head = list_item(f"{label} {latest.version_name}" if latest else label,
                     overline=_when(latest.published_at) if latest else None,
                     supporting=(latest.notes.strip() or "변경 내용 없음") if latest else "아직 배포된 버전이 없어요",
                     trailing=status("이 기기", "live", style="dot_text") if platform == mine else None,
                     action=navigate("home/releases/version", platform=platform, version=latest.version_name)
                     if latest and latest.notes.strip() else None)
    out = [section(label), card(head, _phase_row(phase, info), padding="none", spacing="none")]
    if pending is None:
        if q.repo is not None:
            out.append(text("배포를 기다리는 변경을 읽지 못했어요 — 잠시 뒤 다시 열어 주세요", style="body_small", color="text_muted"))
        return out
    changes = q.of(pending, platform)
    if changes:
        out.append(text(f"{label}에 아직 안 나간 변경 {len(changes)}개", style="body_small", color="text_muted"))
        if ctx.user.is_owner:  # 머지 제목은 집주인에게만 내려보낸다 — 가족은 개수만(UX-494)
            rows = [list_item(c.subject, overline=f"{_ago(c.merged_at)} 머지") for c in changes[:MAX_WAITING]]
            if len(changes) > MAX_WAITING:
                rows.append(list_item(f"그 밖에 {len(changes) - MAX_WAITING}개 더"))
            out.append(card(*rows, padding="none", spacing="none"))
    else:
        out.append(text(f"{label}에 배포를 기다리는 변경이 없어요", style="body_small", color="text_muted"))
    if ctx.user.is_owner and phase in ("idle", "failed", "stale") and (changes or phase != "idle"):
        forced = platform in q.forced
        out += [switch(f"force_{platform}", forced, label="강제 업데이트(--mandatory)로 배포", action=call("force", platform=platform)),
                text_field(f"notes_{platform}", placeholder=f"변경 내용(비우면 '{DEFAULT_NOTES}')"),
                button("다시 시도" if phase != "idle" else "지금 배포",
                       call("flush", confirm=flush_confirm(platform, forced), platform=platform),
                       icon="send")]
    return out


@ui_screen("home/deploy")
def deploy(ctx: UiContext) -> dict:
    """배포 상태(집주인 지시 LEADER-533·551): 이 기기 버전 비교, 그리고 플랫폼마다 마지막 게시(latest.json)·배포 중·실패(status.json)·
    그 플랫폼에 아직 안 나간 변경, 집주인만 버튼. 화면은 읽기만 하고, 버튼은 맥에서 배포 스크립트를 띄운다."""
    store = _store(ctx)
    latest = {p: store.latest(p) for p in DEPLOY_LABELS}
    mine, device = this_device(ctx, latest)
    q = ctx.app.state.release_queue
    pending = q.pending() if q.repo is not None else None
    # 실패·멈춤·배포 중인 플랫폼을 먼저(issue #742) — 같은 무리 안은 DEPLOY_LABELS 순서(안정 정렬). 단계는 한 번만 구한다.
    phases = {p: _phase(ctx, p, store) for p in DEPLOY_LABELS}
    order = sorted(DEPLOY_LABELS, key=lambda p: phases[p][0] == "idle")
    body = [n for p in order for n in _platform(ctx, p, latest[p], mine, pending, *phases[p])]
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
    """집주인만: 그 플랫폼만 30분 묶음을 기다리지 않고 맥에서 바로 배포를 띄운다(scripts/release-now.sh, LEADER-617 —
    tf 티켓을 만들지 않는다). 실패했으면 같은 버튼이 '다시 시도'다. 강제 업데이트 스위치가 켜져 있으면 --mandatory.
    두 번 돌지 않게: 누른 뒤 FLUSH_SECONDS 안·배포 잠금이 쥐어진 동안에는 다시 띄우지 않고, 띄운 스크립트도 잠금을 잡은 뒤에야 빌드한다."""
    platform = _owner_platform(ctx)
    settings, store, q = ctx.app.state.settings, _store(ctx), ctx.app.state.release_queue
    phase, _ = _phase(ctx, platform, store)
    if phase == "requested":
        raise UiError(f"이미 {DEPLOY_LABELS[platform]} 배포를 시작했어요. 곧 '배포 중'으로 바뀌어요")
    if phase == "building":
        raise UiError(f"{DEPLOY_LABELS[platform]}는 지금 배포 중이에요"
                      + (" — Mac·Windows는 한 번에 하나씩 내요" if platform != "android" else ""))
    pending = q.pending(wait=True)  # 낡은 캐시로 '기다리는 변경 없음'이라 거절하지 않게(issue #498)
    changes = q.of(pending, platform) if pending else []
    if not changes and phase == "idle":
        raise UiError(f"{DEPLOY_LABELS[platform]}에 배포를 기다리는 변경이 없어요")
    if not settings.release_runner or not Path(settings.release_runner).is_file():
        raise UiError("배포 스크립트를 찾지 못했어요")
    forced = platform in q.forced
    notes = " ".join(str(ctx.form.get(f"notes_{platform}") or "").split())[:200] or DEFAULT_NOTES
    try:
        release_lock.start(settings.release_runner, settings.release_lock_dir, platform, forced, notes)
    except OSError as e:
        raise UiError(f"배포를 띄우지 못했어요: {e}") from None
    q.requested[platform] = (time.time(), forced)
    q.forced.discard(platform)
    ctx.invalidate("home")
    return [toast(f"{DEPLOY_LABELS[platform]} 배포를 시작했어요")]


@ui_screen("home/releases")
def releases(ctx: UiContext) -> dict:
    rows = _rows(entries(_store(ctx)))
    return screen(
        "업데이트 기록",
        *(rows or [empty_state("history", "아직 업데이트 기록이 없어요")]),
        topics=["home"],
        bg="bg_grouped",
    )


@ui_screen("home/releases/version")
def version(ctx: UiContext) -> dict:
    """버전 상세(집주인 지시 LEADER-752): 업데이트 기록 줄과 배포 상태 플랫폼 줄이 함께 오는 곳. 맨 위에 이 변경을 같은 날 같은 문구로
    함께 낸 버전(연 버전이 먼저)과 게시 시각, 아래에 변경 내용 전문(자르지 않는다). 들어간 변경(머지 제목)은 집주인에게만."""
    platform, ver = ctx.params.get("platform", ""), ctx.params.get("version", "")
    items = entries(_store(ctx))
    found = next((e for e in items if platform in LABELS and (e[2], e[3]) == (LABELS[platform], ver)), None)
    if found is None:
        raise UiError("이 버전의 기록을 찾지 못했어요")
    at, _, label, _, notes = found
    together = [found] + [e for e in items if e is not found and e[0].date() == at.date() and e[4] == notes]
    # 집주인은 함께 낸 다른 버전 줄을 눌러 그 버전의 변경 목록으로 간다 — 업데이트 기록은 같은 문구를 한 줄로 합쳐 첫 버전만 연다
    link = lambda e: {} if e is found or not ctx.user.is_owner else {
        "action": navigate("home/releases/version", platform=e[1], version=e[3]),
        "trailing": icon("chevron_right", color="text_muted")}
    return screen(
        f"{label} {ver}",
        card(*[list_item(f"{e[2]} {e[3]}", supporting=_when(e[0]), **link(e)) for e in together], padding="none", spacing="none"),
        section("바뀐 것"),
        card(text(notes, style="body_large")),
        *(_changes(ctx, platform, ver) if ctx.user.is_owner else []),
        topics=["home"],
        bg="bg_grouped",
    )


def version_changes(ctx: UiContext, platform: str, ver: str) -> list[str] | None:
    """연 버전 하나에 들어간 머지 제목(최신순). 게시 때 기록(changes.jsonl)이 먼저, 없으면 버전 파일 커밋 사이로 다시 센 것
    (release_queue.past). 둘 다 없으면 None(기록 없음)."""
    recorded = _store(ctx).changes(platform).get(ver)
    if recorded is not None:
        return [str(c.get("subject", "")) for c in sorted(recorded, key=lambda c: c.get("merged_at", 0), reverse=True)]
    past = ctx.app.state.release_queue.past(platform).get(ver)
    return None if past is None else [c.subject for c in past]


def _changes(ctx: UiContext, platform: str, ver: str) -> list:
    """한 줄 요약 아래 그 버전의 머지 제목 원문(LEADER-970). 자르지 않는다 — list_item(머리 2줄)이 아니라 text, 개수도 접지 않는다."""
    subjects = version_changes(ctx, platform, ver)
    if subjects:
        return [section(f"들어간 변경 {len(subjects)}개"),
                card(*[text(s, style="body_medium") for s in subjects], spacing="md")]
    empty = ("이 버전에 새로 들어간 변경이 없어요" if subjects is not None
             else "기록 없음 — 변경 목록을 남기기 전에 나온 버전이에요")
    return [section("들어간 변경"), card(text(empty, style="body_medium", color="text_muted"))]
