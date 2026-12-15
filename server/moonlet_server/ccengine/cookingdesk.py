"""요리 훅 `/v1/hook/cooking`(집주인 지시 LEADER-1358, 명세 UX-432) — 엔진 몫.

노바 요리 대화의 도구(cooking_mcp.py)가 부른다. 엔진은
  ① 세션이 노바 요리 대상(profile.cooking_allowed — 소속 nova, 대상 `cooking`·`cooking:<레시피 번호>`)인지 보고
  ② 쓰기(add_shopping)는 owner_said가 이 대화의 집주인 메시지에 실제로 있어야 넘긴다(생일·기념일 peopledesk와 같은 확인 꼴)
  ③ Moonlet 서버 로컬 창구(`rc_local.py`의 `/cooking/*`)에 세션 대상을 그대로 넘긴다 — 장보기는 요리 화면 버튼과 같은 서버 함수로 든다.
"""

import asyncio

from . import profile
from . import screen as link
from .cooking_mcp import OPS, WRITE_OPS
from .errors import EngineError
from .newsconf import said_recently

ARGS_MAX = 5_000  # 도구 인자 JSON 글자 수 한도(재료 이름 60개면 넉넉하다)


def _said_error(engine, sid: int, args: dict) -> str | None:
    said = " ".join(str(args.get("owner_said") or "").split())[:500]
    if not said:
        return "owner_said(이 대화에서 집주인이 확인한 말, 원문 그대로)를 줘라 — 넣을 줄을 먼저 보이고 물어라"
    if not said_recently(engine.store, sid, said, recent=None):
        return "owner_said가 이 대화의 집주인 메시지에 없다 — 실제로 쓴 말을 원문 그대로 넣어라. 아직 확인하지 않았으면 부르지 말고 먼저 물어라"
    return None


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 그대로 전한다."""
    engine._live_turn(sid, turn_id)
    s = engine.store.session(sid)
    if not s or not profile.cooking_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 레시피북을 볼 수 없다"}
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    if not isinstance(args, dict) or len(str(args)) > ARGS_MAX:
        return {"ok": False, "error": "인자가 너무 길거나 꼴이 틀렸다"}
    if op in WRITE_OPS and (bad := _said_error(engine, sid, args)):
        return {"ok": False, "error": bad}
    body = {"target": s["scope_target"], "args": args}
    try:
        out = await asyncio.to_thread(link.request, engine.cfg.rc_url, engine.cfg.rc_token_file, "POST", f"/cooking/{op}", body)
    except EngineError as e:
        return {"ok": False, "error": f"요리 서버에 묻지 못했다 — {e.detail}. 그대로 알려라"}
    data = (out or {}).get("data") or {}
    return data if "ok" in data else {"ok": True, **data}
