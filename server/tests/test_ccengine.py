"""Claude Code 세션 엔진(설계 AR-30 P0-a): 가짜 claude(`fake_claude_cc.py`)로 끝에서 끝까지.

엔진을 진짜 uvicorn으로 127.0.0.1의 빈 포트에 띄운다 — 훅·승인 MCP 자식 프로세스가 HTTP로 엔진에 닿아야 해서다.
이 맥에서 도는 운영 엔진(8793, 진짜 토큰 파일)에는 닿지 않는다.
"""

import base64
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from moonlet_server.ccengine import parser
from moonlet_server.ccengine.api import create_engine_app
from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.ccengine.gate import bash_writes, needs_workspace_choice, touches_protected
from moonlet_server.ccengine.permission_mcp import handle
from moonlet_server.ccengine.runner import RECOVER_NOTE, always_rule, build_env, choice_spec_error

FAKE = Path(__file__).with_name("fake_claude_cc.py")
TOKEN = "test-cc-server-token-0123456789"
HOOK = "test-cc-hook-token-0123456789ab"


class _Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        pass


class EngineRunner:
    def __init__(self, cfg: EngineConfig):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        cfg.port = sock.getsockname()[1]
        self.cfg = cfg
        self.server = _Server(uvicorn.Config(create_engine_app(cfg, TOKEN, HOOK), log_config=None, timeout_graceful_shutdown=2))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                break
            time.sleep(0.02)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{cfg.port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=20)

    def stop(self):
        self.http.close()
        self.server.should_exit = True
        self.thread.join(15)

    @property
    def engine(self):
        return self.server.config.app.state.engine if hasattr(self.server.config.app, "state") else None

    # 짧은 도우미
    def get(self, path, **kw):
        r = self.http.get(path, **kw)
        assert r.status_code < 400, r.text
        return r.json()

    def post(self, path, body=None):
        r = self.http.post(path, json=body or {})
        assert r.status_code < 400, r.text
        return r.json()

    def session(self, sid):
        return self.get(f"/v1/sessions/{sid}")

    def events(self, sid):
        return self.get(f"/v1/sessions/{sid}/events", params={"limit": 200})

    def wait(self, cond, timeout=20.0, what="조건"):
        end = time.time() + timeout
        while time.time() < end:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        raise AssertionError(f"{what}을(를) 기다리다 시간이 지났다")

    def wait_idle(self, sid, timeout=20.0):
        return self.wait(lambda: self.session(sid)["session"]["status"] in ("idle", "closed") and self.engine.tasks.get(sid) is None,
                         timeout, "idle")


def git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "README.md").write_text("# 시험 레포\n")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
    return path


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("MOONLET_FAKE_CC_LOG", str(tmp_path / "fake.log"))
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "should-be-stripped")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-stripped")
    return EngineConfig(
        data_dir=tmp_path / "data/cc", token_file=tmp_path / "token", worktrees_dir=tmp_path / "worktrees",
        repo_root=tmp_path, forbidden_roots=[tmp_path / "srv"], claude_bin=f"{sys.executable} {FAKE}",
        ask_timeout=10, ping_seconds=0.5,
    )


@pytest.fixture
def eng(cfg):
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def repo(tmp_path, eng):
    path = git_repo(tmp_path / "work/demo")
    return eng.post("/v1/repos", {"path": str(path), "name": "demo"})


def fake_calls(tmp_path) -> list[dict]:
    f = tmp_path / "fake.log"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def kinds(events) -> list[str]:
    return [e["kind"] for e in events]


# ── 순수 함수 ──

