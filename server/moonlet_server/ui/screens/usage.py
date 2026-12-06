"""AI 사용량(집주인 전용, admin.usage — 지시 LEADER-895·897, 시안 UX-236 안 A · 결정 LEADER-898).

에이전트 카드마다 5시간 세션·이번 주 쓴 % 막대와 초기화까지 남은 시간, 맨 아래 CLI 버전 줄([업데이트]).
한도를 받는 길이 없는 OpenCode·grok는 마지막 카드에 버전 줄만. 숫자는 늘 "N% 사용"이다(100 = 다 씀, LEADER-409·916).
'Claude' 메뉴(admin.claude)를 대신한다(UP-262): Claude 로그인은 ⋮(UP-261 (나) — 로그인이 풀리면 Claude 카드에도 큰 버튼).
렌더러 28 앱은 이 메뉴 스택 안의 앱 화면(admin.usage/claude)으로, 옛 앱은 'Claude' 메뉴로 연다.
"""

import time
from datetime import datetime, timedelta

from anyio import from_thread

from ... import agent_updates as upd
from ... import agent_usage as au
from ... import claude_login as cl
from ... import claude_token
from ...cc import EngineError
from ...claude_quota import KST
from ...news import ai_choice
from ..compat import USAGE_RENDERER
from ..nodes import (button, call, card, column, icon_button, icon_item, navigate, open_menu, open_url, progress, reload, row, screen, sheet,
                     text, text_field, toast)
from ..registry import UiContext, UiError, ui_action, ui_screen

ROUTE = "admin.usage"
LOGIN_ROUTE = "admin.usage/claude"  # 앱 화면(Claude 로그인) — 서버 화면이 아니다
QUOTA_CARDS = (("claude", "Claude"), ("codex", "Codex"), ("kimi", "Kimi Code"))
VERSION_ONLY = ("opencode", "grok")
WEEKDAYS = "월화수목금토일"
TOKEN_DAYS = 365  # 자동 실행 토큰(`claude setup-token`)의 유효 기간
# 받침 없는 끝 글자로 읽히는 이름(을/를). 글자 끝이 영어라 소리로 정해 둔다
OBJ = {"claude": "를", "codex": "를", "kimi": "를", "opencode": "를", "grok": "을"}


