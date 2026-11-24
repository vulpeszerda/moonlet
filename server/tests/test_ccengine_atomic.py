"""엔진의 상태·이벤트 기록과 예약 복구(#574 2단계).

- `_state`·`_end`는 상태와 그 이벤트를 한 트랜잭션에 쓴다. 이벤트는 commit에 성공한 뒤에만 seq 순서대로 구독자에게 간다.
- 한 번짜리 예약은 차례를 가져간 뒤 세션을 못 열면(실패·그 사이 엔진 꺼짐) 다음 분에 다시 열고, 두 번 열지 않는다.
엔진을 띄우지 않고 Engine·Store만 만들어 본다(세션의 첫 메시지 보내기는 가짜로 바꾼다 — 턴을 돌리지 않는다)."""

import asyncio
import sqlite3
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest

from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.ccengine.runner import Engine, Turn
from moonlet_server.ccengine.store import Store


@pytest.fixture
def cfg(tmp_path):
    return EngineConfig(data_dir=tmp_path / "data/cc", token_file=tmp_path / "token", worktrees_dir=tmp_path / "worktrees",
                        repo_root=tmp_path, forbidden_roots=[tmp_path / "srv"], claude_bin=f"{sys.executable} -c pass")


def make_engine(cfg, monkeypatch) -> Engine:
    e = Engine(cfg, Store(cfg.data_dir / "engine.db"), "hook-token")
    monkeypatch.setattr(e, "send_message", lambda sid, text, files=None, cid=None, origin="": True)  # 턴은 돌리지 않는다
    return e


@pytest.fixture
def eng(cfg, monkeypatch):
    e = make_engine(cfg, monkeypatch)
    yield e
    e.store.close()


def subscribe(e: Engine) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue()
    e.subscribers.add(q)
    return q


def drained(q: asyncio.Queue) -> list[dict]:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


@contextmanager
def failing(piece: str) -> Iterator[None]:
    """안에서 `piece`가 든 SQL을 실행하려 하면 실패한다(그 앞 쓰기는 이미 했다)."""
    real = Store._q

    def q(self, sql, args=()):
        if piece in sql:
            raise sqlite3.OperationalError(f"주입한 실패: {piece}")
        return real(self, sql, args)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Store, "_q", q)
        yield


def count(e: Engine, sql: str, args: tuple = ()) -> int:
    return e.store._q(f"SELECT COUNT(*) FROM {sql}", args).fetchone()[0]


def a_session(e: Engine, tmp_path) -> dict:
    path = tmp_path / "work/demo"
    path.mkdir(parents=True, exist_ok=True)
    repo = e.store.add_repo("demo", str(path))
    return e.store.add_session(repo["id"], "t", None, None)


# ── 상태·이벤트 ──

def test_state_and_its_event_are_written_together(eng, tmp_path):
    """state 줄 쓰기가 실패하면 상태도 그대로다 — running만 남고 state 줄이 없는 세션이 생기지 않는다."""
    s = a_session(eng, tmp_path)
    q = subscribe(eng)
    with failing("INSERT INTO cc_events"), pytest.raises(sqlite3.OperationalError):
        eng._state(s["id"], "running")
    assert eng.store.session(s["id"])["status"] == "idle" and count(eng, "cc_events") == 0 and drained(q) == []
    eng._state(s["id"], "running")
    assert eng.store.session(s["id"])["status"] == "running"
    assert [(x["kind"], x["data"]) for x in drained(q)] == [("state", {"status": "running"})]


