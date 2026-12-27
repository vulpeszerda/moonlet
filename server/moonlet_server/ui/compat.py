"""렌더러 3 화면을 렌더러 2 이하 앱이, composer(렌더러 8) 화면을 렌더러 7 이하 앱이,
composer 첨부 칸(렌더러 9)을 렌더러 8 이하 앱이 그릴 수 있게 낮춘다.

화면(ui/screens/)은 새 노드·토큰 이름만 쓰고, 버전 분기는 여기 한 곳에서 한다(routers/ui.py가 응답 직전에 부른다).
렌더러 2 앱이 모두 사라진 것이 확인되면 이 파일을 지운다.
"""

from typing import Any

from .icons import ICON_PATHS
from .nodes import ICON_SIZE, RADIUS, SPACE, button, card, row, text, text_field

RENDERER = 3
COMPOSER_RENDERER = 8  # 화면 composer·stick_bottom을 아는 앱(설계 AR-30 11.3). 7 이하에는 composer를 본문 맨 위 카드로.
ATTACH_RENDERER = 9  # composer.attach·image_picker accept="any"를 아는 앱(설계 AR-30 11.2). 8 이하에는 첨부 칸을 뺀다.
CHAT_RENDERER = 10  # 화면 subtitle·text font/links를 아는 앱(DV-404). 낮출 것은 없고, 그리핀 세션 화면이 머리 줄 모양만 고른다.
RICH_RENDERER = 11  # text runs(글자 꾸밈)를 아는 앱(DV-411). 낮출 것은 없고, 그리핀 세션 화면이 꾸민 답·말풍선을 고른다.
LINK_RENDERER = 12  # open_menu route·params와 moonlet:// 앱 안 링크를 아는 앱(AR-32). 낮출 것은 없고, 화면이 링크를 넣을지 고른다.
# 명령 sheet(바텀시트)·composer style="card"·tools·menu·stop·attach.upload(한 파일씩 맡기기)·노드 disclosure·status style="working"을
# 아는 앱(DV-432). 낮출 것은 없다: 그리핀 화면이 이 값 미만 앱에는 이 칸들을 쓰지 않는다(모르는 칸·명령은 앱이 무시한다).
SHEET_RENDERER = 12
# 렌더러 13: list_item swipe(밀어서 실행 · 우클릭 메뉴, DV-484). 낮출 것은 없다 — 옛 앱은 칸을 무시하고 같은 일은 ⋮ 메뉴에도 있다.
# 렌더러 14: composer autofocus(열면 입력 칸에 포커스, AR-40). 낮출 것은 없다 — 옛 앱은 칸을 무시한다.
# 렌더러 15: 화면 search + 노드 filter(앱 안에서 거르기, DV-570). 낮출 것은 없다 — 옛 앱은 칸을 무시한다(거르기 버튼만 없다).
# 렌더러 16: search action + 노드 search_key + 명령 search_hits(대화 내용 찾기, DV-577). 낮출 것은 없다 — 15 앱은 action을 무시하고 filter로만 거른다.
# 렌더러 17: progress circular size(아이콘 크기의 작은 스피너, LEADER-586). 낮출 것은 없다 — 옛 앱은 size를 무시해 큰 고리가 되므로
# 화면이 이 값 미만 앱에는 정지 아이콘을 쓴다.
SPINNER_RENDERER = 17
DOCK_RENDERER = 18  # 화면 dock(입력창 바로 위 고정 칸) · disclosure head·scroll(그리핀 tf 진행 띠, LEADER-587). 17 이하에는 띠를 본문 끝에.
# 렌더러 20: 화면 안 링크(route가 있는 open_menu · moonlet://)를 지금 탭 스택에 쌓는다(뒤로 가면 돌아옴, LEADER-594).
# 낮출 것은 없다 — 이 값 이상 앱에만 메뉴 첫 화면도 route로 보내 쌓게 한다(19 이하는 그 메뉴 탭으로 옮긴다).
STACK_RENDERER = 20
# 렌더러 21(설계 AR-41): 노드 key로 그리기 · 요청 have / 응답 same(바뀐 노드만) · 노드 load_more(스크롤로 같은 화면 안에서 이어 받기).
# 낮출 것은 없다 — 20 이하 앱은 have를 보내지 않아 전체를 받고(routers/ui.py가 h·same을 이 값 이상에만), key·h 칸은 무시하고,
# load_more는 fallback(지금의 [이전 보기] 버튼)을 그린다.
DELTA_RENDERER = 21
# 카드 composer tools 셋(마지막 칩 고정, 앞 칩들은 옆으로 밀어 봄 — DV-608 Composer.kt). 20 이하는 첫 칩만 줄여 셋이면 모델 칩이 사라지므로,
# 그리핀 Claude Code 대화는 이 값 미만 앱에 브랜치 칩을 빼고 보낸다. 앱 렌더러를 21로 올리는 것은 부분 갱신(위) 앱 쪽이고,
# 그 앱은 이 칩 줄 코드가 들어간 main에서 만들어지므로 같은 값을 쓴다.
TOOLS_RENDERER = DELTA_RENDERER
# 렌더러 22: list_item leading_style="mark" — 앞 칸을 아이콘 칸(24dp) 대신 좁은 표시 칸(12dp)으로, 표시는 제목 첫 줄 가운데에,
# leading이 없어도 칸을 비워 둔다(그리핀 세션 목록 상태 표시, 집주인 지시 LEADER-629). 낮출 것은 없다 — 21 이하 앱은 칸을 무시해
# 넓은 칸에 작은 표시가 서므로, 화면이 이 값 미만 앱에는 지금의 원 틀 아이콘을 쓴다.
MARK_RENDERER = 22
# 렌더러 24: icon pulse(깜빡이는 표시 — 그리핀 세션 목록 '진행 중' 점, 집주인 지시 LEADER-645). 낮출 것은 없다 — 23 이하 앱은 칸을 무시해
# 가만히 있는 점이 되므로, 화면이 이 값 미만 앱에는 지금의 스피너를 쓴다.
PULSE_RENDERER = 24
# 렌더러 25: 화면 queue(입력창 위 면 없는 칸 — 그리핀 대기 말풍선, LEADER-656). 낮출 것은 없다 — 화면이 24 이하(18 이상) 앱에는
# 같은 노드를 dock 버블에, 17 이하에는 본문 끝에 넣는다.
QUEUE_RENDERER = 25
# 렌더러 27: tf 메뉴 스택에서 그리핀 화면(목록·새 대화·대화 — admin.cc*)을 앱 화면으로 그린다(#571 3단계). 낮출 것은 없다 —
# 모듈 화면 ⋮ "이 모듈과 대화하기"가 이 값 이상 앱에만 tf 모듈 대화 목록·새 대화를 연다. 26 이하 앱은 옛 tf/module/chat(업데이트 안내)으로.
TF_CHAT_RENDERER = 27
# 렌더러 28: 'AI 사용량'(admin.usage) 메뉴 스택에서 Claude 로그인을 앱 화면(admin.usage/claude)으로 연다(UP-262). 낮출 것은 없다 —
# 이 값 이상 앱에는 메뉴 목록(/api/me·'전체')에서 'Claude'(admin.claude)를 빼고, 27 이하 앱에는 남겨 로그인 길을 둔다(views.shown_keys).
USAGE_RENDERER = 28
# 렌더러 30: composer style="answer"(답하기 입력창 — 칩·질문·[+] 첨부·X, LEADER-920 안 B). 낮출 것은 없다 — tf 결정 화면이
# 이 값 이상 앱에만 이 입력창을 쓰고, 29 이하 앱에는 지금의 본문 안 답하기 카드를 그린다.
ANSWER_RENDERER = 30
# 렌더러 31: 공통 대화 화면의 새 경로 이름 `chat/…`(LEADER-936). 낮출 것은 없다 — 노바·tf 모듈 대화가 이 값 이상 앱에만 새 이름을 보내고,
# 30 이하 앱에는 옛 `admin.cc/…`를 보낸다(chat_routes.py). 서버는 두 이름을 모두 받는다.
CHAT_NAMES_RENDERER = 31
# 렌더러 32: 네이티브 '파일' 화면(files, AR-51)을 아는 앱. 낮출 것은 없다 — 이 값 미만 앱에는 메뉴 목록에서 '파일'을 뺀다
# (그 앱은 이 메뉴를 그릴 화면이 없다, views.shown_keys).
FILES_RENDERER = 32
# 렌더러 34: icon_button glyph(앱이 아는 문양 — "nova"는 노바 문양을 물들이지 않고 그린다) · 브리핑 스택이 대화 화면을 앱 화면으로 연다
# (LEADER-987 ③ PR-5, UX-274). 낮출 것은 없다 — 이 값 미만 앱에는 브리핑 홈이 [노바] 버튼을 빼고 보낸다(한 색 대체 그림을 쓰지 않는다).
GLYPH_RENDERER = 34
# 렌더러 35: 대화 답 안 UI 블록(```moonlet-ui, UX-286 — 집주인 결정 UP-292·293). 마크다운 blocks()가 검사를 거친 노드를 세로 묶음에 싸고
# 그 묶음의 CHAT_UI_ALT 칸에 대체 글 노드를 싣는다. 이 값 미만 앱에는 downgrade가 묶음을 대체 글로 바꾸고, 이 값 이상 앱에는 칸만 뺀다.
CHAT_UI_RENDERER = 35
CHAT_UI_ALT = "chat_ui_alt"
# 렌더러 36: count label(숫자 대신 글자 — 브리핑 새 기사 "N", LEADER-1033·UX-298 결정 UP-299 A). 낮출 것은 없다 — 이 값 미만 앱에는
# '전체' 화면 브리핑 줄이 "N" 알약을 빼고 보낸다(옛 앱은 label을 몰라 value를 그린다).
NEW_MARK_RENDERER = 36
# 렌더러 37: 네이티브 '서재' 화면(library — 텍스트·만화 뷰어, LEADER-1054·UX-304). 낮출 것은 없다 — 이 값 미만 앱에는 메뉴 목록에서
# '서재'를 뺀다(그 앱은 이 메뉴를 그릴 화면이 없다, views.shown_keys).
LIBRARY_RENDERER = 37
# 렌더러 38: 명령 stock_key(주식 주문의 지문 서명, AR-57). 낮출 것은 없다 — 옛 앱은 명령을 건너뛰어 아무 일도 없으므로 서버가
# 이 값 미만 앱의 등록·시험·주문 확인을 "앱을 업데이트해 주세요"로 거절한다(ui/screens/stock.py).
STOCK_KEY_RENDERER = 38
# 렌더러 39: 노드 chart(차트 일곱 종류)·canvas(좌표로 그리는 그림), LEADER-1092·UX-317. 낮출 것은 없다 — 35~38 앱은 노드의 fallback(대체 글)을
# 그리고, 34 이하 앱의 대화 블록은 아래 _chat_ui가 대체 글로 바꾼다. 색 chart_1~6은 이 두 노드 안에서만 쓴다(COLORS_V2에 넣지 않는다).
FIGURE_RENDERER = 39
# 렌더러 40: 기사 상세가 원문 페이지 자리에 번역을 끼운다(LEADER-1101·UX-321, 결정 UP-337). 낮출 것은 없다 — 액션 article의 segments를
# 이 값 이상 앱에만 싣는다(옛 앱은 지금처럼 url = 번역 읽기 화면).
SEGMENTS_RENDERER = 40
# 렌더러 41: 화면 차트의 계열 색 info(파랑 — 주식 내림 선, UP-346 (가)). 이 값 미만 앱은 info를 몰라 순서 색으로 그리므로
# 화면이 chart_1(보라)을 골라 보낸다(line_color). 대화 블록 차트는 info를 받지 않는다(UP-324).
INFO_LINE_RENDERER = 41
# 렌더러 42: 명령 stock_key sign의 purpose "mandate"(노바 전략 위임장 서명, LEADER-1141·UX-334 2단계). 낮출 것은 없다 — 41 이하 앱은
# 그 purpose를 거절하므로(서명하지 않음) 서버가 위임장 화면의 지문 단추 대신 "앱을 업데이트해 주세요"를 보인다(ui/screens/stock_mandate.py).
MANDATE_RENDERER = 42
# 렌더러 43: 노드 grid(카드 여러 열, LEADER-1173·UX-351 — 결정 UP-357). 낮출 것은 없다 — 화면이 이 값 미만 앱에는 grid 없이
# 카드를 평평하게 보낸다(ui/screens/news.py). fallback(대체 글)로 낮추면 목록이 글 한 줄로 바뀌니 쓰지 않는다.
GRID_RENDERER = 43
# 렌더러 44: 노드 month_calendar(한 달 달력 칸, LEADER-1354 10번 · UP-403 모양 B). 낮출 것은 없다 — 화면이 이 값 미만 앱에는
# 달력 없이 그달 일정을 날짜별 목록으로 보낸다(ui/screens/stock_schedule.py).
CALENDAR_RENDERER = 44
# 렌더러 45: 미리보기 앱 안 웹뷰(open_url의 web 속성 → 앱 화면 preview?id=…, 집주인 지시 LEADER-1472 · UX 명세 DV-22131 4절).
# 낮출 것은 없다 — 모르는 앱은 web을 무시하고 브라우저로 연다. 화면은 목록 안내 첫 문장("앱 안에서"/"브라우저에서")만 이 값으로 고른다.
PREVIEW_WEB_RENDERER = 45
# 렌더러 46: 앱 화면 novel/read(화를 이어 읽는 뷰어, 집주인 지시 LEADER-1507). 낮출 것은 없다 — 이 값 미만 앱에는 '소설' 메뉴를
# 보이지 않는다(views.hidden_keys).
NOVEL_RENDERER = 46


