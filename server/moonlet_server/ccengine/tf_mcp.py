"""tf 창구 MCP 서버 `moonlet_tf`(설계 AR-32, LEADER-484) — 도구 5개: send·show·inbox·answer·cancel.

승인 서버(`permission_mcp.py`, approve·ask_choice)와 따로 둔다. 얇은 중계다: 실제 tf 호출·결정 카드는 엔진 `/v1/hook/tf`가 한다
(엔진이 세션·업로드 폴더·카드를 다 안다). 엔진 주소·훅 토큰·세션·턴은 `claude`가 물려준 env(`MOONLET_CC_*`)로 안다.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_tf"
# 도구 설명은 매 턴 함께 실린다 — 층 규칙 1절 요지(지시문 형식)를 여기 둔다.
WRITING = ("지시문 쓰는 법: title은 무엇을·왜 한 문장. body는 맨 앞에 배경 1~3문장, ID·약어는 처음에 풀어 쓰고, "
           "한 문장에 한 가지. 결정을 요청하면 질문 → 선택지(각각 무엇이 달라지나) → 추천과 근거 순서.")

WHERE = ("보내는 곳: 이 세션 레포가 tf 인스턴스 폴더(예: tftf)면 그 인스턴스, 아니면 moonlet tf(Moonlet을 고치는 모듈 팀). "
         "다른 인스턴스로 보내려면 instance를 준다(LEADER-688). ")
INSTANCE = {"type": "string", "description": "tf 인스턴스 이름(예: moonlet·tftf). 비우면 이 세션 레포의 인스턴스"}

_TOOLS = [
    {
        "name": "send",
        "description": "tf 인스턴스의 루트(Leader)에 일을 맡긴다. " + WHERE +
                       "부르기 전에 초안(확인한 사실과 추정을 나누고, 집주인 말은 원문 그대로)을 대화에 보여 주고 집주인 확인을 받아라. "
                       "부르면 집주인에게 확인 카드가 뜨고, [보내기]를 골라야만 보낸다. 보충·정정 지시도 같다. "
                       "보고·결정은 이 대화로 돌아온다. " + WRITING,
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "한 줄 요약(80자까지)"},
                "body": {"type": "string", "description": "본문(마크다운)"},
                "files": {"type": "array", "items": {"type": "string"},
                          "description": "붙일 파일: 집주인이 올린 파일의 file_id, 또는 이 세션 레포·worktree 안 경로(10개까지)"},
                "priority": {"type": "string", "enum": ["P0", "P1", "P2", "P3"]},
                "refs": {"type": "array", "items": {"type": "string"}, "description": "참고 tf 티켓 ID(예: LEADER-12) — 보내는 인스턴스의 티켓"},
                "instance": INSTANCE,
            },
            "required": ["title", "body"],
        },
    },
    {
        "name": "show",
        "description": "tf 티켓 하나를 읽는다(제목·상태·담당·본문·결과·최근 스레드·첨부의 로컬 경로). 읽기만 한다. "
                       "번호에 인스턴스 접두어(tftf.LEADER-1)가 있으면 그 인스턴스에서 읽는다.",
        "inputSchema": {"type": "object", "properties": {"ticket": {"type": "string"}, "instance": INSTANCE}, "required": ["ticket"]},
    },
    {
        "name": "inbox",
        "description": "집주인 답을 기다리는 tf 보고·결정 목록을 읽는다(이 세션 레포의 인스턴스, 또는 instance). 읽기만 한다.",
        "inputSchema": {"type": "object", "properties": {"instance": INSTANCE}},
    },
    {
        "name": "answer",
        "description": "tf 결정 요청의 답 카드를 이 대화에 띄운다. 답을 고르지 않는다 — 고르는 것은 집주인이고, 답은 카드에서만 나간다.",
        "inputSchema": {"type": "object", "properties": {"ticket": {"type": "string"}, "instance": INSTANCE}, "required": ["ticket"]},
    },
    {
        "name": "cancel",
        "description": "집주인이 요청한 tf 지시를 취소한다. 대기 중이면 즉시 취소하고, 실행 중이면 취소 요청을 기록한다. 취소 지시 티켓을 새로 만들지 않는다.",
        "inputSchema": {
            "type": "object",
            "properties": {"ticket": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["ticket"],
        },
    },
]
OPS = {t["name"] for t in _TOOLS}


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/tf", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"tf 창구 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 tf를 쓸 수 없다. 집주인에게 그대로 알려라(셸로 taskforce를 부르지 마라).", True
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