@pytest.mark.parametrize("piece", ["INSERT OR REPLACE INTO cc_session_unread", "INSERT INTO cc_events"])
def test_turn_end_records_are_written_together(eng, tmp_path, piece):
    """턴 끝·안 읽음·turn_end 줄 중 하나가 실패하면 셋 다 없다."""
    s = a_session(eng, tmp_path)
    turn = Turn(session_id=s["id"], id=eng.store.add_turn(s["id"]))
    q = subscribe(eng)
    with failing(piece), pytest.raises(sqlite3.OperationalError):
        eng._end(turn, {"status": "ok"})
    assert count(eng, "cc_turns WHERE ended_at IS NOT NULL") == 0
    assert count(eng, "cc_session_unread") == 0 and count(eng, "cc_events") == 0 and drained(q) == []
    eng._end(turn, {"status": "ok"})
    assert count(eng, "cc_turns WHERE ended_at IS NOT NULL") == 1 and count(eng, "cc_session_unread") == 1
    assert [x["kind"] for x in drained(q)] == ["turn_end"]


def test_events_go_out_only_after_commit_and_never_after_rollback(eng, tmp_path):
    s = a_session(eng, tmp_path)
    q = subscribe(eng)
    with pytest.raises(RuntimeError), eng._atomic():
        eng.emit(s["id"], None, "notice", {"text": "되돌릴 줄"})
        raise RuntimeError("중간 실패")
    assert drained(q) == [] and count(eng, "cc_events") == 0  # 되돌린 줄은 저장도 발행도 안 됨
    with eng._atomic():
        eng.emit(s["id"], None, "notice", {"text": "하나"})
        with eng._atomic():  # 겹치면 바깥에 합쳐진다
            eng.emit(s["id"], None, "notice", {"text": "둘"})
        assert drained(q) == []  # 아직 commit 전
    out = drained(q)
    assert [x["data"]["text"] for x in out] == ["하나", "둘"] and out[0]["seq"] < out[1]["seq"]
    eng.emit(s["id"], None, "notice", {"text": "셋"})  # 트랜잭션 밖은 바로
    assert [x["data"]["text"] for x in drained(q)] == ["셋"]


def test_event_committed_but_not_sent_is_replayed_by_seq(eng, tmp_path, monkeypatch):
    """commit 뒤 보내기 전에 엔진이 멈춰도(보내기 실패로 흉내) 줄은 DB에 있다 — 다시 붙는 구독자가 since로 받는다."""
    s = a_session(eng, tmp_path)
    before = eng.store.seq_bounds()[1]

    def crash(line):
        raise KeyboardInterrupt

    monkeypatch.setattr(eng, "_push", crash)
    with pytest.raises(KeyboardInterrupt):
        eng._state(s["id"], "running")
    assert [(x["kind"], x["data"]) for x in eng.store.events_after(before)] == [("state", {"status": "running"})]
    assert eng.store.session(s["id"])["status"] == "running"


def test_events_from_many_threads_go_out_in_seq_order(eng, tmp_path):
    """스트림은 이미 보낸 seq 이하를 버린다 — 여러 스레드가 함께 내보내도 구독자는 seq 오름차순으로 받아야 줄을 잃지 않는다."""
    s = a_session(eng, tmp_path)
    seen: list[int] = []
    lock = threading.Lock()

    class Q:
        def put_nowait(self, line):
            with lock:
                seen.append(line["seq"])

    eng.subscribers.add(Q())

    def work(n):
        for i in range(150):
            if i % 3:
                eng.emit(s["id"], None, "notice", {"text": f"{n}-{i}"})
            else:
                eng._state(s["id"], "running" if i % 2 else "idle")

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(seen) == 600 and seen == sorted(seen)


# ── 한 번짜리 예약 복구 ──

def once(e: Engine, tmp_path, at: datetime) -> dict:
    path = tmp_path / "work/demo"
    path.mkdir(parents=True, exist_ok=True)
    repo = e.store.repo_by_path(str(path)) or e.store.add_repo("demo", str(path))
    return e.store.add_schedule(repo["id"], "농담", "", "#text 농담 하나", None, None, 1, once_at=at.timestamp())


def opened_by(e: Engine, sc: dict) -> int:
    return count(e, "cc_schedule_runs WHERE schedule_id=? AND manual=0", (sc["id"],))


