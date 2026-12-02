"""롤플레이 MCP 서버 `moonlet_rp`(집주인 지시 LEADER-1210, 설계 AR-63 P2, 화면 UX-366) — 노바 롤플레이 대화의 도구 셋.

롤플레이 하나 = 롤플레이 레포(git config `ikran.nova = rp`)의 그리핀 세션 하나, 설정은 그 레포 `plays/<세션 번호>/`에 있다.
노바 대상 `rp:<세션 번호>`의 대화만 이 도구를 싣는다(profile.rp_allowed). 읽기·쓰기·씬 고르기는 엔진 `/v1/hook/rp`(rpdesk.py)가
그 세션의 `plays/<번호>/` 안에서만 한다. 쓰기는 집주인 확인 말(owner_said)이 대화에 실제로 있어야 돈다(tf send와 같은 확인 꼴).
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_rp"
OPS = ("read_play", "write_file", "use_scene")
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)

_OWNER_SAID = {"type": "string", "description": "집주인이 이 대화에서 확인한 말, 원문 그대로(예: \"1\", \"이대로 고쳐\")"}
_TOOLS = [
    {"name": "read_play", "description": "이 롤플레이의 설정 파일을 모두 읽는다: play.md(캐릭터·페르소나·집주인 역·세계·하지 않을 것·길이), "
                                         "scenes/<이름>.md(씬), prompts/<이름>.md(추가 지침), summary.md(줄거리, 읽기만), 지금 씬 이름. "
                                         "고치기 전에 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "write_file", "description": "설정 파일 하나를 새 글로 통째로 바꿔 쓰고 커밋한다(되돌리기용). path는 play.md · scenes/<이름>.md · "
                                          "prompts/<이름>.md만. 부르기 전에 바뀔 내용을 전/후로 대화에 보이고 선택지로 물어라. "
                                          "집주인이 확인하면 그 말을 owner_said에 원문 그대로 — 엔진이 그 말이 이 대화의 집주인 메시지에 있는지 맞대 보고 없으면 거절한다. "
                                          "text가 빈 글이면 그 씬·지침 파일을 지운다(play.md는 못 지운다).",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "play.md · scenes/<이름>.md · prompts/<이름>.md (이름은 글자·숫자·.-_ 40자까지)"},
         "text": {"type": "string", "description": "파일의 새 글 전체(마크다운)"},
         "owner_said": _OWNER_SAID,
     }, "required": ["path", "text", "owner_said"]}},
    {"name": "use_scene", "description": "지금 씬을 scenes/<이름>.md로 바꾼다(다음 턴부터 실린다). 없는 씬이면 먼저 write_file로 만든다. "
                                         "고치는 일이라 집주인 확인 말(owner_said)이 있어야 돈다.",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "씬 이름(scenes/ 안 파일 이름, .md 없이)"},
         "owner_said": _OWNER_SAID,
     }, "required": ["name", "owner_said"]}},
]


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/rp", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"롤플레이 도구 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 롤플레이 설정을 볼 수 없다. 집주인에게 그대로 알려라.", True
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
