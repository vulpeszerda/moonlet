"""가족(집주인 아닌 사람)에게 여는 노바 대화 길(집주인 결정 LEADER-1177, 설계 UX-353).

노바 대화는 그리핀 대화 길(SDUI `admin.cc/…`·REST `/api/cc/…`)을 그대로 써서 모두 집주인만이었다. 가족에게는 자기 기사 토론
(`news.article:<기사>:u<자기>`) 대화와, 메뉴가 켜졌으면 자기 생일·기념일(`people:u<자기>[:<카드>]`, LEADER-1344) 대화만 연다.
그리핀 세션·다른 팩 노바·남의 대화는 그대로 막는다.

- 입구: 아래 표의 화면·액션·동작만 가족에게 연다. 들어온 요청은 [admit]이 그 대화(세션 s 또는 소속 target)가 그 사람의
  기사 토론인지 보고, 맞으면 `ctx.nova_guest`를 켠다. 아니면 "없는 대화"(남의 대화가 있는지조차 알리지 않는다).
- 핸들러: 가족에게 연 핸들러만 `ui._member_only`(집주인 또는 nova_guest)를 쓴다. 나머지는 `_owner_only` 그대로라,
  입구 표에 빠진 길이 있어도 가족은 들어가지 못한다.
- 갱신 알림: 가족 대화의 주제는 그 사람에게만(cc.CcWatcher.flush · 이 파일 [announce]). 집주인 기기로 가지 않는다.
"""

from typing import Any

from . import nova_packs
from .cc import EngineError, EngineOff
from .ui.registry import UiContext, UiError

GONE = "없는 대화예요"
SCOPE = nova_packs.NOVA

# SDUI: 소속(scope=nova + target)으로 여는 화면 → 가족이 부를 수 있는 액션. 화면 함수가 scope로 노바 쪽만 그린다
SCOPE_ROUTES: dict[str, frozenset[str]] = {
    "admin.cc": frozenset({"search", "archive", "reopen"}),  # 이전 대화
    "admin.cc/archive": frozenset({"search", "reopen"}),  # 보관함
    "admin.cc/new": frozenset({"draft", "start"}),  # 새 대화(모델 칩·첫 메시지)
}
# SDUI: 세션 하나(s)를 다루는 화면 → 가족이 부를 수 있는 액션
SESSION_ROUTES: dict[str, frozenset[str]] = {
    "admin.cc/session": frozenset({"send", "stop", "send_now", "cancel_waiting", "regen", "options", "archive", "reopen"}),
    "admin.cc/rename": frozenset({"rename"}),
    "admin.cc/menu": frozenset({"archive", "reopen"}),
    "admin.cc/close": frozenset({"archive"}),
}
# REST /api/cc/sessions/{sid}/op/{name}: 가족이 부를 수 있는 대화 동작(tf 답하기·파일·git·strict 등은 집주인만)
OPS = frozenset({"send", "stop", "send_now", "cancel_waiting", "regen", "options", "archive", "reopen", "rename"})
# REST /api/cc/page: 가족이 여는 작은 화면
PAGES = frozenset({"admin.cc/rename", "admin.cc/menu", "admin.cc/close"})


def _session(ctx: UiContext, sid: int) -> dict | None:
    """세션 요약(엔진). 엔진이 잠깐 꺼졌으면 마지막에 그린 것(ui._recall) — 그것도 없으면 None."""
    from .ui.screens import cc as ui
    try:
        return ui._engine(ctx).session(sid)["session"]
    except EngineOff:
        return ((ui._recall(ctx, sid) or {}).get("info") or {}).get("session")
    except EngineError:
        return None


def target_of(s: dict | None) -> str | None:
    """노바 세션이면 그 대상(엔진 요약은 target, 옛 꼴은 scope_target), 아니면 None."""
    if not s or s.get("scope") != SCOPE:
        return None
    return s.get("target") or s.get("scope_target") or None


