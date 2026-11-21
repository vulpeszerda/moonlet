"""`claude -p --output-format stream-json --verbose --include-partial-messages` 한 줄 → Moonlet 이벤트(설계 5.3).

모르는 줄·모르는 필드는 버린다. `parent_tool_use_id`가 있는 메시지(서브에이전트 안쪽)는 본문에서 빼고 "하위 작업"으로만 센다.
돌려주는 것: `(kind, data)` 목록. kind 중 `delta`(글자 조각)·`subagent`는 저장하지 않고 고정 프레임만 바꾼다.
`context`(호출 한 번의 컨텍스트 토큰)·`compacted`(압축됨)도 저장하지 않고, 턴 끝 줄의 `context_tokens`로만 남긴다.
`task`(하위 작업·워크플로의 시작·끝)도 저장하지 않는다 — 엔진이 답 뒤 남은 작업을 종류별로 기다리는 데만 쓴다(AR-35).
`control`(엔진이 보낸 제어 요청의 응답 — 작업 하나 멈추기 `stop_task`)도 저장하지 않는다.
`echo`(엔진이 stdin에 쓴 메시지의 되울림)도 저장하지 않는다 — 어느 result가 어느 메시지 몫인지 세는 데만 쓴다.
`suggestion`(입력어 추천)도 저장하지 않는다 — 엔진이 세션의 마지막 추천으로 메모리에만 둔다.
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
    if t == "system" and msg.get("subtype") == "compact_boundary":
        return [("compacted", {})]
    if t == "system" and str(msg.get("subtype") or "").startswith("task_") and msg.get("task_id"):
        # task_type: local_bash(백그라운드 Bash·Monitor) · local_agent·remote_agent(서브에이전트) · local_workflow(워크플로)
        return [("task", {"id": str(msg["task_id"]), "done": task_done(msg), "type": msg.get("task_type"),
                          "tool_use_id": msg.get("tool_use_id"), "description": msg.get("description")})]
    if t == "prompt_suggestion":  # `--prompt-suggestions`: 턴 끝 뒤 다음에 칠 법한 말 한 줄(LEADER-973) — 저장하지 않는다
        text = msg.get("suggestion")
        return [("suggestion", {"text": text.strip()})] if not sub and isinstance(text, str) and text.strip() else []
    if t == "control_response":
        r = msg.get("response") or {}
        return [("control", {"request_id": r.get("request_id"), "ok": r.get("subtype") != "error", "error": r.get("error")})]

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
                # uuid·session: 이 답 줄의 대화 기록 번호와 그 대화 — [다시 받기]가 그 답 뒤에서 갈라 낸다(`--resume-session-at`, LEADER-641)
                mark = {"uuid": msg["uuid"], "session": msg.get("session_id")} if msg.get("uuid") else {}
                out.append(("text", {"text": c["text"], **mark}))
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
        used = context_tokens((msg.get("message") or {}).get("usage"))
        if used:
            out.append(("context", {"tokens": used}))
        return out

    if t == "user":
        if sub:
            return []
        if msg.get("isReplay") is True:  # 엔진이 stdin에 쓴 메시지를 claude가 집어 듦(`--replay-user-messages`, AR-35 4.4)
            return [("echo", {})]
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
            "context_window": context_window(msg.get("modelUsage")),
            "result": _short(msg.get("result") or "", 2000),
        })]
    return []


TASK_END = frozenset({"completed", "failed", "cancelled", "canceled", "error", "timed_out", "killed", "stopped"})


def task_done(msg: dict) -> bool:
    """하위 작업·워크플로 한 줄(`task_*`)이 그 작업의 끝인가(Ikran `_parse_task`와 같음).
    `task_notification`은 끝, `task_updated`는 끝 상태일 때만, `task_started`·`task_progress`는 아직."""
    sub = msg.get("subtype")
    if sub == "task_notification":
        return True
    return sub == "task_updated" and (msg.get("patch") or {}).get("status") in TASK_END


def context_tokens(usage: Any) -> int:
    """API 호출 한 번의 usage → 그때 컨텍스트에 올라 있던 토큰 수(input + cache_read + cache_creation).
    output은 그 호출이 새로 만든 것이라 뺀다. result의 usage는 턴 안 모든 호출의 합이라 쓰지 않는다(Ikran issue #76)."""
    if not isinstance(usage, dict):
        return 0
    return sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def context_window(model_usage: Any) -> int | None:
    """result의 `modelUsage: {"<모델>": {"contextWindow": 200000, …}}` → 창 크기. Claude Code가 준 값만 쓰고 짐작하지 않는다.
    모델이 여럿이면(하위 작업이 다른 모델) 가장 큰 것(Ikran과 같음)."""
    if not isinstance(model_usage, dict):
        return None
    sizes = [int(v["contextWindow"]) for v in model_usage.values()
             if isinstance(v, dict) and isinstance(v.get("contextWindow"), (int, float)) and v["contextWindow"] > 0]
    return max(sizes) if sizes else None
