"""대화 답 안 UI 블록(```moonlet-ui) 검사기 — 집주인 결정 UP-292(안 A: 답 마크다운 안 코드 블록)·UP-293(템플릿 다섯 개), 설계 UX-286.

모델이 답 글에 ```` ```moonlet-ui ```` 코드 블록으로 JSON을 쓰면, markdown.doc()가 그릴 때와 검사 도구(check_ui)가 미리 볼 때
**같은 함수**(check)로 읽는다. 읽기용 노드·이름 토큰·허용 명령만 통과시키는 가드레일이다.

    {"template": "<card|stats|steps|actions|gallery>", "data": {…}}   템플릿 — 기존 노드·토큰으로만 펼친다(새 앱 컴포넌트 없음)
    {"tree": <노드>}                                                  자유형 — 안에 {"type":"template","template","data"}를 섞을 수 있다

템플릿·노드 chart·canvas(렌더러 39)는 ui/figure.py가 검사한다.

실패 처리: JSON이 깨졌거나 맨 위 꼴이 틀림 → node None(원래 코드 블록으로) · 노드 하나가 틀림(모르는 타입·막힌 명령) → 그 가지만 원문 글 ·
속성 하나가 틀림 → 그 속성만 뺀다. 오류는 `경로: 무엇이 틀림 — 고칠 값` 꼴.
대체 글(alt, 글 조각 runs): 옛 앱·찾기·복사가 쓰는 글 — 펼친 노드의 글을 이은 것.
"""

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from . import figure
from .compat import COLORS_V2
from .icons import ICON_PATHS
from .nodes import ICON_SIZE, RADIUS, SPACE, TONES, Node, box, button, card, column, icon, image, open_url, row, spacer, status, text

log = logging.getLogger(__name__)

FENCE = "moonlet-ui"
MAX_BYTES = 16 * 1024
MAX_NODES = 200
MAX_DEPTH = 8
MAX_TEXT = 2000
MAX_IMAGES = 8
MAX_BUTTONS = 6
MAX_BLOCKS = 5  # 답 하나에 — 넘는 블록은 원래 코드 블록으로(markdown.doc)
# 처음 넘친 블록 바로 위에 한 번 보이는 안내(markdown._parse) — 아무 말 없이 원문이 나오면 고장처럼 보였다(DV-1662, 집주인 세션 268)
OVERFLOW_NOTE = f"UI 블록은 답 하나에 {MAX_BLOCKS}개까지예요. 여기부터는 넘친 블록이라 원문으로 보여요."
MAX_SIZE_DP = 400

# call 명령으로 부를 수 있는 서버 액션(등록된 것만). 쓸 곳이 생기면 더한다 — 지금은 비어 있다(UX-286).
CHAT_UI_ACTIONS: frozenset[str] = frozenset()

# 앱이 아는 색 이름(theme/Theme.kt token + sdui/Style.kt Material 이름). hex는 받지 않는다.
_MATERIAL = (
    "primary", "on_primary", "primary_container", "on_primary_container", "secondary", "on_secondary", "secondary_container",
    "on_secondary_container", "tertiary", "on_tertiary", "tertiary_container", "on_tertiary_container", "error", "on_error",
    "error_container", "on_error_container", "background", "on_background", "surface", "on_surface", "surface_variant",
    "on_surface_variant", "surface_container_lowest", "surface_container_low", "surface_container", "surface_container_high",
    "surface_container_highest", "outline", "outline_variant", "transparent",
)
COLORS = frozenset(COLORS_V2) | frozenset(_MATERIAL)
TEXT_STYLES = frozenset(f"{k}_{s}" for k in ("headline", "title", "body", "label") for s in ("large", "medium", "small"))

# 노드마다 받는 속성(ui/nodes.py 빌더 인자). 막은 노드: 입력(text_field·switch·checkbox·chips·image_picker)·video·load_more.
COMMON = frozenset({"padding", "width", "height", "weight", "bg", "radius", "border", "click"})
PROPS: dict[str, frozenset[str]] = {k: frozenset(v) for k, v in {
    "column": {"children", "spacing", "align", "arrange"},
    "row": {"children", "spacing", "align", "arrange", "wrap"},
    "box": {"children", "align"},
    "card": {"children", "variant", "color", "spacing"},
    "text": {"text", "runs", "style", "color", "font_weight", "align", "max_lines", "decoration", "font"},
    "icon": {"name", "size", "color"},
    "image": {"url", "shape", "scale", "aspect", "description"},
    "button": {"label", "action", "variant", "icon", "enabled"},
    "icon_button": {"name", "action", "description", "color"},
    "list_item": {"headline", "supporting", "overline", "leading", "trailing", "action"},
    "divider": {"color"},
    "spacer": {"size"},
    "progress": {"value", "variant", "color", "size"},
    "badge": {"text", "color"},
    "status": {"label", "tone", "style"},
    "count": {"value", "tone"},
    "section": {"title"},
    "disclosure": {"title", "children", "head"},
    "chart": figure.CHART_PROPS,
    "canvas": figure.CANVAS_PROPS,
}.items()}
FIGURES = ("chart", "canvas")
FIGURE_COMMON = ("weight", "width")  # 차트·그림이 받는 공통 속성 — 면(bg 등)은 바탕 규칙이, 높이는 앱이 정한다
BLOCKED = frozenset({"text_field", "switch", "checkbox", "chips", "image_picker", "video", "load_more"})
REQUIRED = {"image": ("url",), "button": ("label", "action"), "icon": ("name",), "icon_button": ("name", "action"),
            "list_item": ("headline",), "status": ("tone",), "count": ("value",), "section": ("title",), "disclosure": ("title",)}
