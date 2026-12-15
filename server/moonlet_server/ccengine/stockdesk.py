"""주식 훅 `/v1/hook/stock`(집주인 지시 LEADER-1141, 화면 UX-334) — 엔진 몫.

노바 주식 대화의 도구(stock_mcp.py)가 부른다. 엔진은
  ① 세션이 노바 주식 대상(profile.stock_allowed — 소속 nova, 대상 `stock`·`stock:<종목 코드>`)인지 보고
  ② Moonlet 서버 로컬 창구(`rc_local.py`의 `/stock/*`, 127.0.0.1 + 로컬 토큰 — 계산기 calcdesk.py와 같은 길)에 대신 묻는다.
토스는 엔진이 따로 부르지 않는다. 주문을 보내는 op는 없다 — draft_order는 초안만(확정은 앱 확인 화면 + 지문),
draft_mandate도 위임장 초안만(서명은 앱 위임장 화면 + 지문, 실행은 서버 실행기 → 검사기).
관심 종목 넣기·빼기(watchlist_add·remove, LEADER-1356)는 owner_said가 이 대화의 사람 메시지에 있어야 넘긴다.
"""

import asyncio

from . import profile
from . import screen as link
from .errors import EngineError
from .newsconf import said_recently
from .stock_mcp import OPS, WRITE_OPS

_KEYS = {"text": 50, "symbol": 20, "side": 4, "order_type": 6, "price": 30, "status": 6,
         # 위임장 초안(draft_mandate) — 서명·고치기·넓히기 op는 없다
         "sides": 4, "max_quantity": 12, "price_min": 30, "price_max": 30, "day_count": 12, "day_amount": 30, "until": 10, "owner_said": 500,
         "count": 3,  # 뉴스 기사 수(news, LEADER-1175)·공시 수(filings)
         "days": 4,  # 과거 주가 기간(price_history, LEADER-1284)
         "year": 4, "order_id": 200,  # 실현손익 연도(realized_pnl)·취소·정정할 토스 주문 번호(draft_cancel·draft_modify, LEADER-1354)
         "kind": 8, "value": 30, "month": 7}  # 가격 알림 종류·값(draft_alert)·일정 달(schedule, LEADER-1354 8·10번)


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 집주인에게 전한다."""
    engine._live_turn(sid, turn_id)
    s = engine.store.session(sid)
    if not s or not profile.stock_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 주식 정보를 볼 수 없다"}
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    if op in WRITE_OPS:  # 관심 종목 넣기·빼기(LEADER-1356) — peopledesk와 같은 확인 꼴
        said = " ".join(str(args.get("owner_said") or "").split())[:500]
        if not said:
            return {"ok": False, "error": "owner_said(이 대화에서 집주인이 한 말, 원문 그대로)를 줘라"}
        if not said_recently(engine.store, sid, said, recent=None):
            return {"ok": False, "error": "owner_said가 이 대화의 사람 메시지에 없다 — 실제로 쓴 말을 원문 그대로 넣어라"}
    body = {k: str(args[k])[:n] for k, n in _KEYS.items() if args.get(k) not in (None, "")}
    if "quantity" in args:
        body["quantity"] = str(args["quantity"])[:12]
    try:
        out = await asyncio.to_thread(link.request, engine.cfg.rc_url, engine.cfg.rc_token_file, "POST", f"/stock/{op}", body)
    except EngineError as e:
        return {"ok": False, "error": f"주식 서버에 묻지 못했다 — {e.detail}. 집주인에게 그대로 알려라"}
    data = (out or {}).get("data") or {}
    return data if "ok" in data else {"ok": True, **data}
