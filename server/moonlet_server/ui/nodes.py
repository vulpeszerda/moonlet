"""서버 정의 화면(SDUI)의 노드·명령 빌더.

화면은 JSON 노드 트리이고, 클라이언트(`shared/ui` sdui 렌더러)가 노드 타입별로 Compose 컴포저블을 그린다.
여기 함수들은 그 JSON(dict)을 만드는 얇은 도우미일 뿐이라, 여기에 없는 속성도 키워드 인자로 그대로 실린다.

공통 속성(모든 노드):
  padding(간격 이름 또는 [세로, 가로] 또는 [위, 오른, 아래, 왼]) · width/height("fill" 또는 dp) · weight(row/column 안)
  bg(색) · radius(모서리 이름) · border(색) · click(명령) · fallback(이 노드 타입을 모르는 구버전 앱이 대신 그릴 노드)
값은 토큰 이름으로 쓴다(docs/design-system.md): 색 COLORS, 간격 SPACE, 모서리 RADIUS, 아이콘 크기 ICON_SIZE.
렌더러는 숫자·"#RRGGBB"도 읽지만 Moonlet 화면은 쓰지 않는다(tests/test_ui_design_tokens.py가 막는다).
렌더러 3을 모르는 앱에는 ui/compat.py가 새 노드·이름을 옛 노드·값으로 낮춰 보낸다.
명령: 노드의 click/action, 액션 결과의 effects에 같은 형태로 쓴다(call · navigate · back · reload · toast · open_url · open_menu · copy · render).

렌더러 3: 노드 status·count·avatar·section·empty_state, 화면 fab, toast action, checkbox shape="circle",
chips style="segmented", list_item size="large", card variant="tinted", 토큰 이름(색·간격·모서리·아이콘 크기).
렌더러 4: 노드 video(fallback이 있어 compat.py로 낮추지 않는다 — 서버 compat.RENDERER는 3 그대로).
렌더러 5: 명령 copy. 모르는 앱은 명령을 건너뛰므로, 화면은 ctx.client_version으로 복사 버튼을 숨긴다.
렌더러 6: 화면 title_click(제목을 누르면 할 명령). 모르는 앱은 이 칸을 무시한다.
렌더러 7: 공통 속성 long_click(길게 누르면 할 명령). 모르는 앱은 이 칸을 무시하고 click만 한다.
렌더러 8: 화면 composer(맨 아래 고정 입력창)·stick_bottom(맨 아래 따라가기, 설계 AR-30 11.2). 7 이하 앱에는 compat.py가
composer를 본문 맨 위 카드로 낮춘다.
렌더러 10: 화면 subtitle(상단 바 제목 아래 한 줄) · text font="mono"·links(글 안 링크 색). 모르는 앱은 무시한다(DV-404).
렌더러 11: text runs(글자 꾸밈 조각 — 굵게·기울임·인라인 코드·링크). 모르는 앱은 무시하고 text 칸을 보통 글로 그린다(DV-411).
렌더러 12: 명령 sheet(바텀시트) · 노드 disclosure(접힌 한 줄, 누르면 펼침) · status style="working"(움직이는 점) ·
composer style="card"·tools·menu·stop · image_picker upload(고르는 즉시 한 파일씩 액션으로 맡김). 모르는 앱은 명령·칸을 무시하고
노드는 fallback을 그린다 — 화면은 ctx.client_version으로 이 값 미만 앱에 쓰지 않는다(그리핀, DV-432).
렌더러 14: composer autofocus(화면을 열면 입력 칸에 포커스, AR-40). 모르는 앱은 무시한다.
렌더러 21: 노드 key(부분 갱신, ui/delta.py) · 노드 load_more(같은 화면 안에서 이어 받기). 모르는 앱은 key를 무시하고 load_more는 fallback.
렌더러 23: 화면 pin(props로 — 방금 보낸 내 말 줄의 key). 글을 보낸 뒤 이 값이 바뀌면 앱이 그 줄을 맨 위에 붙이고 답을 아래로 채운다
(stick_bottom 따라가기는 그동안 쉼, 그리핀 LEADER-643). 모르는 앱은 무시하고 맨 아래를 따라간다.
렌더러 25: 화면 queue(props로 — dock·composer 바로 위에 면 없이 그릴 노드, 그리핀 대기 말풍선 LEADER-656). 모르는 앱은 무시하니
화면이 24 이하 앱에는 같은 노드를 dock에 넣는다.
렌더러 26: 화면 max_width(props로 — dp, 본문 줄을 이 폭까지만 쓰고 넓은 칸에서는 가운데에, LEADER-701). 폼 화면은 FORM_WIDTH를 준다.
모르는 앱은 무시하고 지금처럼 칸 폭을 다 쓴다. 목록 화면은 주지 않는다(넓은 창 전폭, DV-655).
렌더러 33(브리핑 ② PR-3·4, 설계 AR-52): 공통 속성 seen(글 — 노드가 1초 넘게 보이면 앱이 모아 두었다가 화면을 떠날 때 그 화면 액션
`seen` {ids:[…]}으로 한 번 보낸다) · 명령 share(기기 공유 시트, 공유 시트가 없는 데스크톱·웹은 링크 복사 + 알림). 모르는 앱은 둘 다 무시하니
화면은 ctx.client_version으로 공유 자리를 copy로 둔다.
렌더러 39(LEADER-1092, UX-317): 노드 chart(차트 일곱 종류)·canvas(좌표로 그리는 그림). 검사·대체 글·바탕 규칙은 ui/figure.py.
모르는 앱은 fallback(대체 글)을 그린다.
"""