ENUMS: dict[tuple[str, str], tuple[str, ...]] = {
    ("column", "align"): ("start", "center", "end"),
    ("column", "arrange"): ("top", "center", "bottom", "space_between"),
    ("row", "align"): ("top", "center", "bottom"),
    ("row", "arrange"): ("start", "center", "end", "space_between", "space_around"),
    ("box", "align"): tuple(f"{v}_{h}" for v in ("top", "center", "bottom") for h in ("start", "center", "end")) + ("center",),
    ("card", "variant"): ("filled", "elevated", "outlined", "tinted"),
    ("text", "font_weight"): ("normal", "medium", "semibold", "bold"),
    ("text", "align"): ("start", "center", "end"),
    ("text", "decoration"): ("line_through", "underline"),
    ("text", "font"): ("mono",),
    ("image", "shape"): ("circle", "rounded"),
    ("image", "scale"): ("crop", "fit"),
    ("button", "variant"): ("filled", "tonal", "outlined", "text"),
    ("progress", "variant"): ("linear", "circular"),
    ("status", "tone"): TONES["status"],
    ("status", "style"): ("dot", "dot_text", "pill", "working"),
    ("count", "tone"): TONES["count"],
}
# 이미지 주소: https와 Moonlet 파일 주소(서버가 내주는 상대 주소)만
FILE_PREFIXES = ("/api/cc/file?", "/api/files/", "/api/tf/attachment?", "/api/studio/file?")
TEMPLATES = ("card", "stats", "steps", "actions", "gallery", *FIGURES)
# 대화 안 navigate가 열 수 있는 화면. 부동산 계산기 결과·계산 화면(노바 계산 답의 버튼, UX-302)은 집주인만 열리는 화면이라
# 어느 대화에서 열어도 권한 경계는 화면이 지킨다. 주식은 확인 화면·종목 화면 둘만(노바 주식 답의 버튼, UX-334) — 둘 다 여는 것만으로는
# 아무 일도 없고(확인 화면은 DB만 읽는다), 본인 초안·본인 키로만 그린다. 주문을 보내는 것은 그 화면의 지문 단추뿐이다.
# 위임장 화면(stock/mandate, UX-334 2단계)도 같다 — 여는 것만으로는 아무 일도 없고, 서명은 그 화면의 지문 단추뿐이다
NAVIGATE_ROUTES = ("admin.cc/session", "tf/ticket", "calc/result", "calc/form", "stock/confirm", "stock/item", "stock/mandate")
NAVIGATE_HINT = ("griffin/<번호> · tf/<티켓 번호> · calc/result·calc/form(params slug) · stock/confirm(params id)·stock/item(params symbol)"
                 "·stock/mandate(params id)")
TONE_COLORS = {"accent": ("accent", "accent_soft"), "success": ("success", "status_live_bg"), "warning": ("warning", "warning_bg"),
               "danger": ("danger", "status_blocked_bg"), "info": ("info", "accent_soft")}
# 한 줄 칸 수 — 칸 폭은 고정하지 않고 남는 폭을 나눈다(weight). 본문이 좁은 tf 티켓(304dp)에서도 2칸·3장(issue #797, UX-286).
STATS_PER_ROW = 2
GALLERY_PER_ROW = 3
# 글자 상한 = 304dp 본문 한 칸에 보이는 길이(issue #797: label_medium 한글 약 11dp, 칸 안쪽 124dp, 사진 칸 약 96dp × 2줄)
STATS_LABEL = 10  # label·note
STATS_VALUE = 8
STATS_UNIT = 4
GALLERY_CAPTION = 16

_FIX_COLOR = "accent·danger·text_muted 등 색 이름"


@dataclass
class Result:
    node: Node | None  # None = 원래 코드 블록으로 보인다
    runs: list[dict] = field(default_factory=list)  # 대체 글 조각
    errors: list[str] = field(default_factory=list)
    shape: str = ""  # 템플릿 이름 또는 "free"
    summary: str = ""  # 펼친 노드 타입 순서(이용 기록)


class _Bad(Exception):
    """노드 하나가 틀림 — 그 가지만 원문 글로."""


def _short(value: Any, n: int = 40) -> str:
    s = json.dumps(value, ensure_ascii=False)
    return s if len(s) <= n else s[: n - 1] + "…"


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def link_ok(url: Any) -> bool:
    """open_url·글 조각 링크: https:// · moonlet://만."""
    return isinstance(url, str) and url.startswith(("https://", "moonlet://")) and len(url) <= 2000 and not any(c.isspace() for c in url)


def image_ok(url: Any) -> bool:
    return isinstance(url, str) and len(url) <= 2000 and not any(c.isspace() for c in url) and (
        url.startswith("https://") or url.startswith(FILE_PREFIXES))