def line_color(color: str, client_version: int) -> str:
    """화면 차트 선 색 — 41 미만 앱에는 info 대신 chart_1."""
    return "chart_1" if color == "info" and client_version < INFO_LINE_RENDERER else color
# 앱 렌더러 4(video 노드, AR-20)에 맞춰 올리지 않는다: video는 fallback을 실어 보내 렌더러 3 앱도 그린다.
# 여기를 4로 올리면 렌더러 3 앱이 옛 색·간격으로 낮춘 화면을 받는다.

# 새 색 이름 → 렌더러 2가 아는 Material 이름 또는 지금 쓰던 hex(지금 앱은 다크 묶음 하나뿐이다).
COLORS_V2 = {
    "accent": "primary", "accent_fill": "primary", "on_accent": "on_primary",
    "accent_soft": "primary_container", "on_accent_soft": "on_primary_container",
    "bg": "background", "bg_grouped": "surface_container_low", "surface_raised": "surface_container_high",
    "nav": "surface_container", "on_nav": "on_surface", "track": "surface_container_highest",
    "text": "on_surface", "text_muted": "on_surface_variant", "text_faint": "outline",
    "line": "outline_variant", "line_strong": "outline",
    "success": "#4CC38A", "warning": "#F0A050", "warning_bg": "#5C3410", "danger": "error", "info": "primary",
    "status_live": "#4CC38A", "status_live_bg": "#1D4A36", "status_live_text": "on_surface",
    "status_human": "tertiary", "status_human_bg": "#4A3B12", "status_human_text": "on_surface",
    "status_human_fill": "tertiary", "on_status_human": "on_tertiary",
    "status_blocked": "error", "status_blocked_bg": "error_container", "status_blocked_text": "on_error_container",
    "status_idle": "outline", "status_idle_bg": "surface_container_highest", "status_idle_text": "on_surface_variant",
    "status_done": "secondary", "status_done_bg": "secondary_container", "status_done_text": "on_secondary_container",
    "avatar_1": "#B5482F", "avatar_2": "#2F6DA8", "avatar_3": "#7550B8", "avatar_4": "#1F7A70",
}
COLOR_KEYS = ("color", "bg", "border")
AVATAR_SIZE = {"s": 24, "m": 32, "l": 40}
COUNT_BG = {"accent": "primary", "human": "tertiary"}