from typing import Any

from .icons import ICON_PATHS

Node = dict[str, Any]
Command = dict[str, Any]

# 클라이언트 렌더러가 아는 노드 타입. 새 타입은 앱 렌더러에 먼저 추가하고(배포) 여기에 올린다.
NODE_TYPES = frozenset(
    {
        "column", "row", "box", "card", "text", "icon", "image", "button", "icon_button",
        "text_field", "switch", "checkbox", "chips", "list_item", "divider", "spacer", "progress", "badge",
        "image_picker",  # 렌더러 2
        "status", "count", "avatar", "section", "empty_state",  # 렌더러 3
        "video",  # 렌더러 4 — 모르는 앱·재생기 없는 기기는 fallback(포스터 + 브라우저 재생)
        "disclosure",  # 렌더러 12 — 모르는 앱은 fallback(펼친 내용)
        "load_more",  # 렌더러 21 — 모르는 앱은 fallback(지금의 [이전 보기]·[더 보기] 버튼)
        "chart", "canvas",  # 렌더러 39 — 모르는 앱은 fallback(대체 글)
        "month_calendar",  # 렌더러 44 — 화면이 이 값 미만 앱에는 날짜별 목록을 보낸다(ui/screens/stock_schedule.py)
    }
)
# attached: 액션 결과로만 온다(렌더러 12 입력창이 한 파일을 맡긴 뒤 그 파일 자리에 id를 둔다).
# search_hits: 액션 결과로만 온다(렌더러 16 화면 search action의 찾은 결과, DV-577).
# article: 액션 결과로만 온다(렌더러 33 기사 상세 화면이 news/article 액션 article로 받는 기사 값).
# stock_key: `stock…` 화면의 액션 결과로만 온다(렌더러 38, AR-57 — 만드는 곳은 ui/screens/stock.py 하나). 화면 노드·대화 블록에 넣지 않는다.
COMMAND_TYPES = frozenset({"call", "navigate", "back", "reload", "toast", "open_url", "open_menu", "copy", "render", "sheet", "attached",
                           "search_hits", "share", "article", "stock_key"})

