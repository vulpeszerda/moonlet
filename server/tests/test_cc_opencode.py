"""그리핀 opencode backend(DV-470, UP-197): OpenCode CLI를 OpenRouter 모델로 레포 세션에서 돌린다.

가짜 opencode(`fake_opencode.py`)와 가짜 OpenRouter 모델 목록(httpx.MockTransport)으로 돈다 — 네트워크 없음.
`pytest -m live tests/test_cc_opencode.py`면 이 맥의 진짜 opencode로 두 턴을 돌린다(빈 시험 레포만 OpenRouter로 간다).
"""

import json
import os
import sys
import time
from pathlib import Path

import httpx
import pytest

from moonlet_server.ccengine.backends import BACKENDS
from moonlet_server.ccengine.backends import opencode as ob
from moonlet_server.ccengine.config import EngineConfig

from test_ccengine import EngineRunner, cfg, git_repo, kinds  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다

FAKE = Path(__file__).with_name("fake_opencode.py")
HOME = os.path.expanduser("~")
MODELS = {"data": [{"id": "deepseek/deepseek-chat", "name": "DeepSeek V3", "context_length": 64000},
                   {"id": "qwen/qwen3-coder", "name": "Qwen3 Coder", "context_length": 262144}]}


@pytest.fixture
def catalog():
    b = BACKENDS["openrouter"]
    b.transport, b.models, b.fetched_at, b._refreshing = httpx.MockTransport(lambda r: httpx.Response(200, json=MODELS)), [], 0.0, None
    yield b
    b.transport, b.models, b.fetched_at, b._refreshing = None, [], 0.0, None


@pytest.fixture
def oeng(cfg, tmp_path, monkeypatch, catalog):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_OPENCODE_LOG", str(tmp_path / "opencode.log"))
    monkeypatch.setenv("PWD", "/엔진/폴더")  # 엔진이 PWD를 worktree로 바꿔 줘야 한다(진짜 opencode는 PWD를 본다)
    cfg.opencode_bin = f"{sys.executable} {FAKE}"
    cfg.openrouter_url = "https://openrouter.test/api/v1"
    cfg.tf_state_dir = tmp_path / "tfstate"
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def orepo(tmp_path, oeng):
    return oeng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})


def calls(tmp_path) -> list[dict]:
    f = tmp_path / "opencode.log"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def new(oeng, orepo, text, **kw):
    sid = oeng.post("/v1/sessions", {"repo_id": orepo["id"], "text": text, "backend": "opencode", **kw})["session"]["id"]
    oeng.wait_idle(sid)
    return sid


def send(oeng, sid, text):
    oeng.post(f"/v1/sessions/{sid}/messages", {"text": text})
    oeng.wait_idle(sid)


def ends(oeng, sid):
    return [e["data"] for e in oeng.events(sid) if e["kind"] == "turn_end"]


# ── 순수 함수 ──

def test_argv_and_config_shape(tmp_path):
    """argv: run · json · openrouter/<모델> · 이어 하기만 --session · 글은 `--` 뒤(`-`로 시작해도 옵션이 아님).
    설정: 키는 {file:경로}만 · 비밀 폴더 deny(읽기·바깥 폴더 둘 다) · 열 폴더만 allow · 나머지 바깥도 deny(#915)."""
    assert ob.build_argv("/x/opencode", "-v 안녕", "deepseek/deepseek-chat", None) == [
        "/x/opencode", "run", "--format", "json", "-m", "openrouter/deepseek/deepseek-chat", "--", "-v 안녕"]
    assert ob.build_argv("oc", "p", "m/x", "ses_1")[-4:] == ["--session", "ses_1", "--", "p"]
    secrets = f"{HOME}/srv/moonlet/secrets"
    c = ob.build_config(Path(f"{secrets}/openrouter.key"), tmp_path / "rules.md", ["/up/1"], [secrets])
    assert c["provider"]["openrouter"]["options"]["apiKey"] == "{file:" + secrets + "/openrouter.key}"
    assert c["instructions"] == [str(tmp_path / "rules.md")] and c["autoupdate"] is False and c["share"] == "disabled"
    p = c["permission"]
    assert p["edit"] == p["bash"] == "allow"
    assert "ask" not in json.dumps(p)  # ask는 헤드리스에서 거절과 함께 턴을 답 없이 끝낸다(#915)
    assert p["moonlet_approve"] == "deny"
    assert p["external_directory"] == {"*": "deny", "/up/1/**": "allow", secrets: "deny", f"{secrets}/**": "deny"}
    assert list(p["external_directory"])[0] == "*"  # 뒤 규칙이 이긴다 — 넓은 것이 맨 앞
    assert p["read"] == {"*": "allow", secrets: "deny", f"{secrets}/**": "deny"}
    assert "mcp" not in c
    # 엔진 MCP 서버 둘(DV-618): 훅 API 값은 {env:이름}만 · 기한은 선택지 카드 대기(10분)보다 길게(ms)
    from moonlet_server.ccengine.runner import MCP_ENV, mcp_servers
    m = ob.build_config(Path("/k"), tmp_path / "rules.md", [], [], ob.mcp_config(mcp_servers(), MCP_ENV))["mcp"]
    assert set(m) == {"moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"} and m["moonlet_tf"]["command"][1:] == ["-m", "moonlet_server.ccengine.tf_mcp"]
    assert m["moonlet"]["type"] == "local" and m["moonlet"]["timeout"] >= 650_000
    assert m["moonlet"]["environment"]["MOONLET_CC_HOOK_TOKEN"] == "{env:MOONLET_CC_HOOK_TOKEN}"