def test_parser_maps_known_lines_and_drops_unknown():
    assert parser.parse_line("not json") == []
    assert parser.parse_line('{"type":"mystery"}') == []
    assert parser.parse_line('{"type":"system","subtype":"init","session_id":"u1","model":"m"}') == [
        ("turn_start", {"model": "m", "claude_session_id": "u1"})]
    todo = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "a", "name": "TodoWrite", "input": {"todos": [{"content": "읽기", "status": "completed"}]}},
        {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "ls " + "x" * 300}},
        {"type": "weird"}, {"type": "text", "text": "안녕"}]}}
    out = parser.parse_line(json.dumps(todo))
    assert out[0] == ("todos", {"items": [{"text": "읽기", "status": "completed"}]})
    assert out[1][0] == "tool" and len(out[1][1]["summary"]) == parser.SUMMARY_TOOL and "path" not in out[1][1]
    write = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "w", "name": "Write", "input": {"file_path": "/r/a.md"}}]}}
    assert parser.parse_line(json.dumps(write))[0][1]["path"] == "/r/a.md"  # 파일 도구는 [받기]용 전체 경로(P3)
    assert out[2] == ("text", {"text": "안녕"})
    # 서브에이전트 안쪽 글은 본문에서 빠지고 하위 작업으로만 센다
    sub = {"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [{"type": "text", "text": "안쪽"}]}}
    assert parser.parse_line(json.dumps(sub)) == []
    sub["message"]["content"] = [{"type": "tool_use", "id": "s", "name": "Grep", "input": {}}]
    assert parser.parse_line(json.dumps(sub)) == [("subagent", {})]
    delta = {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "조각"}}}
    assert parser.parse_line(json.dumps(delta)) == [("delta", {"text": "조각"})]
    res = parser.parse_line('{"type":"result","subtype":"success","is_error":false,"total_cost_usd":0.5,"duration_ms":3,"num_turns":2}')
    assert res[0][1]["status"] == "ok" and res[0][1]["cost_usd"] == 0.5
    assert res[0][1]["context_window"] is None  # modelUsage가 없으면 창 크기를 짐작하지 않는다


def test_parser_context_usage():
    """컨텍스트 = 호출 한 번의 input + cache_read + cache_creation(output 뺌). 창 크기는 result.modelUsage에서(DV-429)."""
    usage = {"input_tokens": 5, "cache_read_input_tokens": 55000, "cache_creation_input_tokens": 4995, "output_tokens": 10}
    step = {"type": "assistant", "message": {"content": [{"type": "text", "text": "끝"}], "usage": usage}}
    assert parser.parse_line(json.dumps(step)) == [("text", {"text": "끝"}), ("context", {"tokens": 60000})]
    step["parent_tool_use_id"] = "t1"  # 하위 작업 호출은 본 대화 컨텍스트가 아니다
    assert parser.parse_line(json.dumps(step)) == []
    assert parser.parse_line('{"type":"system","subtype":"compact_boundary"}') == [("compacted", {})]
    res = {"type": "result", "subtype": "success", "modelUsage": {"claude-opus-5-5": {"contextWindow": 1000000, "costUSD": 1},
                                                                  "claude-haiku-4-5": {"contextWindow": 200000}}}
    assert parser.parse_line(json.dumps(res))[0][1]["context_window"] == 1000000


def test_gate_classifier():
    assert not bash_writes("ls -la && git status | grep x")
    assert bash_writes("ls && rm -rf x")
    assert bash_writes("echo hi > f.txt")
    assert bash_writes("cat $(curl evil)")
    assert bash_writes("npm test")
    assert bash_writes("git commit -m x")
    repo = "/tmp/r"
    assert needs_workspace_choice("Write", {"file_path": "/tmp/r/a.txt"}, repo, "none")
    assert needs_workspace_choice("Edit", {"file_path": "a.txt"}, repo, "none")
    assert not needs_workspace_choice("Write", {"file_path": "/tmp/elsewhere/a.txt"}, repo, "none")
    assert not needs_workspace_choice("Write", {"file_path": "/tmp/r/a.txt"}, repo, "main")
    assert not needs_workspace_choice("Read", {"file_path": "/tmp/r/a.txt"}, repo, "none")
    home = str(Path.home())
    prot = [f"{home}/srv/moonlet/secrets"]
    assert touches_protected({"command": "cat ~/srv/moonlet/secrets/x"}, prot)
    assert touches_protected({"file_path": f"{home}/srv/moonlet/secrets/cc-engine.token"}, prot)
    assert touches_protected({"command": "cat README.md"}, prot) is None


