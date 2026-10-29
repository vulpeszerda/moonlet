"""서버 정의 화면(SDUI)의 노드·명령 빌더.

화면은 JSON 노드 트리이고, 클라이언트(`shared/ui` sdui 렌더러)가 노드 타입별로 Compose 컴포저블을 그린다.
여기 함수들은 그 JSON(dict)을 만드는 얇은 도우미일 뿐이라, 여기에 없는 속성도 키워드 인자로 그대로 실린다.

공통 속성(모든 노드):
  padding(dp 또는 [세로, 가로] 또는 [위, 오른, 아래, 왼]) · width/height("fill" 또는 dp) · weight(row/column 안)
  bg(색) · radius(dp) · border(색) · click(명령) · fallback(이 노드 타입을 모르는 구버전 앱이 대신 그릴 노드)
색: 테마 토큰("primary", "on_surface_variant", "error_container" …) 또는 "#RRGGBB" / "#AARRGGBB".
명령: 노드의 click/action, 액션 결과의 effects에 같은 형태로 쓴다(call · navigate · back · reload · toast · open_url · open_menu · render).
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
    }
)
COMMAND_TYPES = frozenset({"call", "navigate", "back", "reload", "toast", "open_url", "open_menu", "render"})


def _node(type_: str, **props: Any) -> Node:
    return {"type": type_, **{k: v for k, v in props.items() if v is not None}}


def _children(children: tuple[Node | None, ...]) -> list[Node]:
    # 조건부 노드를 `cond and text(...)`처럼 쓸 수 있게 None/False는 뺀다.
    return [c for c in children if c]


def screen(title: str, *body: Node | None, actions: list[Node] | None = None, topics: list[str] | None = None, **props: Any) -> dict[str, Any]:
    """화면 하나. body의 각 노드는 스크롤 목록의 한 줄이 된다(긴 목록도 가볍게 그리도록).
    actions: 제목 오른쪽에 둘 노드(주로 icon_button). topics: 이 주제가 갱신되면 앱이 다시 불러온다(기본: 메뉴 키)."""
    return {"title": title, "body": _children(body), "actions": actions, "topics": topics, **props}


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


def card(*children: Node | None, variant: str | None = None, color: str | None = None, spacing: float | None = None, **mod: Any) -> Node:
    """카드(안쪽은 세로 배치, 기본 여백 16). variant: filled|elevated|outlined."""
    return _node("card", children=_children(children), variant=variant, color=color, spacing=spacing, **mod)


def divider(**mod: Any) -> Node:
    return _node("divider", **mod)


def spacer(size: float = 8, **mod: Any) -> Node:
    return _node("spacer", size=size, **mod)


# ---- 내용 ----


def text(
    value: str,
    style: str | None = None,
    color: str | None = None,
    font_weight: str | None = None,
    align: str | None = None,
    max_lines: int | None = None,
    decoration: str | None = None,
    **mod: Any,
) -> Node:
    """style: display|headline|title|body|label[_large|_medium|_small] (예 "title_medium").
    font_weight: normal|medium|semibold|bold, align: start|center|end, decoration: line_through|underline."""
    return _node("text", text=value, style=style, color=color, font_weight=font_weight, align=align, max_lines=max_lines, decoration=decoration, **mod)


def icon(name: str, size: float | None = None, color: str | None = None, **mod: Any) -> Node:
    """아이콘은 경로 데이터째로 내려가므로 앱 배포 없이 icons.py에 추가만 하면 된다."""
    return _node("icon", name=name, path=icon_path(name), size=size, color=color, **mod)


def icon_path(name: str) -> str:
    try:
        return ICON_PATHS[name]
    except KeyError:
        raise ValueError(f"모르는 아이콘: {name}") from None


def image(url: str, shape: str | None = None, scale: str | None = None, aspect: float | None = None, description: str | None = None, **mod: Any) -> Node:
    """네트워크 이미지. shape: circle|rounded, scale: crop|fit, aspect: 가로/세로 비율."""
    return _node("image", url=url, shape=shape, scale=scale, aspect=aspect, description=description, **mod)


def badge(value: str, color: str | None = None, **mod: Any) -> Node:
    return _node("badge", text=value, color=color, **mod)


def progress(value: float | None = None, variant: str | None = None, color: str | None = None, **mod: Any) -> Node:
    """value(0~1)가 없으면 계속 도는 표시. variant: linear|circular."""
    return _node("progress", value=value, variant=variant, color=color, **mod)


def list_item(
    headline: str,
    supporting: str | None = None,
    overline: str | None = None,
    leading: Node | None = None,
    trailing: Node | None = None,
    action: Command | list[Command] | None = None,
    **mod: Any,
) -> Node:
    return _node("list_item", headline=headline, supporting=supporting, overline=overline, leading=leading, trailing=trailing, action=action, **mod)


# ---- 입력 ----
# 입력 노드의 id/value는 앱의 폼 상태가 되고, call 명령을 보낼 때 form으로 함께 올라온다.


def button(label: str, action: Command | list[Command], variant: str | None = None, icon: str | None = None, enabled: bool | None = None, **mod: Any) -> Node:
    """variant: filled(기본)|tonal|outlined|text|danger."""
    return _node("button", label=label, action=action, variant=variant, icon=icon_path(icon) if icon else None, enabled=enabled, **mod)


def icon_button(name: str, action: Command | list[Command], description: str | None = None, color: str | None = None, **mod: Any) -> Node:
    return _node("icon_button", path=icon_path(name), action=action, description=description, color=color, **mod)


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


def checkbox(id: str, value: bool, label: str | None = None, action: Command | list[Command] | None = None, **mod: Any) -> Node:
    return _node("checkbox", id=id, value=value, label=label, action=action, **mod)


def chips(id: str, options: list[tuple[str, str]], value: str | list[str], multi: bool | None = None, action: Command | list[Command] | None = None, **mod: Any) -> Node:
    """선택 칩 묶음. options: [(값, 표시)], multi면 value는 리스트."""
    return _node("chips", id=id, options=[{"value": v, "label": l} for v, l in options], value=value, multi=multi, action=action, **mod)


def image_picker(id: str, label: str = "사진 붙이기", max: int = 4, fallback: Node | None = None, **mod: Any) -> Node:
    """사진 고르기(렌더러 2). 고른 사진은 form[id] = [{"name", "mime", "data"(base64)}]로 올라온다.
    고를 수 없는 기기(iOS·웹은 아직)와 구버전 앱은 fallback을 그린다."""
    return _node("image_picker", id=id, label=label, max=max, value=[], fallback=fallback, **mod)


# ---- 명령 ----


def call(name: str, confirm: str | None = None, **args: Any) -> Command:
    """서버 액션 호출(POST /api/ui/action). confirm이 있으면 확인 창을 먼저 띄운다."""
    return _node("call", name=name, args=args, confirm=confirm)


def navigate(route: str, **params: Any) -> Command:
    """같은 메뉴 안의 다른 화면으로 이동(뒤로 가기 가능). params 값은 문자열로 보낸다."""
    return _node("navigate", route=route, params={k: str(v) for k, v in params.items()})


def back() -> Command:
    return {"type": "back"}


def reload() -> Command:
    return {"type": "reload"}


def toast(message: str) -> Command:
    return {"type": "toast", "message": message}


def open_url(url: str) -> Command:
    return {"type": "open_url", "url": url}


def open_menu(key: str) -> Command:
    """사이드 메뉴의 다른 메뉴로 전환한다."""
    return {"type": "open_menu", "key": key}


def render(screen: dict[str, Any]) -> Command:
    """(액션 결과 전용) 현재 화면을 이 내용으로 바꾼다."""
    return {"type": "render", "screen": screen}
