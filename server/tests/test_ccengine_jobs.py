"""답 뒤 남은 백그라운드 작업(AR-35): "답 끝" 상태·종류별 기한·작업 하나 멈추기. 가짜 claude의 `#bg:` 시나리오로.

시험에서는 bg_limit(답 뒤 백그라운드 명령 상한)·stop_grace(멈추기 뒤 끝 줄 기다림)·echo_grace(되울림 기다림)를 1초로 줄인다.
"""

import json
import sys
import time

import pytest

from moonlet_server.ccengine import parser
from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.ccengine.runner import BG_NOTE

from test_ccengine import FAKE, EngineRunner, fake_calls, git_repo, eng, repo  # noqa: F401


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("MOONLET_FAKE_CC_LOG", str(tmp_path / "fake.log"))
    return EngineConfig(
        data_dir=tmp_path / "data/cc", token_file=tmp_path / "token", worktrees_dir=tmp_path / "worktrees",
        repo_root=tmp_path, forbidden_roots=[tmp_path / "srv"], claude_bin=f"{sys.executable} {FAKE}",
        ask_timeout=10, ping_seconds=0.5, bg_limit=1.0, stop_grace=1.0, echo_grace=1.0,
    )


def _start(eng, repo, text):
    return eng.post("/v1/sessions", {"repo_id": repo["id"], "text": text})["session"]["id"]


def _answered(eng, sid):
    return eng.wait(lambda: (eng.session(sid)["live"] or {}).get("answered") and eng.session(sid), 10, "답 끝")


def _stdin(tmp_path) -> list[dict]:
    f = tmp_path / "fake.log.stdin"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def _notices(eng, sid) -> list[str]:
    return [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "notice"]


def test_parser_task_type_and_control():
    line = {"type": "system", "subtype": "task_started", "task_id": "t1", "task_type": "local_bash",
            "tool_use_id": "b1", "description": "찾기"}
    assert parser.parse_line(json.dumps(line)) == [
        ("task", {"id": "t1", "done": False, "type": "local_bash", "tool_use_id": "b1", "description": "찾기"})]
    killed = {"type": "system", "subtype": "task_updated", "task_id": "t1", "patch": {"status": "killed"}}
    assert parser.parse_line(json.dumps(killed))[0][1]["done"] is True
    err = {"type": "control_response", "response": {"subtype": "error", "request_id": "r1", "error": "not supported"}}
    assert parser.parse_line(json.dumps(err)) == [("control", {"request_id": "r1", "ok": False, "error": "not supported"})]


def test_t1_answered_with_background_bash(eng, repo, monkeypatch):
    """T1: 끝나지 않는 백그라운드 Bash를 띄운 턴은 답 뒤 "답 끝 · 백그라운드 작업 1개 실행 중"이 된다."""
    eng.engine.cfg.bg_limit = 30  # 이 시험에서는 기한이 오지 않게
    sid = _start(eng, repo, "#bg:bash 코덱스 찾아 줘")
    s = _answered(eng, sid)
    live = s["live"]
    assert live["status"] == "답 끝 · 백그라운드 작업 1개 실행 중"
    assert [(j["kind"], j["label"]) for j in live["jobs"]] == [("bash", "find / -name codex")]
    assert isinstance(live["jobs"][0]["elapsed_s"], int) and "status_tpl" not in live  # 답 끝 줄에는 경과가 없다(DV-1706)
    assert s["session"]["status"] == "running" and s["session"]["answered"] is True and s["session"]["jobs"] == 1
    assert eng.get("/v1/health")["background"] == 1
    ans = [e for e in eng.events(sid) if e["kind"] == "answered"]
    assert len(ans) == 1 and ans[0]["data"]["jobs"][0]["label"] == "find / -name codex"
    assert ans[0]["data"]["result"] == "찾는 중이에요"
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid)


def test_t2_limit_stops_only_that_job(eng, repo, tmp_path):
    """T2: 답 뒤 기한이 지나면 그 작업만 stop_task → 끝 줄(새 result 없음 — 진짜 claude와 같음, T0) → stop_grace 뒤 stdin 닫힘, 턴 ok."""
    sid = _start(eng, repo, "#bg:bash 코덱스 찾아 줘")
    _answered(eng, sid)
    eng.wait_idle(sid, 15)
    assert [x["request"] for x in _stdin(tmp_path)] == [{"subtype": "stop_task", "task_id": "bg1"}]
    assert any("백그라운드 명령 `find / -name codex`이 답 뒤 1초을 넘어 멈췄어요" in n for n in _notices(eng, sid))
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert len(ends) == 1 and ends[0]["data"]["status"] == "ok" and ends[0]["data"]["result"] == "찾는 중이에요"
    assert eng.get("/v1/health")["background"] == 0
    assert not any("프로세스를 끝냈어요" in n for n in _notices(eng, sid))  # 죽이지 않고 stdin을 닫아 끝냈다