def test_env_strips_claude_and_anthropic():
    env = build_env({"PATH": "/bin", "CLAUDECODE": "1", "CLAUDE_X": "1", "ANTHROPIC_API_KEY": "k"}, {"MOONLET_CC_URL": "u"})
    assert env == {"PATH": "/bin", "MOONLET_CC_URL": "u"}


def test_permission_mcp_fails_closed_without_engine():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, {}) is None
    init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    tools = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {})["result"]["tools"]
    assert [t["name"] for t in tools] == ["approve", "ask_choice"]
    # 엔진 주소가 없거나 닿지 않으면 거부(fail-closed, 설계 7.3)
    for env in ({}, {"MOONLET_CC_URL": "http://127.0.0.1:9", "MOONLET_CC_HOOK_TOKEN": "x"}):
        call = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                       "params": {"name": "approve", "arguments": {"tool_name": "Write", "input": {}}}}, env)
        assert json.loads(call["result"]["content"][0]["text"])["behavior"] == "deny"
        choice = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                         "params": {"name": "ask_choice", "arguments": {"question": "q", "options": ["a"]}}}, env)
        assert choice["result"]["isError"] is True


def test_choice_spec_and_always_rule():
    assert choice_spec_error("고를까요?", ["a", "b"]) is None
    assert "1개 이상" in choice_spec_error("q", [])
    assert "10개" in choice_spec_error("q", [str(i) for i in range(11)])
    assert "200자" in choice_spec_error("q", ["x" * 201])
    assert "200자" in choice_spec_error("x" * 201, ["a"])
    assert "빈 글" in choice_spec_error("q", ["a", " "])
    assert "비어" in choice_spec_error(None, ["a"])
    assert "두 번" in choice_spec_error("q", ["a", "a"])
    assert always_rule("Write", {"file_path": "/r/.claude/x", "content": "1"}) == {"tool": "Write", "file_path": "/r/.claude/x"}
    assert always_rule("mcp__gh__create", {"title": "t"}) == {"tool": "mcp__gh__create"}
    assert always_rule("Bash", {"command": "ls"}) == {"tool": "Bash", "command": "ls"}


# ── API ──

def test_tokens(eng):
    assert httpx.get(f"http://127.0.0.1:{eng.cfg.port}/v1/health").status_code == 401
    hook = {"Authorization": f"Bearer {HOOK}"}
    assert eng.http.post("/v1/asks/1", json={"choice": "main"}, headers=hook).status_code == 403
    assert eng.http.get("/v1/sessions", headers=hook).status_code == 403
    assert eng.http.post("/v1/hook/pretooluse", json={"session": 1, "turn": 1, "tool_name": "Read"}).status_code == 403
    r = eng.http.post("/v1/hook/pretooluse", json={"session": 1, "turn": 1, "tool_name": "Read"}, headers=hook)
    assert r.json()["decision"] == "allow"
    assert eng.get("/v1/health") == {"ok": True, "version": "1", "running": 0, "queued": 0}


def test_repo_rules(eng, tmp_path):
    srv = git_repo(tmp_path / "srv/moonlet/app")
    r = eng.http.post("/v1/repos", json={"path": str(srv)})
    assert r.status_code == 400 and r.json()["error"] == "forbidden"
    assert eng.http.post("/v1/repos", json={"path": "relative/path"}).json()["error"] == "bad_path"
    plain = tmp_path / "plain"
    plain.mkdir()
    assert eng.http.post("/v1/repos", json={"path": str(plain)}).json()["error"] == "not_repo"
    good = git_repo(tmp_path / "work/ok")
    (good / "sub").mkdir()
    assert eng.http.post("/v1/repos", json={"path": str(good / "sub")}).json()["error"] == "not_repo"
    added = eng.post("/v1/repos", {"path": str(good)})
    assert added["name"] == "ok"
    assert eng.http.post("/v1/repos", json={"path": str(good)}).status_code == 409
    s = eng.post("/v1/sessions", {"repo_id": added["id"], "text": "hi"})["session"]
    assert eng.http.delete(f"/v1/repos/{added['id']}").status_code == 409
    eng.wait_idle(s["id"])
    eng.post(f"/v1/sessions/{s['id']}/close")
    assert eng.http.delete(f"/v1/repos/{added['id']}").status_code == 204


