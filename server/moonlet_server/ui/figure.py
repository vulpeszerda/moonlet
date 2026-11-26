"""차트(`chart`)·좌표 그림(`canvas`) 노드 — 검사·대체 글·바탕 규칙(집주인 지시 LEADER-1092, 설계 UX-317, 결정 UP-322~325). 렌더러 39.

대화 블록(chat_ui)과 일반 화면 빌더(nodes.chart·canvas)가 같은 검사(check_chart·check_canvas)를 쓴다.
  틀린 값 하나 → 그 값만 빼고 오류 · 노드로 그릴 수 없음 → Bad(대화에서는 그 가지만 원문 글, 빌더에서는 ValueError)
  대체 글(alt_lines)은 옛 앱 fallback·찾기·복사·인용·알림이 쓴다. fallback은 늘 서버가 만든다.
  바탕 규칙(place): 흰 면(bg·surface·surface_raised)에는 바로, 그 밖의 면이면 card filled 안에. 놓인 면 이름을 face로 싣는다.
"""

import math
import re
import unicodedata
from typing import Any, Callable

from .nodes import Node, card, text

KINDS = ("line", "area", "bar", "hbar", "pie", "donut")
ROUND = ("pie", "donut")
CHART_COLORS = tuple(f"chart_{i}" for i in range(1, 7))
SERIES_COLORS = frozenset(CHART_COLORS) | {"success", "warning", "danger"}
# 일반 화면 빌더(nodes.chart)만 info(파랑)를 더 받는다 — 주식 내림 선(UP-346 (가), 렌더러 41). 대화 블록 차트 색은 그대로(UP-324)
SCREEN_SERIES_COLORS = SERIES_COLORS | {"info"}
# 그림: 채우기·선 / 글(차트 색은 글자로 4.5:1이 안 되어 글에는 안 받는다)
DRAW_COLORS = SERIES_COLORS | {"text", "text_muted", "line", "line_strong", "track", "paper"}
DRAW_TEXT_COLORS = frozenset({"text", "text_muted", "success", "warning", "danger", "paper"})
SOFT_FILL = 0.25  # 위에 얹은 글자가 읽히게(alpha를 안 준 차트 색 채우기)

MAX_POINTS = {"line": 60, "area": 60, "bar": 12, "hbar": 12}
MAX_SERIES = 6
MAX_SLICES = 6
MAX_VALUE = 1e12
TITLE, UNIT, NAME = 60, 4, 40
REST = "기타"
EMPTY = "보여 줄 값이 없어요"
ALT_POINTS = 12

MAX_DRAW = 150
MAX_PIECES = 600
MAX_DRAW_TEXTS = 40
MAX_CLICKS = 12
MAX_POLY = 100
DESC, DRAW_TEXT, LABEL = 200, 40, 12
DRAW_STYLES = {"label_small": 12, "label_medium": 12, "label_large": 14, "body_small": 12, "body_medium": 14, "body_large": 16,
               "title_small": 14, "title_medium": 16}  # 글자 크기(sp) — 글이 그림 밖으로 나가는지 어림할 때만 쓴다
NARROW = 304  # 어림하는 폭(dp) — 가장 좁은 tf 티켓 본문
COVER_ALPHA, COVER_PART = 0.5, 0.25  # 글이 덮임: 이 진하기 이상으로 채운 뒤 도형이 글 칸의 이만큼 이상
TEXT_OVERLAP = 4  # 글끼리 겹침(dp): 가로·세로 모두 이만큼 이상 — 글 폭 어림이 흔들리는 폭은 넘긴다

Err = Callable[..., None]  # err(경로, 무엇이 틀림, 고칠 값)


class Bad(Exception):
    """노드로 그릴 수 없다."""


# ── 값 읽기 ──