@pytest.mark.parametrize("mode", ["ignore", "error"])
def test_t3_unstoppable_kills_process_and_tells_next_turn(eng, repo, tmp_path, monkeypatch, mode):
    """T3: stop_task가 무시되거나 거절되면 stop_grace 뒤 프로세스를 끝내고 턴은 ok. 다음 턴 앞에 안내가 붙는다."""
    monkeypatch.setenv("MOONLET_FAKE_CC_STOP", mode)
    sid = _start(eng, repo, "#bg:bash 코덱스 찾아 줘")
    _answered(eng, sid)
    eng.wait_idle(sid, 15)
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert len(ends) == 1 and ends[0]["data"]["status"] == "ok" and ends[0]["data"]["result"] == "찾는 중이에요"
    assert any("멈추지 않아 프로세스를 끝냈어요" in n for n in _notices(eng, sid))
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "다음"})
    eng.wait_idle(sid)
    assert fake_calls(tmp_path)[-1]["prompt"].startswith(BG_NOTE.format(label="find / -name codex"))
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "그다음"})
    eng.wait_idle(sid)
    assert fake_calls(tmp_path)[-1]["prompt"] == "그다음"  # 한 번만


def test_t4_stop_button_api(eng, repo, tmp_path):
    """T4: [멈추기] API. 없는 작업 404, 도는 턴 없음 409."""
    eng.engine.cfg.bg_limit = 30
    sid = _start(eng, repo, "#bg:bash 코덱스 찾아 줘")
    _answered(eng, sid)
    assert eng.http.post(f"/v1/sessions/{sid}/jobs/nope/stop").status_code == 404
    r = eng.post(f"/v1/sessions/{sid}/jobs/bg1/stop")
    assert r == {"ok": True, "label": "find / -name codex"}
    eng.wait_idle(sid)
    assert [x["request"]["task_id"] for x in _stdin(tmp_path)] == ["bg1"]
    assert any("집주인이 멈추라고 해 멈췄어요" in n for n in _notices(eng, sid))
    assert eng.http.post(f"/v1/sessions/{sid}/jobs/bg1/stop").status_code == 409


def test_t5_workflow_holds_turn(eng, repo, monkeypatch):
    """T5: 워크플로는 기한(1초)이 지나도 붙잡는다. 끝 줄과 두 번째 result가 오면 끝."""
    monkeypatch.setenv("MOONLET_FAKE_CC_JOB_DONE", "4")
    sid = _start(eng, repo, "#bg:workflow 조사해 줘")
    _answered(eng, sid)
    time.sleep(2.5)
    assert eng.session(sid)["live"]["answered"] is True
    eng.wait_idle(sid, 15)
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert len(ends) == 1 and ends[0]["data"]["result"] == "작업이 끝났어요"
    assert not any("멈췄어요" in n for n in _notices(eng, sid))


def test_t6_untyped_held_and_mixed_stops_bash_only(eng, repo, tmp_path, monkeypatch):
    """T6: task_type 없는 작업은 붙잡는다. 명령과 워크플로가 함께면 명령만 멈추고 턴은 남는다."""
    monkeypatch.setenv("MOONLET_FAKE_CC_JOB_DONE", "5")
    sid = _start(eng, repo, "#bg:none #bg:bash 섞어서")
    _answered(eng, sid)
    eng.wait(lambda: [j["kind"] for j in eng.session(sid)["live"]["jobs"]] == ["other"], 10, "명령만 멈춤")
    assert [x["request"]["task_id"] for x in _stdin(tmp_path)] == ["bg2"]
    assert eng.session(sid)["live"]["status"] == "답 끝 · 백그라운드 작업 1개 실행 중"
    eng.wait_idle(sid, 15)
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert len(ends) == 1 and ends[0]["data"]["result"] == "작업이 끝났어요"