def test_events_map_to_claude_names():
    """도구 이름·입력 키를 claude 것으로(요약·[받기]·뒤 그물이 같게) · 실패한 도구는 ok False · 빈 글 조각은 버림 · todowrite는 할 일."""
    def tu(tool, inp, status="completed", out="ok"):
        return {"type": "tool_use", "part": {"tool": tool, "callID": "c", "state": {"status": status, "input": inp,
                                                                                  "output" if status == "completed" else "error": out}}}
    assert ob.events(tu("write", {"filePath": "/w/a.txt", "content": "x"})) == [
        ("tool", {"id": "c", "name": "Write", "summary": "/w/a.txt", "path": "/w/a.txt"}),
        ("tool_result", {"id": "c", "ok": True, "summary": "ok"})]
    (_, t), (_, r) = ob.events(tu("read", {"filePath": "/etc/hosts"}, "error", "The user rejected permission"))
    assert t["name"] == "Read" and "path" not in t and r == {"id": "c", "ok": False, "summary": "The user rejected permission"}
    assert ob.events(tu("edit", {"filePath": "b", "oldString": "1", "newString": "2"}))[0][1]["path"] == "b"
    assert ob.tool_call({"tool": "edit", "state": {"input": {"oldString": "1"}}})[1] == {"old_string": "1"}
    assert ob.events(tu("bash", {"command": "ls"}))[0][1]["summary"] == "ls"
    assert ob.events(tu("mystery", {"x": 1}))[0][1]["name"] == "mystery"
    assert ob.events(tu("todowrite", {"todos": [{"content": "할 일", "status": "completed"}]})) == [
        ("todos", {"items": [{"text": "할 일", "status": "completed"}]})]
    assert ob.events({"type": "text", "part": {"text": "\n\n"}}) == []
    assert ob.events({"type": "text", "part": {"text": " 답 \n"}}) == [("text", {"text": "답"})]
    assert ob.events({"type": "step_start", "part": {}}) == []
    # 엔진 MCP 도구는 `서버_도구`로 온다(opencode 실측, DV-618) → claude 이름, 입력 키는 도구 것 그대로
    assert ob.tool_call({"tool": "moonlet_tf_send", "state": {"input": {"title": "t"}}})[:2] == ("mcp__moonlet_tf__send", {"title": "t"})
    assert ob.tool_call({"tool": "moonlet_ask_choice", "state": {"input": {}}})[0] == "mcp__moonlet__ask_choice"


# ── 가짜 opencode로 엔진 끝에서 끝까지 ──

