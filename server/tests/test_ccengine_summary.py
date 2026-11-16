"""세션 목록 요약을 한 번에 읽기(#574 3단계).

전에는 세션마다 SELECT를 8번 더 했다(200개면 1,600번). `Engine.summaries`는 세션 수와 상관없이 쿼리 몇 개로 읽고,
한 세션 요약(`summary`)도 같은 길을 쓴다. 엔진을 띄우지 않고 Engine·Store만 만들어 본다."""

import sys

import pytest

from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.ccengine.runner import Engine
from moonlet_server.ccengine.store import Store

BACKS = ("claude", "openrouter", "opencode", "codex", "bash")


@pytest.fixture
def eng(tmp_path):
    cfg = EngineConfig(data_dir=tmp_path / "data/cc", token_file=tmp_path / "token", worktrees_dir=tmp_path / "worktrees",
                       repo_root=tmp_path, forbidden_roots=[tmp_path / "srv"], claude_bin=f"{sys.executable} -c pass")
    e = Engine(cfg, Store(cfg.data_dir / "engine.db"), "hook-token")
    yield e
    e.store.close()


def repo(e: Engine, tmp_path, name: str) -> dict:
    (tmp_path / name).mkdir(exist_ok=True)
    return e.store.add_repo(name, str(tmp_path / name))


def fill(e: Engine, tmp_path, n: int) -> None:
    """질문·예약·여러 backend·비용이 섞인 세션 n개."""
    st = e.store
    r = repo(e, tmp_path, "demo")
    sc = st.add_schedule(r["id"], "아침", "0 9 * * *", "p", None, None, 1)
    with st.transaction():  # 한 번에 써야 시험이 빠르다
        for i in range(n):
            b = BACKS[i % len(BACKS)]
            s = st.add_session(0 if b == "openrouter" else r["id"], f"s{i}", None, None, b,
                               schedule_run=(sc["id"], False) if i % 3 == 0 else None)
            tid = st.add_turn(s["id"])
            st.add_event(s["id"], tid, "turn_start", {"model": "m", "asked": ""})
            st.add_event(s["id"], tid, "text", {"text": f"답 {i}"})
            st.add_event(s["id"], tid, "turn_end", {"status": "ok", "usage": {"total_tokens": 7}})
            st.end_turn(tid, "ok", cost_usd=0.5)
            if i % 2:
                st.add_ask(s["id"], tid, "permission", {})


def selects(e: Engine, fn) -> tuple[list, int]:
    seen = []
    e.store._db.set_trace_callback(lambda sql: seen.append(sql) if sql.lstrip().upper().startswith("SELECT") else None)
    try:
        out = fn()
    finally:
        e.store._db.set_trace_callback(None)
    return out, len(seen)


@pytest.mark.parametrize("n", [50, 200])
def test_list_query_count_does_not_grow_with_sessions(eng, tmp_path, n):
    fill(eng, tmp_path, n)
    rows = eng.store.sessions(None, 200)
    out, count = selects(eng, lambda: eng.summaries(rows))
    assert len(out) == n and count <= 4  # 세션·이벤트 data·(비용 backend가 있으면) 비용·토큰
    assert [x["id"] for x in out] == [s["id"] for s in rows]  # 목록 순서 그대로
    one, count1 = selects(eng, lambda: eng.summary(rows[0]))
    assert one == out[0] and count1 <= 4


def test_summary_values(eng, tmp_path):
    st = eng.store
    r = repo(eng, tmp_path, "demo")
    sc = st.add_schedule(r["id"], "아침", "0 9 * * *", "p", None, None, 1)
    old = st.add_schedule(r["id"], "옛예약", "0 9 * * *", "p", None, None, 1)
    a = st.add_session(r["id"], "a", "m-a", "high", "claude", schedule_run=(sc["id"], False))
    b = st.add_session(0, "b", None, None, "openrouter", "sp")
    c = st.add_session(r["id"], "⏰ 옛예약", None, None, "bash")  # 실행 기록 전 예약 세션은 제목으로 찾는다
    for sid, cost in ((a["id"], 0.25), (b["id"], 0.5), (b["id"], 0.125)):
        tid = st.add_turn(sid)
        st.add_event(sid, tid, "turn_start", {"model": "m-a-real", "asked": "m-a"})
        st.add_event(sid, tid, "text", {"text": "\n\n  첫 줄\n둘째 줄"})
        st.add_event(sid, tid, "effort", {"level": "high", "asked": "high", "model": "m-a"})
        st.add_event(sid, tid, "turn_end", {"status": "error", "context_tokens": 10, "context_window": 100,
                                            "usage": {"total_tokens": 3}})
        st.end_turn(tid, "error", cost_usd=cost)
    st.add_ask(a["id"], None, "permission", {})
    done = st.add_ask(a["id"], None, "permission", {})
    st.close_ask(done["id"], "answered", "allow")  # 닫힌 질문은 세지 않는다
    rows = {x["id"]: x for x in eng.summaries([st.session(a["id"]), st.session(b["id"]), st.session(c["id"])])}
    sa, sb, s_c = rows[a["id"]], rows[b["id"]], rows[c["id"]]
    assert (sa["repo_name"], sa["last_line"], sa["asks"], sa["schedule_id"], sa["failed"]) == ("demo", "첫 줄", 1, sc["id"], True)
    assert (sa["model_used"], sa["effort_used"], sa["context_tokens"], sa["context_window"]) == ("m-a-real", "high", 10, 100)
    assert "cost_usd" not in sa
    assert (sb["repo_name"], sb["repo_path"], sb["cost_usd"], sb["tokens"], sb["system_prompt"]) == ("", "", 0.625, 6, "sp")
    assert (s_c["schedule_id"], s_c["last_line"], s_c["asks"], s_c["failed"]) == (old["id"], "", 0, False)
    assert eng.summaries([]) == []
