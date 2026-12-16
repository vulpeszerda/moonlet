"""롤플레이 메뉴 `roleplay`(집주인 지시 LEADER-1210 정정, 설계 AR-64, 화면 UX 명세 DV-5532 — 집주인만, UP-367).

롤플레이 하나 = 롤플레이 레포(git 설정 `ikran.nova = rp`)의 그리핀 세션 하나. 실행은 그리핀 그대로이고(grok·rp turn·노바 팩 `rp:<번호>`),
엔진이 그 세션에 `menu: "roleplay"`를 붙여 그리핀 목록에서 빼고 이 메뉴에만 보인다(ccengine/menus.py).
화면은 그리핀 것을 빌린다:
  - 목록(메뉴 첫 화면 `roleplay`)·보관함(`chat/archive?list=roleplay`) = 그리핀 레포 세션 목록·보관함과 같은 데이터 꼴(cc_view.session_item).
  - 새 롤플레이(`chat/new?list=roleplay`) = 그리핀 새 대화에서 레포 고르기·브랜치 칩을 뺀 것. 레포는 엔진 `GET /v1/repos?menu=roleplay` 첫 줄.
  - 대화(`chat/session?s=<번호>`) = 그리핀 대화 화면. 뺄 칸은 cc_view.slots가 한 곳에서 뺀다(ROLEPLAY_DROP).
앱 화면(`/api/cc/list|new|sessions`의 list=roleplay)과 SDUI 판(옛 앱·앱 배포 전 틈 — 아래 `roleplay_list`·`archive_screen`·`new_screen`)이
같은 글을 쓴다.
"""

import re
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import cc_view as view
from .cc import ROLEPLAY_MENU, ROLEPLAY_TOPIC, EngineError, EngineOff, session_summary
from .ui.nodes import (button, call, card, chips, column, empty_state, icon, icon_button, list_item, row, section, sheet, swipe_action,
                       switch, text, toast)
from .ui.registry import UiContext, UiError, ui_action, ui_screen
from .ui.screens import cc as ui

MENU = ROLEPLAY_MENU
LIST = "list"  # 목록·보관함·새 대화 params 이름 — 앱이 소속(scope·target)처럼 그대로 싣는다(ChatList.kt SCOPE_PARAMS)
PARAMS = {LIST: MENU}
TITLE = "롤플레이"
TOPIC = ROLEPLAY_TOPIC
BACKEND = "grok"  # 롤플레이 에이전트(UP-366 — 기본 grok-4.7 · 기본 노력)
ICON = "theater_comedy"
EMPTY = "아직 롤플레이가 없어요\n[새 롤플레이]로 상황을 정해 시작해요"  # 빈 안내 부품은 글 한 칸 — 제목·글을 두 줄로
ARCHIVE_INTRO = "보관한 롤플레이의 대화는 그대로 남아 있어요. 열어서 보거나 [다시 시작]으로 이어 가요."
KST = ZoneInfo("Asia/Seoul")
NOVA = "rp"  # 롤플레이 홈 노바 대상(nova_packs.RP_HOME, UX-375) — 세션 노바 `rp:<번호>`와 다른 팩
GREETING = {"title": "어떤 이야기를 해 볼까요?", "icon": ICON, "note": "누가, 어디서, 무엇을 하는지 적어 보내요"}


def wants(params: dict | None) -> bool:
    """이 화면·요청이 롤플레이 목록 것인가(params list=roleplay)."""
    return (params or {}).get(LIST) == MENU