def downgrade(screen: dict[str, Any], client_version: int) -> dict[str, Any]:
    """화면 하나. 렌더러 8 이하에는 composer의 첨부 칸(attach)을 빼고, 7 이하에는 composer가 본문 맨 위 카드가 되고,
    2 이하에는 fab이 본문 맨 위의 같은 버튼이 된다. 대화 안 UI 블록은 렌더러 35 미만에 대체 글로(_chat_ui)."""
    screen = _chat_ui(screen, client_version < CHAT_UI_RENDERER)
    if client_version < ATTACH_RENDERER and (screen.get("composer") or {}).get("attach"):
        screen = {**screen, "composer": {k: v for k, v in screen["composer"].items() if k != "attach"}}
    if client_version < COMPOSER_RENDERER and "composer" in screen:
        screen = _lower_composer(screen)
    if client_version >= RENDERER:
        return screen
    out = dict(screen)
    body = list(out.get("body") or [])
    if fab := out.pop("fab", None):
        body.insert(0, fab)
    out["body"] = [_node(n) for n in body]
    out["actions"] = [_node(n) for n in out.get("actions") or []]
    return out


def downgrade_effects(effects: list[dict[str, Any]], client_version: int) -> list[dict[str, Any]]:
    """액션 결과. render 안의 화면만 낮춘다(toast action 등 모르는 속성은 구버전이 무시한다). 대화 안 UI 블록은 시트 안도 함께(_chat_ui)."""
    effects = _chat_ui(effects, client_version < CHAT_UI_RENDERER)
    if client_version >= ATTACH_RENDERER:
        return effects
    return [{**e, "screen": downgrade(e["screen"], client_version)} if e.get("type") == "render" else e for e in effects]


