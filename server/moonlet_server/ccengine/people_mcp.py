"""생일·기념일 MCP 서버 `moonlet_people`(집주인 지시 LEADER-1344, 결정 UP-397, 명세 DV-13627 6절) — 노바 생일·기념일 대화의 도구.

롤플레이(`rp_mcp.py`)·주식(`stock_mcp.py`)과 같은 꼴의 얇은 중계다: 엔진 `/v1/hook/people`(peopledesk.py)이 세션 대상
(`people:u<사람>[:<카드>]`)을 보고, 쓰기는 owner_said(그 대화 사람의 확인 말)가 실제로 있는지 맞댄 뒤 Moonlet 서버 로컬 창구
(`rc_local.py`의 `/people/*`)에 넘긴다. 서버가 대상의 그 사람 목록만 다룬다. 엔진은 이 도구를 노바 생일·기념일 대상에만 허락한다.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_people"
READ_OPS = ("list_people", "check_dates")
WRITE_OPS = ("save_person", "delete_person", "save_tone", "delete_tone")
OPS = READ_OPS + WRITE_OPS
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)

_OWNER_SAID = {"type": "string", "description": "이 대화에서 사람이 확인한 말, 원문 그대로(예: \"1\", \"이대로 해\") — 엔진이 그 말이 "
                                               "이 대화의 사람 메시지에 있는지 맞대 보고 없으면 거절한다"}
_DATES = {"type": "array", "description": "날 목록(사람마다 6개까지)", "items": {"type": "object", "properties": {
    "kind": {"type": "string", "enum": ["birthday", "anniversary"], "description": "birthday 생일 · anniversary 기념일"},
    "label": {"type": "string", "description": "화면 제목 — 생신·생일·결혼기념일 등(30자까지)"},
    "calendar": {"type": "string", "enum": ["solar", "lunar"], "description": "solar 양력 · lunar 음력"},
    "month": {"type": "integer", "minimum": 1, "maximum": 12},
    "day": {"type": "integer", "minimum": 1, "maximum": 30},
    "leap": {"type": "boolean", "description": "음력 윤달 생일이면 true(해마다 평달 같은 날로 쇤다)"},
    "year": {"type": "integer", "description": "태어난 해·시작한 해(모르면 빼라) — 몇 번째 생일·몇 주년에만 쓴다"},
}, "required": ["kind", "calendar", "month", "day"]}}
_ID = {"type": "integer", "description": "list_people의 id"}
_TOOLS = [
    {"name": "list_people", "description": "이 대화 사람의 목록: 사람마다 id·이름·관계·취향(likes)·예산(budget_won)·메모·날(서버가 계산한 다음 양력 날짜 "
                                          "next_text·남은 날 days_left, 음력 날은 내년 날짜 following_text)과 말투 예시(tones). 고치기 전에 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "check_dates", "description": "저장하기 전에 날의 다음 양력 날짜(next_text)·음력 날의 내년 날짜(following_text)를 서버가 계산한다. "
                                          "저장하지 않는다. 전/후를 보일 때 이 값을 그대로 쓴다(네가 계산하지 마라).",
     "inputSchema": {"type": "object", "properties": {"dates": _DATES, "name": {"type": "string"}}, "required": ["dates"]}},
    {"name": "save_person", "description": "사람 넣기(id 없음)·고치기(id). 준 칸만 바꾼다. dates를 주면 그 목록이 된다(같은 날은 그대로 남는다). "
                                          "부르기 전에 바뀔 내용을 전/후로 보이고 선택지로 물어라. 결과: 저장된 사람(서버 계산 날짜 포함).",
     "inputSchema": {"type": "object", "properties": {
         "id": _ID, "name": {"type": "string", "description": "이름·호칭(40자까지)"},
         "relation": {"type": "string", "description": "관계(아버지·친구 등)"}, "likes": {"type": "string", "description": "취향(200자까지)"},
         "budget_won": {"type": ["integer", "null"], "description": "선물 예산(원). 모르면 null — 가격대를 섞어 고른다"},
         "memo": {"type": "string"}, "dates": _DATES, "owner_said": _OWNER_SAID,
     }, "required": ["owner_said"]}},
    {"name": "delete_person", "description": "사람 하나와 그 날·선물 후보·초안 기록을 지운다. 부르기 전에 확인을 받아라.",
     "inputSchema": {"type": "object", "properties": {"id": _ID, "owner_said": _OWNER_SAID}, "required": ["id", "owner_said"]}},
    {"name": "save_tone", "description": "말투 예시 하나 넣기 — 사람이 붙여 넣은 '보낸 메시지' 글 그대로(지어내거나 고치지 마라). 메시지마다 한 번씩.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}, "relation": {"type": "string", "description": "받는 사람 관계(알면)"},
                                                      "owner_said": _OWNER_SAID}, "required": ["text", "owner_said"]}},
    {"name": "delete_tone", "description": "말투 예시 하나 지우기(id는 list_people의 tones).",
     "inputSchema": {"type": "object", "properties": {"id": _ID, "owner_said": _OWNER_SAID}, "required": ["id", "owner_said"]}},
]


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/people", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"생일·기념일 도구 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 생일·기념일 목록을 볼 수 없다. 그대로 알려라.", True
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