# ── 턴 ──

def test_turn_resume_and_env(eng, repo, tmp_path):
    s = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#tool 읽어 줘", "model": "sonnet"})["session"]
    sid = s["id"]
    eng.wait_idle(sid)
    ev = eng.events(sid)
    assert kinds(ev)[:2] == ["user", "state"]
    assert {"turn_start", "tool", "tool_result", "todos", "text", "turn_end"} <= set(kinds(ev))
    assert next(e for e in ev if e["kind"] == "turn_end")["data"]["status"] == "ok"
    summary = eng.session(sid)["session"]
    assert summary["last_line"] == "README를 읽었어요" and summary["title"] == "#tool 읽어 줘"

    eng.post(f"/v1/sessions/{sid}/messages", {"text": "이어서"})
    eng.wait_idle(sid)
    first, second = fake_calls(tmp_path)
    assert first["argv"][first["argv"].index("--name") + 1] == f"moonlet-{sid}"
    assert "--resume" not in first["argv"]
    assert second["argv"][second["argv"].index("--resume") + 1] == f"moonlet-{sid}"
    for call in (first, second):
        assert not [k for k in call["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))]
        assert call["env"]["MOONLET_CC_SESSION"] == str(sid)
        assert call["cwd"] == repo["path"]
        assert call["argv"][call["argv"].index("--permission-mode") + 1] == "acceptEdits"
        assert call["argv"][call["argv"].index("--model") + 1] == "sonnet"
        assert "mcp__moonlet__approve" in call["argv"]


def test_turn_end_context_after_compact(eng, repo):
    """턴 중 압축되면 턴 끝 줄의 컨텍스트는 압축 뒤 마지막 호출 값(30k)이다. 압축 전 150k·하위 작업 190k는 안 쓴다(DV-429)."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#compact 길게"})["session"]["id"]
    eng.wait_idle(sid)
    end = [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]
    assert end["context_tokens"] == 30000 and end["context_window"] == 200000
    assert not [e for e in eng.events(sid) if e["kind"] in ("context", "compacted")]  # 저장하지 않는다
    # 앞 턴 값이 남지 않는다: 다음 턴(usage 없음)은 값 없이
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 다음"})
    eng.wait_idle(sid)
    assert [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]["context_tokens"] is None


def test_upload_send_and_read_file(eng, repo, tmp_path):
    """P3: 올린 파일은 세션 업로드 폴더에 두고 턴에 절대 경로를 알린다 · Claude가 쓴 파일은 /file로 받는다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    up = eng.post(f"/v1/sessions/{sid}/files", {"name": "../메모 1.txt", "mime": "text/plain",
                                                "data": base64.b64encode(b"hello").decode()})
    uploads = eng.cfg.data_dir / "uploads" / str(sid)
    assert up["file_id"] == "1-메모 1.txt" and up["path"] == str(uploads / "1-메모 1.txt")  # 경로 조각은 버린다
    assert eng.post(f"/v1/sessions/{sid}/files", {"name": "메모 1.txt", "data": "aGk="})["file_id"] == "2-메모 1.txt"  # 덮지 않음
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#attach", "files": [up["file_id"]]})
    eng.wait_idle(sid)
    call = fake_calls(tmp_path)[-1]
    assert call["argv"][call["argv"].index("--add-dir") + 1] == str(uploads)  # 올린 폴더를 읽을 때 승인 카드가 안 뜨게
    assert f"- {up['path']}" in call["prompt"]
    ev = eng.events(sid)
    user = [e for e in ev if e["kind"] == "user"][-1]["data"]
    assert user["text"] == "#attach" and user["files"] == [{"name": "메모 1.txt", "path": up["path"]}]
    write = next(e for e in ev if e["kind"] == "tool" and e["data"]["name"] == "Write")["data"]
    assert write["path"] == str(Path(repo["path"]) / "out.txt")

    def get_file(path):
        return eng.http.get(f"/v1/sessions/{sid}/file", params={"path": path})

    assert get_file(write["path"]).content == b"HELLO"
    assert get_file("out.txt").content == b"HELLO"  # 상대 경로는 작업 폴더 기준
    assert get_file(up["path"]).content == b"hello"
    for bad, code in [(str(tmp_path / "token"), 403), ("../../token", 403), (".git/config", 403), ("nope.txt", 404)]:
        r = get_file(bad)
        assert r.status_code == code, (bad, r.text)
    assert eng.http.post(f"/v1/sessions/{sid}/files", json={"name": "x", "data": "!!"}).status_code == 400
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": " "}).json()["error"] == "empty"
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "x", "files": ["../token"]}).json()["error"] == "bad_file"


