"""마크다운 → SDUI 노드. 앱에 마크다운 렌더러가 없어서 서버에서 블록 단위로 풀어 그린다.

다루는 것: 제목(#), 문단, 글머리·번호 목록(들여쓰기 단계·이어지는 줄), 인용(>), 코드 블록(```), 표(|…|), 구분선(---).
글자 안 꾸밈(**굵게**, `코드`, [링크](url))은 렌더러 11 앱에는 text runs로 싣고(rich, DV-411),
그보다 옛 앱에는 text 노드가 한 가지 스타일만 지원하므로 기호만 걷어 낸다.
글 안의 링크는 일부만 누르게 할 수 없어서, 그 블록 바로 아래에 링크 버튼을 붙인다.
"""

import re

from typing import Any

from urllib.parse import parse_qsl, urlparse

from . import chat_ui
from . import links as app_links
from .compat import CHAT_UI_ALT
from .nodes import SPACE, Node, button, column, copy, divider, icon, navigate, open_url, row, text

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


# moonlet:// = 앱 안 화면 링크(그리핀 대화 `moonlet://griffin/12` 등 — ui/links.py, LEADER-661). 앱이 그 화면을 연다(ScreenLink.parse).
_MD_LINK = re.compile(r"\[([^\]]*)\]\(((?:https?|moonlet)://[^)\s]+)\)")
_BARE_URL = re.compile(r"(?:https?|moonlet)://[^\s<>\"'`\]]+")
_GITHUB = re.compile(r"^https?://github\.com/[^/]+/([^/]+)/(pull|issues)/(\d+)")
MAX_LINKS = 4


def _link_label(url: str) -> str:
    if m := _GITHUB.match(url):
        return f"{m.group(1)} {'PR' if m.group(2) == 'pull' else 'issue'} #{m.group(3)}"
    if name := app_links.label(url):
        return name
    u = urlparse(url)
    label = (u.netloc + u.path).rstrip("/")
    return label if len(label) <= 40 else label[:39] + "…"


def links(value: str) -> list[tuple[str, str]]:
    """(보여 줄 이름, 주소). [글](주소)는 그 글을, 맨 주소는 줄인 이름을 쓴다."""
    found: dict[str, str] = {}
    for m in _MD_LINK.finditer(value):
        found.setdefault(m.group(2), m.group(1).strip() or _link_label(m.group(2)))
    for m in _BARE_URL.finditer(_MD_LINK.sub("", value)):
        url = m.group(0).rstrip(".,;:!?")
        while url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        found.setdefault(url, _link_label(url))
    return [(label, url) for url, label in list(found.items())[:MAX_LINKS]]


def _indent(dp: float) -> list[str]:
    """왼쪽 들여쓰기 dp → 그보다 크지 않은 가장 큰 간격 토큰(화면 JSON에는 토큰 이름만 — docs/design-system.md)."""
    name = max((k for k, v in SPACE.items() if v <= dp), key=SPACE.get)
    return ["none", "none", "none", name]


def link_command(url: str) -> dict:
    """링크 버튼 명령. 앱 안 화면 링크(moonlet://)는 navigate — 링크를 여는 법을 모르는 옛 앱에서도 그 화면이 열린다."""
    u = urlparse(url)
    if u.scheme == "moonlet":
        route, params = app_links.resolve((u.netloc + u.path).rstrip("/"), dict(parse_qsl(u.query)), "")
        return navigate(route, **params)
    return open_url(url)


def link_buttons(value: str, indent: float = 0) -> Node | None:
    found = links(value)
    if not found:
        return None
    return row(*[button(label, link_command(url), variant="text", icon="open_in_new") for label, url in found],
               spacing="none", wrap=True, padding=_indent(indent) if indent else None)


def inline(value: str) -> str:
    """글자 꾸밈 기호를 걷어 낸다."""
    value = re.sub(r"!?\[([^\]]*)\]\(([^)]*)\)", r"\1", value)
    value = re.sub(r"(\*\*|__)(.+?)\1", r"\2", value)
    value = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", value)
    value = re.sub(r"`([^`]+)`", r"\1", value)
    return value


def plain(value: str) -> str:
    """한 줄 요약용 — 꾸밈 기호와 줄 머리 기호(#, -, 1.)를 뗀다."""
    lines = []
    for line in value.splitlines():
        line = _HEADING.sub(r"\2", line)
        line = _BULLET.sub(r"\2", line)
        line = _ORDERED.sub(r"\3", line)
        line = line.lstrip("> ").strip()
        if line and not _TABLE_SEP.match(line):
            lines.append(inline(line))
    return " ".join(lines)