class _Checker:
    def __init__(self):
        self.errors: list[str] = []
        self.nodes = 0
        self.images = 0
        self.buttons = 0
        self.full = False
        self.depth = 1  # 지금 템플릿의 깊이(actions가 여는 시트 안 노드가 이어 센다)

    def err(self, path: str, what: str, fix: str = "") -> None:
        self.errors.append(f"{path}: {what}" + (f" — {fix}" if fix else ""))

    def raw(self, value: Any) -> Node:
        """틀린 가지 → 그 원문 글."""
        s = json.dumps(value, ensure_ascii=False)
        return text(s if len(s) <= MAX_TEXT else s[: MAX_TEXT - 1] + "…", style="body_small", font="mono", color="text_muted")

    def string(self, value: Any, path: str, limit: int = MAX_TEXT) -> str:
        if not isinstance(value, str):
            if _is_num(value):
                value = str(value)
            else:
                raise _Bad(f"{path}: 글이 아님 — 따옴표 글로")
        if len(value) > limit:
            self.err(path, f"{len(value)}자는 너무 김 — {limit}자까지(뒤를 자름)")
            value = value[: limit - 1] + "…"
        return value

    # ── 노드 ──

    def node(self, value: Any, path: str, depth: int) -> Node | None:
        if self.nodes >= MAX_NODES:
            if not self.full:
                self.err(path, f"노드가 {MAX_NODES}개를 넘음 — 줄이세요(넘은 노드는 뺌)")
                self.full = True
            return None
        if depth > MAX_DEPTH:
            self.err(path, f"깊이가 {MAX_DEPTH}단을 넘음 — 묶음을 줄이세요")
            self.nodes += 1
            return self.raw(value)
        before = (self.nodes, self.images, self.buttons)
        try:
            return self._node(value, path, depth)
        except _Bad as e:
            self.errors.append(str(e))
            self.nodes, self.images, self.buttons = before
            self.nodes += 1
            return self.raw(value)

    def _node(self, value: Any, path: str, depth: int) -> Node | None:
        if not isinstance(value, dict):
            raise _Bad(f"{path}: 노드가 아님 — {{\"type\": …}} 꼴로")
        kind = value.get("type")
        if not isinstance(kind, str):
            raise _Bad(f"{path}.type: {_short(kind)}는 모르는 노드 — {'·'.join(PROPS)} 또는 template")
        if kind == "template":
            return self.template(value.get("template"), value.get("data"), path, depth)
        if kind in FIGURES:
            return self.figure_node(kind, value, path, depth)
        if kind in BLOCKED:
            raise _Bad(f"{path}.type: \"{kind}\"는 대화 안에서 못 씀 — 읽기용 노드만(입력·영상·이어 받기 노드는 막힘)")
        if kind not in PROPS:
            raise _Bad(f"{path}.type: {_short(kind)}는 모르는 노드 — {'·'.join(PROPS)} 또는 template")
        self.nodes += 1
        allowed = PROPS[kind] | COMMON
        out: Node = {"type": kind}
        for key, v in value.items():
            if key == "type":
                continue
            p = f"{path}.{key}"
            if key not in allowed:
                self.err(p, f"{kind}에 없는 속성 — 뺌")
                continue
            got = self.prop(kind, key, v, p, depth)
            if got is not None:
                out[key] = got
        for key in REQUIRED.get(kind, ()):
            if key not in out:
                raise _Bad(f"{path}.{key}: {kind}에 꼭 있어야 함")
        if kind == "text" and "text" not in out:
            if "runs" not in out:
                raise _Bad(f"{path}.text: text에 꼭 있어야 함")
            out["text"] = "".join(r["text"] for r in out["runs"])
        if kind == "image":
            self.images += 1
            if self.images > MAX_IMAGES:
                raise _Bad(f"{path}: 이미지가 {MAX_IMAGES}장을 넘음 — 줄이세요")
        if kind in ("button", "icon_button"):
            self.buttons += 1
            if self.buttons > MAX_BUTTONS:
                raise _Bad(f"{path}: 버튼이 {MAX_BUTTONS}개를 넘음 — 줄이세요")
        if kind in ("icon", "icon_button"):
            out["path"] = ICON_PATHS[out["name"]]
            if kind == "icon_button":
                out.pop("name")
        if kind == "row":
            fill_cards(out)
        if kind == "disclosure":
            out.setdefault("children", [])
            out["fallback"] = column(*out["children"], spacing="none")  # 모르는 앱은 펼친 내용(nodes.disclosure와 같게)
        return out

    # ── 차트·그림(figure.py) ──

    def figure_node(self, kind: str, value: dict, path: str, depth: int) -> Node:
        out = self.figure(kind, {k: v for k, v in value.items() if k != "type" and k not in FIGURE_COMMON}, path, depth)
        for key in FIGURE_COMMON:
            if key in value and (got := self.prop(kind, key, value[key], f"{path}.{key}", depth)) is not None:
                out[key] = got
        return out

    def figure(self, kind: str, data: dict, path: str, depth: int) -> Node:
        self.nodes += 1  # 노드 하나로 센다(누르기 시트 안 노드는 command가 센다)
        try:
            if kind == "chart":
                return figure.check_chart(data, path, self.err)
            return figure.check_canvas(data, path, self.err, lambda v, p: self.command(v, p, depth))
        except figure.Bad as e:
            raise _Bad(str(e)) from None

    def prop(self, kind: str, key: str, v: Any, p: str, depth: int) -> Any:
        if key == "children":
            if not isinstance(v, list):
                self.err(p, "목록이 아님 — [노드, …]")
                return None
            kids = [self.node(c, f"{p}[{i}]", depth + 1) for i, c in enumerate(v)]
            return [k for k in kids if k]
        if key in ("leading", "trailing", "head"):
            return self.node(v, p, depth + 1)
        if key in ("click", "action"):
            return self.command(v, p, depth)
        if (kind, key) in ENUMS:
            if v in ENUMS[(kind, key)]:
                return v
            self.err(p, f"{_short(v)}는 모르는 값", "·".join(ENUMS[(kind, key)]))
            return None
        if key in ("color", "bg", "border"):
            if isinstance(v, str) and v in COLORS:
                return v
            self.err(p, f"{_short(v)}은 색 이름이 아님", _FIX_COLOR)
            return None
        if key == "padding":
            vals = v if isinstance(v, list) else [v]
            if len(vals) in (1, 2, 4) and all(isinstance(x, str) and x in SPACE for x in vals):
                return v
            self.err(p, f"{_short(v)}는 간격 이름이 아님", "·".join(SPACE) + " 하나 또는 [세로, 가로]·[위, 오른, 아래, 왼]")
            return None
        if key == "spacing" or (key == "size" and kind == "spacer"):
            if isinstance(v, str) and v in SPACE:
                return v
            self.err(p, f"{_short(v)}는 간격 이름이 아님", "·".join(SPACE))
            return None
        if key == "radius":
            if isinstance(v, str) and v in RADIUS:
                return v
            self.err(p, f"{_short(v)}는 모서리 이름이 아님", "·".join(RADIUS))
            return None
        if key == "size":
            if isinstance(v, str) and v in ICON_SIZE:
                return v
            self.err(p, f"{_short(v)}는 아이콘 크기 이름이 아님", "·".join(ICON_SIZE))
            return None
        if key in ("width", "height"):
            if v == "fill" or (_is_num(v) and 0 < v <= MAX_SIZE_DP):
                return v
            self.err(p, f"{_short(v)}는 쓸 수 없는 크기", f"\"fill\" 또는 {MAX_SIZE_DP} 이하 숫자(dp)")
            return None
        if key == "weight":
            if _is_num(v) and 0 < v <= 10:
                return v
            self.err(p, f"{_short(v)}는 쓸 수 없는 비율", "0보다 크고 10 이하 숫자")
            return None
        if key == "style":  # text
            if isinstance(v, str) and v in TEXT_STYLES:
                return v
            fix = "display_*는 너무 커서 막힘 — headline_small 등" if str(v).startswith("display") else "body_medium·title_medium·label_small 등"
            self.err(p, f"{_short(v)}는 쓸 수 없는 글자 크기", fix)
            return None
        if key == "max_lines":
            if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 100:
                return v
            self.err(p, f"{_short(v)}는 쓸 수 없는 줄 수", "1~100")
            return None
        if key in ("wrap", "enabled"):
            if isinstance(v, bool):
                return v
            self.err(p, f"{_short(v)}는 참/거짓이 아님", "true 또는 false")
            return None
        if key in ("name", "icon"):  # icon·icon_button 이름, button 앞 아이콘
            if isinstance(v, str) and v in ICON_PATHS:
                return v if key == "name" else ICON_PATHS[v]
            if key == "name":
                raise _Bad(f"{p}: {_short(v)}는 모르는 아이콘 — {'·'.join(list(ICON_PATHS)[:12])} 등")
            self.err(p, f"{_short(v)}는 모르는 아이콘", f"{'·'.join(list(ICON_PATHS)[:12])} 등")
            return None
        if key == "url":  # image
            if image_ok(v):
                return v
            self.err(p, f"{_short(v)}는 쓸 수 없는 이미지 주소", "https:// 또는 Moonlet 파일 주소")
            return None
        if key == "aspect":
            if _is_num(v) and 0.2 <= v <= 5:
                return v
            self.err(p, f"{_short(v)}는 쓸 수 없는 비율", "0.2~5(가로/세로)")
            return None
        if key == "value":
            if kind == "progress" and _is_num(v) and 0 <= v <= 1:
                return v
            if kind == "count" and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 99999:
                return v
            self.err(p, f"{_short(v)}는 쓸 수 없는 값", "0~1" if kind == "progress" else "0 이상 정수")
            return None
        if key == "runs":
            return self.runs(v, p)
        return self.string(v, p)  # text·label·headline·supporting·overline·title·description

    def runs(self, v: Any, p: str) -> list[dict] | None:
        if not isinstance(v, list):
            self.err(p, "목록이 아님 — [{\"text\": …}, …]")
            return None
        out, total = [], 0
        for i, r in enumerate(v):
            rp = f"{p}[{i}]"
            if not isinstance(r, dict) or not isinstance(r.get("text"), str):
                self.err(rp, "글 조각이 아님 — {\"text\": …, \"bold\"?: true}")
                continue
            part = {"text": r["text"]}
            for flag in ("bold", "italic", "code"):
                if r.get(flag) is True:
                    part[flag] = True
            if "url" in r:
                if link_ok(r["url"]):
                    part["url"] = r["url"]
                else:
                    self.err(f"{rp}.url", f"{_short(r['url'])}는 쓸 수 없는 링크", "https:// 또는 moonlet://")
            total += len(part["text"])
            if total > MAX_TEXT:
                self.err(rp, f"글이 {MAX_TEXT}자를 넘음 — 뒤를 뺌")
                break
            out.append(part)
        return out or None

    # ── 명령 ──

    def command(self, v: Any, p: str, depth: int) -> dict:
        if not isinstance(v, dict):
            raise _Bad(f"{p}: 명령이 아님 — {{\"type\": \"open_url\", \"url\": …}} 꼴로")
        kind = v.get("type")
        if kind == "open_url":
            if not link_ok(v.get("url")):
                raise _Bad(f"{p}.url: {_short(v.get('url'))}는 열 수 없는 주소 — https:// 또는 moonlet://")
            return {"type": "open_url", "url": v["url"]}
        if kind == "copy":
            body = v.get("text")
            if not isinstance(body, str) or not body or len(body) > MAX_TEXT:
                raise _Bad(f"{p}.text: 복사할 글이 없거나 {MAX_TEXT}자를 넘음")
            msg = v.get("message")
            return {"type": "copy", "text": body, "message": msg if isinstance(msg, str) and 0 < len(msg) <= 40 else "복사했어요"}
        if kind == "navigate":
            from . import links

            route, params = v.get("route"), v.get("params") or {}
            if not isinstance(route, str) or not isinstance(params, dict):
                raise _Bad(f"{p}.route: 화면 이름이 아님 — {NAVIGATE_HINT}")
            params = {str(k): str(x) for k, x in params.items()}
            resolved, _ = links.resolve(route, params, "")
            if resolved not in NAVIGATE_ROUTES:
                raise _Bad(f"{p}.route: {_short(route)}는 열 수 없는 화면 — {NAVIGATE_HINT}")
            return {"type": "navigate", "route": route, "params": params}
        if kind == "sheet":
            title = self.string(v.get("title") or "", f"{p}.title", 60)
            body = v.get("body")
            if not isinstance(body, list):
                raise _Bad(f"{p}.body: 시트 내용이 목록이 아님 — [노드, …]")
            kids = [self.node(c, f"{p}.body[{i}]", depth + 1) for i, c in enumerate(body)]
            return {"type": "sheet", "title": title, "body": [k for k in kids if k]}
        if kind == "call":
            if v.get("name") in CHAT_UI_ACTIONS:
                return {"type": "call", "name": v["name"], "args": {}}
            raise _Bad(f"{p}.name: {_short(v.get('name'))}는 등록되지 않은 서버 동작 — 대화 안에서는 open_url·copy·navigate·sheet만")
        raise _Bad(f"{p}.type: {_short(kind)} 명령은 대화 안에서 못 씀 — open_url·copy·navigate·sheet만")

    # ── 템플릿 ──

    def template(self, name: Any, data: Any, path: str, depth: int = 1) -> Node:
        if name not in TEMPLATES:
            raise _Bad(f"{path}.template: {_short(name)}는 모르는 템플릿 — {'·'.join(TEMPLATES)}")
        if not isinstance(data, dict):
            raise _Bad(f"{path}.data: 템플릿 값이 없음 — {{…}} 꼴로")
        if name in FIGURES:
            return self.figure(name, data, f"{path}.data", depth)
        self.depth = depth
        node = getattr(self, f"t_{name}")(data, f"{path}.data")
        n, imgs, btns = _tally(node)
        self.nodes += n
        self.images += imgs
        self.buttons += btns
        if self.images > MAX_IMAGES or self.buttons > MAX_BUTTONS or self.nodes > MAX_NODES:
            raise _Bad(f"{path}: 이 템플릿으로 노드·이미지·버튼 상한(노드 {MAX_NODES}·이미지 {MAX_IMAGES}·버튼 {MAX_BUTTONS})을 넘음 — 줄이세요")
        return node

    def items(self, data: dict, key: str, path: str, lo: int, hi: int) -> list[dict]:
        v = data.get(key)
        if not isinstance(v, list) or not v:
            raise _Bad(f"{path}.{key}: 항목 목록이 없음 — {lo}~{hi}개")
        if len(v) > hi:
            self.err(f"{path}.{key}", f"{len(v)}개는 많음 — {hi}개까지(뒤를 뺌)")
            v = v[:hi]
        elif len(v) < lo:
            self.err(f"{path}.{key}", f"{len(v)}개는 적음 — {lo}개부터")
        for i, x in enumerate(v):
            if not isinstance(x, dict):
                raise _Bad(f"{path}.{key}[{i}]: 항목이 아님 — {{…}} 꼴로")
        return v

    def tone(self, v: Any, p: str) -> tuple[str | None, str | None]:
        if v is None:
            return None, None
        if v in TONE_COLORS:
            return TONE_COLORS[v]
        self.err(p, f"{_short(v)}는 모르는 tone", "·".join(TONE_COLORS))
        return None, None

    def opt(self, data: dict, key: str, path: str, limit: int) -> str | None:
        v = data.get(key)
        return self.string(v, f"{path}.{key}", limit) if v not in (None, "") else None

    def need(self, data: dict, key: str, path: str, limit: int) -> str:
        if data.get(key) in (None, ""):
            raise _Bad(f"{path}.{key}: 꼭 있어야 함")
        return self.string(data[key], f"{path}.{key}", limit)

    def title(self, data: dict, path: str) -> Node | None:
        t = self.opt(data, "title", path, 60)
        return t and text(t, style="title_small", font_weight="semibold")

    def t_card(self, data: dict, path: str) -> Node:
        from .markdown import link_command, rich_text

        title = self.need(data, "title", path, 60)
        body = self.opt(data, "body", path, 500)
        fg, soft = self.tone(data.get("tone"), f"{path}.tone")
        lead = None
        if (name := data.get("icon")) is not None:
            if name in ICON_PATHS:
                lead = row(icon(name, size="m", color=fg or "accent"), bg=soft or "accent_soft", radius="full", padding="sm")
            else:
                self.err(f"{path}.icon", f"{_short(name)}는 모르는 아이콘", f"{'·'.join(list(ICON_PATHS)[:12])} 등")
        link = None
        if (lk := data.get("link")) is not None:
            if isinstance(lk, dict) and link_ok(lk.get("url")):
                label = self.string(lk.get("label") or "열기", f"{path}.link.label", 20)
                link = button(label, link_command(lk["url"]), variant="text", icon="open_in_new")
            else:
                self.err(f"{path}.link", "링크가 틀림", "{\"label\": …, \"url\": \"https://…\"}")
        return card(
            row(
                lead,
                column(
                    text(title, style="title_medium", font_weight="bold"),
                    body and rich_text(body, style="body_medium"),
                    link,
                    spacing="xs", weight=1,
                ),
                spacing="md", align="top", width="fill",
            ),
            variant="filled", width="fill",
        )

    def t_stats(self, data: dict, path: str) -> Node:
        cells = []
        for i, x in enumerate(self.items(data, "items", path, 2, 4)):
            p = f"{path}.items[{i}]"
            label = self.need(x, "label", p, STATS_LABEL)
            value = self.need(x, "value", p, STATS_VALUE)
            unit = self.opt(x, "unit", p, STATS_UNIT)
            note = self.opt(x, "note", p, STATS_LABEL)
            fg, _ = self.tone(x.get("tone"), f"{p}.tone")
            cells.append(card(
                text(label, style="label_medium", color="text_muted", max_lines=1),
                row(text(value, style="headline_small", font_weight="bold", color=fg),
                    unit and text(unit, style="body_medium", color="text_muted"), spacing="xs", align="bottom"),
                note and text(note, style="label_small", color=fg or "text_muted", max_lines=1),
                # height fill: note 있는 칸과 없는 칸이 같은 줄에서 같은 높이(DV-1662)
                variant="tinted", spacing="xs", padding="md", weight=1, height="fill",
            ))
        return column(self.title(data, path), *_grid(cells, STATS_PER_ROW), spacing="sm", width="fill")

    def t_steps(self, data: dict, path: str) -> Node:
        items = self.items(data, "items", path, 1, 8)
        rows = []
        for i, x in enumerate(items):
            p = f"{path}.items[{i}]"
            title = self.need(x, "title", p, 60)
            detail = self.opt(x, "detail", p, 120)
            state = x.get("state", "todo")
            if state not in ("done", "now", "todo"):
                self.err(f"{p}.state", f"{_short(state)}는 모르는 단계 상태", "done·now·todo")
                state = "todo"
            dot = (status("", "done", style="dot") if state == "done" else status("", "live", style="dot") if state == "now"
                   else box(width=10, height=10, radius="full", border="text_muted"))
            last = i == len(items) - 1
            # tf 티켓 '세로 단계'(tf.py _rail)와 같은 모양: 점 + 아래 단계로 잇는 세로선
            rail = column(column(dot, padding=["xs", "none", "none", "none"]),
                          not last and column(width=2, height="fill", bg="line_strong"),
                          align="center", width=20, height="fill")
            rows.append(row(
                rail,
                column(text(title, style="body_medium", font_weight="bold" if state == "now" else None,
                            color="text_muted" if state == "todo" else None),
                       detail and text(detail, style="body_small", color="text_muted"),
                       spacing="xs", weight=1, padding=["none", "none", "md", "none"]),
                spacing="md", align="top", width="fill",
            ))
        return column(self.title(data, path), *rows, spacing="none", width="fill")

    def t_actions(self, data: dict, path: str) -> Node:
        buttons, depth = [], self.depth
        for i, x in enumerate(self.items(data, "items", path, 1, 4)):
            p = f"{path}.items[{i}]"
            label = self.need(x, "label", p, 20)
            if "do" not in x:
                raise _Bad(f"{p}.do: 누르면 할 명령이 없음 — open_url·copy·navigate·sheet 하나")
            do = self.command(x["do"], f"{p}.do", depth)
            ic = x.get("icon")
            if ic is not None and ic not in ICON_PATHS:
                self.err(f"{p}.icon", f"{_short(ic)}는 모르는 아이콘", f"{'·'.join(list(ICON_PATHS)[:12])} 등")
                ic = None
            buttons.append(button(label, do, variant="tonal" if not buttons else "outlined", icon=ic))
        return row(*buttons, spacing="sm", wrap=True, width="fill")

    def t_gallery(self, data: dict, path: str) -> Node:
        tiles = []
        for i, x in enumerate(self.items(data, "images", path, 2, 8)):
            p = f"{path}.images[{i}]"
            url = x.get("url")
            if not image_ok(url):
                self.err(f"{p}.url", f"{_short(url)}는 쓸 수 없는 이미지 주소", "https:// 또는 Moonlet 파일 주소(뺌)")
                continue
            caption = self.opt(x, "caption", p, GALLERY_CAPTION)
            # 누르면 원본을 연다(기존 명령 open_url — 앱 안 큰 사진 보기 명령은 아직 없다, UX-286 확인 사항).
            # Moonlet 파일 주소는 로그인 머리글이 있어야 열려 브라우저로 못 여니 누름 없이 그린다.
            click = open_url(url) if url.startswith("https://") else None
            if caption:
                pic = image(url, scale="crop", aspect=1, radius="sm", bg="track", description=caption, width="fill", click=click)
                tiles.append(column(pic, text(caption, style="label_small", color="text_muted", max_lines=2), spacing="xs", weight=1))
            else:  # bg = 받는 동안 자리
                tiles.append(image(url, scale="crop", aspect=1, radius="sm", bg="track", weight=1, click=click))
        if not tiles:
            raise _Bad(f"{path}.images: 쓸 수 있는 사진이 없음 — https:// 주소로")
        return column(self.title(data, path), *_grid(tiles, GALLERY_PER_ROW), spacing="sm", width="fill")