def _owner(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("롤플레이는 집주인만 쓸 수 있어요")


def repo_of(ctx: UiContext) -> dict:
    """롤플레이 레포(엔진이 레포 git 설정으로 가려낸 것의 첫 줄) — 번호를 코드에 박지 않는다(UX 명세 3절)."""
    rows = ui._engine(ctx).repos(menu=MENU)
    if not rows:
        raise UiError("롤플레이 레포가 세션 엔진에 없어요")
    return rows[0]


def rows_of(ctx: UiContext, status: str, limit: int = ui.ARCHIVE_LIMIT) -> list[dict]:
    return [s for s in ui._engine(ctx).sessions(status, limit, menu=MENU) if view.is_roleplay(s)]


def _off(title: str) -> dict:
    return {"v": view.VIEW_VERSION, "off": True, "title": title, "topics": [TOPIC], "refresh": ui.RECONNECT_REFRESH}


# ── 앱 화면 데이터(routers/cc.py가 list=roleplay일 때 부른다 — tf_chat·nova와 같은 꼴) ──

def sessions(ctx: UiContext, target: str | None = None, archive: bool = False, q: str = "") -> dict:
    """롤플레이 목록(그리핀 레포 세션 목록과 같은 꼴) 또는 보관함. 앱 바: `롤플레이` · [보관함]만 · [+ 새 롤플레이]."""
    _owner(ctx)
    engine = ui._engine(ctx)
    try:
        rows = rows_of(ctx, "closed" if archive else "open")
        q = q.strip()[:200]
        hits = (engine.search(q, [s["id"] for s in rows]) or {}) if q and rows else {}
    except EngineOff:
        return _off("보관함" if archive else TITLE)
    except EngineError as e:
        raise UiError(e.detail) from None
    found = {**({"q": q, "hits": {str(k): v for k, v in hits.items()}} if q else {}), "topics": [TOPIC]}
    if archive:
        return {"v": view.VIEW_VERSION, "title": "보관함", "intro": ARCHIVE_INTRO,
                "sessions": [{**view.session_item(s), "summary": session_summary(s)} for s in rows],
                "empty": None if rows else {"title": "보관한 롤플레이가 없어요", "icon": "archive"}, "actions": [], **found}
    return {
        "v": view.VIEW_VERSION,
        "title": TITLE,
        "subtitle": None,
        "sessions": [view.session_item(s) for s in rows],
        "empty": None if rows else {"title": EMPTY, "icon": ICON},
        "actions": [{"icon": "archive", "label": "보관함", "do": view.go(view.ARCHIVE_ROUTE, **PARAMS)}],
        "fab": {"label": "새 롤플레이", "icon": "add", "do": view.go(view.NEW_ROUTE, **PARAMS)},
        "nova": NOVA,  # 앱 바 [노바][보관함] — 롤플레이 전반 노바(UX-375). 보관함·엔진 꺼짐 화면엔 없다. 옛 앱은 모르는 칸이라 무시
        **found,
    }


# 새 롤플레이 모델 칩에서 고르고 아직 보내지 않은 것: 집주인 → {model, effort, at}(그리핀·노바 새 대화 draft와 같은 6시간)
_DRAFTS: dict[int, dict] = {}


def draft(ctx: UiContext) -> dict:
    d = _DRAFTS.get(ctx.user.id)
    if d is None or time.time() - d["at"] > ui.DRAFT_TTL:
        d = _DRAFTS[ctx.user.id] = {"b": BACKEND, "model": "", "effort": "", "at": time.time()}
    return d


def set_draft(ctx: UiContext) -> list:
    """새 롤플레이 모델 칩에서 고른 것(SDUI admin.cc/new draft — list=roleplay면 그리핀 set_draft가 여기로 넘긴다)."""
    _owner(ctx)
    d = draft(ctx)
    for k in ("model", "effort"):
        if ctx.arg(k) is not None:
            d[k] = str(ctx.arg(k))
    d["at"] = time.time()
    return [ui.reload()]


def _backend(ctx: UiContext) -> dict:
    b = next((x for x in ui._backends(ctx) if x["name"] == BACKEND), None)
    if b is None:
        raise UiError("롤플레이 에이전트(grok)가 세션 엔진에 없어요")
    return b


def new(ctx: UiContext, target: str | None = None) -> dict:
    """새 롤플레이(그리핀 새 대화에서 레포 고르기를 뺀 것): 안내 · 입력창 아랫줄 모델 칩만(브랜치 칩 없음, UX 명세 3절).
    대화는 첫 메시지를 보낼 때 생긴다(start)."""
    _owner(ctx)
    try:
        repo_of(ctx)
        b = _backend(ctx)
    except EngineOff:
        return _off("새 롤플레이")
    except EngineError as e:
        raise UiError(e.detail) from None
    d = draft(ctx)
    tool = view.model_sheet_data(d, ui.model_choices(b), note=view.NEW_MODEL_NOTE, act="draft")
    return {
        "v": view.VIEW_VERSION,
        "title": "새 롤플레이",
        "agent": BACKEND,
        "draft": True,
        "greeting": GREETING,
        "composer": {"placeholder": "메시지를 적어요", "tools": [tool] if tool else None},
        "start": PARAMS,
        "topics": [TOPIC],
    }


def start(ctx: UiContext, body: dict) -> dict:
    """POST /api/cc/sessions(list=roleplay): 롤플레이 레포에 grok 세션을 연다. 모델·노력은 몸통(앱이 고른 것) → 없으면 칩 draft.
    파일은 그리핀처럼 받는다(첨부 칸은 그리핀 그대로, UX 명세 4절). 같은 cid는 같은 세션(#590)."""
    _owner(ctx)
    text_ = str(body.get("text") or "").strip()
    files = [f for f in body.get("files") or [] if isinstance(f, str) and f]
    if len(files) > ui.MAX_FILES:
        raise UiError(f"파일은 {ui.MAX_FILES}개까지 붙일 수 있어요")
    if not text_ and not files:
        raise UiError("누가, 어디서, 무엇을 하는지 적어 주세요")
    try:
        repo = repo_of(ctx)
    except EngineOff:
        raise view.CommandError("세션 엔진이 꺼져 있어요", 503) from None
    except EngineError as e:
        raise view.CommandError(e.detail, 400) from None
    d = draft(ctx)
    extra: dict[str, Any] = {"backend": BACKEND}
    for k in ("model", "effort"):
        if v := str(body.get(k) or d[k] or ""):
            extra[k] = v
    if cid := str(body.get("cid") or ""):
        extra["cid"] = view._command_key(ctx, cid)
    try:
        s = ui._engine(ctx).create_session(repo["id"], text_, files, **extra)
    except EngineOff:
        raise view.CommandError("세션 엔진이 꺼져 있어요", 503) from None
    except EngineError as e:
        raise view.CommandError(e.detail, 409 if e.code == "command_conflict" else 400) from None
    _DRAFTS.pop(ctx.user.id, None)
    ctx.invalidate(TOPIC)
    return {"session": {"id": s["id"]}, **({"again": True} if s.get("again") else {})}


# ── SDUI 판(옛 앱·앱 배포 전 틈 — 그리핀 SDUI 세션 목록과 같은 꼴) ──

@ui_screen(MENU)
def roleplay_list(ctx: UiContext) -> dict:
    _owner(ctx)
    v = ctx.client_version
    try:
        rows = rows_of(ctx, "open", ui.list_limit(ctx))
    except EngineOff:
        return ui.engine_off(TITLE, [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    return ui.screen(
        TITLE,
        rows and ui.list_group(*[ui.session_row(s, v) for s in rows], key="open"),
        ui.list_more(ctx, rows),
        not rows and empty_state(ICON, EMPTY),
        actions=[icon_button("archive", ui.navigate("admin.cc/archive", **PARAMS), description="보관함")],
        fab=button("새 롤플레이", ui.navigate("admin.cc/new", **PARAMS), icon="add"),
        search=ui.SEARCH,
        topics=[TOPIC],
    )


@ui_action(MENU, "search")
def search(ctx: UiContext):
    """SDUI 목록 찾기 칸(그리핀 세션 목록 찾기와 같은 명령) — 롤플레이 세션 안에서만."""
    _owner(ctx)
    q = str(ctx.arg("q") or "")[:200]
    ids = [s["id"] for s in ui._call(rows_of, ctx, "open", ui.list_limit(ctx))] if q.strip() else []
    return [{"type": "search_hits", "q": q, "hits": ui._call(ui._engine(ctx).search, q, ids) if ids else {}}]


def archive_screen(ctx: UiContext) -> dict:
    """SDUI admin.cc/archive?list=roleplay — 그리핀 보관함 화면 그대로, 롤플레이 세션만."""
    _owner(ctx)
    try:
        rows = rows_of(ctx, "closed", ui.list_limit(ctx))
    except EngineOff:
        return ui.engine_off("보관함", [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    return ui.screen(
        "보관함",
        text(ARCHIVE_INTRO, style="body_small", color="text_muted"),
        rows and ui.list_group(*[ui.session_row(s, ctx.client_version) for s in rows], key="archive"),
        ui.list_more(ctx, rows),
        not rows and empty_state("archive", "보관한 롤플레이가 없어요"),
        search=ui.SEARCH,
        topics=[TOPIC],
    )


def new_screen(ctx: UiContext) -> dict:
    """SDUI admin.cc/new?list=roleplay — 안내 · 입력창(모델 칩만). 보내면 start 액션이 이 모듈 start로."""
    _owner(ctx)
    try:
        repo_of(ctx)
        b = _backend(ctx)
    except EngineOff:
        return ui.engine_off("새 롤플레이", [TOPIC])
    except EngineError as e:
        raise UiError(e.detail) from None
    d = draft(ctx)
    choices = ui.model_choices(b)
    v = ctx.client_version
    model = choices and v >= ui.SHEET_RENDERER and button(
        ui.model_chip_label(d, choices, short=True), ui.model_sheet(d, choices, act="draft", note=view.NEW_MODEL_NOTE), variant="tonal")
    return ui.screen(
        "새 롤플레이",
        ui.greeting(GREETING["title"], GREETING["note"], ICON),
        composer=ui.composer("text", ui.call("start", **PARAMS), placeholder="메시지를 적어요",
                             attach=ui.attach_picker(v), style="card" if v >= ui.SHEET_RENDERER else None,
                             tools=[model] if model else None, autofocus=True),
        topics=[TOPIC],
    )


def sdui_start(ctx: UiContext) -> list:
    """SDUI 새 롤플레이 [보내기] → 그 대화로(그리핀 SDUI start와 같은 몸짓 — 새 대화 화면은 빼고 대화로)."""
    s = start(ctx, {"text": ctx.text("text"), "files": ui._file_ids(ctx)})["session"]
    return [ui.back(), ui.navigate("admin.cc/session", s=s["id"])]


# ── 디렉터 패널·세이브(AR-67 단계 ④, UX 명세 DV-14883 2·3절 — 집주인 결정 UP-429 안 A + 질문 2 안 1) ──
# 대화 [⋮]의 "디렉터"·"세이브·불러오기"(cc_view.rp_menu_rows)가 연다. 값은 엔진이 롤플레이 도구로 읽고 쓴다(ccengine/rpsave.py).
DIRECTOR_ROUTE, SAVES_ROUTE = view.RP_DIRECTOR, view.RP_SAVES
PICKS = (  # (칸, 이름 옆 부제, 고르기) — `## 디렉터` 값과 1:1
    ("묘사", None, [("적게", "적게"), ("보통", "보통"), ("많이", "많이")]),
    ("적극성", "캐릭터가 먼저 움직이는 정도", [(str(i), str(i)) for i in range(1, 6)]),
    ("사건", "뜻밖의 일이 일어나는 빈도", [("드물게", "드물게"), ("보통", "보통"), ("자주", "자주")]),
)
FEATURES = (
    ("기억", "약속·비밀·지난 일을 기억해요"),
    ("마음", "감정이 턴을 넘어 쌓여요"),
    ("반복 감시", "같은 말버릇을 피해요"),
    ("자율", "캐릭터가 하려는 일을 이어 가요"),
    ("모르는 것", "캐릭터가 모를 일을 말하지 않아요 (기억이 켜져 있어야 해요)"),
    ("시간", "극 중 시각·날씨가 흘러요"),
    ("검수", "설정과 어긋난 말을 다음 턴에 바로잡아요"),
    ("연출", "멈춘 장면에 전개·떡밥 회수를 넣어요"),
)
DIGEST_EVERY = (1, 2, 3, 5)  # 정리 주기 고르기(매 턴 / 2 / 3 / 5턴)
# 다른 칸이 꺼지면 돌지 않는 칸 → 그 칸(흐리게, 값은 그대로 — UX 보충 note). rp.py 실제 관계(DV-14883 확인):
# 모르는 것은 기억 항목에 붙어 know_on = 기억 ∧ 모르는 것 · 적극성은 "하려는 것" 칸(자율이 켜져야 실림)에만 쓰인다.
# 사건은 연출과 상관없이 사건 카드 확률로 늘 쓰인다(연출은 정체 때 +0.35만) — 흐리게 두지 않는다.
LEANS_ON = {"모르는 것": "기억", "적극성": "자율"}
DIRECTOR_NOTE = "바꾸면 바로 저장돼요. 다음 턴부터 반영돼요."
SAVES_NOTE = ("불러오면 그 장면에서 새 롤플레이가 시작돼요.", "이 롤플레이는 그대로예요.")  # 두 줄 — 360dp에서 한 줄이면 잘렸다(DV-14771)
SAVES_EMPTY = "아직 세이브가 없어요. 위 버튼으로 지금 장면을 남겨 두세요."
KEYS = {k: f"dir{i}" for i, k in enumerate([p[0] for p in PICKS] + [f[0] for f in FEATURES] + ["정리 주기"])}  # 폼 칸 id


def _dim(v: dict, name: str) -> bool | None:
    """기대는 칸(LEANS_ON)이 꺼졌으면 False(흐리게) — 아니면 None(칸 없음)."""
    return False if name in LEANS_ON and not v[LEANS_ON[name]] else None


def _every(n: int) -> str:
    return "끔" if n <= 0 else "매 턴" if n == 1 else f"{n}턴마다"


def _rp_call(ctx: UiContext, fn, *args):
    """화면용 엔진 부르기 — 꺼짐은 EngineOff 그대로(화면이 engine_off를 그린다), 거절은 UiError."""
    try:
        return fn(*args)
    except EngineError as e:
        raise UiError(e.detail) from None


@ui_screen(DIRECTOR_ROUTE)
def director_screen(ctx: UiContext) -> dict:
    """디렉터(시안 "패널 화면"): 안내 · 조절(묘사·적극성·사건 분할 버튼) · 기능(스위치 8줄 + 정리 주기). 고르면 바로 저장."""
    _owner(ctx)
    sid = ui._sid(ctx)
    topics = [view.session_topic(sid)]
    try:
        d = _rp_call(ctx, ui._engine(ctx).rp_director, sid)
    except EngineOff:
        return ui.engine_off("디렉터", topics)
    v = d["director"]

    def sub_of(name: str, sub: str | None) -> str | None:  # 흐린 칸은 이유를 부제로(issue #1103)
        return f"{LEANS_ON[name]}이 켜져 있어야 해요" if _dim(v, name) is False else sub

    picks = [column(
        row(text(name, style="title_small"), sub and text(sub, style="body_small", color="text_muted"), spacing="sm", align="center"),
        chips(KEYS[name], opts, str(v[name]), action=call("director_set", k=name), style="segmented",
              enabled=_dim(v, name)),
        spacing="sm") for name, sub, opts in ((n, sub_of(n, s), o) for n, s, o in PICKS)]
    every = int(v["정리 주기"])
    choices = sorted(set(DIGEST_EVERY) | {every})
    feats = [list_item(name, supporting=note, trailing=switch(KEYS[name], bool(v[name]), action=call("director_set", k=name),
                                                             enabled=_dim(v, name)))
             for name, note in FEATURES]
    feats.append(list_item("정리 주기",
                           trailing=row(text(_every(every), style="body_medium", color="text_muted"),
                                        icon("chevron_right", color="text_muted"), align="center"),
                           action=sheet("정리 주기", card(*[list_item(_every(n), trailing=n == every and icon("check", color="accent") or None,
                                                                    action=call("director_set", k="정리 주기", v=str(n)))
                                                          for n in choices], padding="none", spacing="none"))))
    return ui.screen(
        "디렉터",
        text(DIRECTOR_NOTE, style="body_small", color="text_muted"),
        section("조절"),
        card(*picks, spacing="lg"),
        section("기능"),
        card(*feats, padding="none", spacing="none"),
        **({"subtitle": d["title"]} if d.get("title") else {}),
        bg="bg_grouped",
        topics=topics,
    )


@ui_action(DIRECTOR_ROUTE, "director_set")
def director_set(ctx: UiContext) -> list:
    """칸 하나 저장 → 화면 다시(기억을 끄면 "모르는 것"이 흐려진다). 저장 못 하면 알림 뒤 파일 값으로 되돌린다."""
    _owner(ctx)
    sid, k = ui._sid(ctx), str(ctx.arg("k") or "")
    if k not in KEYS:
        raise UiError("잘못된 요청입니다")
    raw = ctx.arg("v") if ctx.arg("v") is not None else ctx.form.get(KEYS[k])
    value = ("켬" if raw else "끔") if isinstance(raw, bool) else str(raw or "")
    try:
        ui._engine(ctx).rp_director(sid, {k: value})
    except EngineOff:
        return [toast("세션 엔진이 꺼져 있어 저장하지 못했어요"), ui.reload()]
    except EngineError as e:
        return [toast(f"저장하지 못했어요 — {e.detail}"), ui.reload()]
    ctx.invalidate(view.session_topic(sid))
    return [ui.reload()]


def _when(at: float) -> str:
    t = datetime.fromtimestamp(at, KST)
    return f"{t.month}월 {t.day}일 {t:%H:%M}"


@ui_screen(SAVES_ROUTE)
def saves_screen(ctx: UiContext) -> dict:
    """세이브·불러오기(시안 A-3): [지금 장면 세이브 (턴 N)] · 안내 두 줄 · 세이브 목록(최근 것부터, 밀어서 지우기)."""
    _owner(ctx)
    sid = ui._sid(ctx)
    topics = [view.session_topic(sid)]
    try:
        d = _rp_call(ctx, ui._engine(ctx).rp_saves, sid)
    except EngineOff:
        return ui.engine_off("세이브·불러오기", topics)
    rows = [list_item(
        f"턴 {s['turn']} · {s.get('head') or ''}".rstrip(" ·"),
        supporting=_when(s["at"]),
        trailing=button("불러오기", call("load", confirm=f"턴 {s['turn']}에서 새 롤플레이를 열까요? 이 롤플레이는 그대로 남아요.",
                                      confirm_label="열기", id=s["id"]), variant="text"),
        swipe=swipe_action("지우기", "delete", call("unsave", id=s["id"])),
    ) for s in d["saves"]]
    return ui.screen(
        "세이브·불러오기",
        button(f"지금 장면 세이브 (턴 {d['turn']})", call("save"), enabled=False if d["busy"] or not d["turn"] else None, width="fill"),
        column(*[text(x, style="body_small", color="text_muted") for x in SAVES_NOTE], spacing="none"),
        rows and card(*rows, padding="none", spacing="none"),
        not rows and text(SAVES_EMPTY, style="body_medium", color="text_muted"),
        bg="bg_grouped",
        topics=topics,
        **({"refresh": ui.RECONNECT_REFRESH} if d["busy"] else {}),  # 답이 끝나면 버튼이 다시 켜지게(턴 끝 알림을 놓쳐도)
    )


@ui_action(SAVES_ROUTE, "save")
def save(ctx: UiContext) -> list:
    """[지금 장면 세이브 (턴 N)] → 목록 맨 위에 그 줄(화면을 다시 그린다)."""
    _owner(ctx)
    ui._call(ui._engine(ctx).rp_save, ui._sid(ctx))
    return [ui.reload()]


def _save_id(ctx: UiContext) -> str:
    sid_ = str(ctx.arg("id") or "")
    if not re.fullmatch(r"s\d{10,16}", sid_):
        raise UiError("잘못된 요청입니다")
    return sid_


@ui_action(SAVES_ROUTE, "unsave")
def unsave(ctx: UiContext) -> list:
    """밀어서 지우기 → 알림에 [되돌리기](같은 액션 undo=1)."""
    _owner(ctx)
    save_id, undo = _save_id(ctx), bool(ctx.arg("undo"))
    ui._call(ui._engine(ctx).rp_unsave, ui._sid(ctx), save_id, undo)
    if undo:
        return [ui.reload()]
    return [toast("세이브를 지웠어요", {"label": "되돌리기", "command": call("unsave", id=save_id, undo="1")}), ui.reload()]


@ui_action(SAVES_ROUTE, "load")
def load(ctx: UiContext) -> list:
    """[불러오기] → [열기] → 그 장면에서 새 롤플레이 대화로(원본은 그대로)."""
    _owner(ctx)
    r = ui._call(ui._engine(ctx).rp_load, ui._sid(ctx), _save_id(ctx))
    ctx.invalidate(TOPIC)
    return [ui.navigate("admin.cc/session", s=r["session"]["id"])]
