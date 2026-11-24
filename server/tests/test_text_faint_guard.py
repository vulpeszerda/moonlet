"""글자에 흐린 장식색 text_faint를 쓰지 않는다(docs/design-system.md, moonlet #872).

text_faint는 흰 바탕 대비 3.0:1이라 본문 기준 4.5:1에 못 미친다. 글자(text 노드)는 text_muted 이상을 쓴다.
아이콘·선 같은 그림 요소의 text_faint는 이 시험이 보지 않는다.
"""
import ast
from pathlib import Path

SCREENS = Path(__file__).resolve().parents[1] / "moonlet_server" / "ui" / "screens"


def _faint_text_calls(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name != "text":
            continue
        for kw in node.keywords:
            if kw.arg == "color" and isinstance(kw.value, ast.Constant) and kw.value.value == "text_faint":
                found.append(f"{path.name}:{node.lineno}")
    return found


def test_no_text_node_uses_text_faint():
    files = sorted(SCREENS.glob("*.py"))
    assert files, SCREENS
    found = [hit for f in files for hit in _faint_text_calls(f)]
    assert found == []


def test_fixed_spots_use_text_muted():
    from moonlet_server.ui.screens.cc import time_divider

    node = time_divider(0.0, now=0.0)
    labels = [c for c in node["children"] if c.get("type") == "text"]
    assert labels and all(c.get("color") == "text_muted" for c in labels)