def test_unknown_lines_and_subagents(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#unknown"})["session"]["id"]
    eng.wait_idle(sid)
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"] == ["아는 줄"]
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#subagent"})["session"]["id"]
    eng.wait_idle(sid)
    assert [e["data"]["text"] for e in eng.events(sid) if e["kind"] == "text"] == ["하위 작업이 끝났어요"]


def test_error_turn(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#error"})["session"]["id"]
    eng.wait_idle(sid)
    end = [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]
    assert end["status"] == "error" and "boom" in end["error"]


def test_coalesce(eng, repo, tmp_path, monkeypatch):
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "1.5")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "하나"}) == {"queued": True}
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘"}) == {"queued": True}
    live = eng.wait(lambda: eng.session(sid)["live"], what="live")
    assert "생각 중" in live["status"]
    eng.wait_idle(sid)
    calls = fake_calls(tmp_path)
    assert [c["prompt"] for c in calls] == ["#slow", "하나\n\n둘"]


def test_stop_abandons(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["live"] and "." in eng.session(sid)["live"]["text"], what="글자 조각")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "취소될 것"})
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid)
    time.sleep(0.5)
    assert eng.session(sid)["session"]["status"] == "idle"
    ev = eng.events(sid)
    assert not [e for e in ev if e["kind"] == "turn_end"]  # 버린 턴은 끝 줄을 남기지 않는다
    assert any(e["kind"] == "notice" and e["data"].get("cancelled") == 1 for e in ev)
    assert [c["prompt"] for c in fake_calls(tmp_path)] == ["#slow"]
    eng.post(f"/v1/sessions/{sid}/close")
    assert eng.session(sid)["session"]["status"] == "closed"
    assert eng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "x"}).status_code == 409


def test_recovery_once(cfg, tmp_path, monkeypatch):
    first = EngineRunner(cfg)
    path = git_repo(tmp_path / "work/demo")
    rid = first.post("/v1/repos", {"path": str(path)})["id"]
    sid = first.post("/v1/sessions", {"repo_id": rid, "text": "#slow"})["session"]["id"]
    first.wait(lambda: first.session(sid)["session"]["status"] == "running", what="running")
    first.wait(lambda: len(fake_calls(tmp_path)) == 1, what="첫 실행")
    first.stop()

    monkeypatch.setenv("MOONLET_FAKE_CC_EMPTY_RESUME", "1")  # --resume이 빈 대화에 붙는 경우
    second = EngineRunner(cfg)
    try:
        info = second.session(sid)
        assert info["session"]["status"] == "interrupted"
        assert any(e["kind"] == "notice" and "다시 시작" in e["data"]["text"] for e in second.events(sid))
        second.post(f"/v1/sessions/{sid}/messages", {"text": "이어서 해"})
        second.wait_idle(sid)
        calls = fake_calls(tmp_path)[1:]
        assert len(calls) == 2  # resume이 빈손 → 새 이름으로 한 번만 다시
        assert calls[0]["prompt"].startswith(RECOVER_NOTE) and "--resume" in calls[0]["argv"]
        assert "--name" in calls[1]["argv"] and calls[1]["argv"][calls[1]["argv"].index("--name") + 1] != f"moonlet-{sid}"
        monkeypatch.delenv("MOONLET_FAKE_CC_EMPTY_RESUME")
        second.post(f"/v1/sessions/{sid}/messages", {"text": "그다음"})
        second.wait_idle(sid)
        last = fake_calls(tmp_path)[-1]
        assert last["prompt"] == "그다음" and "--resume" in last["argv"]
    finally:
        second.stop()


