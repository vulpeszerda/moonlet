"""파일 노바 MCP 서버 `moonlet_files`(집주인 지시 LEADER-1361 3번, 명세 UX-434) — 노바 파일 대화의 도구.

생일·기념일(`people_mcp.py`)과 같은 꼴의 얇은 중계다: 엔진 `/v1/hook/files`(filesdesk.py)이 세션 대상(`files` · `files:dir|file:<기기>:<경로>`)을
보고, 쓰기는 owner_said(집주인이 계획을 보고 확인한 말)가 실제로 있는지 맞댄 뒤 Moonlet 서버 로컬 창구(`rc_local.py`의 `/files/*`)에 넘긴다.
진짜로 지우는 도구는 없다 — 지우기는 늘 휴지통(trash). 파일 내용·zip 속 읽기 도구는 이 서버에 더한다(UX-433 — 도구 목록이 하나가 되게).
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_files"
READ_OPS = ("find", "list_dir", "stat")
FIND_PER_TURN = 5  # 한 답에서 find를 부를 수 있는 횟수(UX-435) — filesdesk가 센다
WRITE_OPS = ("rename", "move", "trash", "mkdir")
# 주간 정리안(LEADER-1362 3번, 서버 files_tidy.py): 보기·끝내기 + 때 바꾸기(owner_said — 엔진이 맞댄다)
TIDY_OPS = ("tidy_plan", "tidy_close", "tidy_schedule")
SAID_OPS = WRITE_OPS + ("tidy_schedule",)  # 엔진이 owner_said를 맞대 보는 도구
OPS = READ_OPS + WRITE_OPS + TIDY_OPS
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)
PATHS_MAX = 100  # 한 계획 건수 한도(휴지통 API 한도와 같다)

_OWNER_SAID = {"type": "string", "description": "정리 계획을 보인 뒤 집주인이 확인한 말, 원문 그대로(예: \"이대로 해\") — 엔진이 그 말이 "
                                               "이 대화의 가장 최근 집주인 메시지에 있는지 맞대 보고 없으면 거절한다"}
_TARGET = {"type": "string", "description": "기기: 맥미니는 \"server\", 연결된 PC는 그 기기 id('보던 화면'·list_dir 결과에 있는 값). "
                                           "이 휴대폰·이 PC(\"local\")는 다룰 수 없다"}
_PATH = {"type": "string", "description": "절대 경로(그 기기의 구분자 그대로)"}
_PATHS = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": PATHS_MAX, "description": f"절대 경로 목록({PATHS_MAX}개까지)"}
_TOOLS = [
    {"name": "find", "description": "이름을 모르는 파일 찾기 — 켜진 모든 기기(맥미니·연결된 PC, 집주인 기기만)에서 이름(맥미니는 글 내용까지)으로 찾는다. "
                                   "결과 줄: device(기기 이름)·target·name·path·kind·size·modified(YYYY-MM-DD)·content_match(내용으로 맞았나). "
                                   "기기마다 50개·10초까지. 못 본 기기는 skipped(이유). 파일 내용은 주지 않는다. "
                                   f"낱말을 바꿔 가며 여러 번 불러도 되지만 한 답에서 {FIND_PER_TURN}번까지.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "찾을 낱말 하나(2~100자, 예 \"보험\", \"증권\") — 문장 말고 파일 이름에 들 법한 낱말"},
         "devices": {"type": "array", "items": {"type": "string"}, "description": "찾을 기기 id만(맥미니 \"server\"). 비우면 모든 기기"},
         "kind": {"type": "string", "enum": ["document", "image", "video", "archive", "any"],
                  "description": "document(pdf·hwp·hwpx·doc·docx·xls·xlsx·ppt·pptx·txt·md) · image · video · archive · any(기본)"},
         "modified_after": {"type": "string", "description": "이 날(YYYY-MM-DD) 이후에 바뀐 것만(그날 포함)"},
         "modified_before": {"type": "string", "description": "이 날(YYYY-MM-DD) 이전에 바뀐 것만(그날 포함)"}},
         "required": ["query"]}},
    {"name": "list_dir", "description": "폴더 항목(이름·경로·종류·크기·바꾼 때 mtime ms) — 계획을 세우려고 본다. path를 비우면 그 기기의 첫 폴더들(roots·home).",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH}, "required": ["target"]}},
    {"name": "stat", "description": "파일·폴더 하나의 정보.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH}, "required": ["target", "path"]}},
    {"name": "rename", "description": "같은 폴더 안에서 이름 바꾸기(name은 새 이름만 — 경로 아님). 같은 이름이 있으면 실패. 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH, "name": {"type": "string"}, "owner_said": _OWNER_SAID},
                     "required": ["target", "path", "name", "owner_said"]}},
    {"name": "move", "description": "같은 기기 안 다른 폴더(to_dir)로 옮기기. 같은 이름이 있으면 덮지 않고 그 줄만 실패. 결과 done·failed(이유). "
                                   "기기 사이 옮기기는 없다. 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "paths": _PATHS, "to_dir": _PATH, "owner_said": _OWNER_SAID},
                     "required": ["target", "paths", "to_dir", "owner_said"]}},
    {"name": "trash", "description": "그 기기 휴지통으로 보내기(진짜로 지우지 않는다 — 휴지통에서 되살릴 수 있다). 결과 done·failed(이유). 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "paths": _PATHS, "owner_said": _OWNER_SAID},
                     "required": ["target", "paths", "owner_said"]}},
    {"name": "mkdir", "description": "새 폴더(path는 만들 폴더의 전체 경로, 부모 폴더는 있어야 한다). 확인받은 계획에 있는 줄만.",
     "inputSchema": {"type": "object", "properties": {"target": _TARGET, "path": _PATH, "owner_said": _OWNER_SAID},
                     "required": ["target", "path", "owner_said"]}},
    {"name": "tidy_plan", "description": "주간 정리안 보기(서버가 매주 다운로드·데스크톱을 보고 만든 것). id를 비우면 열린 정리안. "
                                        "결과 items 줄: n(번호)·device·target·path·name·action(move|trash|mkdir|rename)·to·reason·group. "
                                        "notes = 못 본 기기 한 줄들, more = 다음 주로 넘긴 수. 열린 것이 없으면 none.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer", "description": "정리안 번호('보던 화면'의 정리안 id)"}}}},
    {"name": "tidy_close", "description": "정리안 끝내기 — 실행을 마쳤으면 done, 집주인이 \"이번 주는 됐어\"면 dismissed. 파일 첫 화면 줄이 사라진다.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}, "state": {"type": "string", "enum": ["done", "dismissed"]}},
                     "required": ["id", "state"]}},
    {"name": "tidy_schedule", "description": "정리안을 받을 때 바꾸기(기본 매주 일요일 오전 10시). 바뀔 때를 먼저 보이고 집주인이 확인한 말로.",
     "inputSchema": {"type": "object", "properties": {
         "weekday": {"type": "integer", "minimum": 0, "maximum": 6, "description": "0 월 · 1 화 · 2 수 · 3 목 · 4 금 · 5 토 · 6 일"},
         "hour": {"type": "integer", "minimum": 0, "maximum": 23, "description": "시(0~23, 한국 시간)"},
         "owner_said": _OWNER_SAID}, "required": ["weekday", "hour", "owner_said"]}},
]


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/files", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"파일 도구 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 파일을 다룰 수 없다. 그대로 알려라.", True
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