def number(v: Any, limit: float = MAX_VALUE) -> float | int | None:
    """쓸 수 있는 숫자면 그 값, 아니면 None. 아주 큰 정수도 멈추지 않게 먼저 크기를 본다(math.isfinite는 OverflowError)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, int):
        return v if -limit <= v <= limit else None
    return v if math.isfinite(v) and abs(v) <= limit else None


def _show(v: Any) -> str:
    s = repr(v) if not isinstance(v, str) else f'"{v}"'
    return s if len(s) <= 40 else s[:39] + "…"


def _line(v: Any, path: str, limit: int, err: Err) -> str | None:
    """한 줄 글. 글이 아니면 None."""
    if number(v) is not None:
        v = fmt(v)
    if not isinstance(v, str):
        err(path, f"{_show(v)}는 글이 아님", "따옴표 글로")
        return None
    v = " ".join(v.split())
    if len(v) > limit:
        err(path, f"{len(v)}자는 너무 김", f"{limit}자까지(뒤를 자름)")
        v = v[: limit - 1] + "…"
    return v


def _extra(data: dict, allowed: tuple[str, ...], path: str, err: Err, what: str) -> None:
    for k in data:
        if k not in allowed:
            err(f"{path}.{k}", f"{what}에 없는 칸 — 뺌", "·".join(allowed))


def fmt(v: float | int) -> str:
    """천 단위 쉼표, 소수는 둘째 자리까지(아주 작은 값은 여섯째 자리까지)."""
    s = f"{v:,.{6 if abs(v) < 0.01 else 2}f}" if isinstance(v, float) else f"{v:,}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


# ── 차트 ──

CHART_PROPS = ("kind", "stacked", "title", "unit", "labels", "series")


def check_chart(data: dict, path: str, err: Err, colors: frozenset = SERIES_COLORS) -> Node:
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        raise Bad(f"{path}.kind: {_show(kind)}는 모르는 차트 — {'·'.join(KINDS)}")
    _extra(data, CHART_PROPS, path, err, "chart")
    out: Node = {"type": "chart", "kind": kind}
    if data.get("stacked") not in (None, False):
        if data["stacked"] is not True:
            err(f"{path}.stacked", f"{_show(data['stacked'])}는 참/거짓이 아님", "true 또는 false")
        elif kind != "bar":
            err(f"{path}.stacked", "누적은 bar만 됨 — 뺌")
        else:
            out["stacked"] = True
    for key, limit in (("title", TITLE), ("unit", UNIT)):
        if data.get(key) not in (None, "") and (v := _line(data[key], f"{path}.{key}", limit, err)):
            out[key] = v
    labels = data.get("labels")
    if not isinstance(labels, list):
        raise Bad(f"{path}.labels: 이름 목록이 없음 — [\"6월\", \"7월\", …]")
    labels = [_line(x, f"{path}.labels[{i}]", NAME, err) or "" for i, x in enumerate(labels)]
    rows = data.get("series")
    if not isinstance(rows, list):
        raise Bad(f"{path}.series: 값 묶음이 없음 — [{{\"name\": …, \"values\": [숫자, …]}}]")
    if not labels or not rows:
        err(f"{path}.{'series' if labels else 'labels'}", "비어 있음 — 값을 하나 이상")
    top = 1 if kind in ROUND else MAX_SERIES
    if len(rows) > top:
        err(f"{path}.series", "원·도넛은 첫 묶음만 그림(뒤를 뺌)" if kind in ROUND else f"{len(rows)}개는 많음 — {MAX_SERIES}개까지(뒤를 뺌)")
        rows = rows[:top]
    refuse = kind in ROUND or out.get("stacked")  # 음수를 그릴 수 없는 모양
    series = [_series(r, i, len(rows), labels, kind, f"{path}.series[{i}]", err, refuse, colors) for i, r in enumerate(rows)]
    if kind in ROUND:
        labels, series = _slices(labels, series)
    elif len(labels) > MAX_POINTS[kind]:
        cut = len(labels) - MAX_POINTS[kind]
        err(f"{path}.labels", f"{len(labels)}개는 많음 — {MAX_POINTS[kind]}개까지(앞의 {cut}개를 뺌)")
        labels = labels[cut:]
        for s in series:
            s["values"] = s["values"][cut:]
    out["labels"], out["series"] = labels, series
    out["fallback"] = _fallback(out)
    return out


def _series(value: Any, i: int, count: int, labels: list[str], kind: str, path: str, err: Err, refuse: bool,
            colors: frozenset = SERIES_COLORS) -> dict:
    if not isinstance(value, dict):
        raise Bad(f"{path}: 값 묶음이 아님 — {{\"name\": …, \"values\": [숫자, …]}}")
    _extra(value, ("name", "values", "color"), path, err, "series")
    out: dict = {}
    if value.get("name") not in (None, "") and (name := _line(value["name"], f"{path}.name", NAME, err)):
        out["name"] = name
    elif count > 1:
        err(f"{path}.name", "묶음이 둘 이상이면 이름이 꼭 있어야 함")
        out["name"] = f"계열 {i + 1}"
    if (color := value.get("color")) is not None:
        if kind in ROUND:
            err(f"{path}.color", "원·도넛은 조각 순서대로 칠함 — 뺌")
        elif isinstance(color, str) and color in colors:
            out["color"] = color
        else:
            err(f"{path}.color", f"{_show(color)}은 쓸 수 없는 색", "chart_1~chart_6·success·warning·danger")
    raw = value.get("values")
    if not isinstance(raw, list):
        raise Bad(f"{path}.values: 숫자 목록이 없음 — [260, 330, null]")
    if len(raw) != len(labels):
        err(f"{path}.values", f"{len(raw)}개인데 labels는 {len(labels)}개 — 수를 맞추세요" + ("(모자란 자리는 빈 값)" if len(raw) < len(labels) else "(뒤를 자름)"))
    vals: list = []
    for j, v in enumerate(raw[: len(labels)]):
        n = number(v)
        if v is not None and n is None:
            err(f"{path}.values[{j}]", f"{_show(v)}는 쓸 수 없는 값 — 빈 값으로", "절댓값 1조 이하 숫자 또는 null")
        if n is not None and n < 0 and refuse:
            raise Bad(f"{path}.values[{j}]: 음수 {_show(v)}는 원·도넛·누적에서 그릴 수 없음 — 0 이상 숫자")
        vals.append(n)
    out["values"] = vals + [None] * (len(labels) - len(vals))
    return out


def _slices(labels: list[str], series: list[dict]) -> tuple[list[str], list[dict]]:
    """원·도넛: 빈 값은 빼고, 여섯을 넘으면 큰 값 다섯을 원래 순서로 두고 나머지를 마지막 '기타'로 합친다."""
    if not series:
        return [], []
    pairs = [(n, v) for n, v in zip(labels, series[0]["values"]) if v is not None]
    if len(pairs) > MAX_SLICES:
        named = [i for i, (n, _) in enumerate(pairs) if n != REST]  # 이미 있는 '기타'는 합치는 쪽에 — 두 번 나오지 않게
        keep = set(sorted(named, key=lambda i: -pairs[i][1])[: MAX_SLICES - 1])
        rest = sum(v for i, (_, v) in enumerate(pairs) if i not in keep)
        pairs = [p for i, p in enumerate(pairs) if i in keep] + [(REST, rest)]
    return [n for n, _ in pairs], [{**series[0], "values": [v for _, v in pairs]}]


def is_empty(node: Node) -> bool:
    vals = [v for s in node["series"] for v in s["values"] if v is not None]
    return not vals or (node["kind"] in ROUND and sum(vals) <= 0)


# ── 그림 ──

CANVAS_PROPS = ("size", "desc", "draw")
OPS = {"line": ("x1", "y1", "x2", "y2"), "rect": ("x", "y", "w", "h"), "circle": ("cx", "cy", "r"), "arc": ("cx", "cy", "r", "from", "to"),
       "poly": ("points",), "path": ("d",), "text": ("x", "y", "text")}
_OPT = {"line": (), "rect": ("r",), "circle": (), "arc": ("pie",), "poly": ("close",), "path": (), "text": ("anchor", "style", "color")}
_PAINT = ("fill", "stroke", "width", "alpha")
_NO_FILL = ("line", "text")
_COMMANDS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Q": 4, "Z": 0}
_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_GAP = re.compile(r"[\s,]*")


class _Skip(Exception):
    """이 그리기 명령만 뺀다."""


def check_canvas(data: dict, path: str, err: Err, command: Callable[[Any, str], dict]) -> Node:
    """command(값, 경로): 누르기 명령 검사(틀리면 예외) — 대화와 빌더가 같은 chat_ui 검사를 건넨다."""
    _extra(data, CANVAS_PROPS, path, err, "canvas")
    size = data.get("size")
    dims = [number(v) for v in size] if isinstance(size, list) and len(size) == 2 else []
    if len(dims) != 2 or any(v is None or not 1 <= v <= 1000 for v in dims):
        raise Bad(f"{path}.size: 그림 크기가 틀림 — [가로, 세로] 각각 1~1000")
    w, h = dims
    if not 0.2 <= w / h <= 5:
        raise Bad(f"{path}.size: 비율 {w / h:.2f}는 쓸 수 없음 — 가로/세로 0.2~5")
    desc = data.get("desc")
    desc = _line(desc, f"{path}.desc", DESC, err) if isinstance(desc, str) else None
    if not desc:
        raise Bad(f"{path}.desc: 꼭 있어야 함 — 그린 것을 모두 적은 글({DESC}자까지)")
    rows = data.get("draw")
    if not isinstance(rows, list) or not rows:
        raise Bad(f"{path}.draw: 그릴 것이 없음 — [{{\"op\": \"rect\", …}}, …]")
    if len(rows) > MAX_DRAW:
        err(f"{path}.draw", f"{len(rows)}개는 많음 — {MAX_DRAW}개까지(뒤를 뺌)")
        rows = rows[:MAX_DRAW]
    d = _Draw(w, h, err, command)
    drawn = []
    for i, r in enumerate(rows):
        p = f"{path}.draw[{i}]"
        try:
            drawn.append((i, d.op(r, p)))
        except _Skip as e:
            err(str(e.args[0]), f"{e.args[1]} — 이 명령만 뺌", *e.args[2:])
    d.unreadable(drawn, path)
    out: Node = {"type": "canvas", "size": [w, h], "desc": desc, "draw": [o for _, o in drawn]}
    out["fallback"] = _fallback(out)
    return out


class _Draw:
    def __init__(self, w: float, h: float, err: Err, command: Callable[[Any, str], dict]):
        self.w, self.h, self.err, self.command = w, h, err, command
        self.limit = 10 * max(w, h)
        self.scale = NARROW / w
        self.texts = self.pieces = self.clicks = 0

    def num(self, v: Any, path: str, limit: float | None = None) -> float | int:
        n = number(v, limit or self.limit)
        if n is None:
            raise _Skip(path, f"{_show(v)}는 쓸 수 없는 숫자", f"-{fmt(limit or self.limit)}~{fmt(limit or self.limit)}")
        return round(n, 2)

    def op(self, r: Any, path: str) -> dict:
        kind = r.get("op") if isinstance(r, dict) else None
        if not isinstance(kind, str) or kind not in OPS:
            raise _Skip(path, f"{_show(kind if isinstance(r, dict) else r)}는 모르는 그리기", "·".join(OPS))
        for k in OPS[kind]:
            if r.get(k) is None:
                raise _Skip(f"{path}.{k}", f"{kind}에 꼭 있어야 함")
        known = ("op", *OPS[kind], *_OPT[kind], *(() if kind == "text" else _PAINT), "click", "label")
        for k in r:
            if k not in known:
                self.err(f"{path}.{k}", f"{kind}에 없는 칸 — 뺌")
        out: dict = {"op": kind}
        if kind == "text":
            return self.text(r, out, path)
        if kind == "poly":
            out["points"] = self.points(r["points"], f"{path}.points")
            if r.get("close") is True:
                out["close"] = True
        elif kind == "path":
            out["cmds"] = self.path(r["d"], f"{path}.d")
        else:
            for k in OPS[kind]:
                out[k] = self.num(r[k], f"{path}.{k}", 3600 if k in ("from", "to") else None)
            for k in ("w", "h") if kind == "rect" else ("r",) if kind in ("circle", "arc") else ():
                if out[k] <= 0:
                    raise _Skip(f"{path}.{k}", f"{_show(r[k])}는 0보다 커야 함")
            if kind == "rect" and r.get("r") is not None:
                out["r"] = max(0, self.num(r["r"], f"{path}.r"))
            if kind == "arc" and r.get("pie") is True:
                out["pie"] = True
        self.paint(r, out, kind, path)
        self.click(r, out, kind, path)
        return out

    def paint(self, r: dict, out: dict, kind: str, path: str) -> None:
        for k in ("fill", "stroke"):
            v = r.get(k)
            if v is None:
                continue
            if k == "fill" and kind in _NO_FILL:
                self.err(f"{path}.fill", f"{kind}에는 채우기가 없음 — 뺌")
            elif isinstance(v, str) and v in DRAW_COLORS:
                out[k] = v
            else:
                self.err(f"{path}.{k}", f"{_show(v)}은 쓸 수 없는 색", "chart_1~chart_6·success·warning·danger·text·text_muted·line·line_strong·track·paper")
        if "fill" not in out and "stroke" not in out:
            out["stroke"] = "text"
        if (v := r.get("width")) is not None:
            if (n := number(v)) is not None and 1 <= n <= 12:
                out["width"] = n
            else:
                self.err(f"{path}.width", f"{_show(v)}는 쓸 수 없는 굵기", "1~12")
        if (v := r.get("alpha")) is not None and (n := number(v)) is not None and 0 <= n <= 1:
            out["alpha"] = n
            return
        if v is not None:
            self.err(f"{path}.alpha", f"{_show(v)}는 쓸 수 없는 진하기", "0~1")
        if out.get("fill") in SERIES_COLORS:
            out["alpha"] = SOFT_FILL

    def click(self, r: dict, out: dict, kind: str, path: str) -> None:
        if r.get("click") is None:
            return
        if kind in _NO_FILL:
            self.err(f"{path}.click", f"{kind}는 누를 수 없음 — 뺌", "rect·circle·arc·poly·path에")
            return
        label = r.get("label")
        label = _line(label, f"{path}.label", LABEL, self.err) if isinstance(label, str) else None
        if not label:
            self.err(f"{path}.label", "누르는 도형에는 이름이 꼭 있어야 함(누르기를 뺌)", f"{LABEL}자까지")
            return
        if self.clicks >= MAX_CLICKS:
            self.err(f"{path}.click", f"누르는 도형이 {MAX_CLICKS}개를 넘음(누르기를 뺌)")
            return
        try:
            out["click"] = self.command(r["click"], f"{path}.click")
        except RecursionError:
            raise
        except Exception as e:  # 명령이 틀림 — 도형은 그대로 그린다
            self.err(f"{path}.click", f"누르기를 뺌 ({e})")
            return
        out["label"] = label
        self.clicks += 1

    def text(self, r: dict, out: dict, path: str) -> dict:
        if r.get("click") is not None:
            self.err(f"{path}.click", "text는 누를 수 없음 — 뺌", "rect·circle·arc·poly·path에")
        out["x"], out["y"] = self.num(r["x"], f"{path}.x"), self.num(r["y"], f"{path}.y")
        t = _line(r["text"], f"{path}.text", DRAW_TEXT, self.err)
        if not t:
            raise _Skip(f"{path}.text", "글이 없음")
        if self.texts >= MAX_DRAW_TEXTS:
            raise _Skip(path, f"글이 {MAX_DRAW_TEXTS}개를 넘음")
        self.texts += 1
        out["text"] = t
        for k, allowed in (("anchor", ("start", "center", "end")), ("style", tuple(DRAW_STYLES)), ("color", tuple(sorted(DRAW_TEXT_COLORS)))):
            if (v := r.get(k)) is None:
                continue
            if isinstance(v, str) and v in allowed:
                out[k] = v
            else:
                self.err(f"{path}.{k}", f"{_show(v)}는 쓸 수 없는 값", "·".join(allowed))
        # 글이 그림 밖으로 나가면 알려 준다(그리기는 한다 — 넘친 곳은 잘린다)
        left, top, right, bottom = self.box(out)
        if left < -1 or right > NARROW + 1 or top < -1 or bottom > self.h * self.scale + 1:
            self.err(f"{path}.text", f"{_show(t)} 글이 그림 밖으로 나감", "자리를 옮기거나 짧게")
        return out

    def box(self, o: dict) -> tuple[float, float, float, float]:
        """글 칸(왼·위·오른·아래 dp) — 폭 304dp·글자 크기로 어림한다."""
        fs = DRAW_STYLES[o.get("style", "label_small")]
        wide = sum(fs * (1.0 if unicodedata.east_asian_width(c) in "WF" else 0.58) for c in o["text"])
        left = o["x"] * self.scale - {"center": wide / 2, "end": wide}.get(o.get("anchor", "start"), 0)
        top = o["y"] * self.scale - fs / 2
        return left, top, left + wide, top + fs

    def unreadable(self, drawn: list[tuple[int, dict]], path: str) -> None:
        """뒤 도형에 덮인 글·서로 겹친 글을 알린다(그림은 그대로 — moonlet.UX-327). drawn = (모델이 쓴 draw 번호, 명령)."""
        solid = [(i, o) for i, o in drawn if o["op"] in ("rect", "circle") and "fill" in o and o.get("alpha", 1) >= COVER_ALPHA]
        texts = [(i, o, self.box(o)) for i, o in drawn if o["op"] == "text"]
        for k, (i, t, b) in enumerate(texts):
            at = f"{path}.draw[{i}].text"
            over = next(((j, o) for j, o in solid if j > i and self.covered(b, o) >= COVER_PART), None)
            if over:
                self.err(at, f"{_show(t['text'])} 글이 뒤에 그린 {over[1]['op']}(draw[{over[0]}])에 덮임", "글을 다른 자리로 — 도형 안 글이면 도형 뒤에 쓰기")
            for j, t2, b2 in texts[:k]:
                dx, dy = min(b[2], b2[2]) - max(b[0], b2[0]), min(b[3], b2[3]) - max(b[1], b2[1])
                if dx >= TEXT_OVERLAP and dy >= TEXT_OVERLAP:
                    gap = math.ceil(round(dy / self.scale, 2))
                    self.err(at, f"{_show(t['text'])} 글이 {_show(t2['text'])} 글(draw[{j}])과 겹침", f"세로로 {gap}칸 이상 떼거나 짧게")
                    break

    def covered(self, b: tuple[float, float, float, float], o: dict) -> float:
        """글 칸 가운데 도형이 덮은 몫(0~1)."""
        left, top, right, bottom = b
        rect = o["op"] == "rect"
        x, y, w, h = (o["x"], o["y"], o["w"], o["h"]) if rect else (o["cx"] - o["r"], o["cy"] - o["r"], 2 * o["r"], 2 * o["r"])
        s = self.scale
        dx, dy = min(right, (x + w) * s) - max(left, x * s), min(bottom, (y + h) * s) - max(top, y * s)
        if dx <= 0 or dy <= 0:
            return 0
        if rect:
            return dx * dy / ((right - left) * (bottom - top))
        cx, cy, r2 = o["cx"] * s, o["cy"] * s, (o["r"] * s) ** 2
        xs = [left + (right - left) * i / 4 - cx for i in range(5)]
        ys = [top + (bottom - top) * i / 2 - cy for i in range(3)]
        return sum(px * px + py * py <= r2 for px in xs for py in ys) / 15

    def points(self, v: Any, path: str) -> list:
        if not isinstance(v, list) or len(v) < 2:
            raise _Skip(path, "점이 둘보다 적음", "[[x, y], …]")
        if len(v) > MAX_POLY:
            self.err(path, f"점 {len(v)}개는 많음 — {MAX_POLY}개까지(뒤를 뺌)")
            v = v[:MAX_POLY]
        out = []
        for i, pt in enumerate(v):
            if not isinstance(pt, list) or len(pt) != 2:
                raise _Skip(f"{path}[{i}]", "점이 아님", "[x, y]")
            out.append([self.num(pt[0], f"{path}[{i}]"), self.num(pt[1], f"{path}[{i}]")])
        return out

    def path(self, d: Any, path: str) -> list:
        """d 글 → 절대 좌표 [["M", x, y], ["C", …], ["Z"]]. 앱은 글을 해석하지 않는다."""
        if not isinstance(d, str):
            raise _Skip(path, "경로 글이 아님", "\"M0 0 L10 10\" 꼴로")
        tokens, at = [], 0
        while True:
            at = _GAP.match(d, at).end()
            if at >= len(d):
                break
            m = _TOKEN.match(d, at)
            if m is None:
                raise _Skip(path, f"{_show(d[at:at + 8])}를 읽을 수 없음")
            tokens.append(m.group())
            at = m.end()
        out: list = []
        x = y = sx = sy = 0.0
        i = 0
        cmd = ""
        while i < len(tokens):
            if tokens[i].isalpha():
                cmd = tokens[i]
                i += 1
            elif cmd.upper() in ("", "Z"):
                raise _Skip(path, "명령 글자 없이 숫자가 옴", "M·L·H·V·C·Q·Z")
            up, rel = cmd.upper(), cmd.islower()
            if up not in _COMMANDS:
                raise _Skip(path, f"{_show(cmd)}는 쓸 수 없는 명령", "호는 arc로" if up == "A" else "M·L·H·V·C·Q·Z")
            if not out and up != "M":
                raise _Skip(path, "M으로 시작해야 함")
            n = _COMMANDS[up]
            part = tokens[i:i + n]
            if len(part) < n or any(t.isalpha() for t in part):
                raise _Skip(path, f"{cmd}에 숫자 {n}개가 있어야 함")
            i += n
            nums = [float(t) for t in part]
            if up == "Z":
                x, y = sx, sy
                out.append(["Z"])
            elif up in ("H", "V"):
                if up == "H":
                    x = nums[0] + (x if rel else 0)
                else:
                    y = nums[0] + (y if rel else 0)
                out.append(["L", self.num(x, path), self.num(y, path)])
            else:
                pts = [v + ((x, y)[k % 2] if rel else 0) for k, v in enumerate(nums)]
                out.append([up, *(self.num(v, path) for v in pts)])
                x, y = pts[-2], pts[-1]
                if up == "M":
                    sx, sy = x, y
                    cmd = "l" if rel else "L"  # M 뒤에 이어지는 점은 선
            if self.pieces + len(out) > MAX_PIECES:
                raise _Skip(path, f"경로 조각이 모두 {MAX_PIECES}개를 넘음")
        if len(out) < 2:
            raise _Skip(path, "그릴 선이 없음")
        self.pieces += len(out)
        return out


# ── 대체 글 ──

def alt_lines(node: Node) -> list[list[dict]]:
    """노드 → 대체 글 줄들(줄마다 글 조각)."""
    if node.get("type") == "canvas":
        lines = [[{"text": node.get("desc", "")}]]
        for o in node.get("draw") or []:
            cmd = o.get("click")
            if isinstance(cmd, dict) and cmd.get("type") == "open_url":
                lines.append([{"text": o.get("label", ""), "url": cmd["url"]}])
        return lines
    lines = [[{"text": node["title"], "bold": True}]] if node.get("title") else []
    if is_empty(node):
        return [*lines, [{"text": EMPTY}]]
    unit = f" ({node['unit']})" if node.get("unit") else ""
    for s in node["series"]:
        pts = [f"{n} {'–' if v is None else fmt(v)}".strip() for n, v in zip(node["labels"], s["values"])]
        if len(pts) > ALT_POINTS:
            pts = [f"외 {len(pts) - ALT_POINTS}개", *pts[-ALT_POINTS:]]
        lines.append([{"text": (f"{s['name']}: " if s.get("name") else "") + " · ".join(pts) + unit}])
    return lines


def _fallback(node: Node) -> Node:
    runs: list[dict] = []
    for i, ln in enumerate(alt_lines(node)):
        runs += ([{"text": "\n"}] if i else []) + ln
    return text("".join(r["text"] for r in runs), style="body_medium", runs=runs if any(len(r) > 1 for r in runs) else None)


# ── 바탕 규칙 ──

FACES = frozenset({"bg", "surface", "surface_raised"})
_SAME = {"background": "bg"}  # 두 테마 모두 같은 값인 Material 이름(Theme.kt materialScheme)
_MOVE = ("weight", "width", "key")  # 카드로 쌀 때 카드로 옮기는 칸


def _face(node: dict, face: str) -> str:
    """이 노드 안쪽 면의 이름."""
    if node.get("type") == "card" and node.get("variant") != "list":
        own = node.get("color") or ("accent_soft" if node.get("variant") == "tinted" else "surface")
    else:
        own = node.get("bg")
    if not isinstance(own, str) or own == "transparent":
        return face
    return _SAME.get(own, own)


def place(value: Any, face: str = "bg") -> Any:
    """노드·화면·명령 묶음을 면을 따라 내려가며 차트·그림을 흰 면에 두고 face를 싣는다. 두 번 거쳐도 같다. 바뀐 것이 없으면 같은 객체.
    시트 안은 bg_grouped, 결과 명령 render의 화면은 그 화면 바탕에서 시작한다."""
    if isinstance(value, list):
        new = [place(v, face) for v in value]
        return value if all(a is b for a, b in zip(new, value)) else new
    if not isinstance(value, dict):
        return value
    kind = value.get("type")
    inner = "bg_grouped" if kind == "sheet" else "bg" if kind == "render" else _face(value, face)
    new = {k: place(v, inner) if isinstance(v, (dict, list)) else v for k, v in value.items()}
    out = value if all(new[k] is value[k] for k in value) else new
    if kind not in ("chart", "canvas"):
        return out
    if inner in FACES:
        return out if out.get("face") == inner else {**out, "face": inner}
    moved = {k: out[k] for k in _MOVE if k in out}
    moved.setdefault("width", "fill")
    return card({**{k: v for k, v in out.items() if k not in _MOVE}, "face": "surface"}, variant="filled", padding="md", **moved)


def place_screen(screen: dict[str, Any]) -> dict[str, Any]:
    return place(screen, "bg")
