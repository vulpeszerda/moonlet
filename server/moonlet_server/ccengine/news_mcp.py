"""브리핑 구성 쓰기 MCP 서버 `moonlet_news`(설계 AR-52 4절, 브리핑 ③ PR-6) — 도구 하나: update_config.

tf 창구(`tf_mcp.py`)와 같은 꼴의 얇은 중계다: 검사·쓰기·기록은 엔진 `/v1/hook/news`(newsconf.py)가 한다.
엔진은 이 도구를 노바 브리핑 홈 대상(`news`)에만 허락한다(profile.limit). 엔진 주소·훅 토큰·세션·턴은 물려받은 env(`MOONLET_CC_*`)로 안다.
"""

import json
import os
import sys

from .permission_mcp import _post, _text

SERVER_NAME = "moonlet_news"
TOOLS = (f"mcp__{SERVER_NAME}__update_config",)

_TOOLS = [
    {
        "name": "update_config",
        "description": "브리핑 구성(config.json)을 바꾼다. 다음 회차부터 반영된다. "
                       "부르기 전에 초안(무엇을 · 지금 값 → 바꿀 값 · 왜)을 대화에 보여 주고 집주인 확인을 받아라. "
                       "집주인이 확인하면 그 말을 owner_said에 원문 그대로 넣어 불러라 — 엔진이 그 말이 이 대화의 최근 집주인 메시지 3개 안에 "
                       "있는지 맞대 보고, 없으면 거절한다. 바꿀 수 있는 칸(field): "
                       "slots(회차 시각, 0~23시 정수 목록) · excluded_topics(제외 주제, 글 목록) · min_score(탈락선 0~10) · "
                       "per_perspective(관점 상한 1~30) · total(전체 상한 1~100) · "
                       "perspectives.<관점>.weight(기본 가중치 0~3) · perspectives.<관점>.anchor(점수 기준 글) · "
                       "sources.<출처 id>.enabled(켜짐 true/false) · sources.<출처 id>.trust(신뢰도 -0.5~0.5) · "
                       "sources.<출처 id>.perspective(관점) · sources.<출처 id>.url(주소) · "
                       "sources.<새 출처 id>(새 출처 더하기: 값 {name, perspective, url, trust?}, RSS 피드만). "
                       "관점: kr_econ·world_econ·ai·android·real_estate(부동산). 출처는 지우지 않고 enabled=false로 끈다.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "changes": {
                    "type": "array", "minItems": 1, "maxItems": 20,
                    "items": {"type": "object", "properties": {
                        "field": {"type": "string", "description": "바꿀 칸(예: min_score, sources.mt.enabled)"},
                        "value": {"description": "새 값"},
                    }, "required": ["field", "value"]},
                },
                "owner_said": {"type": "string", "description": "집주인이 이 대화에서 확인한 말, 원문 그대로(예: \"그렇게 해\")"},
            },
            "required": ["changes", "owner_said"],
        },
    },
]
OPS = {t["name"] for t in _TOOLS}


def call(op: str, args: dict, env: dict) -> tuple[str, bool]:
    try:
        resp = _post("/v1/hook/news", {"op": op, "args": args}, env)
    except ValueError as e:
        return f"브리핑 구성 오류: {e}", True
    except OSError:
        return "세션 엔진에 닿지 않아 구성을 바꿀 수 없다. 집주인에게 그대로 알려라.", True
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
