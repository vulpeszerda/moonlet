"""파일 보내기 MCP 서버 `moonlet_share`(집주인 지시 LEADER-1304) — 노바가 만든 보고서(HTML 등 글 파일)를 집주인이 여는 링크로.

노바는 파일 쓰기 도구가 없다(읽기 전용 격리). 그래서 글 내용을 이 도구에 넘기면 엔진(`/v1/hook/share`, Engine.share_file)이
그 대화의 보낸 파일 폴더(outbox — 그리핀 moonlet-files와 같은 곳)에 쓰고 대화에 `file` 줄(📎 이름 [받기])을 낸다.
[받기]는 화면을 그릴 때마다 집주인 앞으로 새로 서명한 `/api/cc/file` 링크라, 대화를 나중에 다시 열어도 열린다.
HTML은 브라우저에서 바로 열린다(inline, 스크립트는 sandbox로 막힘 — routers/cc.py).
엔진은 노바 대화이고 이번 턴에 이 도구를 실었고 가족 대화(하네스 sender)가 아닐 때만 받는다. 셸·다른 경로 쓰기 없음.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_share"
TOOLS = (f"mcp__{SERVER_NAME}__save_file",)
EXTS = (".html", ".htm", ".svg", ".md", ".txt", ".csv", ".json")  # 브라우저가 글로 여는 것만(inline — routers/cc.INLINE)
CONTENT_MAX = 2 * 1024 * 1024  # 글 파일 하나(UTF-8 바이트)

_TOOLS = [
    {
        "name": "save_file",
        "description": "보고서·표 같은 글 파일(HTML·SVG·Markdown·CSV·JSON·텍스트)을 저장해 집주인에게 링크로 보낸다. "
                       "부르면 이 대화에 📎 파일 줄이 생기고, 집주인이 그 줄의 [받기]를 누르면 휴대폰 브라우저에서 바로 열린다"
                       "(링크는 집주인만 열린다). HTML은 파일 하나로 완결되게(CSS는 <style>, 그림은 인라인 SVG, 외부 파일·스크립트 없이 — "
                       "스크립트는 막혀 돌지 않는다) 만들어라. 모바일용이면 <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">를 넣어라. "
                       "부른 뒤 답에는 '아래 📎 <이름>의 [받기]를 누르면 열려요'라고 알린다. 링크 주소를 지어내 답에 쓰지 마라. "
                       "같은 이름으로 다시 부르면 덮어쓰지 않고 번호 붙은 새 파일이 된다.",
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string", "description": f"파일 이름(확장자 {'·'.join(EXTS)} — 없으면 .html). 예: gold-silver-report.html"},
            "content": {"type": "string", "description": f"파일 내용 전체(UTF-8 글, {CONTENT_MAX // 1024 // 1024}MB까지)"},
        }, "required": ["name", "content"]},
    },
]
OPS = {t["name"] for t in _TOOLS}


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/share", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"파일을 보내지 못했다: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 파일을 보내지 못했다. 집주인에게 그대로 알려라.", True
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
