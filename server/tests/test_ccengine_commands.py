"""세션 열기 요청 ID(#590) — 같은 ID면 세션은 하나. 기록은 엔진 DB에 세션과 한 트랜잭션으로 남는다.

- 응답을 잃고 다시 보냄 · 동시에 두 번 · 엔진 다시 켬: 앞서 연 세션을 again으로 돌려준다.
- 같은 ID에 다른 내용: 409 command_conflict(앞 결과로 조용히 바꾸지 않는다).
- 기록 쓰기가 실패하면 세션도 남지 않는다 — 다시 보내면 하나만 열린다.
- 보관 기간(store.COMMAND_TTL)이 지난 ID는 새 명령으로 받는다.
엔진을 띄우지 않고 Engine·Store만 만들어 본다(첫 메시지 보내기는 가짜 — 턴을 돌리지 않는다)."""

import asyncio
import time

import pytest
from test_ccengine_atomic import cfg, count, failing, make_engine  # noqa: F401  (cfg fixture 재사용)

from moonlet_server.ccengine.api import SessionIn
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.ccengine.store import COMMAND_TTL


@pytest.fixture
def eng(cfg, monkeypatch, tmp_path):  # noqa: F811
    e = make_engine(cfg, monkeypatch)
    (tmp_path / "work/demo").mkdir(parents=True)
    e.store.add_repo("demo", str(tmp_path / "work/demo"))
    yield e
    e.store.close()


def body(text="안녕", cid="1:c1", **kw) -> SessionIn:
    return SessionIn(repo_id=1, text=text, cid=cid, **kw)


def open_(e, b: SessionIn) -> dict:
    return asyncio.run(e.open_session(b.repo_id, b.text, b.model, b.effort, b.title, files=b.files, backend=b.backend,
                                      command=b.command()))


def test_same_id_after_lost_response_returns_the_first_session(eng):
    first = open_(eng, body())
    assert "again" not in first
    again = open_(eng, body())  # 엔진은 열었는데 응답을 잃은 앱이 다시 보냄
    assert again["id"] == first["id"] and again["again"] is True
    assert count(eng, "cc_sessions") == 1
    assert eng.store.command("1:c1")["session_id"] == first["id"]


def test_same_id_at_once_opens_one_session(eng):
    """git을 보는 동안(worker 스레드) 같은 ID가 겹쳐 와도 세션 줄은 하나 — 늦은 쪽은 되돌리고 앞 세션을 받는다."""
    async def both():
        b = body()
        args = (b.repo_id, b.text, None, None, "")
        return await asyncio.gather(*(eng.open_session(*args, command=b.command()) for _ in range(3)))
    got = asyncio.run(both())
    assert len({s["id"] for s in got}) == 1 and sum("again" in s for s in got) == 2
    assert count(eng, "cc_sessions") == 1 and count(eng, "cc_commands") == 1


def test_same_id_with_other_content_is_a_conflict(eng):
    open_(eng, body())
    with pytest.raises(EngineError) as e:
        open_(eng, body(text="다른 글"))
    assert (e.value.code, e.value.status) == ("command_conflict", 409)
    with pytest.raises(EngineError):
        open_(eng, body(model="opus"))
    assert count(eng, "cc_sessions") == 1
    assert open_(eng, body(text="다른 글", cid="1:c2"))["id"] != open_(eng, body())["id"]  # 다른 ID면 새 세션


def test_no_id_opens_every_time(eng):
    """cid 없는 요청(SDUI·옛 길)은 전과 같이 매번 연다."""
    open_(eng, body(cid=None))
    open_(eng, body(cid=None))
    assert count(eng, "cc_sessions") == 2 and count(eng, "cc_commands") == 0


def test_engine_restart_keeps_the_record(eng, cfg, monkeypatch):  # noqa: F811
    first = open_(eng, body())
    eng.store.close()
    e2 = make_engine(cfg, monkeypatch)  # 같은 engine.db로 다시 켬
    try:
        again = open_(e2, body())
        assert again["id"] == first["id"] and again["again"] is True and count(e2, "cc_sessions") == 1
    finally:
        e2.store.close()


def test_failed_record_leaves_no_session(eng):
    """기록 줄을 못 쓰면 세션 줄도 되돌린다 — 결과 없이 세션만 남아 다시 보낼 때 둘이 되지 않는다."""
    with failing("INSERT INTO cc_commands"), pytest.raises(Exception):
        open_(eng, body())
    assert count(eng, "cc_sessions") == 0 and eng.store.command("1:c1") is None
    s = open_(eng, body())  # 결과를 모르는 앱이 같은 ID로 다시 보냄
    assert "again" not in s and count(eng, "cc_sessions") == 1


def test_id_after_retention_is_a_new_command(eng):
    """보관 기간이 지난 ID는 기록이 없는 것으로 보고 새로 연다 — 옛 기록은 그때 지운다."""
    first = open_(eng, body())
    eng.store._q("UPDATE cc_commands SET created_at=?", (time.time() - COMMAND_TTL - 1,))
    assert eng.store.command("1:c1") is None
    second = open_(eng, body(text="다른 글"))  # 지난 ID는 내용이 달라도 충돌이 아니다
    assert second["id"] != first["id"] and "again" not in second
    assert count(eng, "cc_commands") == 1 and eng.store.command("1:c1")["session_id"] == second["id"]


def test_hash_ignores_the_id_and_covers_the_body():
    assert body().command()[1] == body(cid="1:other").command()[1]
    assert body().command()[1] != body(text="안녕 ").command()[1]
    assert body(cid=None).command() is None