def _chat_ui(value: Any, old: bool) -> Any:
    """CHAT_UI_ALT 칸이 있는 묶음 → old면 그 대체 글(묶음의 위 간격은 그대로), 아니면 칸만 뺀 묶음. 바뀐 것이 없으면 같은 객체."""
    if isinstance(value, list):
        new = [_chat_ui(v, old) for v in value]
        return value if all(a is b for a, b in zip(new, value)) else new
    if not isinstance(value, dict):
        return value
    if CHAT_UI_ALT in value:
        if old:
            alt = dict(value[CHAT_UI_ALT])
            if "padding" in value:
                alt["padding"] = value["padding"]
            return alt
        value = {k: v for k, v in value.items() if k != CHAT_UI_ALT}
        return {k: _chat_ui(v, old) for k, v in value.items()}
    new = {k: _chat_ui(v, old) for k, v in value.items()}
    return value if all(new[k] is value[k] for k in value) else new


def _lower_composer(screen: dict[str, Any]) -> dict[str, Any]:
    """맨 아래 고정 입력창 → 본문 맨 위의 같은 기능 카드(여러 줄 글 + 보내기). 막힌 입력창은 카드 없이 안내만."""
    out = {k: v for k, v in screen.items() if k not in ("composer", "stick_bottom", "start_top")}
    c = screen["composer"]
    hint = c.get("hint") and text(c["hint"], style="label_small", color="text_muted")
    if c.get("disabled"):
        top = hint
    else:
        top = card(text_field(c["id"], placeholder=c.get("placeholder"), multiline=True),
                   row(button("보내기", c["send"], icon="send"), hint, spacing="sm", align="center"))
    out["body"] = [top, *(screen.get("body") or [])] if top else list(screen.get("body") or [])
    return out


