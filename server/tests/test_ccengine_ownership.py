"""실행 상태는 이벤트 루프가 갖고, 느린 git·파일은 worker에서(#574 4단계).

- 턴·대기열·Future·Task·구독자 Queue를 건드리는 endpoint는 `async def`(루프에서 돈다). `def` endpoint는 FastAPI가
  worker 스레드에서 돌린다.
- 다른 스레드에서 낸 이벤트도 루프가 seq 순서로 보내고, 기다리는 스트림이 바로 깬다(asyncio.Queue는 스레드에 안전하지 않다).
- 새 worktree·브랜치 칩·파일 보내기의 git·복사가 느려도 health와 이벤트 스트림은 멈추지 않는다."""

import asyncio
import inspect
import json
import threading
import time

import httpx
import pytest

from moonlet_server.ccengine import files, runner
from moonlet_server.ccengine.api import create_engine_app
from moonlet_server.ccengine.runner import Engine
from moonlet_server.ccengine.store import Store
from test_ccengine import TOKEN, _cc, cfg, eng, repo  # noqa: F401 — 픽스처 재사용

# 실행 상태를 읽거나 바꾸는 endpoint — 루프에서 돌아야 한다
LOOP_OWNED = {
    ("GET", "/v1/health"), ("GET", "/v1/sessions"), ("GET", "/v1/sessions/{sid}"), ("POST", "/v1/sessions"),
    ("PATCH", "/v1/sessions/{sid}"), ("PUT", "/v1/sessions/{sid}/title"), ("POST", "/v1/sessions/{sid}/messages"),
    ("POST", "/v1/sessions/{sid}/waiting/now"), ("DELETE", "/v1/sessions/{sid}/waiting/{wid}"),
    ("POST", "/v1/sessions/{sid}/stop"), ("POST", "/v1/sessions/{sid}/regenerate"), ("POST", "/v1/sessions/{sid}/close"),
    ("POST", "/v1/sessions/{sid}/jobs/{job_id}/stop"), ("POST", "/v1/sessions/{sid}/reopen"),
    ("GET", "/v1/repos/{repo_id}/git"), ("POST", "/v1/repos/{repo_id}/switch"), ("PUT", "/v1/repos/{repo_id}/strict"),
    ("GET", "/v1/sessions/{sid}/git"), ("POST", "/v1/sessions/{sid}/git"),
    ("POST", "/v1/schedules/{schedule_id}/run"), ("POST", "/v1/sessions/{sid}/tf"), ("POST", "/v1/asks/{ask_id}"),
    ("POST", "/v1/asks/{ask_id}/dismiss"), ("GET", "/v1/events"),
}


def test_endpoints_that_touch_run_state_run_on_the_loop(cfg):  # noqa: F811
    app = create_engine_app(cfg, TOKEN, "hook-token-0123456789abcdef")
    routes = {(m, r.path): r.endpoint for r in app.routes if hasattr(r, "methods") for m in r.methods}
    missing = LOOP_OWNED - routes.keys()
    assert not missing, missing
    on_thread = sorted(k for k in LOOP_OWNED if not inspect.iscoroutinefunction(routes[k]))
    assert on_thread == []
    hooks = sorted(k for k, fn in routes.items() if k[1].startswith("/v1/hook/") and not inspect.iscoroutinefunction(fn))
    assert hooks == []  # 훅은 모두 도는 턴을 본다


def test_events_from_other_threads_wake_the_stream_in_seq_order(cfg, tmp_path):  # noqa: F811
    """worker 스레드가 낸 줄 뒤에 루프가 바로 낸 줄이 앞지르지 않고, 기다리던 구독자가 ping을 기다리지 않고 깬다."""
    async def main():
        e = Engine(cfg, Store(cfg.data_dir / "engine.db"), "hook-token")
        e.loop, e._loop_thread = asyncio.get_running_loop(), threading.get_ident()
        path = tmp_path / "work/demo"
        path.mkdir(parents=True)
        sid = e.store.add_session(e.store.add_repo("demo", str(path))["id"], "t", None, None)["id"]
        q: asyncio.Queue = asyncio.Queue()
        e.subscribers.add(q)
        t = threading.Thread(target=lambda: [e.emit(sid, None, "notice", {"text": f"밖{i}"}) for i in range(50)])
        t.start()
        t.join()
        e.emit(sid, None, "notice", {"text": "루프"})  # 밖에서 낸 50줄이 아직 루프로 안 넘어갔어도 그 뒤에 선다
        got = [await asyncio.wait_for(q.get(), 1) for _ in range(51)]
        seqs = [x["seq"] for x in got]
        assert seqs == sorted(seqs) and got[-1]["data"]["text"] == "루프"
        # 루프가 잠든 채(get 대기) 다른 스레드에서 한 줄 — 바로 깨야 한다
        waiter = asyncio.ensure_future(q.get())
        await asyncio.sleep(0.05)
        threading.Thread(target=e.emit, args=(sid, None, "notice", {"text": "늦은 줄"})).start()
        line = await asyncio.wait_for(waiter, 1)
        assert line["data"]["text"] == "늦은 줄"
        e.store.close()

    asyncio.run(main())


