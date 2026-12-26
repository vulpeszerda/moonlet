"""미리보기 — 그리핀이 맥미니에서 띄운 개발 서버를 앱·브라우저로 연다(집주인 지시 LEADER-1472, 설계 AR-69 PR-2, 화면 UX 명세 DV-22131).

  preview          목록(권한 preview, UP-444 C·UP-448 가): 줄을 누르면 열기 표를 받아 연다 · 줄 [⋮] 시트 · 빈 화면 · 엔진 꺼짐
  preview/share    공개 링크 만들기(집주인만, UP-445 A): 경고 · 만료 1·6·24시간(꼭 고름) · [링크 만들고 공유]
  preview?id=…     웹뷰를 아는 앱(렌더러 45)은 앱 화면(ui/preview/PreviewScreen.kt)으로 그린다 — 액션 web(새 표)·menu(⋮ 시트).
                   옛 앱·웹 클라이언트는 목록 그대로(줄을 누르면 브라우저).

등록·관문·표는 엔진(ccengine/preview.py)에 있고, 서버는 엔진 API만 부른다(cc.EngineClient.previews…, import하지 않음).
표는 60초·한 번이라 화면 JSON에 싣지 않고, 누를 때 액션이 받아 여는 명령을 돌려준다(UX 명세 4절).
공개 링크·닫기는 집주인만 — 그리핀 도구(moonlet_preview)와 대화 카드로는 못 만든다(UP-445 A).
"""

import time
from urllib.parse import urlsplit

from ...cc import PREVIEW_TOPIC, TOPIC, EngineError, EngineOff, elapsed_label
from ..compat import PREVIEW_WEB_RENDERER
from ..nodes import (back, button, call, card, chips, column, copy, empty_state, icon_badge, icon_button, icon_item, list_item, navigate,
                     open_menu, open_url, reload, row, screen, section, share, sheet, status, text, toast)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .cc import _engine, engine_off

MENU = PREVIEW_TOPIC  # 권한 키 = 메뉴 키 = 첫 화면 route(catalog.py)
SHARE = f"{MENU}/share"
TITLE = "미리보기"
HOURS = [("1", "1시간"), ("6", "6시간"), ("24", "24시간")]  # UP-445 A — 기본 1시간, 최대 24시간
SHARE_RENDERER = 33  # 명령 share(기기 공유 시트)를 아는 앱 — 모르는 앱은 링크 복사
CLOSED = "미리보기가 닫혔어요"
HINT = ("줄을 누르면 브라우저에서 열려요. 30분 동안 아무도 안 보면 저절로 닫혀요. "
        "그리핀 대화에서 \"5173 포트 미리보기 열어 줘\"라고 하면 여기에 생겨요.")
SHARE_HINT = "언제든 [⋮] → 공개 링크 끊기로 바로 막을 수 있어요. 미리보기가 닫히면 링크도 함께 끊겨요."
WARN = ("링크를 가진 사람은 누구나 로그인 없이 봐요.\n"
        "개발 서버의 디버그 화면이 열려 있으면 그 사람이 맥미니에서 코드를 돌릴 수 있어요.")


