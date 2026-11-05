"""승인 MCP 서버(설계 7.3) — `--permission-prompt-tool mcp__moonlet__approve`가 부르는 작은 stdio JSON-RPC 서버.

Claude Code가 스스로 사람에게 물어야 한다고 본 도구(`.claude/**` 쓰기 등)가 여기로 온다.
**P0·P1에서는 묻지 않고 바로 거부한다**("Moonlet 앱 승인은 아직 준비 중"). P2에서 엔진 `/v1/hook/permission`에 묻게 바꾼다.
답의 꼴은 Ikran `mcp/permission_server.py`와 같다: 단일 text 블록 안의 `{"behavior":"allow","updatedInput":…}` 또는
`{"behavior":"deny","message":…}`. 표준 라이브러리만 쓴다.
"""

import json
import sys

SERVER_NAME = "moonlet"
TOOL_NAME = "approve"
NOT_READY = "Moonlet 앱 승인은 아직 준비 중이라 이 도구는 거부했다. 다른 방법으로 하거나 사람에게 직접 하라고 알려라."

_TOOL = {
    "name": TOOL_NAME,
    "description": "Moonlet 앱에서 집주인에게 도구 사용 승인을 묻는다.",
    "inputSchema": {
        "type": "object",
        "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"}},
        "required": ["tool_name", "input"],
    },
}


def decide(tool_name: str, tool_input: dict) -> dict:
    return {"behavior": "deny", "message": NOT_READY}


def handle(req: dict) -> dict | None:
    """요청 하나에 답 하나. 알림(id 없음)은 답하지 않는다."""
    if "id" not in req:
        return None
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": SERVER_NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [_TOOL]}
    elif method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") != TOOL_NAME:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
        args = params.get("arguments") or {}
        decision = decide(str(args.get("tool_name") or ""), args.get("input") or {})
        result = {"content": [{"type": "text", "text": json.dumps(decision, ensure_ascii=False)}]}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        resp = handle(req) if isinstance(req, dict) else None
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
