"""생일·기념일 훅 `/v1/hook/people`(집주인 지시 LEADER-1344, 결정 UP-397, 명세 DV-13627 6절) — 엔진 몫.

노바 생일·기념일 대화의 도구(people_mcp.py)가 부른다. 엔진은
  ① 세션이 노바 생일·기념일 대상(profile.people_allowed — 소속 nova, 대상 `people:u<사람>[:<카드>]`)인지 보고
  ② 쓰기(save_person·delete_person·save_tone·delete_tone)는 owner_said가 이 대화의 사람 메시지에 실제로 있어야 넘긴다
     (롤플레이 rpdesk·tf send와 같은 확인 꼴 — 가족 대화도 그 세션에 글을 넣는 사람은 그 가족뿐이다, 서버 nova_guest)
  ③ Moonlet 서버 로컬 창구(`rc_local.py`의 `/people/*`)에 세션 대상을 그대로 넘긴다 — 서버가 그 사람 목록만 다룬다.
"""

import asyncio

from . import profile
from . import screen as link
from .errors import EngineError
from .newsconf import said_recently
from .people_mcp import OPS, WRITE_OPS

ARGS_MAX = 20_000  # 도구 인자 JSON 글자 수 한도(말투 예시 2천 자 + 날 6개면 넉넉하다)


def _said_error(engine, sid: int, args: dict) -> str | None:
    said = " ".join(str(args.get("owner_said") or "").split())[:500]
    if not said:
        return "owner_said(이 대화에서 사람이 확인한 말, 원문 그대로)를 줘라 — 바뀔 내용을 전/후로 보이고 먼저 물어라"
    if not said_recently(engine.store, sid, said, recent=None):
        return "owner_said가 이 대화의 사람 메시지에 없다 — 실제로 쓴 말을 원문 그대로 넣어라. 아직 확인하지 않았으면 부르지 말고 먼저 물어라"
    return None


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 그대로 전한다."""
    engine._live_turn(sid, turn_id)
    s = engine.store.session(sid)
    if not s or not profile.people_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 생일·기념일 목록을 볼 수 없다"}
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    if not isinstance(args, dict) or len(str(args)) > ARGS_MAX:
        return {"ok": False, "error": "인자가 너무 길거나 꼴이 틀렸다"}
    if op in WRITE_OPS and (bad := _said_error(engine, sid, args)):
        return {"ok": False, "error": bad}
    body = {"target": s["scope_target"], "args": args}
    try:
        out = await asyncio.to_thread(link.request, engine.cfg.rc_url, engine.cfg.rc_token_file, "POST", f"/people/{op}", body)
    except EngineError as e:
        return {"ok": False, "error": f"생일·기념일 서버에 묻지 못했다 — {e.detail}. 그대로 알려라"}
    data = (out or {}).get("data") or {}
    return data if "ok" in data else {"ok": True, **data}