def _space(value: Any) -> Any:
    if isinstance(value, list):
        return [SPACE.get(v, v) if isinstance(v, str) else v for v in value]
    return SPACE.get(value, value) if isinstance(value, str) else value


def _node(node: Any) -> Any:
    if isinstance(node, list):
        return [_node(n) for n in node]
    if not isinstance(node, dict):
        return node
    kind = node.get("type")
    if kind in _REPLACE:
        node = _REPLACE[kind](node)
        kind = node.get("type")
    out = {}
    for key, value in node.items():
        if key in COLOR_KEYS and isinstance(value, str):
            value = COLORS_V2.get(value, value)
        elif key in ("padding", "spacing"):
            value = _space(value)
        elif key == "radius" and isinstance(value, str):
            value = RADIUS.get(value, value)
        elif key == "size" and isinstance(value, str):
            value = ICON_SIZE.get(value, value) if kind in ("icon", "progress") else SPACE.get(value, value) if kind == "spacer" else value
        elif isinstance(value, (dict, list)):
            value = _node(value)
        out[key] = value
    if kind == "card" and out.get("variant") == "tinted":
        out.pop("variant")
        out.setdefault("color", "primary_container")
    return out


def _common(node: dict[str, Any]) -> dict[str, Any]:
    """새 노드에서 공통 속성만 옮긴다."""
    return {k: v for k, v in node.items() if k in ("padding", "width", "height", "weight", "click", "bg", "radius", "border")}