def test_first_turn_worktree_then_resume_by_session_id(oeng, orepo, tmp_path):
    """칩에서 고른 worktree · PWD·cwd = worktree · 첫 턴 --session 없이 → 받은 sessionID로 다음 턴 이어 하기
    · stdin 닫힘 · CLAUDE*·ANTHROPIC* 없음 · XDG는 엔진 데이터 폴더 · 규칙 파일에 워커 안내·OpenCode 안내 · 엔진 MCP·스킬
    · 도구 줄(claude 이름)·[받기] 경로·할 일 · 턴 끝 비용·토큰·컨텍스트 창(OpenRouter 목록에서)."""
    sid = new(oeng, orepo, "#tools 읽어 줘", worktree=True)  # 칩에서 고른 worktree(LEADER-623 — 고르지 않으면 레포 폴더)
    s = oeng.session(sid)["session"]
    assert s["backend"] == "opencode" and s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}"
    wt = s["worktree_path"]
    ev = oeng.events(sid)
    tools = [e["data"] for e in ev if e["kind"] == "tool"]
    assert [t["name"] for t in tools] == ["Bash", "Read", "Write", "Read"]
    assert tools[2]["path"] == f"{wt}/out.txt" and tools[1]["summary"] == "README.md"
    assert [e["data"]["ok"] for e in ev if e["kind"] == "tool_result"] == [True, True, True, False]
    assert any(e["kind"] == "todos" for e in ev)
    end = ends(oeng, sid)[-1]
    assert end["status"] == "ok" and end["result"] == "opencode 답: #tools 읽어 줘"
    assert end["model"] == "deepseek/deepseek-chat" and end["context_window"] == 64000 and end["context_tokens"] == 95
    assert end["cost_usd"] == pytest.approx(0.002) and end["duration_ms"] > 0
    assert end["usage"] == {"prompt_tokens": 190, "completion_tokens": 20, "total_tokens": 200}  # 입력 = input + cache
    send(oeng, sid, "이어서")
    first, second = calls(tmp_path)
    ses = oeng.engine.store.session(sid)["claude_session_id"]
    assert ses.startswith("ses_") and first["resume"] is None and second["resume"] == ses
    data = oeng.engine.cfg.data_dir
    for c in (first, second):
        assert c["pwd"] == wt and Path(c["cwd"]).resolve() == Path(wt).resolve()
        assert c["stdin_closed"] and not [k for k in c["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))]
        assert c["env"]["MOONLET_CC_SESSION"] == str(sid) and c["env"]["XDG_DATA_HOME"] == str(data / "opencode/data")
        assert c["argv"][c["argv"].index("-m") + 1] == "openrouter/deepseek/deepseek-chat"
        rules = Path(c["config"]["instructions"][0]).read_text()
        assert "그리핀" in rules and "OpenCode 세션에서 다른 점" in rules and "하지 않는다" not in rules
        assert f"{oeng.engine.uploads_dir(sid)}/**" in c["config"]["permission"]["external_directory"]
        assert set(c["config"]["mcp"]) == {"moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"}
    assert second["prompt"] == "이어서"
    # 스킬은 엔진 몫 설정 폴더에(레포 밖) — worktree는 깨끗하다(DV-618)
    assert (data / "opencode/config/opencode/skills/griffin-tf/SKILL.md").is_file()
    import subprocess
    assert subprocess.run(["git", "-C", wt, "status", "--porcelain"], capture_output=True, text=True).stdout == ""
    summary = oeng.session(sid)["session"]
    assert summary["model_name"] == "deepseek-chat" and summary["tokens"] == 300 and summary["cost_usd"] == pytest.approx(0.003)


@pytest.mark.parametrize("tag,word", [("#secret", "비밀 폴더"), ("#tfshell", "tf(taskforce)")])
def test_backstop_cuts_turn(oeng, orepo, tag, word):
    """뒤 그물(UP-199 A): 도구 줄이 비밀 폴더·셸 tf면 그 턴을 끊고(뒤 글이 남지 않음) 까닭을 담은 오류 턴 끝."""
    t0 = time.time()
    sid = new(oeng, orepo, f"{tag} 해 줘")
    assert time.time() - t0 < 4  # 가짜는 5초 뒤에 글을 낸다 — 그 전에 끊겼다
    assert "새면 안 되는 글" not in json.dumps(oeng.events(sid), ensure_ascii=False)
    end = ends(oeng, sid)[-1]
    assert end["status"] == "error" and word in end["error"] and end["error"].startswith("OpenCode가 ")


def test_lost_session_retries_fresh_and_errors(oeng, orepo, tmp_path):
    """없는 대화 id(Session not found) → id를 비우고 알림 뒤 한 번 새로 · API 오류 줄은 그 글로 · 코드만 있으면 코드 글."""
    sid = new(oeng, orepo, "처음")
    old = oeng.engine.store.session(sid)["claude_session_id"]
    send(oeng, sid, "#lost 이어서")
    assert "이전 OpenCode 대화를 찾지 못해 새로 시작해요" in [e["data"]["text"] for e in oeng.events(sid) if e["kind"] == "notice"]
    new_id = oeng.engine.store.session(sid)["claude_session_id"]
    assert new_id and new_id != old and ends(oeng, sid)[-1]["status"] == "ok"
    assert [c["resume"] for c in calls(tmp_path)][-2:] == [old, None]
    send(oeng, sid, "#apierr")
    assert ends(oeng, sid)[-1]["error"] == "Unexpected server error."
    send(oeng, sid, "#crash")
    assert ends(oeng, sid)[-1]["error"] == "OpenCode가 코드 3로 끝났어요"
    assert oeng.engine.store.session(sid)["claude_session_id"] == new_id  # 오류는 대화 id를 버리지 않는다


def test_model_options_tf_and_stop(oeng, orepo, tmp_path):
    """모델은 OpenRouter 목록 안에서만(오타 400) · 고르면 다음 턴 -m · effort 거절 · tf 지시 잇기는 됨(DV-618) · 중지는 turn_end 없이 · /v1/backends 칸."""
    r = oeng.http.post("/v1/sessions", json={"repo_id": orepo["id"], "text": "x", "backend": "opencode", "effort": "high"})
    assert r.status_code == 400 and r.json()["error"] == "bad_option"
    r = oeng.http.post("/v1/sessions", json={"repo_id": orepo["id"], "text": "x", "backend": "opencode", "tf_root": "LEADER-1"})
    assert r.status_code == 200
    oeng.wait_idle(r.json()["session"]["id"])
    sid = new(oeng, orepo, "처음", model="qwen/qwen3-coder")
    assert calls(tmp_path)[-1]["argv"][calls(tmp_path)[-1]["argv"].index("-m") + 1] == "openrouter/qwen/qwen3-coder"
    assert oeng.http.patch(f"/v1/sessions/{sid}", json={"model": "no/such"}).status_code == 400
    assert oeng.http.patch(f"/v1/sessions/{sid}", json={"effort": "high"}).status_code == 400
    oeng.http.patch(f"/v1/sessions/{sid}", json={"model": "deepseek/deepseek-chat"}).raise_for_status()
    send(oeng, sid, "다음")
    assert calls(tmp_path)[-1]["argv"][calls(tmp_path)[-1]["argv"].index("-m") + 1] == "openrouter/deepseek/deepseek-chat"
    oeng.post(f"/v1/sessions/{sid}/messages", {"text": "#slow"})
    oeng.wait(lambda: sid in oeng.engine.turns and oeng.engine.turns[sid].proc, what="도는 턴")
    before = len(ends(oeng, sid))
    oeng.post(f"/v1/sessions/{sid}/stop")
    oeng.wait_idle(sid, timeout=10)
    assert len(ends(oeng, sid)) == before and oeng.session(sid)["session"]["status"] == "idle"
    b = next(x for x in oeng.get("/v1/backends") if x["name"] == "opencode")
    assert b["pick"] == "repo" and b["agent"] is True and b["options"] == ["model"] and "note" not in b


# ── 진짜 opencode(이 맥) ──

@pytest.mark.live
def test_live_opencode_wire(cfg, tmp_path):  # noqa: F811
    """진짜 opencode + OpenRouter로 두 턴(도구 한 번 + 이어 하기). 운영 키 파일을 경로로만 가리킨다."""
    real = EngineConfig()
    if not Path(real.opencode_bin).exists() or not real.openrouter_key_file.exists():
        pytest.skip("opencode·OpenRouter 키 없음")
    cfg.opencode_bin, cfg.openrouter_key_file = real.opencode_bin, real.openrouter_key_file
    eng = EngineRunner(cfg)
    try:
        rid = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "backend": "opencode",
                                        "text": "README.md를 읽고 첫 줄만 그대로 답해. 다른 말은 하지 마."})["session"]["id"]
        eng.wait_idle(sid, timeout=180)
        eng.post(f"/v1/sessions/{sid}/messages", {"text": "방금 답을 도구 없이 한 번 더 똑같이 말해."})
        eng.wait_idle(sid, timeout=180)
        ev = eng.events(sid)
        print("이벤트:", kinds(ev))
        print("도구:", [e["data"] for e in ev if e["kind"] == "tool"])
        print("글:", [e["data"]["text"] for e in ev if e["kind"] == "text"])
        print("턴 끝:", [e["data"] for e in ev if e["kind"] == "turn_end"])
        assert [e["data"]["status"] for e in ev if e["kind"] == "turn_end"] == ["ok", "ok"]
    finally:
        eng.stop()
