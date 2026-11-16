"""엔진 DB(ccengine/store.py)의 원자성(#574 1단계): 여러 줄 쓰기 사이에 실패를 넣어도 반쯤 쓴 줄이 남지 않고,
여러 스레드가 함께 써도 서로의 트랜잭션에 끼지 않는다."""

import sqlite3
import threading

import pytest

from moonlet_server.ccengine.store import Store


@pytest.fixture
def st(tmp_path):
    s = Store(tmp_path / "engine.db")
    yield s
    try:
        s.close()
    except sqlite3.ProgrammingError:
        pass


def fail_on(st: Store, monkeypatch, piece: str) -> None:
    """`piece`가 든 SQL을 실행하려 하면 실패한다(그 앞 쓰기는 이미 했다)."""
    real = Store._q

    def q(self, sql, args=()):
        if piece in sql:
            raise sqlite3.OperationalError(f"주입한 실패: {piece}")
        return real(self, sql, args)

    monkeypatch.setattr(Store, "_q", q)


def count(st: Store, table: str) -> int:
    return st._q(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.mark.parametrize("piece", ["INSERT INTO cc_session_backends", "UPDATE cc_sessions"])
def test_add_session_leaves_nothing_when_a_step_fails(st, monkeypatch, piece):
    """backend·실행 이름 쓰기가 실패하면 세션 본체도 없다 — codex로 만들려던 세션이 claude로 남지 않는다."""
    repo = st.add_repo("moonlet", "/r")
    fail_on(st, monkeypatch, piece)
    with pytest.raises(sqlite3.OperationalError):
        st.add_session(repo["id"], "t", None, None, backend="codex")
    monkeypatch.undo()
    assert count(st, "cc_sessions") == 0 and count(st, "cc_session_backends") == 0
    s = st.add_session(repo["id"], "t", None, None, backend="codex")  # 실패 뒤에도 연결은 쓸 수 있다
    assert s["backend"] == "codex" and s["claude_name"] == f"moonlet-{s['id']}"


@pytest.mark.parametrize("piece", ["cc_schedule_state", "cc_schedule_once", "cc_schedule_backends"])
def test_delete_schedule_is_all_or_nothing(st, monkeypatch, piece):
    repo = st.add_repo("moonlet", "/r")
    sch = st.add_schedule(repo["id"], "아침", "", "p", None, None, 1, once_at=100.0, backend="codex")
    st.set_schedule_paused(sch["id"], True)
    fail_on(st, monkeypatch, f"DELETE FROM {piece}")
    with pytest.raises(sqlite3.OperationalError):
        st.delete_schedule(sch["id"])
    monkeypatch.undo()
    again = st.schedule(sch["id"])  # 지우다 만 예약이 cron 예약·claude로 바뀌어 돌지 않는다
    assert again["once_at"] == 100.0 and again["backend"] == "codex" and again["paused"] == 1
    st.delete_schedule(sch["id"])
    assert all(count(st, t) == 0 for t in ("cc_schedules", "cc_schedule_state", "cc_schedule_once", "cc_schedule_backends"))


@pytest.mark.parametrize("piece", ["INSERT INTO cc_schedule_once", "INSERT INTO cc_schedule_backends"])
def test_add_schedule_keeps_its_guarantee(st, monkeypatch, piece):
    repo = st.add_repo("moonlet", "/r")
    fail_on(st, monkeypatch, piece)
    with pytest.raises(sqlite3.OperationalError):
        st.add_schedule(repo["id"], "아침", "", "p", None, None, 1, once_at=100.0, backend="codex")
    monkeypatch.undo()
    assert count(st, "cc_schedules") == 0 and count(st, "cc_schedule_once") == 0


def test_update_schedule_backend_is_all_or_nothing(st, monkeypatch):
    repo = st.add_repo("moonlet", "/r")
    sch = st.add_schedule(repo["id"], "아침", "0 9 * * *", "p", None, None, 1, backend="codex")
    fail_on(st, monkeypatch, "INSERT INTO cc_schedule_backends")
    with pytest.raises(sqlite3.OperationalError):
        st.update_schedule(sch["id"], backend="kimi", name="저녁")
    monkeypatch.undo()
    again = st.schedule(sch["id"])
    assert again["backend"] == "codex" and again["name"] == "아침"


@pytest.mark.parametrize("piece", ["UPDATE cc_sessions", "UPDATE cc_turns", "UPDATE cc_asks"])
def test_recover_is_all_or_nothing(st, monkeypatch, piece):
    """반만 복구되면 돌던 세션이 interrupted가 됐는데 턴·질문은 열린 채 남는다 — 하나라도 실패하면 다음에 켤 때 처음부터 다시."""
    repo = st.add_repo("moonlet", "/r")
    a = st.add_session(repo["id"], "a", None, None)["id"]
    b = st.add_session(repo["id"], "b", None, None)["id"]
    st.update_session(a, status="running")
    st.update_session(b, status="queued")
    st.add_turn(a)
    st.add_ask(a, None, "permission", {})
    fail_on(st, monkeypatch, piece)
    with pytest.raises(sqlite3.OperationalError):
        st.recover()
    monkeypatch.undo()
    assert [st.session(x)["status"] for x in (a, b)] == ["running", "queued"]
    assert count(st, "cc_turns WHERE ended_at IS NULL") == 1 and len(st.open_asks(a)) == 1
    assert sorted(st.recover()) == [a, b]
    assert [st.session(x)["status"] for x in (a, b)] == ["interrupted", "interrupted"]
    assert count(st, "cc_turns WHERE ended_at IS NULL") == 0 and st.open_asks(a) == []


def test_nested_transaction_joins_outer_and_rolls_back_together(st):
    repo = st.add_repo("moonlet", "/r")
    with pytest.raises(RuntimeError):
        with st.transaction():
            st.add_session(repo["id"], "안쪽", None, None)  # add_session도 transaction() — 바깥에 합쳐진다
            raise RuntimeError("바깥 실패")
    assert count(st, "cc_sessions") == 0
    with st.transaction():
        with st.transaction():
            st.add_session(repo["id"], "안쪽", None, None)
    assert count(st, "cc_sessions") == 1


def test_other_threads_do_not_slip_into_a_transaction(st):
    """트랜잭션을 쥔 동안 다른 스레드의 쓰기는 기다린다 — 되돌릴 때 같이 지워지지 않는다."""
    repo = st.add_repo("moonlet", "/r")
    inside, done = threading.Event(), threading.Event()

    def other():
        inside.wait(5)
        st.add_session(repo["id"], "다른 스레드", None, None)
        done.set()

    t = threading.Thread(target=other)
    t.start()
    with pytest.raises(RuntimeError):
        with st.transaction():
            st.add_session(repo["id"], "되돌릴 것", None, None)
            inside.set()
            assert not done.wait(0.3)  # 잠금을 쥔 동안 끼어들지 못한다
            raise RuntimeError
    t.join(5)
    assert [s["title"] for s in st.sessions(None, 10)] == ["다른 스레드"]


def test_concurrent_reads_and_writes_without_deadlock(st):
    repo = st.add_repo("moonlet", "/r")
    errors: list[BaseException] = []

    def work(n):
        try:
            for i in range(40):
                sid = st.add_session(repo["id"], f"{n}-{i}", None, "high", backend="codex" if i % 2 else "claude")["id"]
                st.add_event(sid, None, "user", {"text": "x"})
                assert st.session(sid)["claude_name"] == f"moonlet-{sid}"
                st.sessions("open", 5)
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not any(t.is_alive() for t in threads) and errors == []
    assert count(st, "cc_sessions") == 240 and count(st, "cc_session_backends") == 240


def test_close_waits_for_running_transaction(st):
    repo = st.add_repo("moonlet", "/r")
    inside, closed = threading.Event(), threading.Event()

    def closer():
        inside.wait(5)
        st.close()
        closed.set()

    t = threading.Thread(target=closer)
    t.start()
    with st.transaction():
        st.add_session(repo["id"], "닫기 전", None, None)
        inside.set()
        assert not closed.wait(0.3)  # 트랜잭션이 끝나야 닫힌다
    t.join(5)
    assert closed.is_set()
    with pytest.raises(sqlite3.ProgrammingError):
        st.sessions(None, 10)
