"""마크다운 → SDUI 노드. 앱에 마크다운 렌더러가 없어서 서버에서 블록 단위로 풀어 그린다.

다루는 것: 제목(#), 문단, 글머리·번호 목록(들여쓰기 단계·이어지는 줄), 인용(>), 코드 블록(```), 표(|…|), 구분선(---).
글자 안 꾸밈(**굵게**, `코드`, [링크](url))은 text 노드가 한 가지 스타일만 지원하므로 기호만 걷어 낸다.
글 안의 링크는 일부만 누르게 할 수 없어서, 그 블록 바로 아래에 링크 버튼을 붙인다.
"""

import re

from urllib.parse import urlparse

from .nodes import SPACE, Node, button, column, divider, open_url, row, text

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
_BARE_URL = re.compile(r"https?://[^\s<>\"'`\]]+")
_GITHUB = re.compile(r"^https?://github\.com/[^/]+/([^/]+)/(pull|issues)/(\d+)")
MAX_LINKS = 4


def _link_label(url: str) -> str:
    if m := _GITHUB.match(url):
        return f"{m.group(1)} {'PR' if m.group(2) == 'pull' else 'issue'} #{m.group(3)}"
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


def link_buttons(value: str, indent: float = 0) -> Node | None:
    found = links(value)
    if not found:
        return None
    return row(*[button(label, open_url(url), variant="text", icon="open_in_new") for label, url in found],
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
    return [inline(c.strip()) for c in line.strip().strip("|").split("|")]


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


def blocks(value: str, link_spans: bool = False) -> list[Node]:
    """마크다운 → 노드 목록. link_spans(렌더러 10 앱만): 링크를 블록 아래 버튼 대신 글 안에서 색으로 칠하고 누르게 한다.
    고정폭 글꼴(코드 블록 font="mono")은 모르는 앱이 무시하므로 늘 싣는다."""
    lines = value.replace("\r\n", "\n").split("\n")
    out: list[Node] = []
    para: list[str] = []

    def emit(node: Node, source: str = "", indent: float = 0, target: Node | None = None):
        out.append(node)
        target = target if target is not None else node if node.get("type") == "text" else None
        if link_spans and target is not None:
            if found := inline_links(source):
                target["links"] = found
        elif buttons := link_buttons(source, indent):
            out.append(buttons)

    item: dict | None = None  # 열려 있는 목록 항목 {"level","marker","lines"}

    def flush_para():
        nonlocal para
        if para:
            emit(text(inline("\n".join(para)), style="body_medium"), "\n".join(para))
            para = []

    def flush_item():
        nonlocal item
        if item:
            body = text(inline("\n".join(item["lines"])), style="body_medium", weight=1)
            emit(row(
                text(item["marker"], style="body_medium", color="primary", width=18 if item["marker"] == "•" else 24),
                body,
                spacing="xs", width="fill", padding=_indent(16 * item["level"]),
            ), "\n".join(item["lines"]), 16 * item["level"] + 16, body)
            item = None

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_para(); flush_item()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append(column(text("\n".join(code), style="body_small", font="mono"), bg="surface_container_highest", radius="sm", padding="sm", width="fill"))
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            flush_para(); flush_item()
            header = _cells(line)
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            table = [row(*[text(c, style="label_medium", font_weight="semibold", weight=1) for c in header],
                         spacing="sm", width="fill", padding=["sm", "sm"], bg="surface_container_high")]
            for r in rows:
                table.append(row(*[text(c, style="body_small", weight=1) for c in (r + [""] * len(header))[:len(header)]],
                                 spacing="sm", width="fill", padding=["sm", "sm"]))
            emit(column(*table, spacing="none", radius="sm", border="line", width="fill"),
                 "\n".join(" ".join(r) for r in [header, *rows]))
            continue

        if not stripped:
            flush_para(); flush_item()
        elif _RULE.match(line):
            flush_para(); flush_item()
            out.append(divider())
        elif m := _HEADING.match(stripped):
            flush_para(); flush_item()
            level = len(m.group(1))
            emit(text(inline(m.group(2)), style="title_medium" if level <= 2 else "title_small", font_weight="semibold",
                      padding=["xs", "none", "none", "none"]), m.group(2))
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
            body = text(inline("\n".join(quote)), style="body_medium", color="on_surface_variant")
            emit(column(body, bg="surface_container_high", radius="sm", padding=["sm", "md"], width="fill"), "\n".join(quote), target=body)
            continue
        elif item is not None and line[:1] in (" ", "\t"):
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            if indent >= item["body"]:
                item["lines"].append(stripped)  # 목록 항목의 이어지는 줄
            else:
                # 하위 항목보다 덜 들여쓴 줄 = 바깥 항목에 딸린 문장. 그 항목 글자 줄에 맞춰 따로 그린다.
                flush_item()
                pad = 16 * max(indent // 2 - 1, 0) + 28
                emit(text(inline(stripped), style="body_medium", padding=_indent(pad)), stripped, pad)
        else:
            flush_item()
            para.append(stripped)
        i += 1
    flush_para(); flush_item()
    return out