# ---- 토큰 이름(값은 앱 theme/에 있다. 렌더러 2용 숫자는 compat.py) ----
SPACE = {"none": 0, "xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24, "xxl": 32}
RADIUS = {"sm": 8, "md": 12, "lg": 16, "full": 999}
ICON_SIZE = {"s": 16, "m": 20, "l": 24, "xl": 40}
# 폼 화면 본문의 최대 폭(dp, 화면 max_width — 렌더러 26). 데스크톱에서 입력 칸이 칸 끝까지 늘어나 읽기 어려웠다(LEADER-701).
# 폰(360~430dp)보다 넓어 폰 모양은 그대로다.
FORM_WIDTH = 720
TONES = {
    "status": ("live", "human", "blocked", "idle", "done"),
    "count": ("accent", "human"),
}


def _node(type_: str, **props: Any) -> Node:
    return {"type": type_, **{k: v for k, v in props.items() if v is not None}}


def _children(children: tuple[Node | None, ...]) -> list[Node]:
    # 조건부 노드를 `cond and text(...)`처럼 쓸 수 있게 None/False는 뺀다.
    return [c for c in children if c]


def screen(
    title: str, *body: Node | None, actions: list[Node] | None = None, topics: list[str] | None = None, fab: Node | None = None,
    title_click: Command | None = None, composer: dict[str, Any] | None = None, stick_bottom: bool | None = None,
    search: dict[str, Any] | None = None, dock: Node | None = None, **props: Any
) -> dict[str, Any]:
    """화면 하나. body의 각 노드는 스크롤 목록의 한 줄이 된다(긴 목록도 가볍게 그리도록).
    actions: 제목 오른쪽에 둘 노드(주로 icon_button). topics: 이 주제가 갱신되면 앱이 다시 불러온다(기본: 메뉴 키).
    fab: 화면 오른쪽 아래에 떠 있는 button 노드(렌더러 3). title_click: 제목(폰은 상단 바)을 누르면 할 명령(렌더러 6).
    bg: 화면 바탕 색 이름. 카드·묶음(surface)을 쓰는 화면은 "bg_grouped"(회색 바탕 + 흰 카드, moonlet #181). 없으면 bg.
    모르는 앱은 이 칸을 무시하고 bg로 그린다.
    composer: 화면 맨 아래에 고정된 입력창(composer(), 렌더러 8). 이 칸을 쓰는 화면은 fab을 쓰지 않는다(같은 아래 자리).
    stick_bottom: 새 내용이 오면 맨 아래로 따라간다(사용자가 위로 올려 보고 있을 때는 그대로, 렌더러 8).
    subtitle: 상단 바 제목 아래 작은 한 줄(렌더러 10, props로 넘긴다). 모르는 앱은 무시한다.
    refresh: 초. 갱신 알림이 이만큼 없으면 앱이 이 화면을 스스로 다시 받는다(props로, 지금 도는 일이나 알림 없이 바뀌는 것을 보이는 화면만 — DV-480·LEADER-600).
    알림을 놓쳐도 지난 상태에 머물지 않게 하는 안전망이다. 모르는 앱은 무시한다.
    search: 왼쪽 아래 돋보기 → 거르기 칸(search(), 렌더러 15). 앱이 노드의 filter 글(list_item(filter=…))로 그 자리에서 거른다.
    composer 화면에서는 쓰지 않는다(같은 아래 자리). 모르는 앱은 칸을 무시한다(거르기 버튼만 없다).
    dock: composer 바로 위에 고정해 그릴 노드 하나(렌더러 18, 그리핀 tf 진행 띠 — LEADER-587). 대화와 함께 스크롤되지 않고,
    대화 끝·"맨 아래로"는 dock까지 합친 높이 위에서 멈춘다. 높이는 화면의 30% + 머리 줄까지. 17 이하 앱은 칸을 무시하니 화면이 본문에 넣는다."""
    out = {"title": title, "body": _children(body), "actions": actions, "topics": topics, **props}
    if fab:
        out["fab"] = fab
    if title_click:
        out["title_click"] = title_click
    if composer:
        out["composer"] = composer
    if stick_bottom:
        out["stick_bottom"] = True
    if search:
        out["search"] = search
    if dock:
        out["dock"] = dock
    return out


def search(placeholder: str, action: str | None = None) -> dict[str, Any]:
    """화면 search(렌더러 15, DV-570): 칸의 안내 글. 거를 노드에는 filter="<찾을 글>"을 단다(list_item 등 아무 노드의 칸).
    action(렌더러 16, DV-577): 앱이 입력을 멈추면 이 화면 액션을 args {q}로 부르고, 결과 명령 search_hits {q, hits: {search_key: 조각}}의
    search_key를 가진 노드도 남기며 조각을 그 아래에 낱말을 칠해 보여 준다(서버만 아는 글 — 대화 내용 — 로 찾기). 옛 앱은 무시한다."""
    return {"placeholder": placeholder, **({"action": action} if action else {})}


def composer(id: str, send: Command, placeholder: str | None = None, disabled: bool = False, hint: str | None = None,
             attach: Node | None = None, style: str | None = None, tools: list[Node] | None = None,
             menu: list[Node] | None = None, stop: Command | None = None, autofocus: bool = False,
             value: str | None = None, label: str | None = None, question: str | None = None,
             choices: list[dict] | None = None, dismiss: Command | None = None) -> dict[str, Any]:
    """화면 맨 아래 고정 입력창(렌더러 8). 여러 줄 글 + 보내기 버튼. 데스크톱·웹은 Enter로도 보내고 Shift+Enter는 줄바꿈.
    렌더러 30: style="answer" — 답하기 입력창(LEADER-920 안 B). label(머리 줄 "UP-10에 답하기") · question(굵은 질문, 두 줄까지) ·
    choices([{label, recommended, send}] 칩 줄 — 누르면 그 send를 글·첨부와 함께) · dismiss(오른쪽 X — 보통 입력창으로 돌아가기).
    send(↑)는 칩 없이 글·첨부만 보낸 답. attach는 [+](그림·동영상). 모르는 앱은 화면이 이 모양을 쓰지 않는다(서버가 고른다).
    글은 form[id]로 send 명령과 함께 간다. disabled면 입력을 막는다. hint: 입력창 위 작은 안내 한 줄.
    attach(렌더러 9): image_picker 노드 — 입력창 왼쪽 [붙이기] 버튼, 고른 파일은 form[attach.id]로 함께 간다.
    렌더러 8 이하에는 compat이 뺀다.
    렌더러 12: style="card" — 두 줄 둥근 카드(윗줄 글, 아랫줄 [+] · tools · 보내기). tools: 아랫줄 [+] 옆 노드(모델 칩 등).
    menu: [+] 바텀시트에서 사진·파일 타일 아래 놓을 노드. stop: 글·파일이 없을 때 보내기 자리에 그릴 중지 명령(실행 중).
    렌더러 14: autofocus — 화면을 열면 입력 칸에 바로 포커스(키보드)를 준다. 첫 글을 쓰러 오는 화면만 켠다(AR-40).
    value: 입력창에 미리 채워 둘 글(렌더러 8부터 앱이 form[id]의 처음 값으로 쓴다)."""
    out = {"id": id, "send": send, "value": value or None, "placeholder": placeholder, "disabled": disabled or None, "hint": hint, "attach": attach,
           "style": style, "tools": tools, "menu": menu, "stop": stop, "autofocus": autofocus or None,
           "label": label, "question": question, "choices": choices, "dismiss": dismiss}
    return {k: v for k, v in out.items() if v is not None}


# ---- 레이아웃 ----


def column(*children: Node | None, spacing: float | None = None, align: str | None = None, arrange: str | None = None, **mod: Any) -> Node:
    """세로 배치. align: start|center|end(가로 정렬), arrange: top|center|bottom|space_between."""
    return _node("column", children=_children(children), spacing=spacing, align=align, arrange=arrange, **mod)


def row(*children: Node | None, spacing: float | None = None, align: str | None = None, arrange: str | None = None, wrap: bool | None = None, **mod: Any) -> Node:
    """가로 배치. align: top|center|bottom, arrange: start|center|end|space_between|space_around. wrap=True면 줄바꿈."""
    return _node("row", children=_children(children), spacing=spacing, align=align, arrange=arrange, wrap=wrap, **mod)


def box(*children: Node | None, align: str | None = None, **mod: Any) -> Node:
    """겹쳐 그리기. align: top_start|top_center|…|center|…|bottom_end."""
    return _node("box", children=_children(children), align=align, **mod)


def card(*children: Node | None, variant: str | None = None, color: str | None = None, spacing: Any = None, **mod: Any) -> Node:
    """카드(안쪽은 세로 배치, 기본 여백 lg). variant: filled|elevated|outlined|tinted(렌더러 3, 바탕 accent_soft)|list(list_group).
    안쪽 여백이 있는 카드 안의 list_item은 제 좌우 여백을 빼고 그린다(여백이 두 번 들어가지 않게, LEADER-585)."""
    return _node("card", children=_children(children), variant=variant, color=color, spacing=spacing, **mod)


def list_group(*rows: Node | None, **mod: Any) -> Node:
    """전폭 목록(LEADER-584·585): list_item 줄을 카드 없이 이어 놓고 줄 사이에 얇은 선. 화면 본문에 놓이면 화면 가로 끝까지 닿는다.
    목록만 있는 흰 바탕 화면의 표준 목록이다. 묶음 카드 화면(bg_grouped — 홈·tf 등, UP-166)과 바텀시트는 card(padding="none")를 쓴다.
    card의 변형이라 이 변형을 모르는 옛 앱은 여백 없는 카드로 그린다(compat 할 일 없음)."""
    return card(*rows, variant="list", padding="none", spacing="none", **mod)


def grid(*children: Node | None, min_column: float = 340, max_columns: int = 3, **mod: Any) -> Node:
    """카드 여러 열(렌더러 43, compat.GRID_RENDERER — DS "카드 여러 열"). 열 수 = 칸 폭에 min_column dp 열이 몇 개 들어가나(1~max_columns).
    왼쪽→오른쪽, 위→아래로 채우고 같은 줄 카드는 높이를 맞춘다. 1열이면 카드를 평평하게 놓은 것과 똑같다. 42 이하 앱은 모른다 — 화면이 버전으로 가른다."""
    return _node("grid", children=_children(children), min_column=min_column, max_columns=max_columns, **mod)


def keyed(node, key: str):
    """노드에 key(설계 AR-41 — 화면 안에서 겹치지 않는, 데이터에서 나온 이름)를 단다. 없는 노드(None·False·[])는 그대로."""
    return {**node, "key": key} if node else node


def divider(**mod: Any) -> Node:
    return _node("divider", **mod)


def spacer(size: Any = "sm", **mod: Any) -> Node:
    """size: 간격 이름(SPACE)."""
    return _node("spacer", size=size, **mod)


def section(title: str, **mod: Any) -> Node:
    """섹션 머리(렌더러 3, SectionHeader). 목록 묶음 위의 작은 제목."""
    return _node("section", title=title, **mod)


# ---- 내용 ----


def text(
    value: str,
    style: str | None = None,
    color: str | None = None,
    font_weight: str | None = None,
    align: str | None = None,
    max_lines: int | None = None,
    decoration: str | None = None,
    font: str | None = None,
    links: list[dict[str, str]] | None = None,
    **mod: Any,
) -> Node:
    """style: display|headline|title|body|label[_large|_medium|_small] (예 "title_medium").
    font_weight: normal|medium|semibold|bold, align: start|center|end, decoration: line_through|underline.
    font: "mono"(고정폭, 렌더러 10). links: [{"text","url"}] — 글 안의 그 글자를 링크 색으로 칠하고 누르면 연다(렌더러 10).
    runs(렌더러 11, 키워드로 넘긴다): [{"text", "bold"?, "italic"?, "code"?, "url"?}] — 이어 붙이면 text와 같은 글.
    조각마다 굵게·기울임·인라인 코드(고정폭 + 바탕)·링크로 그린다. 있으면 links보다 먼저다(markdown.runs가 만든다).
    모르는 앱은 이 칸들을 무시하고 보통 글로 그린다."""
    return _node("text", text=value, style=style, color=color, font_weight=font_weight, align=align, max_lines=max_lines,
                 decoration=decoration, font=font, links=links or None, **mod)


def icon(name: str, size: float | None = None, color: str | None = None, **mod: Any) -> Node:
    """아이콘은 경로 데이터째로 내려가므로 앱 배포 없이 icons.py에 추가만 하면 된다.
    pulse=True(렌더러 24): 알파가 1.2초마다 진하게 → 옅게 → 진하게 깜빡인다(그리핀 '진행 중' 점, LEADER-645)."""
    return _node("icon", name=name, path=icon_path(name), size=size, color=color, **mod)


def icon_path(name: str) -> str:
    try:
        return ICON_PATHS[name]
    except KeyError:
        raise ValueError(f"모르는 아이콘: {name}") from None


def image(url: str, shape: str | None = None, scale: str | None = None, aspect: float | None = None, description: str | None = None, **mod: Any) -> Node:
    """네트워크 이미지. shape: circle|rounded, scale: crop|fit, aspect: 가로/세로 비율."""
    return _node("image", url=url, shape=shape, scale=scale, aspect=aspect, description=description, **mod)


def video(url: str, poster: str, aspect: float | None = None, description: str | None = None, **mod: Any) -> Node:
    """짧은 영상(렌더러 4). 포스터를 눌러야 재생하고(자동 재생 없음), 반복·소리 없음이 기본이다.
    "/"로 시작하는 주소는 서버 주소 기준. 재생기가 없는 기기(데스크톱·iOS·웹)와 렌더러 3 이하 앱은
    fallback — 포스터 + 재생 표시, 누르면 브라우저로 원본을 연다(집주인 답 UP-111 A)."""
    fallback = box(
        image(poster, scale="fit", aspect=aspect, description=description, width="fill", radius=mod.get("radius")),
        icon("play_arrow", size="xl", color="on_accent"),
        align="center", width="fill", click=open_url(url),
    )
    return _node("video", url=url, poster=poster, aspect=aspect, loop=True, muted=True, description=description,
                 fallback=fallback, **mod)


def disclosure(
    title: str, *children: Node | None, head: Node | None = None, scroll: bool | None = None, remember: str | None = None, **mod: Any
) -> Node:
    """접힌 한 줄(렌더러 12): 제목 + '>' — 누르면 그 아래 children을 펼친다. 모르는 앱은 fallback(펼친 내용)을 그린다.
    head(렌더러 18): 회색 제목 글 대신 그릴 노드(점·번호·제목 한 줄 등). 17 이하 앱은 title을 그린다.
    scroll(렌더러 18): 펼친 내용이 받은 높이를 넘으면 그 안에서 스크롤한다(제목 줄은 그대로) — 화면 dock처럼 높이가 정해진 자리에서.
    remember(렌더러 19): 이 이름으로 사람이 접고 펼친 상태를 기기에 기억한다(화면을 다시 열어도 그대로). 18 이하 앱은 무시한다."""
    kids = _children(children)
    return _node("disclosure", title=title, children=kids, fallback=column(*kids, spacing="none"), head=head, scroll=scroll,
                 remember=remember, **mod)


def load_more(key: str, params: dict[str, Any], label: str, fallback: Node | None = None) -> Node:
    """긴 목록 이어 받기(렌더러 21, 설계 AR-41 4.4): 본문 줄로만 둔다. 사람이 스크롤해 이 줄이 보이면(또는 [label]을 누르면) 앱이
    화면 params에 [params]를 덮어 같은 화면을 have와 함께 제자리에서 다시 받는다 — 화면을 쌓지 않는다(LEADER-612).
    모르는 앱은 fallback을 그린다(지금의 버튼)."""
    return _node("load_more", key=key, params={k: str(v) for k, v in params.items()}, label=label, fallback=fallback)


def badge(value: str, color: str | None = None, **mod: Any) -> Node:
    return _node("badge", text=value, color=color, **mod)


def status(label: str, tone: str, style: str = "pill", **mod: Any) -> Node:
    """상태 표시(렌더러 3, StatusIndicator). tone: TONES["status"], style: dot|dot_text|pill."""
    if tone not in TONES["status"]:
        raise ValueError(f"모르는 상태 tone: {tone}")
    return _node("status", label=label, tone=tone, style=style, **mod)


def count(value: int, tone: str = "accent", label: str | None = None, **mod: Any) -> Node:
    """숫자 배지(렌더러 3, CountBadge). tone: accent(안 읽음·남은 것)|human(사람 차례).
    label(렌더러 36 — compat.NEW_MARK_RENDERER): 숫자 대신 그릴 글자(브리핑 새 기사 "N", LEADER-1033). 모르는 앱은 value를 그리므로
    label을 쓰는 화면은 36 미만 앱에 이 노드를 보내지 않는다."""
    if tone not in TONES["count"]:
        raise ValueError(f"모르는 숫자 tone: {tone}")
    return _node("count", value=value, tone=tone, label=label, **mod)


def avatar(name: str, seed: int, size: str = "m", **mod: Any) -> Node:
    """아바타(렌더러 3, Avatar). 이니셜 한 글자 + 색 avatar_<seed % 4 + 1>. size: s(24)|m(32)|l(40)."""
    return _node("avatar", name=name, seed=seed, size=size, **mod)


def empty_state(icon: str, text: str, variant: str = "empty", button: Node | None = None, **mod: Any) -> Node:
    """빈 화면·오류(렌더러 3, EmptyState). variant: empty|error."""
    return _node("empty_state", icon=icon_path(icon), text=text, variant=variant, button=button, **mod)


def progress(value: float | None = None, variant: str | None = None, color: str | None = None, size: str | None = None,
             **mod: Any) -> Node:
    """value(0~1)가 없으면 계속 도는 표시. variant: linear|circular.
    size(렌더러 17, circular만): 아이콘 크기 토큰 — 아이콘 자리에 두는 얇은 작은 스피너. 16 이하 앱은 size를 무시해 큰 고리가 된다."""
    return _node("progress", value=value, variant=variant, color=color, size=size, **mod)


def _ignore(path: str, what: str, fix: str = "") -> None:
    """빌더는 값 하나가 틀려도 검사가 뺀 대로 그린다(데이터 화면이 값 하나로 안 열리지 않게)."""


def chart(kind: str, labels: list[str], series: list[dict[str, Any]], title: str | None = None, unit: str | None = None,
          stacked: bool | None = None, **mod: Any) -> Node:
    """차트(렌더러 39). kind: line|area|bar|hbar|pie|donut, series: [{"name"?, "values": [숫자|None], "color"?}]. stacked는 bar만.
    한도·색 이름은 ui/figure.py — 대화 블록 chart와 같은 검사를 거친다. 그릴 수 없는 값이면 ValueError."""
    from . import figure

    data = {"kind": kind, "labels": labels, "series": series, "title": title, "unit": unit, "stacked": stacked}
    try:
        return {**figure.check_chart({k: v for k, v in data.items() if v is not None}, "chart", _ignore, figure.SCREEN_SERIES_COLORS), **mod}
    except figure.Bad as e:
        raise ValueError(str(e)) from None


def canvas(size: list[float], desc: str, draw: list[dict[str, Any]], **mod: Any) -> Node:
    """좌표로 그리는 그림(렌더러 39). desc는 그린 것을 모두 적은 글(옛 앱·복사·화면 읽기가 이 글만 본다). draw의 op 일곱·한도는 ui/figure.py.
    도형의 click은 대화와 같은 네 가지(open_url·copy·navigate·sheet)만 — 틀린 명령은 뺀다."""
    from . import chat_ui, figure

    command = chat_ui._Checker().command
    try:
        return {**figure.check_canvas({"size": size, "desc": desc, "draw": draw}, "canvas", _ignore, lambda v, p: command(v, p, 1)), **mod}
    except figure.Bad as e:
        raise ValueError(str(e)) from None


def list_item(
    headline: str,
    supporting: str | None = None,
    overline: str | None = None,
    leading: Node | None = None,
    trailing: Node | None = None,
    action: Command | list[Command] | None = None,
    swipe: dict[str, Any] | None = None,
    leading_style: str | None = None,
    **mod: Any,
) -> Node:
    """swipe(렌더러 13, `swipe_action`): 왼쪽으로 끝까지 밀면 실행하는 명령 — 데스크톱은 같은 것을 우클릭 메뉴로.
    모르는 앱은 칸을 무시하므로 같은 일을 하는 다른 길(⋮ 메뉴 등)을 함께 둔다.
    leading_style(렌더러 22) "mark": 앞 칸이 아이콘 칸 대신 좁은 표시 칸(12dp) — 작은 점·스피너를 제목 첫 줄 가운데에 두고,
    leading이 없어도 칸을 비워 줄마다 제목이 한 선에서 시작한다(LEADER-629). 21 이하 앱은 무시하니 화면이 버전으로 고른다."""
    return _node("list_item", headline=headline, supporting=supporting, overline=overline, leading=leading, trailing=trailing,
                 action=action, swipe=swipe, leading_style=leading_style, **mod)


def swipe_action(label: str, icon_name: str, action: Command | list[Command]) -> dict[str, Any]:
    """list_item swipe: 민 자리 뒤에 보일 아이콘·글과 실행할 명령. 되돌리기는 명령 결과(toast action)가 맡는다."""
    return {"label": label, "icon": icon(icon_name), "action": action}


def icon_badge(name: str, **mod: Any) -> Node:
    """둥근 면 위 아이콘 — 목록 줄 앞(시트의 '대화 링크 복사' 등). 면은 surface_container_high(라이트 track · 다크 surface_raised)라
    흰 카드·시트 위에서도 보인다. 있는 노드(row + icon)만 쓰므로 어느 렌더러에서나 그린다(LEADER-505)."""
    return row(icon(name, color="text"), bg="surface_container_high", radius="full", padding="sm", **mod)


def icon_item(headline: str, icon_name: str, supporting: str | None = None, action: Command | list[Command] | None = None,
              more: bool = False, **mod: Any) -> Node:
    """원형 아이콘 면 + 제목 + 회색 부제(+ more면 '>') 목록 줄(시트·카드 안, LEADER-505). more = 누르면 다음 단계가 열린다."""
    return list_item(headline, supporting=supporting, leading=icon_badge(icon_name),
                     trailing=more and icon("chevron_right", color="text_muted") or None, action=action, **mod)


# ---- 입력 ----
# 입력 노드의 id/value는 앱의 폼 상태가 되고, call 명령을 보낼 때 form으로 함께 올라온다.


def button(label: str, action: Command | list[Command], variant: str | None = None, icon: str | None = None, enabled: bool | None = None, **mod: Any) -> Node:
    """variant: filled(기본)|tonal|outlined|text|danger."""
    return _node("button", label=label, action=action, variant=variant, icon=icon_path(icon) if icon else None, enabled=enabled, **mod)


def icon_button(name: str, action: Command | list[Command], description: str | None = None, color: str | None = None,
                glyph: str | None = None, **mod: Any) -> Node:
    """glyph(렌더러 34 — compat.GLYPH_RENDERER): 앱이 아는 문양 이름("nova"). 아는 앱은 그 문양을 물들이지 않고 그리고(color 무시),
    모르는 앱은 path(name 아이콘)를 그린다."""
    return _node("icon_button", path=icon_path(name), action=action, description=description, color=color, glyph=glyph, **mod)


def text_field(
    id: str,
    label: str | None = None,
    value: str = "",
    placeholder: str | None = None,
    multiline: bool | None = None,
    keyboard: str | None = None,
    submit: Command | list[Command] | None = None,
    **mod: Any,
) -> Node:
    """keyboard: text|number|email|password|phone. submit: 키보드 완료(엔터) 시 실행할 명령(여러 줄이면 무시)."""
    return _node("text_field", id=id, label=label, value=value, placeholder=placeholder, multiline=multiline, keyboard=keyboard, submit=submit, **mod)


def switch(id: str, value: bool, label: str | None = None, action: Command | list[Command] | None = None, **mod: Any) -> Node:
    """action이 있으면 값을 바꾼 직후 실행한다(바뀐 값은 form에 들어 있다)."""
    return _node("switch", id=id, value=value, label=label, action=action, **mod)


def checkbox(
    id: str, value: bool, label: str | None = None, action: Command | list[Command] | None = None, shape: str | None = None, **mod: Any
) -> Node:
    """shape="circle"(렌더러 3): 28dp 둥근 큰 체크(RoundCheck). 구버전은 네모 체크로 그린다."""
    return _node("checkbox", id=id, value=value, label=label, action=action, shape=shape, **mod)


def chips(
    id: str,
    options: list[tuple[str, str]],
    value: str | list[str],
    multi: bool | None = None,
    action: Command | list[Command] | None = None,
    style: str | None = None,
    **mod: Any,
) -> Node:
    """선택 칩 묶음. options: [(값, 표시)], multi면 value는 리스트.
    style="segmented"(렌더러 3): 하나만 고르는 분할 버튼(Segmented). 구버전은 칩으로 그린다.
    style="scroll": 한 줄로 두고 넘치면 옆으로 민다(끝 흐림, UP-289). 모르는 앱은 지금처럼 줄바꿈 칩으로 그린다."""
    return _node("chips", id=id, options=[{"value": v, "label": l} for v, l in options], value=value, multi=multi, action=action, style=style, **mod)


def image_picker(id: str, label: str = "사진 붙이기", max: int = 4, fallback: Node | None = None, accept: str | None = None,
                 **mod: Any) -> Node:
    """사진 고르기(렌더러 2). 고른 사진은 form[id] = [{"name", "mime", "data"(base64)}]로 올라온다.
    고를 수 없는 기기(iOS·웹은 아직)와 구버전 앱은 fallback을 그린다.
    accept="any"(렌더러 9): 사진뿐 아니라 일반 파일. 모르는 앱은 사진만 고른다."""
    return _node("image_picker", id=id, label=label, max=max, value=[], fallback=fallback, accept=accept, **mod)


# ---- 명령 ----


def month_calendar(
    id: str,
    month: str,
    lead: int,
    days: int,
    selected: str | None = None,
    today: str | None = None,
    marks: dict[str, list[str]] | None = None,
    red_days: list[str] | None = None,
    legend: list[tuple[str, str]] | None = None,
    on_select: Command | list[Command] | None = None,
    on_prev: Command | list[Command] | None = None,
    on_next: Command | list[Command] | None = None,
    **mod: Any,
) -> Node:
    """한 달 달력 칸(렌더러 44, DS "한 달 달력", LEADER-1354 10번 · UP-403 모양 B).
    month "2026-12" · lead = 1일 앞 빈칸 수(일요일 시작, 0~6) · days = 그달 날 수 — 요일 자리는 서버가 달력으로 센다(calendar.monthrange).
    selected·today "YYYY-MM-DD" · marks {날짜: [색 토큰, 최대 3]} = 날짜 아래 점 · red_days = 글자를 danger로 그릴 날(휴장 — 일요일은 앱이 스스로)
    · legend [(색 토큰, 이름)] = 점 범례(달력 점과 같은 토큰). 날을 누르면 form[id] = 날짜를 넣고 on_select, ‹ ›는 on_prev·on_next(없으면 그 화살표를 흐리게).
    모르는 앱은 fallback을 그린다 — 화면은 ctx.client_version으로 날짜별 목록을 보낸다."""
    return _node("month_calendar", id=id, month=month, lead=lead, days=days, selected=selected, today=today, marks=marks or {},
                 red_days=red_days or [], legend=[{"color": c, "label": l} for c, l in legend or []], on_select=on_select,
                 on_prev=on_prev, on_next=on_next, **mod)


def sheet(title: str, *body: Node | None) -> Command:
    """바텀시트를 연다(렌더러 12). body 노드는 지금 화면과 같은 폼·액션으로 그린다 — 안의 명령을 누르면 시트를 닫고 실행한다.
    모르는 앱은 이 명령을 건너뛴다(화면은 그 앱에 쓰지 않는다)."""
    return {"type": "sheet", "title": title, "body": _children(body)}


def call(name: str, confirm: str | None = None, confirm_label: str | None = None, **args: Any) -> Command:
    """서버 액션 호출(POST /api/ui/action). confirm이 있으면 확인 창을 먼저 띄운다.
    confirm_label: 확인 창의 확인 버튼 글(없으면 "확인", DV-14883 — 모르는 앱은 "확인")."""
    return _node("call", name=name, args=args, confirm=confirm, confirm_label=confirm_label if confirm else None)


def navigate(route: str, **params: Any) -> Command:
    """같은 메뉴 안의 다른 화면으로 이동(뒤로 가기 가능). params 값은 문자열로 보낸다."""
    return _node("navigate", route=route, params={k: str(v) for k, v in params.items()})


def back() -> Command:
    return {"type": "back"}


def reload() -> Command:
    return {"type": "reload"}


def toast(message: str, action: dict[str, Any] | None = None) -> Command:
    """action(렌더러 3): {"label": "실행 취소", "command": 명령} — 5초 동안 버튼이 붙는다. 구버전은 글만 보인다."""
    out = {"type": "toast", "message": message}
    if action:
        out["action"] = action
    return out


def open_url(url: str) -> Command:
    return {"type": "open_url", "url": url}


def copy(text: str, message: str = "복사했어요") -> Command:
    """(렌더러 5) 글을 클립보드에 넣고 message를 짧게 띄운다."""
    return {"type": "copy", "text": text, "message": message}


def share(url: str, title: str | None = None) -> Command:
    """(렌더러 33) 기기 공유 시트로 url을 보낸다. 공유 시트가 없는 데스크톱·웹은 링크를 복사하고 "링크를 복사했어요"."""
    return _node("share", url=url, title=title)


def open_menu(key: str, route: str | None = None, **params) -> Command:
    """사이드 메뉴의 다른 메뉴로 전환한다. route가 있으면 그 메뉴의 그 화면까지 연다(렌더러 12, AR-32 —
    옛 앱은 route를 무시하고 메뉴 첫 화면). 값이 None인 params는 뺀다."""
    if route is None:
        return {"type": "open_menu", "key": key}
    return {"type": "open_menu", "key": key, "route": route,
            "params": {k: str(v) for k, v in params.items() if v is not None}}


def render(screen: dict[str, Any]) -> Command:
    """(액션 결과 전용) 현재 화면을 이 내용으로 바꾼다."""
    return {"type": "render", "screen": screen}