def test_t6_unstoppable_with_long_job_does_not_kill(eng, repo, monkeypatch):
    """긴 작업이 함께 남았으면 명령이 안 멈춰도 프로세스를 끝내지 않고 알린다."""
    monkeypatch.setenv("MOONLET_FAKE_CC_STOP", "ignore")
    monkeypatch.setenv("MOONLET_FAKE_CC_JOB_DONE", "30")
    sid = _start(eng, repo, "#bg:workflow #bg:bash 섞어서")
    _answered(eng, sid)
    eng.wait(lambda: any("만 멈추지 못했어요" in n for n in _notices(eng, sid)), 10, "못 멈춤 알림")
    assert eng.session(sid)["session"]["status"] == "running"
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid)


def test_parser_echo():
    """`--replay-user-messages`의 되울림(isReplay)만 echo — 도구 결과 user 줄은 그대로."""
    echo = {"type": "user", "isReplay": True, "message": {"role": "user", "content": [{"type": "text", "text": "다음"}]}}
    assert parser.parse_line(json.dumps(echo)) == [("echo", {})]
    tool = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}
    assert parser.parse_line(json.dumps(tool))[0][0] == "tool_result"


def test_argv_replays_user_messages(eng, repo, tmp_path):
    sid = _start(eng, repo, "#text 안녕")
    eng.wait_idle(sid)
    assert "--replay-user-messages" in fake_calls(tmp_path)[-1]["argv"]
    assert len([e for e in eng.events(sid) if e["kind"] == "turn_end"]) == 1  # 첫 메시지 되울림으로 바로 끝(기다림 없음)


def test_t7_message_after_answer_goes_to_stdin(eng, repo, tmp_path, monkeypatch):
    """T7: 답 끝에 온 메시지는 대기열 대신 stdin으로. 말풍선 queued false, 되울림+result(작업 없음)면 턴 하나로 끝."""
    monkeypatch.setenv("MOONLET_FAKE_CC_JOB_DONE", "60")
    sid = _start(eng, repo, "#bg:workflow 조사해 줘")
    _answered(eng, sid)
    assert eng.engine.busy(sid) is False  # 답 끝은 tf 깨우기를 붙잡지 않는다
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "그동안 이것도 봐 줘"}) == {"queued": False}
    assert eng.engine.pending.get(sid) is None
    eng.wait_idle(sid, 10)
    users = [x for x in _stdin(tmp_path) if x.get("type") == "user"]
    assert [u["message"]["content"][0]["text"] for u in users] == ["그동안 이것도 봐 줘"]
    bubble = [e for e in eng.events(sid) if e["kind"] == "user"][-1]
    assert bubble["data"] == {"text": "그동안 이것도 봐 줘", "queued": False}
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert len(ends) == 1 and ends[0]["data"]["result"] == "이어서 답했어요"
    assert len(fake_calls(tmp_path)) == 1  # 새 claude를 띄우지 않았다


def test_t8_slash_message_after_answer_is_queued(eng, repo, tmp_path, monkeypatch):
    """T8: `/` 메시지는 되울리지 않으니 바로 넣지 않고 대기열로."""
    monkeypatch.setenv("MOONLET_FAKE_CC_JOB_DONE", "60")
    sid = _start(eng, repo, "#bg:workflow 조사해 줘")
    _answered(eng, sid)
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "/compact"}) == {"queued": True}
    assert [w["prompt"] for w in eng.engine.waiting[sid]] == ["/compact"]  # 대기 말풍선으로(LEADER-656)
    assert eng.session(sid)["waiting"]["now"] is False  # `/`는 되울리지 않아 [지금 보내기]도 없다
    assert not [x for x in _stdin(tmp_path) if x.get("type") == "user"]
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid)


def test_t9_no_echo_gives_up_after_grace(eng, repo, tmp_path, monkeypatch):
    """T9: 되울림 없이 result만 오면 echo_grace 뒤 stdin을 닫고 알린다."""
    monkeypatch.setenv("MOONLET_FAKE_CC_JOB_DONE", "60")
    monkeypatch.setenv("MOONLET_FAKE_CC_NO_ECHO", "1")
    sid = _start(eng, repo, "#bg:workflow 조사해 줘")
    _answered(eng, sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "이것도"})
    assert eng.engine.busy(sid) is True  # 되울림을 기다리는 동안은 바쁘다
    eng.wait_idle(sid, 10)
    assert any("보낸 메시지가 처리됐는지 확인하지 못했어요" in n for n in _notices(eng, sid))
    ends = [e for e in eng.events(sid) if e["kind"] == "turn_end"]
    assert len(ends) == 1 and ends[0]["data"]["status"] == "ok"
