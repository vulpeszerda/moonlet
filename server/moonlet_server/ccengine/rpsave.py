"""롤플레이 디렉터 단계 ④ — 평행세계(세이브·불러오기·내 말풍선에서 갈라 내기)와 디렉터 패널(집주인 지시 LEADER-1409,
설계 AR-67, 화면 UX 명세 DV-14883 · 집주인 결정 UP-429 "A + 1").

- 세이브: 지금 장면(보이는 대화의 끝 seq·턴 번호·그 턴 답 첫 구절)과 롤플레이 설정·상태·로그를 `plays/<번호>/saves/<id>/`에 복사해 둔다
  (롤플레이 레포 `tools/rp.py save`). 대화 줄은 엔진 DB에 그대로 있으니 seq만 적는다.
- 불러오기·갈라 내기: 늘 새 롤플레이를 만든다. 원본 대화·`plays/<번호>/`·기억은 읽기만 한다.
  ① 새 그리핀 세션(같은 레포·backend·모델)을 만들고 ② 원본에서 그 지점 앞까지 보이던 내 말·답 줄을 새 세션에 옮겨 적고(화면에 시작 지점이 보이게)
  ③ `rp fork`가 새 `plays/<새 번호>/`를 원본(또는 세이브)에서 그 턴까지로 잘라 만든다(옮겨 적은 내 말의 옛 seq → 새 seq 표로).
  ④ 새 세션 첫 턴은 [다시 받기]처럼 옮겨 적은 대화를 맥락으로 붙여 새 대화로 시작한다(recover_pending = BRANCHED, runner._turn).
- 디렉터 패널: `play.md`의 `## 디렉터` 칸을 `rp director`로 읽고 그 값만 바꾼다(노바가 글로 고치는 칸과 같은 형식).
그 지점까지 보이던 대화 = 그 seq 앞 이벤트에 그 앞에 남은 [다시 받기]·[✎ 수정] 표지만 적용한 것(regen.shown) — 세이브 뒤에 원본을 고쳐도
세이브 때 보이던 대화 그대로다.
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import menus, regen
from .errors import EngineError

BRANCHED = 3  # cc_sessions.recover_pending: 갈라 낸 롤플레이 — 첫 턴에 옮겨 적은 대화를 맥락으로 붙인다(1 끊김 · 2 다시 엶)
BRANCH_NOTE = ("(Moonlet 안내) 이 롤플레이는 집주인이 앞 롤플레이의 턴 {turn}에서 갈라 낸 새 롤플레이다. 아래는 그 턴까지의 지난 대화"
               "(집주인·{who} 글만, 오래된 것부터)다. 이 대화에서 이어 맨 아래 집주인 말에 답해라.")
NOTICE = "「{title}」의 턴 {turn}에서 갈라 낸 롤플레이예요. 위 대화는 원래 롤플레이에서 옮겨 왔고, 원래 롤플레이는 그대로예요."
TITLE_MAX = 80
HEAD_MAX = 16  # 세이브 줄 머리의 "그 턴 답의 첫 구절" — 360dp에서 "턴 N · " 뒤 불러오기 버튼 옆에 들어가게
RP_TIMEOUT = 60
SAVE_ID = re.compile(r"s\d{10,16}")


def is_play(engine, sid: int) -> bool:
    """롤플레이 메뉴 세션(롤플레이 레포의 그리핀 세션)인가."""
    return engine.menu_of(sid) == menus.ROLEPLAY


def _play(engine, sid: int, what: str, busy_check: bool = True) -> tuple[dict, Path]:
    """열린 롤플레이 세션 → (세션 줄, 레포 뿌리). 아니면 그 이유로 EngineError. 답 만드는 중이면(busy_check) 409."""
    if not is_play(engine, sid):
        raise EngineError("not_roleplay", "롤플레이 대화가 아니에요", 400)
    engine._rewind_backend(sid, what, busy_check=busy_check)  # 끝난 세션·되감지 못하는 backend·답 만드는 중이면 거절
    s = engine._session(sid)
    root = Path((engine.store.repo(s["repo_id"]) or {}).get("path") or "")
    if not (root / "tools" / "rp.py").is_file():
        raise EngineError("no_rp", "롤플레이 레포에 tools/rp.py가 없어요", 500)
    return s, root


def _rp(root: Path, sid: int, *args: str) -> dict:
    """`tools/rp.py --session <sid> …` → JSON. 실패하면 rp가 낸 까닭으로 409."""
    try:
        r = subprocess.run([sys.executable, str(root / "tools" / "rp.py"), "--session", str(sid), *args],
                           capture_output=True, text=True, timeout=RP_TIMEOUT, cwd=str(root))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EngineError("rp_failed", f"롤플레이 도구를 돌리지 못했어요 — {e}", 500) from None
    if r.returncode != 0:
        why = (r.stderr or r.stdout).strip().splitlines()
        raise EngineError("rp_failed", (why[-1] if why else "롤플레이 도구가 실패했어요")[:200], 409)
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise EngineError("rp_failed", "롤플레이 도구가 이상한 답을 냈어요", 500) from None


def _said(e: dict) -> bool:
    """옮겨 적을 대화 줄 — 집주인 말(`!` 명령 아님)·캐릭터 답 글."""
    d = e.get("data") or {}
    if e["kind"] == "user":
        return not d.get("shell") and bool((d.get("text") or "").strip() or d.get("files") or (d.get("ooc") or "").strip())
    return e["kind"] == "text" and bool((d.get("text") or "").strip())


def visible(engine, sid: int, cut: int | None = None) -> list[dict]:
    """seq `cut` 앞에서 보이던 내 말·답 줄(seq 오름차순). cut 뒤에 남은 되감기 표지는 보지 않는다 — 그때 보이던 그대로."""
    evs = [e for e in engine.store.events_of(sid, ("user", "text", "regen")) if cut is None or (e.get("seq") or 0) < cut]
    return [e for e in regen.shown(evs) if _said(e)]


def answered(evs: list[dict]) -> list[tuple[dict, str]]:
    """끝난 턴(답이 붙은 내 말)마다 (그 내 말, 답 글) — rp 로그가 세는 턴과 같다(답 없는 내 말은 다음 말과 한 턴)."""
    out, cur, parts = [], None, []
    for e in evs + [None]:
        if e is None or e["kind"] == "user":
            if cur is not None and parts:
                out.append((cur, "\n\n".join(parts)))
            if e is not None and (cur is None or parts):
                cur, parts = e, []
            continue
        parts.append(e["data"]["text"].strip())
    return out


def head_of(answer: str) -> str:
    """답의 첫 구절 — 별표·따옴표를 걷고 첫 문장(넘치면 …)."""
    t = " ".join(re.sub(r"[*_\"“”'‘’]", "", answer).split())
    first = re.split(r"(?<=[.!?…~])\s", t, maxsplit=1)[0] if t else ""
    return first if len(first) <= HEAD_MAX else first[:HEAD_MAX - 1].rstrip() + "…"


def scene(engine, sid: int) -> dict:
    """지금 장면: {turn: 끝난 턴 수, cut: 이 장면 끝(마지막 보이는 줄 seq + 1), head: 마지막 답 첫 구절}."""
    evs = visible(engine, sid)
    turns = answered(evs)
    return {"turn": len(turns), "cut": (evs[-1]["seq"] + 1) if evs else 0, "head": head_of(turns[-1][1]) if turns else ""}


def busy(engine, sid: int) -> bool:
    return bool((sid in engine.tasks and not engine.tasks[sid].done()) or engine.pending.get(sid) or engine.waiting.get(sid))


# ── 세이브 ──

def saves(engine, sid: int) -> dict:
    """세이브 화면 데이터: {saves: [{id, turn, head, at}], turn: 지금 마지막 턴, busy: 답 만드는 중}."""
    s, root = _play(engine, sid, "세이브", busy_check=False)
    rows = _rp(root, sid, "saves")["saves"] if (root / "plays" / str(sid)).is_dir() else []
    return {"saves": [{k: r.get(k) for k in ("id", "turn", "head", "at")} for r in rows],
            "turn": scene(engine, sid)["turn"], "busy": busy(engine, sid), "title": s["title"]}


def save(engine, sid: int) -> dict:
    """[지금 장면 세이브 (턴 N)]. 답 만드는 중이면 409(앱은 버튼을 흐리게)."""
    _, root = _play(engine, sid, "세이브")
    now = scene(engine, sid)
    if not now["turn"] or not (root / "plays" / str(sid) / "play.md").is_file():
        raise EngineError("no_scene", "아직 세이브할 장면이 없어요. 첫 답을 받은 뒤에 남겨요", 409)
    return {"save": _rp(root, sid, "save", "--cut", str(now["cut"]), "--turn", str(now["turn"]), "--head", now["head"])}


def unsave(engine, sid: int, save_id: str, undo: bool = False) -> dict:
    """세이브 지우기(앱이 [되돌리기]를 보이는 동안은 표시만) · undo면 되살린다."""
    _, root = _play(engine, sid, "세이브", busy_check=False)
    if not SAVE_ID.fullmatch(save_id):
        raise EngineError("not_found", "그런 세이브가 없어요", 404)
    return {"save": _rp(root, sid, "unsave", save_id, *(["--undo"] if undo else []))}


def load(engine, sid: int, save_id: str) -> dict:
    """[불러오기] → 세이브한 장면에서 새 롤플레이. 원본은 답 만드는 중이어도 그대로라 막지 않는다."""
    _, root = _play(engine, sid, "불러오기", busy_check=False)
    row = next((r for r in _rp(root, sid, "saves")["saves"] if r.get("id") == save_id), None)
    if row is None:
        raise EngineError("not_found", "그런 세이브가 없어요", 404)
    return fork(engine, sid, int(row["cut"]), f"plays/{sid}/saves/{save_id}")


def branch(engine, sid: int, seq: int) -> dict:
    """내 말풍선 [⑂ 여기서 갈라 내기] → 그 말 직전 턴까지를 가진 새 롤플레이. 답 만드는 중이면 409."""
    _play(engine, sid, "갈라 내기")
    if not any(e["kind"] == "user" and e["seq"] == seq for e in visible(engine, sid)):
        raise EngineError("not_found", "이 메시지에서는 갈라 낼 수 없어요", 409)
    return fork(engine, sid, seq, f"plays/{sid}")


def fork(engine, sid: int, cut: int, src: str) -> dict:
    """새 롤플레이를 만든다 → {session: 요약, turn}. 원본 대화·파일은 읽기만 한다."""
    s, root = _play(engine, sid, "갈라 내기", busy_check=False)
    if not (root / src / "play.md").is_file():
        raise EngineError("no_scene", "아직 롤플레이 설정이 없어 갈라 낼 수 없어요. 첫 답을 받은 뒤에 해요", 409)
    evs = visible(engine, sid, cut)
    turn = len(answered(evs))
    title = f"{s['title']} · 턴 {turn}에서"
    if len(title) > TITLE_MAX:
        title = s["title"][:TITLE_MAX - len(f" · 턴 {turn}에서") - 1].rstrip() + "…" + f" · 턴 {turn}에서"
    new = engine.store.add_session(s["repo_id"], title, s["model"], s["effort"], s["backend"])
    nid = new["id"]
    seqmap: dict[int, int] = {}
    with engine._atomic():
        if s.get("workspace") in ("folder", "main") and not s.get("worktree_path"):  # 원본과 같은 작업 위치(롤플레이는 레포 폴더)
            engine.store.update_session(nid, workspace=s["workspace"])
        for e in evs:
            d = e.get("data") or {}
            if e["kind"] == "user":
                keep = {k: d[k] for k in ("text", "files", "ooc", "origin") if d.get(k)}
                ev = engine.emit(nid, None, "user", {"text": "", **keep, "queued": False})
                seqmap[e["seq"]] = ev["seq"]
            else:
                engine.emit(nid, None, "text", {"text": d["text"]})
        engine.emit(nid, None, "notice", {"text": NOTICE.format(title=s["title"], turn=turn), "branch": {"from": sid, "turn": turn}})
        engine.store.update_session(nid, recover_pending=BRANCHED)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(seqmap, f)
    try:
        _rp(root, nid, "fork", "--from", src, "--map", f.name)
    except EngineError:
        engine.store.update_session(nid, status="closed")  # 반쯤 만든 롤플레이는 보관함으로 — 원본은 그대로다
        raise
    finally:
        Path(f.name).unlink(missing_ok=True)
    return {"session": engine.summary(engine.store.session(nid)), "turn": turn}


def branch_context(engine, sid: int) -> str:
    """갈라 낸 롤플레이 첫 턴에 붙일 맥락 — 옮겨 적은 대화(갈라 낸 표시 줄 앞). 표시 줄이 없으면 ""."""
    mark = next((e for e in engine.store.events_of(sid, ("notice",)) if (e.get("data") or {}).get("branch")), None)
    if mark is None:
        return ""
    who = engine.backend(sid).label
    note = BRANCH_NOTE.format(turn=mark["data"]["branch"].get("turn", 0), who=who)
    return engine._history(sid, before=mark["seq"], who=who, note=note)


# ── 디렉터 패널 ──

def director(engine, sid: int, sets: dict | None = None) -> dict:
    """`## 디렉터` 칸 읽기(sets 없음) · 바꾸기({이름: 값 글}) → {director: 지금 값 전부, play: play.md가 있나, title}.
    보관된 롤플레이는 막는다(다시 시작한 뒤 쓴다). 답 만드는 중이어도 바꾼다 — 다음 턴부터 실린다."""
    s, root = _play(engine, sid, "디렉터", busy_check=False)
    args = [f"--set={k}={v}" for k, v in (sets or {}).items()]
    return {**_rp(root, sid, "director", *args), "title": s["title"]}