def fill_cards(node: Node) -> None:
    """가로 한 줄(wrap 아님)에 카드가 둘 이상이면 높이를 안 준 카드에 height "fill" — 줄에서 가장 긴 카드 높이로 맞춘다.
    앱은 렌더러 29부터 row 안 fill 칸을 그 줄 높이로 그린다(UiNode.kt FillHeightRow). 새 속성 없이 서버만으로(DV-1662, UX-296)."""
    if node.get("wrap"):
        return
    cards = [c for c in node.get("children") or [] if isinstance(c, dict) and c.get("type") == "card"]
    if len(cards) >= 2:
        for c in cards:
            c.setdefault("height", "fill")


def _grid(cells: list[Node], per_row: int) -> list[Node]:
    """칸을 per_row개씩 끊어 가로 줄로 — 칸마다 weight=1이라 남는 폭을 똑같이 나눈다. 모자란 마지막 줄은 빈 칸(spacer)으로 같은 폭을 지킨다."""
    rows = []
    for i in range(0, len(cells), per_row):
        part = cells[i:i + per_row]
        part += [spacer("none", weight=1) for _ in range(per_row - len(part))]
        rows.append(row(*part, spacing="sm", width="fill"))
    return rows


def _walk(node: Any):
    if isinstance(node, dict):
        if "type" in node and node.get("type") not in ("sheet", "open_url", "copy", "navigate", "call"):
            yield node
        for k, v in node.items():
            if k != "fallback":
                yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _tally(node: Node) -> tuple[int, int, int]:
    kinds = [n["type"] for n in _walk(node)]
    return len(kinds), kinds.count("image"), kinds.count("button") + kinds.count("icon_button")