# ── 첫 쓰기 게이트 ──

def _wait_ask(eng, sid):
    return eng.wait(lambda: eng.session(sid)["asks"], what="질문")[0]


def test_gate_worktree(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write"})["session"]["id"]
    ask = _wait_ask(eng, sid)
    assert ask["kind"] == "workspace" and ask["payload"]["choices"] == ["worktree", "main"]
    assert eng.http.post(f"/v1/asks/{ask['id']}", json={"choice": "nope"}).status_code == 400
    eng.post(f"/v1/asks/{ask['id']}", {"choice": "worktree"})
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    wt = Path(s["worktree_path"])
    assert s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}"
    assert wt == tmp_path / "worktrees/demo" / str(sid)
    assert (wt / "note.txt").read_text() == "hello"
    assert not (Path(repo["path"]) / "note.txt").exists()
    calls = fake_calls(tmp_path)
    assert calls[-1]["cwd"] == str(wt) and "--resume" in calls[-1]["argv"]
    assert [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]["status"] == "ok"


def test_gate_main(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write"})["session"]["id"]
    eng.post(f"/v1/asks/{_wait_ask(eng, sid)['id']}", {"choice": "main"})
    eng.wait_idle(sid)
    assert (Path(repo["path"]) / "note.txt").read_text() == "hello"
    assert eng.session(sid)["session"]["workspace"] == "main"
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#write 또"})  # 한 번 정하면 다시 묻지 않는다
    eng.wait_idle(sid)
    assert not eng.session(sid)["asks"]


def test_gate_strict(eng, repo):
    subprocess.run(["git", "-C", repo["path"], "config", "ikran.policy", "strict"], check=True)
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#write"})["session"]["id"]
    eng.wait_idle(sid)
    s = eng.session(sid)["session"]
    assert s["workspace"] == "worktree"
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]


def test_gate_timeout_open(cfg, tmp_path):
    cfg.ask_timeout = 0.5
    eng = EngineRunner(cfg)
    try:
        path = git_repo(tmp_path / "work/demo")
        rid = eng.post("/v1/repos", {"path": str(path)})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "text": "#write"})["session"]["id"]
        eng.wait_idle(sid)
        assert eng.session(sid)["session"]["workspace"] == "main"
        assert (path / "note.txt").exists()
        assert any(e["kind"] == "notice" and "답이 없어" in e["data"]["text"] for e in eng.events(sid))
    finally:
        eng.stop()


def _last_text(eng, sid) -> str:
    return [e for e in eng.events(sid) if e["kind"] == "text"][-1]["data"]["text"]


def _answer_permission(eng, sid, choice):
    ask = _wait_ask(eng, sid)
    assert ask["kind"] == "permission" and ask["payload"]["choices"] == ["allow", "deny", "always"]
    assert ask["payload"]["tool"] == "Write" and ".claude/settings.json" in ask["payload"]["summary"]
    eng.post(f"/v1/asks/{ask['id']}", {"choice": choice})
    eng.wait_idle(sid)
    return _last_text(eng, sid)


