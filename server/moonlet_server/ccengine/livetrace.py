"""그리핀 답 흘림 디버그 기록(LEADER-878): 답이 "한 번에 퍽" 뜰 때 어디서 몰렸는지 가린다.

한 줄 = JSON 하나, `<data_dir>/live-trace.jsonl`. MAX_BYTES를 넘으면 `.1`로 한 번 밀어 두 파일만 남는다(합쳐 1MB 안).
- `start`: 턴이 시작된 때.
- `live`: 엔진이 `live` 신호를 보낸 때(0.5초에 한 번까지) — 그때 흘리는 중인 답 글자 수.
- `get`: 서버가 세션 화면을 그리려 `/v1/sessions/{sid}`를 받아 간 때 — 그때 내준 흘리는 중인 답 글자 수.
  턴이 끝난 뒤 AFTER_END초 안의 `get`도 남긴다(글자 수 없음 = 도는 턴이 없어 대화 기록의 완성본으로 그림).
- `end`: 턴이 끝난 때(모든 backend — 턴이 빠진 뒤 오는 `live` 신호로 안다).
`el`은 턴 시작부터 초. 앱이 실제로 받은 시각은 `get`에 서버→앱 길(웹소켓 알림·HTTP) 시간이 더해진 것이다.
보기 명령은 엔진 DB `cc_events`의 `text`(완성본 한 덩어리 — 이때 흘리던 글은 비고 완성본으로 바뀐다)·`turn_end`를 함께 읽기만 한다.

보기: `python3 -m moonlet_server.ccengine.livetrace <세션> [턴]` (턴을 빼면 그 세션의 마지막 기록 턴)
"""

import json
import sqlite3
import sys
import time
from pathlib import Path

MAX_BYTES = 512 * 1024
FILE = "live-trace.jsonl"
AFTER_END = 60.0  # 턴 끝 뒤 이만큼은 get을 남긴다 — 완성본으로 바뀌는 때를 보려고


class LiveTrace:
    def __init__(self, data_dir: Path):
        self.path = data_dir / FILE
        self.cur: dict = {}  # 세션 → 도는 턴(Turn)
        self.ended: dict[int, tuple[int, float, float]] = {}  # 세션 → (턴, 턴 시작, 끝난 때)

    def _write(self, ev: str, sid: int, tid: int, started: float, n: int | None, **extra) -> None:
        now = time.time()
        rec = {"at": round(now, 3), "ev": ev, "s": sid, "t": tid, "el": round(now - started, 3), "n": n, **extra}
        try:
            if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                self.path.replace(self.path.with_name(FILE + ".1"))
            with self.path.open("a") as f:
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        except OSError:
            pass  # 디버그 기록이 답을 막지 않는다

    def start(self, sid: int, turn) -> None:
        self.cur[sid] = turn
        self._write("start", sid, turn.id, turn.started, 0)

    def live(self, sid: int, turn, rev: int) -> None:
        if turn is not None:
            self.cur[sid] = turn
            self._write("live", sid, turn.id, turn.started, len(turn.text), rev=rev)
        elif (t := self.cur.pop(sid, None)) is not None:
            self._write("end", sid, t.id, t.started, len(t.text))
            self.ended[sid] = (t.id, t.started, time.time())

    def get(self, sid: int, turn) -> None:
        if turn is not None:
            self._write("get", sid, turn.id, turn.started, len(turn.text))
        elif (last := self.ended.get(sid)) is not None:
            if time.time() - last[2] > AFTER_END:
                del self.ended[sid]
            else:
                self._write("get", sid, last[0], last[1], None)


def read(path: Path, sid: int, turn: int | None) -> list[dict]:
    rows = []
    for p in (path.with_name(FILE + ".1"), path):
        if p.exists():
            for ln in p.read_text().splitlines():
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("s") == sid:
                    rows.append(r)
    if turn is None and rows:
        turn = rows[-1]["t"]
    return [r for r in rows if r["t"] == turn]


def db_rows(db: Path, turn: int) -> list[dict]:
    """엔진 DB의 그 턴 `text`·`turn_end` 줄(읽기만) — 시작 시각은 cc_turns.started_at."""
    if not db.exists():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT started_at FROM cc_turns WHERE id=?", (turn,)).fetchone()
        if row is None:
            return []
        out = []
        for at, kind, data in con.execute(
                "SELECT at, kind, data FROM cc_events WHERE turn_id=? AND kind IN ('text','turn_end') ORDER BY seq", (turn,)):
            n = len(json.loads(data).get("text") or "") if kind == "text" else None
            out.append({"at": at, "ev": "db:" + kind, "el": round(at - row[0], 3), "n": n})
        return out
    finally:
        con.close()


def table(rows: list[dict]) -> str:
    out = ["  턴 시작부터(초)  무엇          글자 수  앞 같은 줄보다"]
    prev: dict[str, int] = {}
    for r in rows:
        n, ev = r["n"], r["ev"]
        grow = f"+{n - prev[ev]}" if n is not None and ev in prev else ""
        if n is not None:
            prev[ev] = n
        shown = "완성본" if n is None and ev == "get" else "" if n is None else n
        out.append(f"  {r['el']:>10.2f}      {ev:<12}  {shown:>6}  {grow}")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    from .config import EngineConfig

    if not argv or not argv[0].isdigit():
        print(__doc__)
        return 2
    sid, turn = int(argv[0]), int(argv[1]) if len(argv) > 1 else None
    data_dir = EngineConfig.from_env().data_dir
    rows = read(data_dir / FILE, sid, turn)
    turn = rows[0]["t"] if rows else turn
    if turn is None:
        print("기록 없음")
        return 1
    rows = sorted(rows + db_rows(data_dir / "engine.db", turn), key=lambda r: r["at"])
    if not rows:
        print("기록 없음")
        return 1
    print(f"세션 {sid} · 턴 {turn}")
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