def _alt(node: Any) -> list[list[dict]]:
    """노드 → 대체 글 줄들(줄마다 글 조각). 세로 묶음·줄바꿈 가로 묶음은 줄을 나누고, 가로 한 줄은 이어 붙인다."""
    if not isinstance(node, dict):
        return []
    kind = node.get("type")
    if kind == "text":
        parts = node.get("runs") or [{"text": node.get("text", "")}]
        return [[dict(r) for r in parts]] if any(r.get("text") for r in parts) else []
    if kind == "button":
        act = node.get("action") or {}
        url = act.get("url") if isinstance(act, dict) and act.get("type") == "open_url" else None
        return [[{"text": node.get("label", ""), **({"url": url} if url else {})}]]
    if kind == "list_item":
        return [[{"text": " · ".join(x for x in (node.get("headline"), node.get("supporting")) if x)}]]
    if kind == "section":
        return [[{"text": node.get("title", ""), "bold": True}]]
    if kind in ("badge", "status") and (label := node.get("text") or node.get("label")):
        return [[{"text": label}]]
    if kind == "count":
        return [[{"text": str(node.get("value", ""))}]]
    if kind == "image":
        url = node.get("url", "")
        return [[{"text": node.get("description") or "사진", **({"url": url} if url.startswith("https://") else {})}]]
    if kind in FIGURES:
        return figure.alt_lines(node)
    kids = [_alt(c) for c in node.get("children") or []]
    lines = [ln for k in kids for ln in k]
    if kind == "disclosure" and node.get("title"):
        lines = [[{"text": node["title"], "bold": True}], *lines]
    # 가로 한 줄은 자식이 모두 한 줄일 때만 잇는다 — 여러 줄 칸(stats 칸·설명 붙은 사진)을 나란히 둔 줄은 칸마다 줄을 둔다(issue #797)
    if kind == "row" and not node.get("wrap") and lines and all(len(k) <= 1 for k in kids):
        joined: list[dict] = []
        for ln in lines:
            if joined:
                joined.append({"text": " "})
            joined.extend(ln)
        return [joined]
    return lines