def looks_like_markdown(value: str) -> bool:
    return bool(re.search(r"(^|\n)\s*(#{1,6}\s|[-*+]\s|\d+[.)]\s|>|```|\|)|\*\*|`", value))


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]  # 꾸밈 기호는 그리는 쪽(para_text)이 처리


_ANY_LINK = re.compile(_MD_LINK.pattern + "|" + _BARE_URL.pattern)


def inline_links(value: str) -> list[dict[str, str]]:
    """글 안 링크 → text 노드 links 칸(렌더러 10). text는 inline()을 거친 뒤 화면에 남는 글자 — [글](주소)는 그 글,
    맨 주소는 주소 그대로. 나오는 차례대로(앱이 앞에서부터 찾는다)."""
    out = []
    for m in _ANY_LINK.finditer(value):
        if m.group(2):
            label, url = m.group(1).strip() or m.group(2), m.group(2)
        else:
            url = m.group(0).rstrip(".,;:!?")
            while url.endswith(")") and url.count(")") > url.count("("):
                url = url[:-1]
            label = url
        if label:
            out.append({"text": inline(label), "url": url})
    return out


def named_links(value: str) -> tuple[str, list[dict[str, str]]]:
    """inline_links와 같되 맨 앱 안 주소는 글에서 이름으로 바꾼다(`moonlet://griffin/12` → `그리핀 대화 #12`, LEADER-661).
    `[글](moonlet://…)`도 글만 남긴다 — 답 참조(`[어쩌구…](moonlet://griffin/12?m=34)`, LEADER-754)가 말풍선에 링크 글로 보이게.
    돌려주는 것은 (화면에 보일 글, links 칸)."""
    found = inline_links(value)
    value = _MD_LINK.sub(lambda m: (inline(m.group(1).strip()) or m.group(2)) if m.group(2).startswith("moonlet://") else m.group(0), value)
    for link in found:
        if link["text"] == link["url"] and (name := app_links.label(link["url"])):
            value = re.sub(re.escape(link["url"]) + r"(?![\w/?=&])", lambda _: name, value, count=1)
            link["text"] = name
    return value, found


# 글자 꾸밈(렌더러 11 text runs). 코드가 먼저다 — 코드 안의 `**`·`_`를 꾸밈으로 읽지 않게.
_INLINE = re.compile(
    r"`(?P<code>[^`\n]+)`"
    r"|!?\[(?P<label>[^\]]*)\]\((?P<href>(?:https?|moonlet)://[^)\s]+)\)"
    r"|(\*\*|__)(?P<bold>.+?)\4"
    r"|(?<![\w*])\*(?!\s)(?P<em>.+?)(?<!\s)\*(?![\w*])"
    r"|(?<![\w_])_(?!\s)(?P<em2>.+?)(?<!\s)_(?![\w_])"
    r"|(?P<url>" + _BARE_URL.pattern + ")"
)


def runs(value: str, style: dict | None = None) -> list[dict]:
    """한 블록 글 → 꾸밈 조각 [{"text", "bold"?, "italic"?, "code"?, "url"?}](렌더러 11). 이어 붙이면 화면에 남는 글.
    굵게 안의 기울임·코드처럼 겹친 꾸밈은 바깥 꾸밈을 이어받는다. 맨 주소 끝 문장부호는 주소에서 뺀다."""
    style = style or {}
    out: list[dict] = []

    def add(part: dict):
        if not part["text"]:
            return
        if out and {**out[-1], "text": ""} == {**part, "text": ""}:
            out[-1]["text"] += part["text"]
        else:
            out.append(part)

    at = 0
    for m in _INLINE.finditer(value):
        add({"text": value[at:m.start()], **style})
        at = m.end()
        if m.group("code") is not None:
            inner = [{"text": m.group("code"), **style, "code": True}]
        elif m.group("href"):
            inner = runs(m.group("label").strip() or m.group("href"), {**style, "url": m.group("href")})
        elif m.group("bold") is not None:
            inner = runs(m.group("bold"), {**style, "bold": True})
        elif (em := m.group("em") or m.group("em2")) is not None:
            inner = runs(em, {**style, "italic": True})
        else:
            url = m.group("url").rstrip(".,;:!?")
            while url.endswith(")") and url.count(")") > url.count("("):
                url = url[:-1]
            # 맨 앱 안 주소는 이름으로 보인다(`그리핀 대화 #12`, LEADER-661). 그 밖의 주소는 그대로.
            inner = [{"text": app_links.label(url) or url, **style, "url": url}]
            at = m.start() + len(url)
        for part in inner:
            add(part)
    add({"text": value[at:], **style})
    return out


