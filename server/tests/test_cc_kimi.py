"""그리핀 Kimi Code backend(DV-654, 집주인 지시 LEADER-644): `kimi -p --output-format stream-json` 와이어 번역 · grok과 같은 턴 흐름.

가짜 kimi(`fake_kimi.py`, 2.5.2 CLI 코드에서 옮긴 줄 꼴)로 돈다. `pytest -m live tests/test_cc_kimi.py`면 이 맥의 진짜 kimi로 두 턴을 돌린다
— 빈 시험 레포만 Moonshot으로 간다(`kimi login`이 돼 있어야 한다).
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from moonlet_server.ccengine.backends import kimi as kb
from moonlet_server.ccengine.config import EngineConfig

from test_ccengine import EngineRunner, _wait_ask, cfg, git_repo, kinds  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다

FAKE = Path(__file__).with_name("fake_kimi.py")
# `kimi login` 뒤 `~/.kimi-code/config.toml` 꼴(CLI 코드 `applyManagedKimiCodeConfig`에서 옮김 — 키 칸은 비움)
CONFIG = '''default_model = "kimi-code/kimi-for-coding"

[providers."managed:kimi-code"]
type = "kimi"
base_url = "https://api.kimi.com/coding/v1"
api_key = ""

[models."kimi-code/kimi-for-coding"]
provider = "managed:kimi-code"
model = "kimi-for-coding"
max_context_size = 262144
display_name = "Kimi for Coding"
support_efforts = ["low", "high"]
default_effort = "high"

[models."kimi-code/kimi-k3-turbo"]
provider = "managed:kimi-code"
model = "kimi-k3-turbo"
max_context_size = 131072
'''


@pytest.fixture
def keng(cfg, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_KIMI_LOG", str(tmp_path / "kimi.log"))
    monkeypatch.setenv("MOONLET_FAKE_KIMI_HOME", str(tmp_path))  # 대화 기록 자리 = kimi_config 옆 sessions/
    cfg.kimi_bin = f"{sys.executable} {FAKE}"
    cfg.tf_state_dir = tmp_path / "tfstate"
    cfg.kimi_config = tmp_path / "kimi-config.toml"
    cfg.kimi_config.write_text(CONFIG)
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def krepo(tmp_path, keng):
    return keng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})


def calls(tmp_path) -> list[dict]:
    f = tmp_path / "kimi.log"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def new(keng, krepo, text, **kw):
    sid = keng.post("/v1/sessions", {"repo_id": krepo["id"], "text": text, "backend": "kimi", **kw})["session"]["id"]
    keng.wait_idle(sid)
    return sid


def send(keng, sid, text):
    keng.post(f"/v1/sessions/{sid}/messages", {"text": text})
    keng.wait_idle(sid)


def ends(keng, sid):
    return [e["data"] for e in keng.events(sid) if e["kind"] == "turn_end"]


# ── 순수 함수 ──

def test_argv_models_and_mcp_shape(tmp_path):
    """argv: 글은 `--prompt=`로 붙여(`-`로 시작해도 옵션이 아님) · `--auto` 없음(print 모드와 함께 못 쓴다) · 모델 `-m` · 이어 하기 `-S`.
    모델 목록: 별칭이 id, 기본 모델이 맨 앞, 노력 없음 · 설정이 없으면 빈 목록. MCP 설정: 엔진 머리말 + mcpServers."""
    assert kb.build_argv("/n /k", "-v 안녕", None) == ["/n", "/k", "--prompt=-v 안녕", "--output-format", "stream-json"]
    assert kb.build_argv("k", "p", "ses-1", "kimi-code/x")[-4:] == ["-m", "kimi-code/x", "-S", "ses-1"]
    (tmp_path / "c.toml").write_text(CONFIG)
    models = kb.load_models(tmp_path / "c.toml")
    assert [(m["id"], m["name"], m["note"], m["efforts"]) for m in models] == [
        ("kimi-code/kimi-for-coding", "Kimi for Coding", "기본 모델", []), ("kimi-code/kimi-k3-turbo", "kimi-k3-turbo", "", [])]
    # 고를 노력은 없어도 그 모델이 늘 쓰는 노력은 싣는다 · support_efforts가 없는 모델은 노력 없음(LEADER-708)
    assert [(m["default_effort"], m["no_effort"]) for m in models] == [("high", False), (None, True)]
    assert kb.load_models(tmp_path / "없음.toml") == []
    (tmp_path / "bad.toml").write_text("default_model = ")
    assert kb.load_models(tmp_path / "bad.toml") == []
    from moonlet_server.ccengine.runner import mcp_servers
    text = kb.mcp_json(mcp_servers())
    assert text.startswith(kb.JSON_HEAD)
    m = json.loads(text)["mcpServers"]
    assert set(m) == {"moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"} and m["moonlet_tf"]["args"] == ["-m", "moonlet_server.ccengine.tf_mcp"]
    assert m["moonlet"]["toolTimeoutMs"] >= 650_000 and "PYTHONPATH" in m["moonlet"]["env"]


def test_translate_wire_to_claude_lines():
    """도구 부르기(arguments는 JSON 글) → claude tool_use(이름·`path`→`file_path`·할 일) · 결과 줄 · 오류 글이면 실패 ·
    resume_hint → turn_start(세션 id) + 마지막 글로 result · error 줄 → 오류 result · 버전·재시도 줄은 버림."""
    st: dict = {}
    def use(name, args):
        (line,) = kb.translate({"role": "assistant", "tool_calls": [{"id": "c", "function": {"name": name, "arguments": json.dumps(args)}}]}, st)
        return line["message"]["content"][0]
    assert use("Read", {"path": "/w/a.py", "n_lines": 5}) == {"type": "tool_use", "id": "c", "name": "Read", "input": {"file_path": "/w/a.py", "n_lines": 5}}
    assert use("Bash", {"command": "ls"})["input"] == {"command": "ls"}
    assert use("Agent", {"prompt": "x"})["name"] == "Task" and use("FetchURL", {"url": "u"})["name"] == "WebFetch"
    assert use("TodoList", {"todos": [{"title": "할 일", "status": "done"}]}) == {
        "type": "tool_use", "id": "c", "name": "TodoWrite", "input": {"todos": [{"content": "할 일", "status": "done"}]}}
    assert use("mcp__moonlet_tf__send", {"title": "t"})["name"] == "mcp__moonlet_tf__send"
    (bad,) = kb.translate({"role": "assistant", "tool_calls": [{"id": "c", "function": {"name": "Bash", "arguments": "{깨짐"}}]}, st)
    assert bad["message"]["content"][0]["input"] == {"arguments": "{깨짐"}
    (r,) = kb.translate({"role": "tool", "tool_call_id": "c", "content": "Error: no such file"}, st)
    assert r["message"]["content"][0]["is_error"] is True
    assert kb.translate({"role": "tool", "tool_call_id": "c", "content": "ok"}, st)[0]["message"]["content"][0]["is_error"] is False
    assert kb.translate({"role": "assistant", "content": "  답  "}, st)[0]["message"]["content"] == [{"type": "text", "text": "답"}]
    assert kb.translate({"role": "assistant", "content": "\n"}, st) == []
    init, res = kb.translate({"role": "meta", "type": "session.resume_hint", "session_id": "s-1"}, st)
    assert init["session_id"] == "s-1" and res["result"] == "답" and res["is_error"] is False
    assert kb.translate({"type": "error", "message": "busy"}, st)[0]["is_error"] is True
    for msg in ({"role": "meta", "type": "system.version"}, {"role": "meta", "type": "turn.step.retrying"}):
        assert kb.translate(msg, st) == []


def test_wire_usage_reads_last_turn(tmp_path):
    """대화 기록(DV-661): 마지막 `turn.prompt` 뒤만 · 컨텍스트 = 마지막 turn_recorded · 사용량은 호출 합 · 창은 쓴 모델의 max_context_size
    · 파일 없음·깨진 줄·숫자 아닌 값·이상한 id → 표시 칸 없음({}) · 설정에 없는 모델이면 창만 None."""
    (tmp_path / "config.toml").write_text(CONFIG)
    wire = tmp_path / "sessions/wd_x/session_a1/agents/main/wire.jsonl"
    wire.parent.mkdir(parents=True)
    rec = lambda **r: json.dumps(r) + "\n"  # noqa: E731
    use = lambda model, i, o, cr: rec(type="usage.record", model=model, usageScope="turn",  # noqa: E731
                                      usage={"inputOther": i, "output": o, "inputCacheRead": cr, "inputCacheCreation": 0})
    wire.write_text(rec(type="turn.prompt") + use("kimi-code/kimi-for-coding", 9, 9, 9) + rec(type="token_counting.turn_recorded", tokens=999)
                    + rec(type="turn.prompt") + "깨진 줄\n" + use("kimi-code/kimi-k3-turbo", 1578, 28, 12544)
                    + rec(type="token_counting.measured", tokens=14100) + rec(type="token_counting.turn_recorded", turnId=1, tokens=14150))
    cfg_path = tmp_path / "config.toml"
    assert kb.wire_usage(cfg_path, "session_a1") == {
        "context_tokens": 14150, "context_window": 131072,
        "usage": {"prompt_tokens": 14122, "completion_tokens": 28, "total_tokens": 14150}}
    from moonlet_server.ui.screens.cc import context_left
    assert context_left(kb.wire_usage(cfg_path, "session_a1")) == 89  # 14150/131072 = 10.8% 씀 → 올림 11 → 89% 남음
    assert kb.wire_usage(cfg_path, "없는-id") == {} and kb.wire_usage(cfg_path, None) == {} and kb.wire_usage(cfg_path, "*/..") == {}
    wire.write_text(rec(type="turn.prompt") + rec(type="token_counting.turn_recorded", tokens="많이"))
    assert kb.wire_usage(cfg_path, "session_a1") == {}
    wire.write_text(rec(type="turn.prompt") + use("other/model", 1, 1, 1) + rec(type="token_counting.turn_recorded", tokens=3))
    assert kb.wire_usage(cfg_path, "session_a1")["context_window"] is None


# ── 가짜 kimi로 엔진 끝에서 끝까지 ──

def test_turn_end_carries_context_and_tokens(keng, krepo):
    """턴 끝에 컨텍스트(이 턴의 마지막 값)·창(고른 모델)·입력/출력 토큰 · 세션 목록 요약에도 · 화면 턴 끝 줄에 '컨텍스트 N% 남음'·토큰
    · 기록이 없거나 깨졌으면 표시만 빠지고 턴은 ok."""
    from moonlet_server.ui.screens.cc import event_node
    sid = new(keng, krepo, "처음")
    send(keng, sid, "이어서")
    first, second = ends(keng, sid)
    assert (first["context_tokens"], first["context_window"]) == (14000, 262144) and second["context_tokens"] == 15000
    assert second["usage"] == {"prompt_tokens": 27000, "completion_tokens": 48, "total_tokens": 27048}  # 두 번째 턴 것만
    summary = keng.session(sid)["session"]
    assert (summary["context_tokens"], summary["context_window"]) == (15000, 262144)
    line = event_node({"kind": "turn_end", "data": second})["text"]
    assert "컨텍스트 94% 남음" in line and "입력 27,000 · 출력 48 토큰" in line and "$" not in line
    keng.http.patch(f"/v1/sessions/{sid}", json={"model": "kimi-code/kimi-k3-turbo"}).raise_for_status()
    send(keng, sid, "모델 바꿔서")
    assert ends(keng, sid)[-1]["context_window"] == 131072
    send(keng, sid, "#usage 공식 줄")  # 공식 사용량 줄이 오면 토큰은 그 값, 컨텍스트는 그대로 기록에서(LEADER-655)
    end = ends(keng, sid)[-1]
    assert end["usage"] == {"prompt_tokens": 21000, "completion_tokens": 50, "total_tokens": 21050}
    assert (end["context_tokens"], end["context_window"]) == (17000, 131072)
    assert "turn.usage" not in json.dumps(keng.events(sid), ensure_ascii=False)
    send(keng, sid, "#badwire")
    other = new(keng, krepo, "#nowire")
    for end in (ends(keng, sid)[-1], ends(keng, other)[-1]):
        assert end["status"] == "ok" and end.get("context_tokens") is None and "usage" not in end
        node = event_node({"kind": "turn_end", "data": end})  # 보일 값이 없으면 줄이 없다(#594)
        assert node is None or "컨텍스트" not in node["text"]

def test_first_turn_then_resume_by_session_id(keng, krepo, tmp_path):
    """레포 폴더에서(LEADER-623) · 첫 턴은 -S 없이, 워커 안내를 글 앞에 · 끝 줄의 세션 id로 다음 턴 -S(안내 없이)
    · stdin 닫힘 · CLAUDE*·ANTHROPIC* 없음 · 폴더 신뢰 env · 엔진 MCP·스킬은 `.kimi-code/`에 두고 git에서 감춤
    · 도구 줄(claude 이름)·[받기] 경로·할 일·실패한 도구."""
    sid = new(keng, krepo, "#tools 읽어 줘")
    s = keng.session(sid)["session"]
    assert s["backend"] == "kimi" and s["workspace"] != "worktree"
    wd = keng.engine.workdir(keng.engine.store.session(sid))
    ev = keng.events(sid)
    tools = [e["data"] for e in ev if e["kind"] == "tool"]
    assert [t["name"] for t in tools] == ["Bash", "Read", "Write", "Edit"]
    assert tools[1]["summary"] == "README.md" and tools[2]["path"] == f"{wd}/out.txt"
    assert [e["data"]["ok"] for e in ev if e["kind"] == "tool_result"] == [True, True, True, False, True]
    assert any(e["kind"] == "todos" and e["data"]["items"] == [{"text": "할 일", "status": "in_progress"}] for e in ev)
    end = ends(keng, sid)[-1]
    assert end["status"] == "ok" and end["result"] == "kimi 답: #tools 읽어 줘"
    send(keng, sid, "이어서")
    first, second = calls(tmp_path)
    kid = keng.engine.store.session(sid)["claude_session_id"]
    assert kid.startswith("session-") and first["resume"] is None and second["resume"] == kid
    assert "Kimi Code 세션에서 다른 점" in first["prompt"] and "그리핀" in first["prompt"] and first["prompt"].endswith("#tools 읽어 줘")
    assert second["prompt"] == "이어서"
    for c in (first, second):
        assert Path(c["cwd"]).resolve() == Path(wd).resolve() and c["stdin_closed"]
        assert "--auto" not in c["argv"] and not [k for k in c["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))]
        assert c["env"]["KIMI_CODE_TRUST_WORKSPACE"] == "1" and c["env"]["MOONLET_CC_SESSION"] == str(sid)
    assert set(json.loads((Path(wd) / ".kimi-code/mcp.json").read_text())["mcpServers"]) == {"moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"}
    assert (Path(wd) / ".kimi-code/skills/griffin-tf/SKILL.md").is_file()
    assert subprocess.run(["git", "-C", wd, "status", "--porcelain"], capture_output=True, text=True).stdout == ""


def test_mcp_choice_reaches_engine(keng, krepo):
    """kimi가 `.kimi-code/mcp.json`의 엔진 MCP를 띄워 선택지 카드를 낸다 — 집주인 답이 돌아온다(DV-618과 같은 도구)."""
    choice = {"question": "무엇을 고를까요?", "options": ["사과", "배"]}
    sid = keng.post("/v1/sessions", {"repo_id": krepo["id"], "backend": "kimi",
                                     "text": f"#mcp moonlet__ask_choice {json.dumps(choice, ensure_ascii=False)}"})["session"]["id"]
    ask = _wait_ask(keng, sid)
    assert ask["kind"] == "choice" and ask["payload"]["choices"] == ["사과", "배"]
    keng.post(f"/v1/asks/{ask['id']}", {"choice": "배"})
    keng.wait_idle(sid)
    assert [e for e in keng.events(sid) if e["kind"] == "text"][-1]["data"]["text"] == "mcp: 배"
    assert [e["data"]["name"] for e in keng.events(sid) if e["kind"] == "tool"] == ["mcp__moonlet__ask_choice"]


@pytest.mark.parametrize("tag,word", [("#secret", "비밀 폴더"), ("#tfshell", "tf(taskforce)")])
def test_backstop_cuts_turn(keng, krepo, tag, word):
    """뒤 그물: 도구 줄이 비밀 폴더·셸 tf면 그 턴을 끊고(뒤 글이 남지 않음) 까닭을 담은 오류 턴 끝."""
    t0 = time.time()
    sid = new(keng, krepo, f"{tag} 해 줘")
    assert time.time() - t0 < 4  # 가짜는 5초 뒤에 글을 낸다 — 그 전에 끊겼다
    assert "새면 안 되는 글" not in json.dumps(keng.events(sid), ensure_ascii=False)
    end = ends(keng, sid)[-1]
    assert end["status"] == "error" and word in end["error"] and end["error"].startswith("Kimi Code가 ")


def test_lost_session_retries_fresh_and_errors(keng, krepo, tmp_path):
    """없는 세션 id → id를 비우고 알림 뒤 한 번 새로(안내를 다시 붙여) · error 줄은 그 글로 · 코드만 있으면 코드 글 · 오류는 id를 버리지 않는다."""
    sid = new(keng, krepo, "처음")
    old = keng.engine.store.session(sid)["claude_session_id"]
    send(keng, sid, "#lost 이어서")
    assert "이전 Kimi Code 대화를 찾지 못해 새로 시작해요" in [e["data"]["text"] for e in keng.events(sid) if e["kind"] == "notice"]
    new_id = keng.engine.store.session(sid)["claude_session_id"]
    assert new_id and new_id != old and ends(keng, sid)[-1]["status"] == "ok"
    retried = calls(tmp_path)[-2:]
    assert [c["resume"] for c in retried] == [old, None] and "Kimi Code 세션에서 다른 점" in retried[1]["prompt"]
    send(keng, sid, "#occupied")
    end = ends(keng, sid)[-1]  # 오류 result 줄의 글은 result 칸에(화면은 error 또는 result를 보인다)
    assert end["status"] == "error" and end["result"] == "Session is busy in another client."
    send(keng, sid, "#crash")
    assert ends(keng, sid)[-1]["error"] == "Kimi Code가 코드 3로 끝났어요"
    assert keng.engine.store.session(sid)["claude_session_id"] == new_id


def test_model_options_and_stop(keng, krepo, tmp_path):
    """모델은 설정의 별칭만(오타 400) · 첫 메시지 전에 고른 모델로 -m · 고치면 다음 턴 -m · effort 거절 · 중지는 turn_end 없이
    · /v1/backends 줄에 모델 목록."""
    r = keng.http.post("/v1/sessions", json={"repo_id": krepo["id"], "text": "x", "backend": "kimi", "effort": "high"})
    assert r.status_code == 400
    r = keng.http.post("/v1/sessions", json={"repo_id": krepo["id"], "text": "x", "backend": "kimi", "model": "no/such"})
    assert r.status_code == 400
    sid = new(keng, krepo, "처음", model="kimi-code/kimi-k3-turbo")
    argv = calls(tmp_path)[-1]["argv"]
    assert argv[argv.index("-m") + 1] == "kimi-code/kimi-k3-turbo"
    assert keng.http.patch(f"/v1/sessions/{sid}", json={"model": "no/such"}).status_code == 400
    assert keng.http.patch(f"/v1/sessions/{sid}", json={"effort": "high"}).status_code == 400
    keng.http.patch(f"/v1/sessions/{sid}", json={"model": "kimi-code/kimi-for-coding"}).raise_for_status()
    send(keng, sid, "다음")
    argv = calls(tmp_path)[-1]["argv"]
    assert argv[argv.index("-m") + 1] == "kimi-code/kimi-for-coding"
    keng.post(f"/v1/sessions/{sid}/messages", {"text": "#slow"})
    keng.wait(lambda: sid in keng.engine.turns and keng.engine.turns[sid].proc, what="도는 턴")
    before = len(ends(keng, sid))
    keng.post(f"/v1/sessions/{sid}/stop")
    keng.wait_idle(sid, timeout=10)
    assert len(ends(keng, sid)) == before and keng.session(sid)["session"]["status"] == "idle"
    b = next(x for x in keng.get("/v1/backends") if x["name"] == "kimi")
    assert b["pick"] == "repo" and b["agent"] is True and b["options"] == ["model"] and b["label"] == "Kimi Code"
    assert [m["id"] for m in b["models"]] == ["kimi-code/kimi-for-coding", "kimi-code/kimi-k3-turbo"]


def test_default_model_effort_from_config_then_wire(keng, krepo, tmp_path):
    """'기본'이 풀린 실제 값(LEADER-708): 턴 전에는 kimi 설정(default_model · 그 모델의 default_effort), 턴 뒤에는 대화 기록의
    llm.request(modelAlias·thinkingEffort)로 이 세션이 실제로 쓴 것. 노력이 없는 모델은 effort 이벤트가 없다."""
    b = next(x for x in keng.get("/v1/backends") if x["name"] == "kimi")
    assert (b["default_model"], b["default_effort"]) == ("kimi-code/kimi-for-coding", "high")
    sid = new(keng, krepo, "처음")
    s = keng.session(sid)["session"]
    assert (s["model_used"], s["effort_used"]) == ("kimi-code/kimi-for-coding", "high")
    keng.http.patch(f"/v1/sessions/{sid}", json={"model": "kimi-code/kimi-k3-turbo"}).raise_for_status()
    send(keng, sid, "다음")
    s = keng.session(sid)["session"]
    assert (s["model_used"], s["effort_used"]) == ("kimi-code/kimi-k3-turbo", None)
    assert kb.wire_resolved(tmp_path / "kimi-config.toml", "../x") == {} and kb.wire_resolved(tmp_path / "없음.toml", "s") == {}


def test_regenerate_new_session_keeps_rules_and_earlier_talk(keng, krepo, tmp_path):
    """[다시 받기](LEADER-642): `kimi -S`는 세션 id로만 잇는다 — 새 kimi 세션으로. 새 대화라 워커 안내가 다시 맨 앞에 붙고,
    그 뒤에 앞 대화 맥락, 끝에 같은 질문."""
    sid = new(keng, krepo, "첫 질문")
    send(keng, sid, "둘째 질문")
    assert keng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": False}
    keng.wait(lambda: len(ends(keng, sid)) >= 3, what="턴 끝 3개")
    keng.wait_idle(sid)
    c = calls(tmp_path)[-1]
    assert c["resume"] is None
    assert kb.KIMI_NOTE in c["prompt"] and c["prompt"].index(kb.KIMI_NOTE) < c["prompt"].index("<지난 대화>")
    assert "[Kimi Code] kimi 답: 첫 질문" in c["prompt"] and c["prompt"].endswith("\n\n둘째 질문")


# ── 진짜 kimi(이 맥) ──

@pytest.mark.live
def test_live_kimi_wire(cfg, tmp_path):  # noqa: F811
    """진짜 kimi로 두 턴(도구 한 번 + 이어 하기). `kimi login`이 안 돼 있으면 건너뛴다(모델 별칭이 없다)."""
    real = EngineConfig()
    if not Path(real.kimi_bin.split()[-1]).exists() or not kb.load_models(real.kimi_config):
        pytest.skip("kimi 없음 또는 로그인 전(~/.kimi-code/config.toml에 모델 없음)")
    cfg.kimi_bin, cfg.kimi_config = real.kimi_bin, real.kimi_config
    eng = EngineRunner(cfg)
    try:
        rid = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "backend": "kimi",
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
        from moonlet_server.ui.screens.cc import event_node
        first, second = [e["data"] for e in ev if e["kind"] == "turn_end"]
        print("턴 끝 줄:", [event_node({"kind": "turn_end", "data": d})["text"] for d in (first, second)])
        assert all(isinstance(d.get("context_tokens"), int) and isinstance(d.get("context_window"), int) for d in (first, second))
        assert second["context_tokens"] > first["context_tokens"]  # 두 번째 턴 값을 읽었다(앞 턴 값이 아님)
        # 도구를 쓴 첫 턴은 호출이 둘 — kimi가 끝날 때 마저 쓰는 뒤 호출 줄까지 읽었다(턴 끝 줄에서 읽으면 첫 호출만 보였다)
        assert first["usage"]["prompt_tokens"] > first["context_tokens"]
    finally:
        eng.stop()