def test_permission_ask_allow(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    assert _answer_permission(eng, sid, "allow") == "승인 결과: allow "
    assert eng.session(sid)["session"]["status"] == "idle"


def test_permission_ask_deny(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    out = _answer_permission(eng, sid, "deny")
    assert out.startswith("승인 결과: deny") and "집주인이 거부했다" in out


def test_permission_ask_always(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    assert _answer_permission(eng, sid, "always") == "승인 결과: allow "
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#protected 또"})  # 같은 도구·같은 경로는 다시 묻지 않는다
    eng.wait_idle(sid)
    assert _last_text(eng, sid) == "승인 결과: allow "
    assert len([e for e in eng.events(sid) if e["kind"] == "ask"]) == 1
    # 다른 세션에는 넘어가지 않는다
    other = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#protected"})["session"]["id"]
    assert _answer_permission(eng, other, "deny").startswith("승인 결과: deny")


def test_permission_ask_timeout_denies(cfg, tmp_path):
    cfg.ask_timeout = 0.5
    eng = EngineRunner(cfg)
    try:
        rid = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo"))})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "text": "#protected"})["session"]["id"]
        eng.wait_idle(sid)
        assert _last_text(eng, sid).startswith("승인 결과: deny")  # 10분 무응답 → 거부(fail-closed)
        assert any(e["kind"] == "notice" and "답이 없어 거부" in e["data"]["text"] for e in eng.events(sid))
        assert not eng.session(sid)["asks"]
    finally:
        eng.stop()


def test_choice_answer_and_free_text(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#choice"})["session"]["id"]
    ask = _wait_ask(eng, sid)
    assert ask["kind"] == "choice" and ask["payload"]["choices"] == ["사과", "배"]
    assert ask["payload"]["question"] == "무엇을 고를까요?"
    eng.post(f"/v1/asks/{ask['id']}", {"choice": "배"})
    eng.wait_idle(sid)
    assert _last_text(eng, sid) == "선택 결과: 배"
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#choice 다시"})
    eng.post(f"/v1/asks/{_wait_ask(eng, sid)['id']}", {"choice": "둘 다 싫어요, 귤로"})  # 직접 쓰기
    eng.wait_idle(sid)
    assert _last_text(eng, sid) == "선택 결과: 둘 다 싫어요, 귤로"


def test_choice_spec_error(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#badchoice"})["session"]["id"]
    eng.wait_idle(sid)
    out = _last_text(eng, sid)
    assert out.startswith("선택 결과: 오류 선택지 스펙 오류:") and "10개" in out  # 묻지 않고 워커에 돌려준다
    assert not [e for e in eng.events(sid) if e["kind"] == "ask"]


def test_set_options_next_turn(eng, repo, tmp_path):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 하나"})["session"]["id"]
    eng.wait_idle(sid)
    assert "--model" not in fake_calls(tmp_path)[-1]["argv"]
    r = eng.http.patch(f"/v1/sessions/{sid}", json={"model": "sonnet", "effort": "high"})
    assert r.status_code == 200 and r.json()["session"]["model"] == "sonnet"
    assert eng.http.patch(f"/v1/sessions/{sid}", json={"effort": "turbo"}).status_code == 400
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 둘"})
    eng.wait_idle(sid)
    argv = fake_calls(tmp_path)[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "sonnet" and argv[argv.index("--effort") + 1] == "high"
    assert any(e["kind"] == "notice" and "다음 턴부터" in e["data"]["text"] for e in eng.events(sid))
    eng.http.patch(f"/v1/sessions/{sid}", json={"model": "", "effort": ""})  # 빈 글 = 기본값
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#text 셋"})
    eng.wait_idle(sid)
    assert "--model" not in fake_calls(tmp_path)[-1]["argv"] and "--effort" not in fake_calls(tmp_path)[-1]["argv"]


def test_secret_path_denied_by_hook(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#secret"})["session"]["id"]
    eng.wait_idle(sid)
    assert [e for e in eng.events(sid) if e["kind"] == "text"][-1]["data"]["text"] == "훅: deny"


# ── 이벤트 스트림 ──

def test_event_stream_hello_and_reset(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "안녕"})["session"]["id"]
    eng.wait_idle(sid)
    with eng.http.stream("GET", "/v1/events", params={"since": 0}) as r:
        lines = r.iter_lines()
        hello = json.loads(next(lines))
        assert hello["type"] == "hello" and hello["seq"] > 0
        got = [json.loads(next(lines)) for _ in range(hello["seq"])]
        assert [g["seq"] for g in got] == list(range(1, hello["seq"] + 1))
        eng.post(f"/v1/sessions/{sid}/messages", {"text": "또"})
        nxt = json.loads(next(lines))
        while nxt["type"] in ("ping", "live"):
            nxt = json.loads(next(lines))
        assert nxt["type"] == "event" and nxt["seq"] == hello["seq"] + 1 and nxt["kind"] == "user"
    eng.wait_idle(sid)
    with eng.http.stream("GET", "/v1/events", params={"since": 10**6}) as r:
        lines = r.iter_lines()
        assert json.loads(next(lines))["type"] == "hello"
        assert json.loads(next(lines))["type"] == "reset"