def alt_runs(node: Node) -> list[dict]:
    out: list[dict] = []
    for ln in _alt(node):
        if out:
            out.append({"text": "\n"})
        out.extend(ln)
    merged: list[dict] = []
    for r in out:  # 같은 꾸밈 조각은 잇는다(markdown.runs와 같은 모양)
        if merged and {**merged[-1], "text": ""} == {**r, "text": ""}:
            merged[-1]["text"] += r["text"]
        elif r["text"]:
            merged.append(r)
    return merged


def check(source: str) -> Result:
    """블록 원문(JSON 글) → Result. node가 None이면 블록 전체를 원래 코드 블록으로 보인다.
    무엇이 와도 예외를 내지 않는다 — 모델이 쓴 블록 하나 때문에 대화 화면이 안 열리면 안 된다."""
    try:
        return _check(source)
    except RecursionError:
        return Result(None, errors=["블록: 묶음이 너무 깊음 — 겹친 괄호를 줄이세요"])
    except Exception:  # 원문은 로그에 남기지 않는다
        log.exception("chat_ui 검사 실패")
        return Result(None, errors=["블록: 읽을 수 없는 값이 있음 — 값의 꼴을 보세요"])


def _close_missing(source: str) -> str | None:
    """끝에서 닫는 괄호만 모자란 JSON 글이면 모자란 괄호를 붙인 글, 아니면 None.
    따옴표 안은 건너뛴다. 짝이 어긋난 괄호·닫히지 않은 따옴표처럼 다른 데가 깨진 글은 고치지 않는다."""
    stack: list[str] = []
    in_str = esc = False
    for ch in source:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack or stack.pop() != ch:
                return None
    if in_str or not stack:
        return None
    return source.rstrip() + "".join(reversed(stack))


