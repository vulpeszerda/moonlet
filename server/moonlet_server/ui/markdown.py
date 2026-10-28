"""마크다운 → SDUI 노드. 앱에 마크다운 렌더러가 없어서 서버에서 블록 단위로 풀어 그린다.

다루는 것: 제목(#), 문단, 글머리·번호 목록(들여쓰기 단계·이어지는 줄), 인용(>), 코드 블록(```), 표(|…|), 구분선(---).
글자 안 꾸밈(**굵게**, `코드`, [링크](url))은 text 노드가 한 가지 스타일만 지원하므로 기호만 걷어 낸다.
"""

import re

from .nodes import Node, column, divider, row, text

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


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


def blocks(value: str) -> list[Node]:
    lines = value.replace("\r\n", "\n").split("\n")
    out: list[Node] = []
    para: list[str] = []
    item: dict | None = None  # 열려 있는 목록 항목 {"level","marker","lines"}

    def flush_para():
        nonlocal para
        if para:
            out.append(text(inline("\n".join(para)), style="body_medium"))
            para = []

    def flush_item():
        nonlocal item
        if item:
            out.append(row(
                text(item["marker"], style="body_medium", color="primary", width=18 if item["marker"] == "•" else 24),
                text(inline("\n".join(item["lines"])), style="body_medium", weight=1),
                spacing=4, width="fill", padding=[0, 0, 0, 16 * item["level"]],
            ))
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
            out.append(column(text("\n".join(code), style="body_small"), bg="surface_container_highest", radius=8, padding=10, width="fill"))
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
                         spacing=8, width="fill", padding=[8, 10], bg="surface_container_high")]
            for r in rows:
                table.append(row(*[text(c, style="body_small", weight=1) for c in (r + [""] * len(header))[:len(header)]],
                                 spacing=8, width="fill", padding=[8, 10]))
            out.append(column(*table, spacing=0, radius=8, border="outline_variant", width="fill"))
            continue

        if not stripped:
            flush_para(); flush_item()
        elif _RULE.match(line):
            flush_para(); flush_item()
            out.append(divider())
        elif m := _HEADING.match(stripped):
            flush_para(); flush_item()
            level = len(m.group(1))
            out.append(text(inline(m.group(2)), style="title_medium" if level <= 2 else "title_small", font_weight="semibold",
                            padding=[6, 0, 0, 0]))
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
            out.append(column(text(inline("\n".join(quote)), style="body_medium", color="on_surface_variant"),
                              bg="surface_container_high", radius=8, padding=[8, 12], width="fill"))
            continue
        elif item is not None and line[:1] in (" ", "\t"):
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            if indent >= item["body"]:
                item["lines"].append(stripped)  # 목록 항목의 이어지는 줄
            else:
                # 하위 항목보다 덜 들여쓴 줄 = 바깥 항목에 딸린 문장. 그 항목 글자 줄에 맞춰 따로 그린다.
                flush_item()
                out.append(text(inline(stripped), style="body_medium", padding=[0, 0, 0, 16 * max(indent // 2 - 1, 0) + 28]))
        else:
            flush_item()
            para.append(stripped)
        i += 1
    flush_para(); flush_item()
    return out
