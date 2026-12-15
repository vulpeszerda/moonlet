"""파일 노바 훅 `/v1/hook/files`(집주인 지시 LEADER-1361 3번, 명세 UX-434) — 엔진 몫.

노바 파일 대화의 도구(files_mcp.py)가 부른다. 엔진은
  ① 세션이 노바 파일 대상(profile.files_allowed — 소속 nova, 대상 `files` · `files:dir|file:<기기>:<경로>`)인지 보고
  ② 쓰기(rename·move·trash·mkdir)는 owner_said가 이 대화의 **가장 최근** 집주인 메시지에 실제로 있어야 넘긴다
     (생일 peopledesk와 같은 확인 꼴이되 더 좁게 — "한 번 확인 = 그 계획 그대로만", 계획이 바뀌어 다시 보였으면 다시 확인받아야 한다)
  ③ Moonlet 서버 로컬 창구(`rc_local.py`의 `/files/*`)에 세션 대상을 그대로 넘긴다 — 서버가 파일 화면과 같은 길로 다룬다.
"""

import asyncio

from . import profile
from . import screen as link
from .errors import EngineError
from .files_mcp import BUNDLE, BUNDLE_WAIT, COMPARE, FILE_OPS, FIND_PER_TURN, OPS, PATHS_MAX, READ_TEXT_MAX, SAID_OPS
from .newsconf import _norm, said_recently

ARGS_MAX = 600_000  # 도구 인자 글자 수 한도(경로 4096자 × 100개 + 여유)
READ_WAIT = 150.0  # 파일 읽기(zip 진단 등)는 서버가 90초까지 읽는다 — 그보다 넉넉히
_finds: dict[tuple[int, int], int] = {}  # (세션, 턴) → 이 답에서 부른 find 수(UX-435 — 한 답에 5번까지)
_FINDS_KEEP = 500
SCAN_WAIT = 90.0  # storage_scan: 서버가 60초까지 훑고(기기는 70초까지 기다린다) 답할 여유
_reads: dict[tuple, int] = {}  # (세션, 턴, 기기, 경로) → 이 답에서 읽은 글 바이트(UX-435 3절 — 한 파일 1MB까지)


def _pointed(engine, sid: int, path: str) -> bool:
    """why=pointed의 근거: 경로가 이 대화의 '보던 화면'(user 줄 seen — 고른 파일 목록 포함)에 있거나,
    집주인 메시지에 그 경로·파일 이름(확장자 빼고도)이 있다. 앱이 대신 보낸 말(origin)은 집주인 말로 치지 않는다."""
    p = str(path or "").strip()
    name = p.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if not name:
        return False
    stem = name.rsplit(".", 1)[0] if "." in name[1:] else name
    events = engine.store.events_of(sid, ("user",))
    seen = [str(e["data"].get("seen") or "").lower() for e in events]
    said = [_norm(e["data"].get("text")).lower() for e in events if not e["data"].get("origin")]
    low_p, low_n, low_s = p.lower(), name.lower(), _norm(stem).lower()
    if any(low_p in s or low_n in s for s in seen if s):
        return True
    return any(low_p in t or low_n in t or (len(low_s) >= 2 and low_s in t) for t in said)


def _why(engine, sid: int, args: dict) -> str:
    return "pointed" if args.get("why") == "pointed" and _pointed(engine, sid, str(args.get("path") or "")) else "self"


def _read_key(sid: int, turn_id: int, args: dict) -> tuple:
    if len(_reads) >= _FINDS_KEEP * 4:
        for old in list(_reads)[:_FINDS_KEEP * 2]:
            _reads.pop(old, None)
    return (sid, turn_id, str(args.get("target") or ""), str(args.get("path") or ""))


