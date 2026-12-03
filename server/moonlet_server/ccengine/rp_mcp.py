"""롤플레이 MCP 서버 `moonlet_rp`(집주인 지시 LEADER-1210, 설계 AR-63 P2, 화면 UX-366) — 노바 롤플레이 대화의 도구 셋.

롤플레이 하나 = 롤플레이 레포(git config `ikran.nova = rp`)의 그리핀 세션 하나, 설정은 그 레포 `plays/<세션 번호>/`에 있다.
노바 대상 `rp:<세션 번호>`의 대화만 이 도구를 싣는다(profile.rp_allowed). 읽기·쓰기·씬 고르기는 엔진 `/v1/hook/rp`(rpdesk.py)가
그 세션의 `plays/<번호>/` 안에서만 한다. 쓰기는 집주인 확인 말(owner_said)이 대화에 실제로 있어야 돈다(tf send와 같은 확인 꼴).
롤플레이 홈 노바(대상 정확히 `rp`, LEADER-1229·UX-375)는 홈 도구 셋(HOME_OPS — 공통 파일 읽기·쓰기, 롤플레이 목록,
모든 롤플레이의 plays/<번호>/ 읽기·쓰기 — UP-371 B)만 싣는다
(profile.rp_home_allowed). 두 셋은 겹치지 않고, 엔진(하네스 검사·훅)이 대상으로 가른다.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_rp"
OPS = ("read_play", "write_file", "use_scene")  # 세션 팩(`rp:<번호>`) — 그 세션 plays/<번호>/ 안만
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)
# 홈 팩(대상 정확히 `rp`, LEADER-1229·UX-375) — 롤플레이 레포의 공통 파일(plays/·tools/·숨은 폴더 밖의 *.md)과
# 모든 롤플레이의 plays/<번호>/ 설정(집주인 결정 UP-371 B). tools/는 못 쓴다. 세션 도구와 이름이 겹치지 않는다
HOME_OPS = ("read_common", "list_plays", "write_common", "read_any_play", "write_play_file")
HOME_TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in HOME_OPS)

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
    {"name": "read_common", "description": "롤플레이 레포의 공통 파일(모든 롤플레이에 함께 쓰이는 규칙·지침·틀 — plays/·tools/·숨은 폴더 밖의 *.md, "
                                           "예 templates/play.md)을 모두 읽는다. 고치기 전에 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_plays", "description": "열린 롤플레이 목록: 세션 번호 · 제목 · 지금 씬 · play.md 첫 몇 줄. 읽기만. "
                                          "롤플레이 하나의 설정을 고치려면 그 번호의 롤플레이 노바(`rp:<번호>`)를 열어 준다.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "write_common", "description": "공통 파일 하나를 새 글로 통째로 바꿔 쓰고 그 파일만 커밋한다(되돌리기용). path는 read_common이 준 범위만"
                                            "(plays/·tools/·숨은 폴더 밖의 *.md). 빈 글은 거절(지우기 없음). 부르기 전에 바뀔 내용을 전/후로 대화에 보이고 "
                                            "선택지로 물어라. 집주인이 확인하면 그 말을 owner_said에 원문 그대로 — 없으면 엔진이 거절한다.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "레포 뿌리에서 본 *.md 경로(예 templates/play.md, rules.md)"},
         "text": {"type": "string", "description": "파일의 새 글 전체(마크다운)"},
         "owner_said": _OWNER_SAID,
     }, "required": ["path", "text", "owner_said"]}},
    {"name": "read_any_play", "description": "롤플레이 하나(번호 play — list_plays의 session)의 설정 파일을 모두 읽는다: play.md · scenes/ · prompts/ · "
                                             "줄거리 summary.md(읽기만) · 지금 씬. 그 롤플레이를 고치기 전에 먼저 부른다.",
     "inputSchema": {"type": "object", "properties": {
         "play": {"type": "integer", "description": "롤플레이 번호(list_plays의 session)"},
     }, "required": ["play"]}},
    {"name": "write_play_file", "description": "롤플레이 하나(번호 play)의 설정 파일 하나를 새 글로 통째로 바꿔 쓰고 그 파일만 커밋한다(되돌리기용). "
                                               "path는 play.md · scenes/<이름>.md · prompts/<이름>.md만. 빈 글은 거절(지우기 없음). "
                                               "부르기 전에 바뀔 내용을 전/후로 대화에 보이고 선택지로 물어라. 집주인이 확인하면 그 말을 owner_said에 원문 그대로.",
     "inputSchema": {"type": "object", "properties": {
         "play": {"type": "integer", "description": "롤플레이 번호(list_plays의 session)"},
         "path": {"type": "string", "description": "play.md · scenes/<이름>.md · prompts/<이름>.md (이름은 글자·숫자·.-_ 40자까지)"},
         "text": {"type": "string", "description": "파일의 새 글 전체(마크다운)"},
         "owner_said": _OWNER_SAID,
     }, "required": ["play", "path", "text", "owner_said"]}},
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
        if params.get("name") not in OPS + HOME_OPS:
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
