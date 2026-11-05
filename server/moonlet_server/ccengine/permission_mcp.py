"""승인 MCP 서버(설계 7.3·7.5) — `--permission-prompt-tool mcp__moonlet__approve`가 부르는 작은 stdio JSON-RPC 서버.

도구 두 개:
- `approve`: Claude Code가 스스로 사람에게 물어야 한다고 본 도구(`.claude/**` 쓰기 등)가 여기로 온다.
  엔진 `/v1/hook/permission`에 묻고 앱의 [허용]/[거부]/[항상] 답을 기다린다. 엔진에 못 닿거나 답이 없으면 **거부**(fail-closed, 집주인 결정 3).
- `ask_choice`: Claude가 집주인에게 선택지를 낼 때 부른다. 엔진 `/v1/hook/choice`가 카드를 띄우고 고른 값을 돌려준다.
  스펙이 틀리면(엔진이 400) 그 이유를 도구 오류로 돌려줘 Claude가 스스로 고치게 한다.
답의 꼴은 Ikran `mcp/permission_server.py`와 같다: 단일 text 블록 안의 `{"behavior":"allow","updatedInput":…}` 또는
`{"behavior":"deny","message":…}`. 엔진 주소·훅 토큰·세션·턴은 `claude`가 물려준 env(`MOONLET_CC_*`)로 안다. 표준 라이브러리만 쓴다.
"""

import json
import os
import sys
import urllib.error
import urllib.request

SERVER_NAME = "moonlet"
TOOL_NAME = "approve"
CHOICE_TOOL = "ask_choice"
WAIT_SECONDS = 650  # 엔진이 10분(ask_timeout)을 기다린 뒤 답한다 — 훅 timeout과 같은 여유
NO_ENGINE = "Moonlet 앱에 물을 수 없어(세션 엔진에 닿지 않음) 이 도구는 거부했다. 다른 방법으로 하거나 사람에게 직접 하라고 알려라."

_TOOLS = [
    {
        "name": TOOL_NAME,
        "description": "Moonlet 앱에서 집주인에게 도구 사용 승인을 묻는다.",
        "inputSchema": {
            "type": "object",
            "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"}},
            "required": ["tool_name", "input"],
        },
    },
    {
        "name": CHOICE_TOOL,
        "description": "집주인에게 선택지를 내고 고른 답을 받는다(Moonlet 앱 카드). 선택지는 1~10개, 글은 200자까지. "
                       "집주인은 선택지 대신 직접 쓴 글로 답할 수도 있다.",
        "inputSchema": {
            "type": "object",
            "properties": {"question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}}},
            "required": ["question", "options"],
        },
    },
]


def _post(path: str, body: dict, env: dict) -> dict:
    """엔진 훅 API를 부른다. 4xx면 엔진의 detail을 담은 ValueError, 못 닿으면 OSError."""
    url = env.get("MOONLET_CC_URL")
    if not url:
        raise OSError("MOONLET_CC_URL 없음")
    body = {"session": int(env.get("MOONLET_CC_SESSION") or 0), "turn": int(env.get("MOONLET_CC_TURN") or 0), **body}
    req = urllib.request.Request(
        url.rstrip("/") + path, data=json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {env.get('MOONLET_CC_HOOK_TOKEN', '')}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=WAIT_SECONDS) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if 400 <= e.code < 500:
            try:
                detail = json.load(e).get("detail")
            except ValueError:
                detail = None
            raise ValueError(str(detail or f"엔진 오류 {e.code}")) from None
        raise OSError(f"엔진 오류 {e.code}") from None


def decide(tool_name: str, tool_input: dict, env: dict) -> dict:
    try:
        resp = _post("/v1/hook/permission", {"tool_name": tool_name, "tool_input": tool_input}, env)
    except (OSError, ValueError):
        return {"behavior": "deny", "message": NO_ENGINE}
    if resp.get("behavior") == "allow":
        return {"behavior": "allow", "updatedInput": tool_input}
    return {"behavior": "deny", "message": str(resp.get("message") or "집주인이 거부했다.")}


def choose(question: str, options, env: dict) -> tuple[str, bool]:
    """(도구 결과 글, 오류인가)."""
    try:
        resp = _post("/v1/hook/choice", {"question": question, "options": options}, env)
    except ValueError as e:  # 스펙이 틀림 — 고쳐서 다시 부르게
        return f"선택지 스펙 오류: {e}", True
    except OSError:
        return "Moonlet 앱에 물을 수 없다(세션 엔진에 닿지 않음). 선택지 없이 글로 물어라.", True
    if resp.get("answer") is None:
        return str(resp.get("message") or "집주인이 답하지 않았다."), True
    return str(resp["answer"]), False


def _text(t: str, error: bool = False) -> dict:
    out = {"content": [{"type": "text", "text": t}]}
    if error:
        out["isError"] = True
    return out


def handle(req: dict, env: dict | None = None) -> dict | None:
    """요청 하나에 답 하나. 알림(id 없음)은 답하지 않는다."""
    if "id" not in req:
        return None
    env = dict(os.environ) if env is None else env
    rid, method = req["id"], req.get("method")
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or "2024-11-05"
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": SERVER_NAME, "version": "2"}}
    elif method == "tools/list":
        result = {"tools": _TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        args = params.get("arguments") or {}
        if params.get("name") == TOOL_NAME:
            tool_input = args.get("input") if isinstance(args.get("input"), dict) else {}
            decision = decide(str(args.get("tool_name") or ""), tool_input, env)
            result = _text(json.dumps(decision, ensure_ascii=False))
        elif params.get("name") == CHOICE_TOOL:
            result = _text(*choose(args.get("question"), args.get("options"), env))
        else:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown tool"}}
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