def _owner(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def name_of(p: dict) -> str:
    return p.get("title") or f"포트 {p.get('port')}"


def left_label(expires_at: float | None, now: float | None = None) -> str | None:
    """공개 링크 남은 시간 '52분'·'5시간'(내림 — 막 만든 1시간 링크는 '59분'). 없거나 지났으면 None."""
    if not expires_at:
        return None
    sec = int(expires_at - (now or time.time()))
    if sec <= 0:
        return None
    return f"{max(1, sec // 60)}분" if sec < 3600 else f"{sec // 3600}시간"


def port_label(p: dict) -> str | None:
    """보조 글에 쓸 `포트 N`. 제목 자리가 이미 '포트 N'이면(제목 없이 열면 엔진이 title을 그렇게 채운다) None — 같은 말을 두 번 쓰지 않는다."""
    port = f"포트 {p.get('port')}"
    return None if name_of(p) == port else port


def supporting(p: dict, now: float | None = None) -> str | None:
    """`포트 N · 10분 전 열림` / `레포 · 세션 제목` — 좁은 줄에서 뒤가 잘려도 서버를 가르는 포트·연 시각이 먼저 보이게(#1166). 없는 칸은 뺀다."""
    opened = elapsed_label(p.get("created"), now)
    lines = ((port_label(p), opened and f"{opened} 열림"), (p.get("repo"), p.get("session_title")))
    return "\n".join(filter(None, (" · ".join(filter(None, line)) for line in lines))) or None


def in_app(ctx: UiContext) -> bool:
    """줄을 누르면 앱 안 웹뷰로 여는 앱인가(렌더러 45, 웹 클라이언트 빼고) — 목록 안내 첫 문장만 가른다. 여는 길은 open_cmd 하나다."""
    return ctx.client_version >= PREVIEW_WEB_RENDERER and ctx.device_platform != "web"


def hint(ctx: UiContext) -> str:
    return HINT.replace("브라우저에서", "앱 안에서") if in_app(ctx) else HINT


def open_cmd(url: str, pid: str) -> list[dict]:
    """열기 명령(UX 명세 4절): open_url + web(앱 안에서 열 화면). 웹뷰를 아는 앱(렌더러 45 — Android·iOS·데스크톱)은 web의 화면
    preview?id=…를 지금 탭 스택에 쌓고 그 화면이 새 표로 연다. 모르는 앱·웹 클라이언트는 web을 무시하고 url을 브라우저(새 탭)로."""
    return [{**open_url(url), "web": {"route": MENU, "params": {"id": pid}}}]


def more_sheet(ctx: UiContext, p: dict, now: float | None = None, web: bool = False) -> dict:
    """줄 [⋮] 시트(UX 명세 3절). 가족은 '브라우저로 열기' 한 줄만. [web]이면 앱 안 웹뷰 화면 앱 바 ⋮(같은 시트) — 닫기 뒤 그 화면을 뺀다."""
    pid, owner = p["id"], ctx.user.is_owner
    here = {"web": "1"} if web else {}
    first = [icon_item("브라우저로 열기", "open_in_new", action=call("browser", id=pid))]
    if owner and p.get("session"):
        first.append(icon_item("이 미리보기를 연 대화로", "chat", p.get("session_title") or None,
                               open_menu(TOPIC, f"{TOPIC}/session", s=p["session"])))
    second = []
    if owner:
        left = left_label(p.get("public_expires_at"), now)
        if left:
            second += [
                icon_item("공개 링크 다시 공유", "share", f"{left} 남음 · 로그인 없이 열려요", call("reshare", id=pid)),
                icon_item("공개 링크 끊기", "block", action=call("unshare", confirm="공개 링크를 끊을까요? 링크를 가진 사람은 더 못 열어요.",
                                                                 id=pid, **here), color="danger"),
            ]
        else:
            second.append(icon_item("공개 링크 만들기", "link", "로그인 없이 열리는 링크", navigate(SHARE, id=pid)))
        second.append(icon_item("미리보기 닫기", "close", "개발 서버는 그대로, 바깥에서만 못 열어요",
                                call("close", confirm="이 미리보기를 닫을까요? 공개 링크도 함께 끊겨요.", id=pid, **here), color="danger"))
    return sheet(name_of(p), card(*first, padding="none"), second and card(*second, padding="none"))


def preview_row(ctx: UiContext, p: dict, now: float | None = None) -> dict:
    left = left_label(p.get("public_expires_at"), now)
    return list_item(
        name_of(p),
        supporting=supporting(p, now),
        leading=icon_badge("language"),
        # 알약은 공개 링크가 있을 때만, ⋮는 늘 같은 자리(UX 명세 3절)
        trailing=row(left and status(f"공개 · {left}", "human", style="pill"),
                     icon_button("more_vert", more_sheet(ctx, p, now), description="미리보기 메뉴"), spacing="xs", align="center"),
        action=call("open", id=p["id"]),
        key=f"pv:{p['id']}",
    )


def chat_card(d: dict) -> dict:
    """그리핀 대화 안 카드(UX 명세 7절) — 엔진의 '미리보기 열림' 알림 data(cc.preview_notice, closed는 cc.closed_previews가 붙임).
    [열기] = 앱 링크 moonlet://preview?id=…(목록 화면이 그 미리보기를 연다). 공개 링크 버튼은 넣지 않는다(UP-445 A)."""
    closed = bool(d.get("closed"))
    port = f"포트 {d['port']}" if d.get("port") else ""
    title = d.get("title") or port or "미리보기"
    detail = title if not port or title == port else f"{title} · {port}"  # "제목 · 포트 5173"(제목이 없으면 "포트 5173" 하나)
    return row(
        icon_badge("language"),
        column(text("미리보기 닫힘" if closed else "미리보기 열림", style="body_medium", font_weight="semibold"),
               text(detail, style="body_small", color="text_muted", max_lines=2), spacing="none", weight=1),
        button("열기", navigate(MENU, id=d["preview"]), variant="text", enabled=False if closed else None),
        spacing="md", align="center", width="fill", bg="surface_container_high", radius="lg", padding=["sm", "md"],
    )


def _list(ctx: UiContext) -> list[dict]:
    return _engine(ctx).previews()


@ui_screen(MENU)
def previews(ctx: UiContext) -> dict:
    try:
        items = _list(ctx)
    except EngineOff:
        return engine_off(TITLE, [MENU])
    except EngineError as e:
        raise UiError(e.detail) from None
    now = time.time()
    if not items:
        how = ("그리핀 대화에서 \"개발 서버 미리보기 열어 줘\"라고 하면 여기에 생겨요" if ctx.user.is_owner
               else "집주인이 열면 여기에 보여요")
        return screen(TITLE, empty_state("language", f"열린 미리보기가 없어요\n{how}"), topics=[MENU], bg="bg_grouped", refresh=60)
    return screen(
        TITLE,
        card(*[preview_row(ctx, p, now) for p in items], padding="none"),
        text(hint(ctx), style="body_small", color="text_muted"),
        topics=[MENU],
        bg="bg_grouped",
        refresh=60,  # 공개 알약의 남은 분 · 'N분 전 열림'이 알림 없이도 바뀌게(가족은 엔진 알림을 받지 않는다)
    )


def _find(ctx: UiContext, pid: str) -> dict | None:
    try:
        return next((p for p in _list(ctx) if p["id"] == pid), None)
    except EngineOff:
        raise UiError("세션 엔진이 꺼져 있어요") from None
    except EngineError as e:
        raise UiError(e.detail) from None


def _ticket_url(ctx: UiContext, pid: str) -> str | None:
    """열기 표가 붙은 주소. 없는(닫힌) 미리보기면 None."""
    try:
        return _engine(ctx).preview_ticket(pid)["url"]
    except EngineOff:
        raise UiError("세션 엔진이 꺼져 있어요") from None
    except EngineError as e:
        if e.status == 404:
            return None
        raise UiError(e.detail) from None


def _pid(ctx: UiContext) -> str:
    pid = str(ctx.arg("id") or ctx.params.get("id") or "")
    if not pid:
        raise UiError("잘못된 요청입니다")
    return pid


def _gone(ctx: UiContext) -> list[dict]:
    ctx.invalidate(MENU)
    return [toast(CLOSED), reload()]


@ui_action(MENU, "open")
def open_preview(ctx: UiContext):
    """줄 누르기·대화 카드 [열기] — 누를 때마다 새 표(60초·한 번)."""
    pid = _pid(ctx)
    url = _ticket_url(ctx, pid)
    return open_cmd(url, pid) if url else _gone(ctx)


@ui_action(MENU, "web")
def web_page(ctx: UiContext):
    """앱 안 웹뷰 화면(preview?id=…, 렌더러 45)이 열릴 때·다시 열 때: 새 표 붙은 주소와 앱 바 글(제목 · 주소 이름) — 명령 preview_web.
    앱 링크·대화 카드로 들어왔는데 없거나 닫혔으면 토스트 "미리보기가 닫혔어요" + 그 자리에서 목록으로(UX 명세 3절 ?id)."""
    pid = _pid(ctx)
    p = _find(ctx, pid)
    url = _ticket_url(ctx, pid) if p else None
    if not url:
        ctx.invalidate(MENU)
        return [toast(CLOSED), back(), navigate(MENU)]
    return [{"type": "preview_web", "url": url, "title": name_of(p), "host": urlsplit(url).hostname or ""}]


@ui_action(MENU, "menu")
def web_menu(ctx: UiContext):
    """앱 안 웹뷰 화면 앱 바 ⋮ — 누를 때마다 지금 상태(공개 링크 남은 시간)로 목록 줄 [⋮]과 같은 시트."""
    p = _find(ctx, _pid(ctx))
    return [more_sheet(ctx, p, web=True)] if p else [toast(CLOSED)]


@ui_action(MENU, "browser")
def open_browser(ctx: UiContext):
    """[⋮] 브라우저로 열기 — 늘 외부 브라우저(새 표)."""
    url = _ticket_url(ctx, _pid(ctx))
    return [open_url(url)] if url else _gone(ctx)


def _engine_call(fn, *args):
    try:
        return fn(*args)
    except EngineOff:
        raise UiError("세션 엔진이 꺼져 있어요") from None
    except EngineError as e:
        if e.status == 404:
            raise UiError(CLOSED) from None
        raise UiError(e.detail) from None


def share_cmd(ctx: UiContext, url: str, title: str) -> dict:
    if ctx.client_version >= SHARE_RENDERER:
        return share(url, title)
    return copy(url, "링크를 복사했어요")


@ui_action(MENU, "reshare")
def reshare(ctx: UiContext):
    """공개 링크 다시 공유 — 같은 링크(만료 그대로)를 엔진 목록의 public_url로 받아 다시 보낸다."""
    _owner(ctx)
    p = _find(ctx, _pid(ctx))
    if p is None:
        return _gone(ctx)
    if not p.get("public_url"):
        ctx.invalidate(MENU)
        return [toast("공개 링크가 끊겼어요"), reload()]
    return [share_cmd(ctx, p["public_url"], name_of(p))]


@ui_action(MENU, "unshare")
def unshare(ctx: UiContext):
    _owner(ctx)
    _engine_call(_engine(ctx).preview_unshare, _pid(ctx))
    ctx.invalidate(MENU)
    return [toast("공개 링크를 끊었어요")] + ([] if ctx.arg("web") else [reload()])


@ui_action(MENU, "close")
def close(ctx: UiContext):
    """미리보기 닫기 — 등록만 지운다(개발 서버 프로세스는 그대로). 공개 링크도 함께 끊긴다. 앱 안 웹뷰에서 닫았으면(web) 그 화면을 뺀다."""
    _owner(ctx)
    _engine_call(_engine(ctx).preview_close, _pid(ctx))
    ctx.invalidate(MENU, TOPIC)
    return [toast("미리보기를 닫았어요"), back() if ctx.arg("web") else reload()]


@ui_screen(SHARE)
def share_screen(ctx: UiContext) -> dict:
    """공개 링크 만들기(집주인만, UX 명세 5절)."""
    _owner(ctx)
    try:
        p = next((x for x in _list(ctx) if x["id"] == ctx.params.get("id")), None)
    except EngineOff:
        return engine_off("공개 링크 만들기", [MENU])
    except EngineError as e:
        raise UiError(e.detail) from None
    if p is None:
        return screen("공개 링크 만들기", empty_state("language", CLOSED), topics=[MENU], bg="bg_grouped")
    where = " · ".join(filter(None, (p.get("repo"), port_label(p))))
    return screen(
        "공개 링크 만들기",
        card(text(name_of(p), style="title_medium", font_weight="semibold"),
             where and text(where, style="body_small", color="text_muted"), spacing="xs"),
        card(text(WARN, style="body_medium", runs=[{"text": "링크를 가진 사람은 누구나 "}, {"text": "로그인 없이", "bold": True},
                                                   {"text": WARN.removeprefix("링크를 가진 사람은 누구나 로그인 없이")}]),
             color="warning_bg"),
        section("얼마 동안 열까요"),
        chips("hours", HOURS, "1", style="segmented"),
        button("링크 만들고 공유", call("make", id=p["id"]), variant="filled", width="fill"),
        text(SHARE_HINT, style="body_small", color="text_muted"),
        topics=[MENU],
        bg="bg_grouped",
    )


@ui_action(SHARE, "make")
def make_public(ctx: UiContext):
    """만료는 꼭 고른다 — 1·6·24시간 밖(없음·24시간 초과)은 거절(UP-445 A). 엔진도 1~24 정수만 받는다."""
    _owner(ctx)
    hours = ctx.text("hours")
    if hours not in {h for h, _ in HOURS}:
        raise UiError("열어 둘 시간을 골라 주세요(1시간·6시간·24시간)")
    pid = _pid(ctx)
    out = _engine_call(_engine(ctx).preview_public, pid, int(hours))
    ctx.invalidate(MENU)
    p = _find(ctx, pid) or {"id": pid}
    return [share_cmd(ctx, out["url"], name_of(p)), back()]