def rich_text(source: str, **props: Any) -> Node:
    """꾸밈 조각을 실은 text 노드(렌더러 11). text 칸은 조각을 이어 붙인 글 — 꾸밈이 없으면 runs를 싣지 않는다."""
    parts = runs(source)
    return text("".join(p["text"] for p in parts), runs=parts if any(len(p) > 1 for p in parts) else None, **props)


# 렌더러 11 블록 위 간격(rich): 문단 사이는 md, 제목 위는 넓게(xl), 제목 바로 아래는 좁게(sm), 목록 항목 사이는 md
# (xs는 여러 줄 항목끼리 붙어 보였다 — DV-430. Claude 앱은 항목 사이를 반 줄쯤 띄운다 — DV-455). 블록마다 위 간격을 padding으로 주고 바깥 세로 배치는 spacing="none"
# — 한 가지 spacing으로는 이 차이를 못 낸다.
_GAP_AFTER_HEADING = "sm"
_GAP_HEADING = "xl"
_GAP_LIST = "md"
_GAP = "md"


_SHELL = frozenset({"bash", "sh", "zsh", "shell", "console", "shell-session"})
_TREE = re.compile(r"[├└│┌┐┘┬┴┼]")  # 트리·상자 그림 — 설명용이라 붙여 넣을 일이 없다


def code_copy_text(lang: str, code: list[str]) -> str | None:
    """코드 블록 복사 버튼에 실을 글(LEADER-561). 복사할 만하지 않으면(빈 블록·트리 그림) None.
    셸 블록에 `$ ` 프롬프트 줄이 있으면 그 줄들만 프롬프트를 떼고 싣는다 — 나머지는 명령의 출력이다."""
    body = "\n".join(code).strip("\n")
    if not body.strip() or _TREE.search(body):
        return None
    if lang.lower() in _SHELL and (cmds := [ln.lstrip()[2:] for ln in code if ln.lstrip().startswith("$ ")]):
        return "\n".join(cmds)
    return body


