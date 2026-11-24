"""부동산 계산기 MCP 서버 `moonlet_calc`(집주인 지시 LEADER-1047, 화면 UX-302) — 공통 도구 셋: list_calcs · describe_calc · calculate.

tf 창구(`tf_mcp.py`)·브리핑 구성(`news_mcp.py`)과 같은 꼴의 얇은 중계다: 엔진 `/v1/hook/calc`(Engine.calc)가 세션 대상을 보고
Moonlet 서버 로컬 창구(`rc_local.py`의 `/calc/*`)에 묻는다. 계산은 서버가 손 계산과 같은 길로 한다(같은 API 키·한도, 결과도 화면에 남음).
엔진은 이 도구를 노바 계산기 대상(`calc`·`calc:<slug>`)에만 허락한다(profile.calc_allowed). 쓰기·셸·파일 없음.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_calc"
TOOLS = tuple(f"mcp__{SERVER_NAME}__{t}" for t in ("list_calcs", "describe_calc", "calculate"))

_TOOLS = [
    {
        "name": "list_calcs",
        "description": "부동산 계산기 41종 목록(묶음·slug·이름). 무슨 계산인지 정할 때 본다.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_calc",
        "description": "계산기 하나의 칸 설명: 칸 이름(name)·라벨·종류(money 만원/num/pick/yn/date/text)·단위·필수(required)·기본값·"
                       "고르기 선택지(options의 value를 값으로)·보이는 조건(shown_when — 그 칸이 그 값일 때만 쓰임)·세부 조건(detail)·도움말, "
                       "목록 칸(kind list: 물건·대출·건물 등)의 항목 칸과 최소 개수. calculate 전에 본다.",
        "inputSchema": {"type": "object", "properties": {"slug": {"type": "string", "description": "계산기 slug(list_calcs)"}},
                        "required": ["slug"]},
    },
    {
        "name": "calculate",
        "description": "계산한다(집주인이 계산 화면에서 [계산하기]를 누른 것과 같다 — 계산 화면·결과 화면에도 이 값과 결과가 남는다). "
                       "values = {칸 이름: 값, 목록 이름: [{항목 칸 이름: 값}, …]}. 금액은 만원 숫자, pick은 선택지 value, yn은 true/false, "
                       "date는 \"YYYYMMDD\". 안 준 칸은 기본값, 보이는 조건이 안 맞는 칸은 버린다. "
                       "계산 API 한도(1시간 500회·하루 3,000회)를 손 계산과 함께 쓰니 같은 값으로 다시 부르지 마라. "
                       "결과: ok·summary(조건 한 줄)·tables(행마다 label·value·strong=강조)·basis(계산 근거)·open_result·open_form·source. "
                       "실패면 ok false와 error(집주인에게 그대로 전할 안내).",
        "inputSchema": {"type": "object", "properties": {
            "slug": {"type": "string", "description": "계산기 slug"},
            "values": {"type": "object", "description": "칸 이름 → 값"},
        }, "required": ["slug", "values"]},
    },
]
OPS = {t["name"] for t in _TOOLS}


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/calc", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"계산기 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 계산할 수 없다. 집주인에게 그대로 알려라.", True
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