def _find_spent(sid: int, turn_id: int) -> bool:
    """이번 find가 한 답 한도를 넘는가. 넘지 않으면 센다."""
    key = (sid, turn_id)
    if _finds.get(key, 0) >= FIND_PER_TURN:
        return True
    if key not in _finds and len(_finds) >= _FINDS_KEEP:
        for old in list(_finds)[:_FINDS_KEEP // 2]:
            _finds.pop(old, None)
    _finds[key] = _finds.get(key, 0) + 1
    return False


def _said_error(engine, sid: int, args: dict) -> str | None:
    said = " ".join(str(args.get("owner_said") or "").split())[:500]
    if not said:
        return "owner_said(정리 계획을 보인 뒤 집주인이 확인한 말, 원문 그대로)를 줘라 — 계획을 먼저 보이고 물어라"
    if not said_recently(engine.store, sid, said, recent=1):
        return ("owner_said가 가장 최근 집주인 메시지에 없다 — 계획을 보인 바로 뒤 집주인이 확인한 말을 원문 그대로 넣어라. "
                "아직 확인받지 않았거나 계획이 바뀌었으면 부르지 말고 계획을 다시 보여 물어라")
    return None


async def call(engine, sid: int, turn_id: int, op: str, args: dict) -> dict:
    """훅 본체. 거절·실패는 {ok: False, error} — 노바가 그 글을 그대로 전한다."""
    engine._live_turn(sid, turn_id)
    s = engine.store.session(sid)
    if not s or not profile.files_allowed(s["scope"], s["scope_target"]):
        return {"ok": False, "error": "이 대화는 파일을 다룰 수 없다"}
    if op not in OPS:
        return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    if not isinstance(args, dict) or len(str(args)) > ARGS_MAX:
        return {"ok": False, "error": "인자가 너무 길거나 꼴이 틀렸다"}
    if isinstance(args.get("paths"), list) and len(args["paths"]) > PATHS_MAX:
        return {"ok": False, "error": f"한 번에 {PATHS_MAX}건까지다 — 계획을 나눠 보이고 다시 확인받아라"}
    if isinstance(args.get("items"), list) and len(args["items"]) > PATHS_MAX:
        return {"ok": False, "error": f"한 번에 {PATHS_MAX}개까지 묶는다 — 계획을 줄여 다시 보이고 확인받아라"}
    if op in SAID_OPS and (bad := _said_error(engine, sid, args)):
        return {"ok": False, "error": bad}
    if op == "find" and _find_spent(sid, turn_id):
        return {"ok": False, "error": f"한 답에서 find는 {FIND_PER_TURN}번까지다 — 지금까지 찾은 것으로 답하고, 못 찾았으면 그렇다고 말해라"}
    # 읽을 폴더 규칙의 why(UX-435 1절): 노바가 pointed라 해도 근거가 대화에 없으면 self — 서버는 엔진이 정한 값만 본다
    if op in FILE_OPS:
        args = {**args, "why": _why(engine, sid, args)}
    elif op == COMPARE:
        args = {**args, **{k: {**v, "why": _why(engine, sid, v)} for k in ("a", "b") if isinstance(v := args.get(k), dict)}}
    key = _read_key(sid, turn_id, args) if op == "read" else None
    if key and _reads.get(key, 0) >= READ_TEXT_MAX:
        return {"ok": False, "error": f"이 답에서 이 파일은 글 {READ_TEXT_MAX // 1024 // 1024}MB까지 읽었다 — 더 읽지 말고 읽은 데까지로 답하고, "
                                      "'앞 N쪽만 요약했어요'처럼 어디까지 읽었는지 밝혀라"}
    # session: 이 휴대폰 파일(local) 읽기는 이 대화를 열어 둔 앱이 읽어 넘긴다 — 서버가 그 기기를 찾는다(LEADER-1360)
    body = {"target": s["scope_target"], "args": args, "session": sid}
    wait = (BUNDLE_WAIT if op == BUNDLE else READ_WAIT if op in FILE_OPS or op == COMPARE
            else SCAN_WAIT if op == "storage_scan" else link.TIMEOUT)
    try:
        out = await asyncio.to_thread(link.request, engine.cfg.rc_url, engine.cfg.rc_token_file, "POST", f"/files/{op}", body, wait)
    except EngineError as e:
        return {"ok": False, "error": f"Moonlet 서버에 묻지 못했다 — {e.detail}. 그대로 알려라"}
    data = (out or {}).get("data") or {}
    if key and isinstance(data.get("text"), str):
        _reads[key] = _reads.get(key, 0) + len(data["text"].encode())
    return data if "ok" in data else {"ok": True, **data}