def blocks(value: str, link_spans: bool = False, rich: bool = False, live: bool = False) -> list[Node]:
    """마크다운 → 노드 목록. 읽기는 doc()와 같은 해석기(_parse) — 여기서는 그 블록을 SDUI 노드로 바꾸기만 한다(UX-286).
    link_spans(렌더러 10 앱만): 링크를 블록 아래 버튼 대신 글 안에서 색으로 칠하고 누르게 한다.
    rich(렌더러 11 앱만, DV-411): 글자 꾸밈(굵게·기울임·인라인 코드·링크)을 runs로 싣고, 블록 위 간격을 padding에 넣는다
    — 돌려받은 노드는 spacing="none" 세로 배치에 쌓는다. 글은 body_large(답을 읽는 화면이라 한 단계 크게).
    고정폭 글꼴(코드 블록 font="mono")은 모르는 앱이 무시하므로 늘 싣는다.
    UI 블록(```moonlet-ui)은 검사를 거친 노드를 세로 묶음에 싸고 CHAT_UI_ALT에 대체 글을 실는다 — 렌더러 35 미만 앱에는
    compat.downgrade가 대체 글로 바꾼다."""
    out: list[Node] = []
    body_style = "body_large" if rich else "body_medium"
    g = "none"  # rich: 지금 블록 위 간격(_parse가 정함)

    def gap(kind: str) -> str:
        return g

    def para_text(source: str, **props: Any) -> Node:
        return rich_text(source, **props) if rich else text(inline(source), **props)

    def emit(node: Node, source: str = "", indent: float = 0, target: Node | None = None, kind: str = "block"):
        if rich:
            if node.get("bg") or node.get("border") or node.get("type") == "divider":
                node = column(node, width="fill", padding=[gap(kind), "none", "none", "none"])  # 면 있는 블록은 바깥에서 띄운다
            else:
                pad = node.get("padding") or ["none", "none", "none", "none"]
                node["padding"] = [gap(kind), *pad[1:]]
            out.append(node)
            return  # 링크는 runs의 url로 글 안에서 누른다
        out.append(node)
        target = target if target is not None else node if node.get("type") == "text" else None
        if link_spans and target is not None:
            if found := inline_links(source):
                target["links"] = found
        elif buttons := link_buttons(source, indent):
            out.append(buttons)

    parsed = _parse(value, live)
    for i, b in enumerate(parsed):
        g = b["gap"]
        t = b["t"]
        if t == "p":
            emit(para_text(b["src"], style=body_style), b["src"])
        elif t == "li":
            body = para_text(b["src"], style=body_style, weight=1)
            # rich(DV-430): 표시는 본문과 같은 글자 크기·위 맞춤이라 첫 줄 기준선에 맞는다. 점은 굵게(작아 보이지 않게),
            # 색은 본문보다 옅은 on_surface_variant(Discord처럼 — 파란 점이 글보다 눈에 띄던 것을 줄임).
            marker = (text(b["marker"], style=body_style, color="on_surface_variant", font_weight="bold",
                           width=20 if b["marker"] == "•" else 24) if rich else
                      text(b["marker"], style=body_style, color="primary", width=18 if b["marker"] == "•" else 24))
            emit(row(
                marker,
                body,
                spacing="xs", width="fill", padding=_indent(16 * b["level"]),
            ), b["src"], 16 * b["level"] + 16, body, kind="item")
        elif t == "sub":
            # 하위 항목보다 덜 들여쓴 줄 = 바깥 항목에 딸린 문장. 그 항목 글자 줄에 맞춰 따로 그린다.
            emit(para_text(b["src"], style=body_style, padding=_indent(b["indent"])), b["src"], b["indent"], kind="item")
        elif t == "code":
            if rich:  # 인라인 코드(본문의 0.85배 ≈ 14)와 같은 크기, 얇은 테두리(Discord처럼 — DV-430)
                body = text(b["text"], style="body_medium", font="mono")
                if (copied := b["copy"]) is not None:  # 오른쪽 위 복사(LEADER-561)
                    body = row(column(body, weight=1),
                               icon("content_copy", size="m", color="text_muted", description="코드 복사",
                                    click=copy(copied, "코드를 복사했어요")),
                               spacing="sm", align="top", width="fill")
                emit(column(body, bg="surface_container_highest", radius="sm", border="line", padding="md", width="fill"))
            else:
                out.append(column(text(b["text"], style="body_small", font="mono"), bg="surface_container_highest",
                                  radius="sm", padding="sm", width="fill"))
        elif t == "table":
            header, rows = b["head_src"], b["rows_src"]
            if rich:  # Claude 앱처럼(DV-455): 머리 칸은 바탕 없이 굵게, 칸 글은 본문 한 단계 아래(14), 줄마다 선, 넉넉한 칸 여백
                cells = [row(*[para_text(c, style="body_medium", font_weight="bold", weight=1) for c in header],
                             spacing="md", width="fill", padding=["md", "md"])]
                for r in rows:
                    cells.append(divider(color="line"))
                    cells.append(row(*[para_text(c, style="body_medium", weight=1) for c in r],
                                     spacing="md", width="fill", padding=["md", "md"]))
                emit(column(*cells, spacing="none", radius="sm", border="line", width="fill"),
                     "\n".join(" ".join(r) for r in [header, *rows]))
                continue
            table = [row(*[para_text(c, style="label_medium", font_weight="semibold", weight=1) for c in header],
                         spacing="sm", width="fill", padding=["sm", "sm"], bg="surface_container_high")]
            for r in rows:
                table.append(row(*[para_text(c, style="body_small", weight=1) for c in r],
                                 spacing="sm", width="fill", padding=["sm", "sm"]))
            emit(column(*table, spacing="none", radius="sm", border="line", width="fill"),
                 "\n".join(" ".join(r) for r in [header, *b["raw_rows"]]))
        elif t == "rule":
            if rich:
                emit(divider())
            else:
                out.append(divider())
        elif t == "h":
            if rich:  # 제목은 본문보다 크고 굵게: # headline_small(24), ## title_large(22), ### 아래 title_medium
                # (그리핀 대화 앱은 본문 17·title_medium 19로 그린다 — ReadingText). 굵기는 Claude 앱처럼 모두 bold(DV-455).
                emit(para_text(b["src"], style=("headline_small", "title_large", "title_medium")[b["level"] - 1],
                               font_weight="bold"), kind="heading")
            else:
                emit(text(inline(b["src"]), style="title_medium" if b["lv"] <= 2 else "title_small", font_weight="semibold",
                          padding=["xs", "none", "none", "none"]), b["src"])
        elif t == "quote":
            body = para_text(b["src"], style=body_style, color="on_surface_variant")
            emit(column(body, bg="surface_container_high", radius="sm", padding=["sm", "md"], width="fill"), b["src"], target=body)
        elif t == "ui":
            parts = b["runs"]
            alt = text("".join(p["text"] for p in parts), style=body_style, runs=parts if any(len(p) > 1 for p in parts) else None)
            node = column(b["node"], width="fill", **{CHAT_UI_ALT: alt})
            if rich:
                node["padding"] = [g, "none", "none", "none"]
            else:  # 바깥 spacing="xs"(4)에 더해 위아래 12 — 차트 제목이 위 차트에 붙어 보이지 않게(UX-326)
                prev, nxt = parsed[i - 1] if i else None, parsed[i + 1] if i + 1 < len(parsed) else None
                top = "none" if prev is None or prev["t"] == "ui" else "xs" if g == _GAP_AFTER_HEADING else "sm"
                bottom = "none" if nxt is None or nxt["gap"] == "xs" else "sm"  # xs = 넘침 안내와 한 덩어리인 원문
                node["padding"] = [top, "none", bottom, "none"]
            out.append(node)
        elif t == "ui_wait":
            emit(text("그리는 중…", style=body_style, color="text_muted"))
    return out


