"""미리보기 MCP 서버 `moonlet_preview`(집주인 지시 LEADER-1472, 설계 AR-69 PR-1) — 그리핀 세션이 띄운 개발 서버를 앱·브라우저에서 보게 등록한다.

얇은 중계다: 엔진 `/v1/hook/preview`(preview.Previews)가 그 세션·포트를 보고 등록·닫기·목록을 한다. 받는 값은 포트 숫자뿐이다.
공개 링크(로그인 없이 여는 링크)는 집주인이 앱에서만 만든다(집주인 결정 UP-445 A) — 이 도구에는 없다. 열기 표도 주지 않는다.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_preview"
OPS = ("open", "close", "list")
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in OPS)

_TOOLS = [
    {"name": "open",
     "description": "이 세션 폴더에서 띄운 개발 서버(예: npm run dev가 띄운 5173)를 미리보기로 등록한다 — 집주인이 Moonlet 앱의 미리보기 화면에서 "
                    "휴대폰·PC 브라우저로 연다(로그인한 사람만). 받는 값은 포트 숫자뿐이고 늘 이 맥미니의 루프백으로 넘긴다. "
                    "그 포트를 듣는 프로세스의 작업 폴더가 이 세션 폴더 안이어야 하고, Moonlet이 쓰는 포트(8790·8792~8794 등)는 안 된다. "
                    "서버는 턴이 끝나도 살게 떼어 띄워라(예: `nohup npm run dev -- --port 5173 > /tmp/dev-5173.log 2>&1 &`) — "
                    "백그라운드 실행 도구로 띄운 명령은 답 뒤 10분이면 멈춘다. 30분 동안 아무도 안 보거나, 12시간이 지나거나, 세션을 닫거나, "
                    "서버가 5분 넘게 꺼져 있으면 저절로 닫힌다(세션을 닫으면 그 서버도 끈다). "
                    "돌려주는 url은 앱을 거쳐야 열린다(그냥 열면 로그인 화면) — 답에는 '앱의 미리보기 화면에서 열 수 있어요'라고 알리고, "
                    "링크를 쓰려면 결과의 app_link(moonlet://preview?id=…)를 그대로 쓴다. "
                    "로그인 없이 여는 공개 링크는 집주인만 앱에서 만든다. 만들어 주겠다고 하지 마라.",
     "inputSchema": {"type": "object", "properties": {
         "port": {"type": "integer", "minimum": 1024, "maximum": 65535, "description": "개발 서버 포트"},
         "title": {"type": "string", "description": "미리보기 이름(60자까지, 예: \"가계부 새 화면\") — 비우면 '포트 N'"}},
         "required": ["port"]}},
    {"name": "close", "description": "이 세션의 미리보기 하나를 닫는다(바깥 노출만 지운다 — 개발 서버는 그대로).",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "미리보기 id(open·list 결과의 id)"}},
                     "required": ["id"]}},
    {"name": "list", "description": "이 세션의 열린 미리보기: id·title·port·url·created·last_seen·expires_at(유닉스 초)·down(서버 꺼짐).",
     "inputSchema": {"type": "object", "properties": {}}},
]


def call(op: str, args: dict, env: dict) -> dict:
    try:
        resp = _post("/v1/hook/preview", {"op": op, "args": args}, env)
    except ValueError as e:
        return _text(f"미리보기 도구 오류: {e}", True)
    except OSError:
        return _text("세션 엔진에 닿지 않아 미리보기를 다룰 수 없다. 그대로 알려라.", True)
    return _text(json.dumps(resp, ensure_ascii=False), not resp.get("ok", False))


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
        result = call(params["name"], params.get("arguments") or {}, env)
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
