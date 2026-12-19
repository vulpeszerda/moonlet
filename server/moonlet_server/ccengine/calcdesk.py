"""부동산 계산기 훅 `/v1/hook/calc`(집주인 지시 LEADER-1047, 화면 UX-302) — 엔진 몫.

노바 계산기 대화의 도구(calc_mcp.py — list_calcs·describe_calc·calculate)가 부른다. 엔진은
  ① 세션이 노바 계산기 대상(profile.calc_allowed — 소속 nova, 대상 `calc`·`calc:<slug>`)인지 보고
  ② Moonlet 서버 로컬 창구(`rc_local.py`의 `/calc/*`, 127.0.0.1 + 로컬 토큰 — 화면 보기 screen.py와 같은 길)에 대신 묻는다.
계산 API는 엔진이 따로 부르지 않는다 — 서버가 손 계산과 같은 길(같은 키·한도, 같은 입력·결과 보관)로 부른다.
"""

import asyncio

from . import profile
from . import screen as link
from .errors import EngineError

OPS = {"list_calcs": "list", "describe_calc": "describe", "calculate": "calculate"}
# 우리 집 부동산 대장(LEADER-1434, DV-16923) — 대상 `home_re`만. 서버 로컬 창구 /calc/home_*에 인자를 그대로 넘긴다
HOME_OPS = {"list_assets": "home_list", "save_asset": "home_save", "delete_asset": "home_delete", "save_household": "home_household",
            "read_article": "home_article"}  # 기사 링크 읽기(2단계 기사 해설, DV-16924) — 원문은 저장하지 않는다


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 집주인에게 전한다."""
    engine._live_turn(sid, turn_id)
    s = engine.store.session(sid)
    if not s or not profile.calc_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 부동산 계산기를 쓸 수 없다"}
    if op in HOME_OPS:
        if not profile.home_re_allowed(s["scope"], s["scope_target"]):
            return {"ok": False, "error": "이 대화는 우리 집 부동산 대장을 쓸 수 없다"}
        body = {"args": {k: v for k, v in (args or {}).items() if k != "values"}}
        path = HOME_OPS[op]
    else:
        path = OPS.get(op)
        if path is None:
            return {"ok": False, "error": "op는 list_calcs·describe_calc·calculate·list_assets·save_asset·delete_asset·save_household다"}
        values = args.get("values") or {}
        if not isinstance(values, dict):
            return {"ok": False, "error": "values는 {칸 이름: 값} 꼴이어야 한다"}
        body = {"slug": str(args.get("slug") or "")[:40], "values": values}
    try:
        out = await asyncio.to_thread(link.request, engine.cfg.rc_url, engine.cfg.rc_token_file, "POST", f"/calc/{path}", body)
    except EngineError as e:
        return {"ok": False, "error": f"계산기 서버에 묻지 못했다 — {e.detail}. 집주인에게 그대로 알려라"}
    data = (out or {}).get("data") or {}
    return data if "ok" in data else {"ok": True, **data}
