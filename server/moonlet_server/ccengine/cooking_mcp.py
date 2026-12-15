"""요리 MCP 서버 `moonlet_cooking`(집주인 지시 LEADER-1358, 명세 UX-432) — 노바 요리 대화의 도구.

생일·기념일(`people_mcp.py`)과 같은 꼴의 얇은 중계다: 엔진 `/v1/hook/cooking`(cookingdesk.py)이 세션 대상(`cooking`·`cooking:<레시피 번호>`)을
보고, 쓰기(add_shopping)는 owner_said(그 대화 집주인의 확인 말)가 실제로 있는지 맞댄 뒤 Moonlet 서버 로컬 창구(`rc_local.py`의 `/cooking/*`)에 넘긴다.
엔진은 이 도구를 노바 요리 대상에만 허락한다. 레시피 고치기·새로 넣기는 없다(범위 밖).
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_cooking"
READ_OPS = ("find_recipes", "read_recipe")
WRITE_OPS = ("add_shopping",)
OPS = READ_OPS + WRITE_OPS
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)

_ID = {"type": "integer", "description": "find_recipes의 레시피 번호(id)"}
_SERVINGS = {"type": "number", "description": "몇 인분으로 볼지(빼면 레시피 그대로). 양은 서버가 바꿔 준다 — 네가 계산하지 마라"}
_TOOLS = [
    {"name": "find_recipes", "description": "레시피북에서 이름·재료로 찾는다(query를 빼면 전부). 레시피마다 id·이름·인분·재료 수·"
                                            "'이번 주에 해 먹을 것'에 있는지(this_week).",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string", "description": "이름이나 재료 낱말(띄어 쓰면 모두 맞는 것)"}}}},
    {"name": "read_recipe", "description": "레시피 하나: 재료(이름·양)·만드는 법·메모. servings를 주면 서버가 그 인분으로 양을 바꿔 준다(화면 인분 칩과 같은 계산). "
                                           "재료마다 line은 add_shopping이 '할 일'에 넣을 줄 글 그대로, memo는 그 줄의 메모다.",
     "inputSchema": {"type": "object", "properties": {"id": _ID, "servings": _SERVINGS}, "required": ["id"]}},
    {"name": "add_shopping", "description": "그 레시피 재료 중 names만 '할 일'에 장보기 줄로 넣는다(요리 화면 [할 일에 n개 넣기]와 같다). "
                                            "부르기 전에 read_recipe의 line·memo를 그대로 보이고 선택지로 물어라. 레시피에 없는 재료는 거절된다.",
     "inputSchema": {"type": "object", "properties": {
         "id": _ID, "servings": _SERVINGS,
         "names": {"type": "array", "items": {"type": "string"}, "description": "넣을 재료 이름 — read_recipe의 name 그대로"},
         "owner_said": {"type": "string", "description": "이 대화에서 집주인이 확인한 말, 원문 그대로(예: \"1\", \"이대로 넣어\") — 엔진이 그 말이 "
                                                         "이 대화의 집주인 메시지에 있는지 맞대 보고 없으면 거절한다"},
     }, "required": ["id", "names", "owner_said"]}},
]


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/cooking", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"요리 도구 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 레시피북을 볼 수 없다. 그대로 알려라.", True
    return json.dumps(resp, ensure_ascii=False), not resp.get("ok", False)


def handle(req: dict, env: dict | None = None) -> dict | None:
    if "id" not in req:
        return None
    env = dict(os.environ) if env is None else env
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": "1"}}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        if params.get("name") not in OPS:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
        result = _text(*call(params["name"], params.get("arguments") or {}, env))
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