def _check(source: str) -> Result:
    size = len(source.encode(errors="replace"))
    if size > MAX_BYTES:
        return Result(None, errors=[f"블록: {size}바이트는 너무 큼 — {MAX_BYTES // 1024}KB까지"])
    notes: list[str] = []
    try:
        value = json.loads(source)
    except json.JSONDecodeError as e:
        fixed = _close_missing(source)
        try:
            value = json.loads(fixed) if fixed else None
        except ValueError:
            value = None
        if value is None:
            return Result(None, errors=[f"블록: JSON이 깨짐({e.msg}, {e.lineno}줄 {e.colno}칸) — 따옴표·쉼표·괄호를 보세요"])
        # 끝 괄호만 모자란 블록은 채워 그린다(issue #1002 — 모델이 맨 끝 }를 자주 빠뜨림). check_ui에는 고칠 것으로 알린다
        notes.append(f"블록: 끝 괄호가 모자람 — {fixed[len(source.rstrip()):]}를 끝에 더해 그림, 블록 글 끝에 넣으세요")
    except ValueError:  # 자릿수가 너무 많은 정수
        return Result(None, errors=["블록: 숫자가 너무 김 — 1조 이하로"])
    try:
        json.dumps(value, ensure_ascii=False).encode()
    except UnicodeEncodeError:  # 짝 없는 대리 글자 — 이대로 실으면 응답을 못 보낸다
        return Result(None, errors=["블록: 깨진 글자(\\ud800 등)가 있음 — 빼세요"])
    c = _Checker()
    c.errors.extend(notes)
    if isinstance(value, dict) and "tree" in value and "template" not in value:
        extra = [k for k in value if k != "tree"]
        for k in extra:
            c.err(k, "맨 위에 없는 칸 — 뺌", "{\"tree\": …}")
        try:
            node = c._node(value["tree"], "tree", 1) if isinstance(value["tree"], dict) else None
        except _Bad as e:
            return Result(None, errors=[*c.errors, str(e)])
        if node is None:
            return Result(None, errors=[*c.errors, "tree: 노드가 아님 — {\"type\": …} 꼴로"])
        shape = "free"
    elif isinstance(value, dict) and "template" in value:
        for k in value:
            if k not in ("template", "data"):
                c.err(k, "맨 위에 없는 칸 — 뺌", "{\"template\": …, \"data\": …}")
        try:
            node = c.template(value["template"], value.get("data"), "")
        except _Bad as e:
            return Result(None, errors=[*c.errors, str(e).lstrip(".")])
        shape = value["template"]
    else:
        return Result(None, errors=["블록: 맨 위 꼴이 틀림 — {\"template\": …, \"data\": …} 또는 {\"tree\": …}"])
    c.errors = [e.lstrip(".") for e in c.errors]
    summary = ",".join(n["type"] for n in _walk(node)) if shape == "free" else ""  # 자유형 모양 요약 = 노드 타입 순서
    return Result(figure.place(node), alt_runs(node), c.errors, shape, summary[:64])


# ── 이용 기록(설계 AR-17 표 usage_events 그대로 — name "chat_ui", target 템플릿 이름 또는 free, detail 노드 타입 순서) ──

_recorder = None
_seen: "OrderedDict[str, None]" = OrderedDict()
_seen_lock = threading.Lock()
SEEN_LIMIT = 4096


def set_recorder(recorder) -> None:
    """main.py가 이용 기록기를 건넨다(없으면 남기지 않는다)."""
    global _recorder
    _recorder = recorder
    with _seen_lock:
        _seen.clear()


def record(source: str, result: Result) -> None:
    """그린 블록마다 한 줄. 화면은 몇 초마다 다시 그려지므로 같은 블록은 이 서버가 처음 그릴 때 한 번만 남긴다."""
    if _recorder is None or result.node is None:
        return
    key = hashlib.sha1(source.encode()).hexdigest()
    with _seen_lock:
        if key in _seen:
            return
        _seen[key] = None
        while len(_seen) > SEEN_LIMIT:
            _seen.popitem(last=False)
    try:
        _recorder.add(source="server", name="chat_ui", target=result.shape, detail=result.summary or None,
                      status=422 if result.errors else 200)
    except Exception:  # 기록은 화면을 막지 않는다
        pass