def _status(node: dict[str, Any]) -> dict[str, Any]:
    tone, label, style = node.get("tone", "idle"), node.get("label", ""), node.get("style", "pill")
    if style == "pill":
        return {"type": "badge", "text": label, "color": f"status_{tone}_bg", **_common(node)}
    dot = {"type": "icon", "name": "dot", "path": ICON_PATHS["dot"], "size": 10, "color": f"status_{tone}"}
    if style == "dot":
        return {**dot, **_common(node)}
    return {"type": "row", "children": [dot, {"type": "text", "text": label, "style": "label_medium"}],
            "spacing": 6, "align": "center", **_common(node)}


def _count(node: dict[str, Any]) -> dict[str, Any]:
    return {"type": "badge", "text": str(node.get("value", "")), "color": COUNT_BG.get(node.get("tone"), "primary"), **_common(node)}


def _avatar(node: dict[str, Any]) -> dict[str, Any]:
    size = AVATAR_SIZE.get(node.get("size"), 32)
    name = (node.get("name") or "?").strip() or "?"
    return {
        "type": "box", "align": "center", "width": size, "height": size, "radius": 999,
        "bg": f"avatar_{int(node.get('seed') or 0) % 4 + 1}",
        "children": [{"type": "text", "text": name[0].upper(), "style": "label_large" if size >= 32 else "label_small", "color": "#FFFFFF"}],
        **{k: v for k, v in _common(node).items() if k not in ("width", "height", "radius", "bg")},
    }


def _section(node: dict[str, Any]) -> dict[str, Any]:
    return {"type": "text", "text": node.get("title", ""), "style": "label_large", "color": "text_muted",
            "padding": [8, 4, 0, 4], **_common(node)}


def _empty_state(node: dict[str, Any]) -> dict[str, Any]:
    error = node.get("variant") == "error"
    children = [
        {"type": "icon", "path": node.get("icon"), "size": 40, "color": "danger" if error else "accent"},
        {"type": "text", "text": node.get("text", ""), "style": "body_medium", "color": "text_muted", "align": "center"},
        node.get("button"),
    ]
    return {"type": "column", "children": [c for c in children if c], "align": "center", "spacing": 8,
            "width": "fill", "padding": 32, **_common(node)}


_REPLACE = {"status": _status, "count": _count, "avatar": _avatar, "section": _section, "empty_state": _empty_state}
