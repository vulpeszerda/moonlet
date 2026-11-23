"""답 꾸미기 검사 MCP 서버 `moonlet_ui`(집주인 지시 LEADER-1014, 설계 UX-286) — 도구 `check_ui` 하나.

에이전트가 답에 ```moonlet-ui 블록을 넣기 전에 그 JSON을 미리 검사한다. 앱에 그릴 때(`markdown.doc()`)와 **같은 함수**
`ui.chat_ui.check`를 부르므로, 여기서 통과하면 그대로 그려지고 오류는 `경로: 무엇이 틀림 — 고칠 값` 꼴로 돌려준다.
- 읽기만 한다: 엔진 훅·DB·env를 쓰지 않는다. 그래서 그리핀·노바·tf 모듈 대화 모두에 붙인다(profile.UI_TOOLS).
- 승인 서버(`moonlet` — approve·ask_choice)와 따로 둔다: 읽기 전용 하네스(노바·모듈 대화)에 승인·선택지 도구를 함께 보이지 않게.
"""

import json
import sys

from ..ui import chat_ui
from .permission_mcp import _text

SERVER_NAME = "moonlet_ui"
TOOL_NAME = "check_ui"
TOOLS = (f"mcp__{SERVER_NAME}__{TOOL_NAME}",)

_TOOLS = [{
    "name": TOOL_NAME,
    "description": "답에 넣을 ```moonlet-ui 블록의 JSON(울타리 ``` 안쪽 글)을 앱이 그리는 규칙으로 미리 검사한다. "
                   "통과하면 그대로 넣고, 오류가 나오면 '경로: 무엇이 틀림 — 고칠 값'대로 고쳐 다시 검사한다. "
                   "맨 위는 {\"template\": card|stats|steps|actions|gallery, \"data\": …} 또는 {\"tree\": 노드}.",
    "inputSchema": {"type": "object", "properties": {
        "block": {"type": "string", "description": "블록 JSON 글(울타리 없이)"},
    }, "required": ["block"]},
}]


def check(block) -> tuple[str, bool]:
    """(도구 결과 글, 오류인가). 블록이 JSON 객체로 와도 글로 바꿔 같은 검사를 한다."""
    if isinstance(block, (dict, list)):
        block = json.dumps(block, ensure_ascii=False)
    if not isinstance(block, str) or not block.strip():
        return "block에 ```moonlet-ui 블록의 JSON 글을 주세요", True
    r = chat_ui.check(block)
    if r.node is None:
        return "\n".join(["그려지지 않음 — 블록 전체가 원래 코드 블록(원문)으로 보입니다. 고칠 것:", *(f"- {e}" for e in r.errors)]), True
    shape = f"템플릿 {r.shape}" if r.shape != "free" else "자유형"
    if r.errors:
        return "\n".join([f"일부만 그려짐({shape}) — 아래 부분은 빠지거나 원문 글로 보입니다. 고칠 것:", *(f"- {e}" for e in r.errors)]), True
    return f"통과({shape}) — 이대로 ```moonlet-ui 블록에 넣으면 앱에 그려집니다.", False


def handle(req: dict) -> dict | None:
    """요청 하나에 답 하나. 알림(id 없음)은 답하지 않는다."""
    if "id" not in req:
        return None
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") != TOOL_NAME:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
        result = _text(*check((params.get("arguments") or {}).get("block")))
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