_PRIVATE = ("src", "lv", "head_src", "rows_src", "raw_rows")  # _parse가 blocks()에 넘기는 원문 칸 — 앱에는 보내지 않는다


def doc(value: str, live: bool = False) -> list[dict]:
    """마크다운 → 블록 데이터(네이티브 대화 — 그리핀·tf 모듈 대화·노바, LEADER-704). 노드가 아니라 문서 구조라 앱이 제 컴포넌트로 그린다.
    읽는 규칙·블록 위 간격은 blocks()와 같은 해석기(_parse) — 블록마다 gap(간격 토큰)을 실어 앱이 따로 셈하지 않게 한다.
      p {runs} · h {level 1~3, runs} · li {marker, level, runs} · sub {indent dp, runs}(항목에 딸린 덜 들여쓴 문장) ·
      code {text, copy(복사할 글 또는 None)} · quote {runs} · table {head:[runs], rows:[[runs]]} · rule ·
      ui {node(검사를 거친 SDUI 노드), runs(옛 앱·찾기·복사용 대체 글)} · ui_wait {runs}(스트리밍 중 아직 안 닫힌 UI 블록, UX-286).
    모르는 블록은 앱이 runs로 그린다(옛 앱). live: 지금 흘러오는 답(안 닫힌 ```moonlet-ui는 ui_wait)."""
    return [{k: v for k, v in b.items() if k not in _PRIVATE} for b in _parse(value, live)]


def _fence(lines: list[str], i: int) -> tuple[str, list[str], bool, int] | None:
    """i번째 줄이 ``` 울타리면 (언어, 안쪽 줄들, 닫혔나, 다음 줄 번호). 아니면 None — _parse와 ui_sources가 함께 쓴다."""
    stripped = lines[i].strip()
    if not stripped.startswith("```"):
        return None
    code = []
    i += 1
    while i < len(lines) and not lines[i].strip().startswith("```"):
        code.append(lines[i])
        i += 1
    return stripped[3:].strip(), code, i < len(lines), i + 1


def ui_sources(value: str) -> list[str]:
    """답 마크다운 → ```moonlet-ui 블록 원문(JSON 글)을 순서대로. 그릴 때(_parse)와 같은 울타리 읽기 — check_ui 답 전체 검사(DV-1662).
    _parse에서 여러 줄을 한꺼번에 먹는 것은 울타리·표(|)·인용(>) 뿐이고, 표·인용 줄은 ```로 시작하지 않아 줄마다 울타리만 보면 같다."""
    lines = value.replace("\r\n", "\n").split("\n")
    out, i = [], 0
    while i < len(lines):
        if fence := _fence(lines, i):
            lang, code, _, i = fence
            if lang == chat_ui.FENCE:
                out.append("\n".join(code))
        else:
            i += 1
    return out


