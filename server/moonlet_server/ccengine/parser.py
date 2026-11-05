"""`claude -p --output-format stream-json --verbose --include-partial-messages` 한 줄 → Moonlet 이벤트(설계 5.3).

모르는 줄·모르는 필드는 버린다. `parent_tool_use_id`가 있는 메시지(서브에이전트 안쪽)는 본문에서 빼고 "하위 작업"으로만 센다.
돌려주는 것: `(kind, data)` 목록. kind 중 `delta`(글자 조각)·`subagent`는 저장하지 않고 고정 프레임만 바꾼다.
"""

import json
from typing import Any

SUMMARY_TOOL = 120
SUMMARY_RESULT = 300
FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")  # 파일을 만들거나 고치는 도구 — 화면이 [받기]를 붙인다(P3)


def _short(s: Any, n: int) -> str:
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def tool_summary(name: str, inp: dict) -> str:
    """도구 입력에서 사람이 알아볼 한 줄(경로·명령) 앞 120자."""
    if not isinstance(inp, dict):
        return ""
    for key in ("command", "file_path", "notebook_path", "path", "pattern", "url", "query", "description", "prompt"):
        v = inp.get(key)
        if isinstance(v, str) and v:
            return _short(v, SUMMARY_TOOL)
    return ""


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


def parse_line(raw: str) -> list[tuple[str, dict]]:
    try:
        msg = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(msg, dict):
        return []
    t = msg.get("type")
    sub = bool(msg.get("parent_tool_use_id"))

    if t == "system" and msg.get("subtype") == "init":
        return [("turn_start", {"model": msg.get("model"), "claude_session_id": msg.get("session_id")})]

    if t == "stream_event":
        if sub:
            return []
        ev = msg.get("event") or {}
        delta = ev.get("delta") or {}
        if ev.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
            return [("delta", {"text": delta["text"]})]
        return []

    if t == "assistant":
        content = (msg.get("message") or {}).get("content") or []
        if sub:
            return [("subagent", {})] if any(isinstance(c, dict) and c.get("type") == "tool_use" for c in content) else []
        out: list[tuple[str, dict]] = []
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "text" and c.get("text"):
                out.append(("text", {"text": c["text"]}))
            elif c.get("type") == "tool_use":
                name = str(c.get("name") or "")
                inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                if name == "TodoWrite":
                    items = [
                        {"text": str(i.get("content") or i.get("activeForm") or ""), "status": str(i.get("status") or "pending")}
                        for i in inp.get("todos") or [] if isinstance(i, dict)
                    ]
                    out.append(("todos", {"items": items}))
                else:
                    data = {"id": c.get("id"), "name": name, "summary": tool_summary(name, inp)}
                    path = inp.get("file_path") or inp.get("notebook_path")
                    if name in FILE_TOOLS and isinstance(path, str) and path:
                        data["path"] = path
                    out.append(("tool", data))
        return out

    if t == "user":
        if sub:
            return []
        content = (msg.get("message") or {}).get("content")
        if not isinstance(content, list):
            return []
        return [
            ("tool_result", {"id": c.get("tool_use_id"), "ok": not c.get("is_error"),
                             "summary": _short(_result_text(c.get("content")), SUMMARY_RESULT)})
            for c in content if isinstance(c, dict) and c.get("type") == "tool_result"
        ]

    if t == "result":
        return [("turn_end", {
            "status": "error" if msg.get("is_error") or msg.get("subtype") not in (None, "success") else "ok",
            "cost_usd": msg.get("total_cost_usd"),
            "duration_ms": msg.get("duration_ms"),
            "num_turns": msg.get("num_turns"),
            "result": _short(msg.get("result") or "", 2000),
        })]
    return []