def test_failed_once_schedule_is_retried_next_minute_once(eng, tmp_path):
    t = datetime(2026, 11, 17, 9, 0, 30)
    sc = once(eng, tmp_path, t - timedelta(minutes=1))
    with failing("INSERT INTO cc_session_backends"):  # 세션 만들기가 실패
        assert eng.run_due(t) == []
    assert count(eng, "cc_sessions") == 0 and opened_by(eng, sc) == 0
    assert eng.run_due(t) == []  # 같은 분에는 다시 안 함
    opened = eng.run_due(t + timedelta(minutes=1))
    assert len(opened) == 1 and opened_by(eng, sc) == 1 and eng.store.schedule_of_session(opened[0]) == sc["id"]
    assert eng.run_due(t + timedelta(minutes=2)) == [] and eng.run_due(t + timedelta(hours=3)) == []
    assert count(eng, "cc_sessions") == 1


def test_session_and_run_record_are_one_transaction(eng, tmp_path):
    """실행 기록 쓰기가 실패하면 세션도 없다 — 기록 없는 세션이 남아 다음 분에 또 열리지(겹치지) 않는다."""
    t = datetime(2026, 11, 17, 9, 0, 30)
    sc = once(eng, tmp_path, t)
    with failing("INSERT INTO cc_schedule_runs"):
        assert eng.run_due(t) == []
    assert count(eng, "cc_sessions") == 0
    assert len(eng.run_due(t + timedelta(minutes=1))) == 1 and count(eng, "cc_sessions") == 1 and opened_by(eng, sc) == 1


def test_engine_stopped_between_claim_and_session_opens_after_restart(cfg, tmp_path, monkeypatch):
    """차례만 가져가고 엔진이 꺼졌다(세션 없음). 같은 DB로 다시 켠 엔진은 다음 분에 한 번 연다."""
    t = datetime(2026, 11, 17, 9, 0, 30)
    a = make_engine(cfg, monkeypatch)
    sc = once(a, tmp_path, t)
    assert a.store.claim_once(sc["id"], t.replace(second=0).timestamp())
    a.store.close()
    b = make_engine(cfg, monkeypatch)
    assert b.run_due(t) == []  # 같은 분은 앞선 엔진 몫(겹친 호출로 본다)
    assert len(b.run_due(t + timedelta(minutes=1))) == 1 and b.run_due(t + timedelta(minutes=2)) == []
    assert opened_by(b, sc) == 1
    b.store.close()


def test_old_claim_without_session_is_not_reopened(eng, tmp_path):
    """하루가 넘은 차례는 다시 열지 않는다 — 이 고침 전에 묻힌 오래된 실패가 갑자기 열리지 않게."""
    t = datetime(2026, 11, 17, 9, 0, 30)
    sc = once(eng, tmp_path, t - timedelta(days=3))
    assert eng.store.claim_once(sc["id"], (t - timedelta(days=2)).replace(second=0).timestamp())
    assert eng.run_due(t) == [] and count(eng, "cc_sessions") == 0


def test_manual_run_does_not_use_up_the_once_schedule(eng, tmp_path):
    t = datetime(2026, 11, 17, 9, 0, 30)
    sc = once(eng, tmp_path, t)
    eng.run_schedule_now(sc["id"])  # 지금 한 번(손으로)
    assert len(eng.run_due(t)) == 1 and eng.run_due(t + timedelta(minutes=1)) == []
    assert count(eng, "cc_sessions") == 2


def test_one_failing_schedule_does_not_stop_the_others(eng, tmp_path):
    t = datetime(2026, 11, 17, 9, 0, 30)
    bad, good = once(eng, tmp_path, t), once(eng, tmp_path, t)
    real = Engine._open_scheduled

    def open_(self, sc, manual, **kw):
        if sc["id"] == bad["id"]:
            raise RuntimeError("주입한 실패")
        return real(self, sc, manual, **kw)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Engine, "_open_scheduled", open_)
        assert len(eng.run_due(t)) == 1 and opened_by(eng, good) == 1 and opened_by(eng, bad) == 0
    assert len(eng.run_due(t + timedelta(minutes=1))) == 1 and opened_by(eng, bad) == 1