SLOWING = threading.Event()  # _slow로 늦춘 함수가 지금 자고 있다


def _health_while(eng, slow_call) -> list[float]:  # noqa: F811
    """slow_call을 다른 스레드에서 돌리고, 늦춘 git·복사가 자는 동안의 /v1/health 응답 시간들."""
    SLOWING.clear()
    t = threading.Thread(target=slow_call)
    t.start()
    assert SLOWING.wait(10), "늦춘 함수가 불리지 않았다"
    times = []
    while SLOWING.is_set() and len(times) < 5:
        start = time.monotonic()
        assert eng.http.get("/v1/health").status_code == 200
        times.append(time.monotonic() - start)
    t.join(10)
    assert times, "느린 작업이 너무 빨리 끝났다"
    return times


def _slow(fn, sec=1.5):
    def wrapped(*a, **kw):
        SLOWING.set()
        time.sleep(sec)
        SLOWING.clear()
        return fn(*a, **kw)
    return wrapped


def test_slow_worktree_does_not_block_health_or_stream(eng, repo, monkeypatch):  # noqa: F811
    """[새 worktree에서 시작]의 `git worktree add`가 느려도 health가 바로 답하고, 그동안 이벤트 스트림에 ping이 온다."""
    monkeypatch.setattr(runner, "add_worktree", _slow(runner.add_worktree))
    pings: list[float] = []
    done = threading.Event()

    def stream():
        with httpx.Client(base_url=eng.http.base_url, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=10) as c, \
                c.stream("GET", "/v1/events") as r:
            for raw in r.iter_lines():
                if json.loads(raw)["type"] == "ping":
                    pings.append(time.monotonic())
                if done.is_set():
                    return
    s = threading.Thread(target=stream)
    s.start()
    time.sleep(0.3)  # 스트림이 붙게
    out: dict = {}

    def create():
        start = time.monotonic()
        out.update(eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작", "worktree": True}))
        out["window"] = (start, time.monotonic())
    times = _health_while(eng, create)
    done.set()
    s.join(10)
    assert max(times) < 0.5, times
    lo, hi = out.pop("window")
    assert hi - lo >= 1.4 and len([p for p in pings if lo <= p <= hi]) >= 2  # ping_seconds=0.5 — 루프가 막히면 그동안 안 온다
    sid = out["session"]["id"]
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["workspace"] == "worktree"


def test_slow_branch_chip_git_does_not_block_health(eng, repo, monkeypatch):  # noqa: F811
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)
    monkeypatch.setattr(runner, "git_state", _slow(runner.git_state, 1.0))
    out: dict = {}
    times = _health_while(eng, lambda: out.update(eng.get(f"/v1/sessions/{sid}/git")))
    assert max(times) < 0.5, times
    assert out["git"] is True and out["branch"] == "main" and out["busy"] is False
    times = _health_while(eng, lambda: out.update(eng.post(f"/v1/sessions/{sid}/git", {"op": "worktree"})))
    assert max(times) < 0.5, times
    assert out["session"]["workspace"] == "worktree"


def test_slow_file_copy_does_not_block_health(eng, repo, tmp_path, monkeypatch):  # noqa: F811
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)
    src = tmp_path / "밖/큰파일.bin"
    src.parent.mkdir()
    src.write_bytes(b"x" * 1000)
    monkeypatch.setattr(files.shutil, "copyfile", _slow(files.shutil.copyfile))
    out: list = []
    times = _health_while(eng, lambda: out.append(_cc(eng, sid, f"send-file {src}")))
    assert max(times) < 0.5, times
    code, body = out[0]
    assert code == 0 and body["name"] == "큰파일.bin"


@pytest.mark.parametrize("on", [True, False])
def test_scheduled_sessions_use_git_checked_off_loop(cfg, tmp_path, monkeypatch, on):  # noqa: F811
    """예약 루프는 git(레포 맨 위인가)을 worker에서 미리 보고 그 값으로 세션을 연다 — 루프에서 git을 부르지 않는다."""
    from datetime import datetime
    e = Engine(cfg, Store(cfg.data_dir / "engine.db"), "hook-token")
    monkeypatch.setattr(e, "send_message", lambda sid, text, files=None, cid=None, origin="": True)
    path = tmp_path / "work/demo"
    path.mkdir(parents=True)
    r = e.store.add_repo("demo", str(path))
    e.store.add_schedule(r["id"], "아침", "* * * * *", "#text 아침", None, None, 0)
    monkeypatch.setattr(runner, "is_git_top", lambda p: on)
    tops = e._schedule_tops()
    assert tops == {r["id"]: on}
    monkeypatch.setattr(runner, "is_git_top", lambda p: pytest.fail("루프에서 git을 불렀다"))
    sid = e.run_due(datetime(2026, 11, 17, 9, 0, 30), tops)[0]
    assert e.store.session(sid)["workspace"] == ("none" if on else "folder")
    e.store.close()