def _parse(value: str, live: bool = False) -> list[dict]:
    """doc()·blocks()가 함께 쓰는 해석기. 블록마다 원문 칸(_PRIVATE)을 함께 싣는다 — blocks()의 옛 모양(기호만 걷어 낸 글·링크 버튼)용."""
    lines = value.replace("\r\n", "\n").split("\n")
    ui_count = 0
    out: list[dict] = []
    para: list[str] = []
    prev: str | None = None

    def emit(block: dict, kind: str = "block"):
        nonlocal prev
        if prev is None:
            g = "none"
        elif prev == "heading":
            g = _GAP_AFTER_HEADING
        elif kind == "heading":
            g = _GAP_HEADING
        elif kind == "item" and prev == "item":
            g = _GAP_LIST
        else:
            g = _GAP
        prev = kind
        out.append({**block, "gap": g})

    item: dict | None = None

    def flush_para():
        nonlocal para
        if para:
            src = "\n".join(para)
            emit({"t": "p", "runs": runs(src), "src": src})
            para = []

    def flush_item():
        nonlocal item
        if item:
            src = "\n".join(item["lines"])
            emit({"t": "li", "marker": item["marker"], "level": item["level"], "runs": runs(src), "src": src}, "item")
            item = None

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if fence := _fence(lines, i):
            flush_para(); flush_item()
            lang, code, closed, i = fence
            if lang == chat_ui.FENCE:
                ui_count += 1
                over = ui_count > chat_ui.MAX_BLOCKS
                if live and not closed and not over:  # 아직 흘러오는 블록 — 닫히면 실제 UI로 바뀐다
                    emit({"t": "ui_wait", "runs": [{"text": "그리는 중…"}]})
                    continue
                if not over:
                    source = "\n".join(code)
                    res = chat_ui.check(source)
                    if res.node is not None:
                        chat_ui.record(source, res)
                        emit({"t": "ui", "node": res.node, "runs": res.runs})
                        continue
                    # 깨진 블록은 원래 코드 블록(원문) 그대로 — check_ui가 미리 잡는다
                elif ui_count == chat_ui.MAX_BLOCKS + 1:
                    # 처음 넘친 블록 바로 위에 한 번 이유(DV-1662). 흘러오는 중에도 ui_wait 없이 처음부터 원문으로(그리는 중이라 했다가 바뀌지 않게)
                    note = chat_ui.OVERFLOW_NOTE
                    emit({"t": "ui", "node": text(note, style="label_medium", color="text_muted"), "runs": [{"text": note}]})
                    emit({"t": "code", "text": "\n".join(code), "copy": code_copy_text(lang, code)})
                    out[-1]["gap"] = "xs"  # 안내와 한 덩어리로 읽히게
                    continue
            emit({"t": "code", "text": "\n".join(code), "copy": code_copy_text(lang, code)})
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            flush_para(); flush_item()
            header = _cells(line)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            padded = [(r + [""] * len(header))[:len(header)] for r in rows]
            emit({"t": "table", "head": [runs(c) for c in header], "rows": [[runs(c) for c in r] for r in padded],
                  "head_src": header, "rows_src": padded, "raw_rows": rows})
            continue
        if not stripped:
            flush_para(); flush_item()
        elif _RULE.match(line):
            flush_para(); flush_item()
            emit({"t": "rule"})
        elif m := _HEADING.match(stripped):
            flush_para(); flush_item()
            emit({"t": "h", "level": min(len(m.group(1)), 3), "runs": runs(m.group(2)), "src": m.group(2), "lv": len(m.group(1))},
                 "heading")
        elif m := _BULLET.match(line):
            flush_para(); flush_item()
            lead = len(m.group(1).expandtabs(4))
            item = {"level": lead // 2, "marker": "•", "lines": [m.group(2)], "body": lead + 2}
        elif m := _ORDERED.match(line):
            flush_para(); flush_item()
            lead = len(m.group(1).expandtabs(4))
            item = {"level": lead // 2, "marker": f"{m.group(2)}.", "lines": [m.group(3)], "body": lead + len(m.group(2)) + 2}
        elif stripped.startswith(">"):
            flush_para(); flush_item()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].lstrip())
                i += 1
            emit({"t": "quote", "runs": runs("\n".join(quote)), "src": "\n".join(quote)})
            continue
        elif item is not None and line[:1] in (" ", "\t"):
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            if indent >= item["body"]:
                item["lines"].append(stripped)  # 목록 항목의 이어지는 줄
            else:
                flush_item()
                emit({"t": "sub", "indent": 16 * max(indent // 2 - 1, 0) + 28, "runs": runs(stripped), "src": stripped}, "item")
        else:
            flush_item()
            para.append(stripped)
        i += 1
    flush_para(); flush_item()
    return out