def not_others(ctx: UiContext, s: dict | None) -> None:
    """세션(엔진 요약)이 다른 사람의 기사 토론 대화면 "없는 대화" — 집주인도 가족 대화를 열거나 메시지를 넣지 못한다(UX-353:
    owner_said는 그 세션 사람 메시지와 맞대므로, 그 세션에 글을 넣는 사람이 그 가족뿐이어야 확인이 그 사람 것이 된다).
    이미 세션을 읽은 곳(대화 화면·보내기)에서 부른다 — 엔진을 더 부르지 않게."""
    uid = nova_packs.target_user(target_of(s))
    if uid is not None and uid != ctx.user.id:
        raise UiError(GONE)


def admit(ctx: UiContext, sid: int | None = None, target: str | None = None) -> None:
    """가족을 그 대화 길에 들인다. 준 것(sid·target)이 모두 그 사람의 기사 토론이어야 한다. 집주인은 그대로 지나간다
    (집주인이 남의 기사 토론을 열거나 보내는 것은 대화 화면·보내기가 not_others로 막는다)."""
    if ctx.user.is_owner:
        return
    if sid is None and target is None:
        raise UiError(GONE)
    if target is not None and not _mine(ctx, target):
        raise UiError(GONE)
    if sid is not None and not _mine(ctx, target_of(_session(ctx, sid))):
        raise UiError(GONE)
    ctx.nova_guest = True


def _mine(ctx: UiContext, target: str | None) -> bool:
    """그 사람의 대화이고, 생일·기념일 대화면 그 사람에게 메뉴가 켜져 있다(LEADER-1344 — 역할에서 끄면 대화 길도 닫힌다)."""
    if not nova_packs.guest_target(target, ctx.user.id):
        return False
    return nova_packs.parse_people(target) is None or ctx.can(nova_packs.PEOPLE)


def _arg_sid(ctx: UiContext) -> int | None:
    raw = ctx.arg("s") or ctx.params.get("s")
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise UiError(GONE) from None


def admit_sdui(ctx: UiContext, action: str | None = None) -> None:
    """SDUI(`/api/ui/screen`·`/action`)에서 admin.cc 메뉴 권한이 없는 사람의 요청. 표에 있는 화면·액션만, 그 사람의 대화만."""
    route = ctx.route
    if route in SCOPE_ROUTES:
        allowed = SCOPE_ROUTES[route]
        if ctx.params.get("scope") != SCOPE:  # scope 없이 열면 그리핀 화면이다
            raise UiError(GONE)
        if action == "start" and ctx.arg("scope") != SCOPE:  # 첫 메시지 args의 소속이 노바가 아니면 그리핀 세션을 연다
            raise UiError(GONE)
        target = str(ctx.arg("target") or "") if action == "start" else None
        admit(ctx, sid=_arg_sid(ctx), target=ctx.params.get("target") or "")
        if target is not None:
            admit(ctx, target=target)
    elif route in SESSION_ROUTES:
        allowed = SESSION_ROUTES[route]
        if (sid := _arg_sid(ctx)) is None:
            raise UiError(GONE)
        admit(ctx, sid=sid)
    else:
        raise UiError(GONE)
    if action is not None and action not in allowed:
        raise UiError(GONE)


async def announce(app, ctx: UiContext) -> bool:
    """가족 요청이 바꾼 주제는 그 사람 기기에만 알린다(집주인 기기로 가족 대화 주제가 가지 않게). 가족 요청이면 True."""
    if not getattr(ctx, "nova_guest", False):
        return False
    if ctx.invalidated:
        await app.state.hub.broadcast({"type": "ui", "topics": sorted(ctx.invalidated)}, user_ids={ctx.user.id})
    return True


def person(s: dict | None, owners: set[int]) -> int | None:
    """그 세션 대화의 사람이 가족이면 그 번호, 아니면 None(집주인 — 지금처럼 집주인에게). 엔진 감시·tf watch가 쓴다."""
    uid = nova_packs.target_user(target_of(s))
    if uid is None or uid in owners:
        return None
    return uid


def guest_link(link: dict[str, Any], owners: set[int]) -> int | None:
    """tf 연결 줄(엔진 tf_links — session_scope·session_target)의 대화가 가족 대화면 그 사람 번호."""
    return person({"scope": link.get("session_scope"), "target": link.get("session_target")}, owners)