def _owner_only(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def _ro(v: str) -> str:
    """버전 숫자 뒤 '으로/로'(끝 숫자를 읽은 소리: 0 영·3 삼·6 육은 받침이 있다)."""
    return "으로" if v and v[-1] in "036" else "로"


def reset_text(at: float, now: float) -> str:
    """"2시간 13분 뒤 초기화 (15:40)" · 하루 넘으면 "2일 19시간 뒤 초기화 (11/21 금 09:00)" · 1시간 안이면 "M분 뒤 초기화 (HH:MM)"."""
    when = datetime.fromtimestamp(at, KST)
    left = max(0, int(at - now) // 60)
    days, hours, minutes = left // 1440, left % 1440 // 60, left % 60
    if days:
        return f"{days}일 {hours}시간 뒤 초기화 ({when:%m/%d} {WEEKDAYS[when.weekday()]} {when:%H:%M})"
    if hours:
        return f"{hours}시간 {minutes}분 뒤 초기화 ({when:%H:%M})"
    return f"{minutes}분 뒤 초기화 ({when:%H:%M})"


def bar_color(used: int) -> str:
    return "success" if used <= 50 else "warning" if used <= 80 else "danger"


def _window(w: dict, now: float) -> dict:
    used = w["used"]
    value = text(f"{used}% 사용", style="body_medium", font_weight="bold") if used is not None \
        else text(w["note"] or "%를 아직 못 받음", style="body_medium", color="text_muted")
    return column(
        row(text(w["name"], style="body_medium"), value, arrange="space_between", align="center", width="fill"),
        used is not None and progress(used / 100, variant="linear", color=bar_color(used), width="fill"),
        w["resets_at"] and w["resets_at"] > now and text(reset_text(w["resets_at"], now), style="body_small", color="text_muted"),
        spacing="xs",
    )


def _login(ctx: UiContext) -> dict:
    """Claude 로그인 화면 — 렌더러 28 앱은 이 메뉴 스택 안의 앱 화면, 옛 앱은 'Claude' 메뉴."""
    return navigate(LOGIN_ROUTE) if ctx.client_version >= USAGE_RENDERER else open_menu("admin.claude")


def _quota_rows(ctx: UiContext, key: str, q: dict, now: float, has_token: bool = False) -> list:
    """has_token: 자동 실행 토큰 파일이 있다 — 로그인 만료를 "터미널 로그인 만료"로 적는다(자동 실행은 토큰으로 돌므로, UX-386)."""
    if q["fail"]:
        expired = q["fail"] == au.LOGIN
        login = "터미널 로그인 만료 — 한도를 받지 못함" if has_token else "로그인 만료 — 한도를 받지 못함"
        return [
            text(login if expired else "지금 한도를 받지 못함", style="body_medium", color="text_muted"),
            expired and key == "claude" and button("Claude 다시 로그인", _login(ctx), variant="tonal", icon="key", width="fill"),
        ]
    return [_window(w, now) for w in q["windows"]] or [text("지금 한도를 받지 못함", style="body_medium", color="text_muted")]


def version_label(v: dict, named: bool) -> str:
    """"버전 2.1.281 · 새 버전 2.1.326" · "버전 2.1.326 · 최신" · "버전 1.0.50 · 최신 확인 안 됨". 이름이 앞에 붙는 줄(named)은 짧게: "1.19.5 · 새 1.19.6"."""
    if v["state"] == "missing":
        return "설치 안 됨"
    tail = {"new": f"새 {v['latest']}" if named else f"새 버전 {v['latest']}", "latest": "최신"}.get(v["state"], "최신 확인 안 됨")
    return f"{v['current']} · {tail}" if named else f"버전 {v['current']} · {tail}"


def pending_line(rec: dict | None, turns: int | None) -> tuple[str, str] | None:
    """대기 요청 줄(UX-238): (토큰, 글). turns = 지금 그 backend의 도는 턴 수(모르거나 0이면 수를 빼고 쓴다)."""
    if rec is None:
        return None
    state = rec["state"]
    if state == upd.WAITING:
        many = f"도는 대화 {turns}개가" if turns else "도는 대화가"
        return "info", f"업데이트 대기 중 — {many} 끝나면 자동으로 해요 ({upd.hhmm(rec['until'])}까지)"
    if state == upd.RUNNING:
        return "info", "업데이트 중…"
    if state == upd.DONE:
        return "text_muted", upd.done_text(rec)
    if state == upd.FAILED:
        return "danger", upd.failed_text(rec)
    if state == upd.EXPIRED:
        return "text_muted", upd.expired_text()
    if state == upd.CUT:
        return "danger", "서버가 다시 시작돼 업데이트가 끊겼어요 — 버전을 확인하고 다시 눌러 주세요"
    return None


def _version_rows(v: dict, named: bool, rec: dict | None = None, turns: int | None = None) -> list:
    """버전 줄: 왼쪽 글(4번 카드는 앞에 이름) · 오른쪽 [업데이트](새 버전이 있거나 최신을 모를 때) 또는 대기 중이면 [취소].
    아래 한 줄: 대기 요청의 상태(pending_line), 없으면 마지막 업데이트가 실패한 출력 끝부분."""
    label = version_label(v, named)
    left = row(text(v["name"], style="body_medium"), text(label, style="body_small", color="text_muted"), spacing="sm", align="center") \
        if named else text(label, style="body_small", color="text_muted")
    target = v["latest"] or "최신 버전"
    confirm = f"맥의 {v['name']}{OBJ[v['key']]} {target}{_ro(v['latest']) if v['latest'] else '으로'} 업데이트할까요?"
    state = rec["state"] if rec else None
    if state == upd.WAITING:
        right = button("취소", call("cancel_update", a=v["key"]), variant="text")
    elif state == upd.RUNNING:
        right = None
    else:
        can = v["state"] in ("new", "unknown") or state in (upd.FAILED, upd.EXPIRED, upd.CUT)
        right = can and button("업데이트", call("update", confirm=confirm, a=v["key"]), variant="text")
    line = pending_line(rec, turns)
    return [
        row(left, right, arrange="space_between", align="center", width="fill"),
        text(line[1], style="body_small", color=line[0]) if line else v["failed"] and text(v["failed"], style="body_small", color="danger"),
    ]


def _pending(ctx: UiContext, key: str) -> tuple[dict | None, int | None]:
    """그 에이전트의 대기 줄과(대기 중일 때만) 지금 도는 턴 수."""
    q = ctx.app.state.agent_updates
    rec = q.get(key)
    if not rec or rec["state"] != upd.WAITING:
        return rec, None
    try:
        return rec, q.turns(key)
    except EngineError:
        return rec, None


def _menu(ctx: UiContext, has_token: bool) -> list:
    """앱 바 오른쪽은 ⋮ 하나(UP-252): 새로고침 · Claude 다시 로그인 · 자동 실행 토큰 만들기(UX-387 — 토큰이 있으면 확인 창)."""
    confirm = "자동 실행 토큰을 새로 만들까요? 지금 토큰은 새 토큰으로 바뀌어요" if has_token else None
    return [icon_button("more_vert", sheet("AI 사용량", card(
        icon_item("새로고침", "refresh", action=call("refresh")),
        icon_item("Claude 다시 로그인", "key", action=_login(ctx)),
        icon_item("자동 실행 토큰 만들기", "key", action=call("token_start", confirm=confirm)),
        padding="none", spacing="none",
    )), description="AI 사용량 메뉴")]


def _logged_in(ctx: UiContext):
    manager = getattr(ctx.app.state, "claude_login", None) if ctx.app else None

    def check() -> bool | None:
        if manager is None:
            return None
        status = manager.status_now()
        return None if status.error else status.logged_in
    return check


def _news_line(used: dict[str, list[str]], agent: str, named: bool = False):
    """브리핑 기사 모음(LEADER-1101 6)이 지금 이 에이전트를 쓰면 한 줄 — 일부 단계만이면 그 단계 이름까지. named: 앞에 에이전트 이름."""
    stages = used.get(agent)
    if not stages:
        return None
    line = "브리핑 기사 모음에 쓰는 중"
    if len(stages) < len(ai_choice.STAGES):
        line += " · " + ", ".join(ai_choice.STAGES[s] for s in stages)
    return text(f"{ai_choice.AGENTS[agent]} · {line}" if named else line, style="body_small", color="text_muted")


def token_line(state: str, written_at: float | None, now: float) -> tuple[str, str, str | None]:
    """자동 실행 토큰 줄(UX-386, UP-379 가): (오른쪽 글, 색, 아래 줄 또는 None). 같은 색을 아래 줄에도 쓴다.
    만료 예정일 = 파일을 쓴 날(KST) + 365일(`claude setup-token` 토큰은 1년). 남은 날 31↑ text_muted · 1~30 warning · 0↓ danger."""
    if state == claude_token.UNREADABLE:
        return "확인 못 함", "text_muted", None
    if state != claude_token.PRESENT or written_at is None:
        return "없음", "text_muted", "브리핑·그리핀은 터미널 로그인으로 실행"
    expires = datetime.fromtimestamp(written_at, KST).date() + timedelta(days=TOKEN_DAYS)
    left = (expires - datetime.fromtimestamp(now, KST).date()).days
    if left <= 0:
        return "만료됨", "danger", "브리핑·그리핀이 멈출 수 있어요"
    if left <= 30:
        return f"{left}일 뒤 만료 ({expires:%m/%d})", "warning", None
    return f"{expires:%Y-%m-%d}까지", "text_muted", None


def token_button_label(state: str, written_at: float | None, now: float) -> str | None:
    """줄 아래 큰 버튼 글(UX-387, 자리 규칙 UX-236 (나)): 없음 → 만들기 · 30일 이하·만료 → 다시 만들기 · 그 밖(31일↑·확인 못 함)은 ⋮에만."""
    right, color, _ = token_line(state, written_at, now)
    if right == "없음":
        return "자동 실행 토큰 만들기"
    if color in ("warning", "danger"):
        return "자동 실행 토큰 다시 만들기"
    return None


def _token_manager(ctx: UiContext):
    return getattr(ctx.app.state, "claude_login", None) if ctx.app else None


def _token_flow(ctx: UiContext):
    """기다리는 setup-token 흐름(없으면 None)."""
    manager = _token_manager(ctx)
    return manager.pending_of(cl.SETUP_TOKEN) if manager is not None else None


def _token_rows(ctx: UiContext, state: str, written_at: float | None, now: float) -> list:
    right, color, below = token_line(state, written_at, now)
    rows = [
        row(text("자동 실행 토큰", style="body_medium"), text(right, style="body_small", color=color),
            arrange="space_between", align="center", width="fill"),
        below and text(below, style="body_small", color=color),
    ]
    flow = _token_flow(ctx)
    if flow is not None:
        until = datetime.fromtimestamp(flow.expires_at, KST)
        return rows + [
            text(f"Claude 승인 페이지에서 승인하고, 나온 코드를 붙여 넣어 주세요 ({until:%H:%M}까지)",
                 style="body_small", color="text_muted"),
            text_field("token_code", label="인증 코드", submit=call("token_code")),
            row(button("코드 보내기", call("token_code")),
                button("취소", call("token_cancel"), variant="text"),
                button("승인 페이지 열기", open_url(flow.url), variant="text"),
                spacing="sm", align="center", wrap=True),
        ]
    label = token_button_label(state, written_at, now)
    return rows + [label and button(label, call("token_start"), variant="tonal", icon="key", width="fill")]


@ui_screen(ROUTE)
def usage(ctx: UiContext) -> dict:
    _owner_only(ctx)
    state = ctx.app.state
    data = au.read_all(state.settings, state.tf, _logged_in(ctx))
    versions, now = data["versions"], time.time()
    used = ai_choice.in_use(ai_choice.load(ai_choice.ai_path(state.settings)))
    token, written_at = claude_token.file_state(state.settings.claude_token_file)
    cards = [
        card(text(title, style="title_medium"),
             *_quota_rows(ctx, key, data["quota"][key], now, has_token=key == "claude" and token == claude_token.PRESENT),
             _news_line(used, key), *(_token_rows(ctx, token, written_at, now) if key == "claude" else []),
             *_version_rows(versions[key], False, *_pending(ctx, key)), variant="filled", spacing="md")
        for key, title in QUOTA_CARDS
    ]
    rest = card(text("한도 조회가 안 되는 에이전트", style="title_medium"),
                *[n for key in VERSION_ONLY for n in _version_rows(versions[key], True, *_pending(ctx, key))],
                _news_line(used, "grok", named=True), _news_line(used, "openrouter", named=True),
                variant="filled", spacing="md")
    return screen("AI 사용량", *cards, rest, actions=_menu(ctx, token == claude_token.PRESENT), bg="bg_grouped")


def _manager_or_fail(ctx: UiContext):
    manager = _token_manager(ctx)
    if manager is None:
        raise UiError("Claude 로그인 기능이 꺼져 있어요")
    return manager


@ui_action(ROUTE, "token_start")
def token_start(ctx: UiContext) -> list:
    """`claude setup-token`을 띄워 승인 페이지를 연다(UX-387). 카드는 다시 그려 코드 칸을 보인다. 액션은 스레드에서 돈다."""
    _owner_only(ctx)
    manager = _manager_or_fail(ctx)
    try:
        flow = from_thread.run(manager.start, cl.SETUP_TOKEN)
    except cl.ClaudeLoginError:
        return [toast("승인 페이지를 받지 못했어요. 잠시 뒤 다시 눌러 주세요")]
    return [open_url(flow.url), reload()]


@ui_action(ROUTE, "token_code")
def token_code(ctx: UiContext) -> list:
    """붙여 넣은 코드로 토큰을 받아 파일(0600)에 쓴다. 토큰 글자는 응답·toast에 넣지 않는다(claude_login이 가린다)."""
    _owner_only(ctx)
    manager = _manager_or_fail(ctx)
    path = ctx.app.state.settings.claude_token_file
    try:
        ok, message = from_thread.run(manager.submit_token, ctx.text("token_code"), path)
    except ValueError:
        return [toast("코드 형식이 올바르지 않아요. 승인 페이지에 나온 코드를 그대로 붙여 주세요")]
    except cl.ClaudeLoginError:
        return [toast("기다리는 토큰 만들기가 없거나 시간이 지났어요. 다시 눌러 주세요"), reload()]
    if not ok:
        return [toast(f"토큰을 만들지 못했어요: {message}"), reload()]
    right, _, _ = token_line(*claude_token.file_state(path), time.time())
    return [toast(f"자동 실행 토큰을 만들었어요 ({right})"), reload()]


@ui_action(ROUTE, "token_cancel")
def token_cancel(ctx: UiContext) -> list:
    _owner_only(ctx)
    from_thread.run(_manager_or_fail(ctx).cancel, cl.SETUP_TOKEN)
    return [reload()]


@ui_action(ROUTE, "refresh")
def refresh(ctx: UiContext) -> None:
    _owner_only(ctx)
    au.forget()


def _cli(ctx: UiContext) -> au.Cli:
    c = au.CLI_BY_KEY.get(str(ctx.arg("a") or ""))
    if c is None:
        raise UiError("모르는 에이전트예요")
    return c


@ui_action(ROUTE, "update")
def update(ctx: UiContext) -> list | None:
    """그 에이전트(엔진 backend)로 도는 턴(그리핀 대화·tf 모듈 대화)이 있으면 대기 요청으로 받는다(LEADER-912, UX-238).
    기다리지 않아도 되는 에이전트(grok — agent_updates.WAIT_FOR 밖)와 도는 턴이 없으면 바로 돌린다."""
    _owner_only(ctx)
    c = _cli(ctx)
    q = ctx.app.state.agent_updates
    if c.key in upd.WAIT_FOR:
        try:
            busy = q.turns(c.key)
        except EngineError:
            return [toast("그리핀에서 도는 대화를 확인하지 못했어요. 잠시 뒤 다시 눌러 주세요")]
        if busy:
            q.ask(c.key)
            return [toast("대화가 끝나면 자동으로 업데이트해요"), reload()]
    q.clear(c.key)
    try:
        ok, out = au.update(c)
    except au.Busy:
        return [toast("다른 업데이트가 끝난 뒤 다시 눌러 주세요")]
    if not ok:
        return None  # 같은 화면을 다시 그린다 — 그 카드에 출력 끝부분이 보인다
    return [toast(f"{c.name} {out}{_ro(out)} 업데이트했어요" if out else f"{c.name} 업데이트했어요"), reload()]


@ui_action(ROUTE, "cancel_update")
def cancel_update(ctx: UiContext) -> list:
    """대기 요청 취소 — 확인 창 없음. 이미 돌기 시작했으면 다시 그려 '업데이트 중…'을 보인다."""
    _owner_only(ctx)
    c = _cli(ctx)
    if ctx.app.state.agent_updates.cancel(c.key):
        return [toast("업데이트 대기를 취소했어요"), reload()]
    return [reload()]
