"""그리핀 `! 명령`(LEADER-740, ccengine/bang.py): bash를 뺀 모든 에이전트 세션에서 `!`로 시작하는 메시지는 엔진이 셸로 돌리고,
결과는 대화 줄(shell 이벤트)과 다음 에이전트 턴 앞 문맥(Claude Code `!` 모드 꼴)에 들어간다.

에이전트마다 엔진 공용 길(send_message → _consume)이라 claude·Codex·OpenRouter(레포 없는 세션) 세 가지로 끝에서 끝까지 본다.
"""

import json
import sys

import pytest

from moonlet_server import cc_view
from moonlet_server.ccengine import bang, regen
from moonlet_server.ccengine.backends import BACKENDS
from moonlet_server.ui.screens import cc as ui

from test_cc_codex import FAKE as FAKE_CODEX, MODELS_CACHE
from test_cc_openrouter import KEY, FakeOR
from test_ccengine import EngineRunner, cfg, fake_calls, git_repo  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다


# ── 순수 함수 ──

def test_command_of():
    """`!` 뒤 글이 명령(앞뒤 공백·`!` 뒤 공백 상관없음). bash 세션 · `!` 하나뿐 · 파일을 붙임 · `!`가 첫 글자가 아님은 아니다."""
    for b in [n for n in BACKENDS if n != "bash"]:  # claude·grok·codex·opencode·kimi·openrouter 모두
        assert bang.command_of(b, "! ls", []) == "ls" and bang.command_of(b, "  !ls -a ", []) == "ls -a"
        assert isinstance(bang.command_of(b, "!ls", []), bang.Command)
    assert bang.command_of("bash", "! ls", []) is None
    assert bang.command_of("claude", "!", []) is None and bang.command_of("claude", "  !  ", []) is None
    assert bang.command_of("claude", "ls !", []) is None and bang.command_of("claude", "왜 ! 이래", []) is None
    assert bang.command_of("claude", "! ls", ["/tmp/a.png"]) is None


def test_tail_keeps_last_and_marks_cut():
    t = bang.Tail()
    t.add("a" * (bang.OUTPUT_MAX * 3))
    t.add("끝")
    v = t.value()
    assert v.startswith(bang.CUT) and v.endswith("끝") and len(v) == len(bang.CUT) + bang.OUTPUT_MAX
    s = bang.Tail()
    s.add("짧음\n")
    assert s.value() == "짧음"


def test_note_like_claude_code():
    d = {"command": "ls", "stdout": "a\nb", "stderr": "warn", "exit_code": 0, "status": "done"}
    assert bang.note(d) == "<bash-input>ls</bash-input>\n<bash-stdout>a\nb</bash-stdout><bash-stderr>warn</bash-stderr>\n(종료 코드 0)"
    assert bang.note({**d, "status": "timeout", "exit_code": None, "limit_s": 600}).endswith("(시간 제한 10분에 걸려 멈춤)")
    assert bang.note({**d, "status": "stopped", "exit_code": None}).endswith("(집주인이 중지함)")


def test_shell_status_lines():
    """UX 명세 3의 상태 줄 글·톤 그대로."""
    ok = {"output": "```\nx\n```", "exit_code": 0, "duration_ms": 1234, "status": "done"}
    assert ui.shell_status(ok) == ("종료 코드 0 · 1.2초 · 다음 답에 넘겨요", "muted")
    assert ui.shell_status({**ok, "exit_code": 1, "duration_ms": 400}) == ("종료 코드 1 · 0.4초 · 다음 답에 넘겨요", "danger")
    assert ui.shell_status({**ok, "output": "", "exit_code": 1, "duration_ms": 400}) == (
        "출력 없음 · 종료 코드 1 · 0.4초 · 다음 답에 넘겨요", "danger")
    assert ui.shell_status({**ok, "output": "", "exit_code": 0}) == ("출력 없음 · 종료 코드 0 · 1.2초 · 다음 답에 넘겨요", "muted")
    assert ui.shell_status({**ok, "status": "timeout", "exit_code": None, "limit_s": 600}) == (
        "시간 제한(10분)에 걸려 멈췄어요 · 다음 답에 넘겨요", "danger")
    assert ui.shell_status({**ok, "status": "stopped", "exit_code": None}) == ("중지했어요 · 다음 답에 넘겨요", "muted")
    assert ui.shell_status({**ok, "duration_ms": 75_300})[0] == "종료 코드 0 · 1분 15초 · 다음 답에 넘겨요"


SHELL_EVENTS = [
    {"seq": 1, "kind": "user", "at": 100.0, "data": {"text": "! ls", "shell": True}},
    {"seq": 2, "kind": "shell", "at": 101.0, "data": {"command": "ls", "output": "```\nREADME.md\n```", "exit_code": 0,
                                                       "duration_ms": 1200, "status": "done"}},
    {"seq": 3, "kind": "user", "at": 102.0, "data": {"text": "! false", "shell": True}},
    {"seq": 4, "kind": "shell", "at": 103.0, "data": {"command": "false", "output": "", "exit_code": 1, "duration_ms": 400,
                                                       "status": "done"}},
]


def test_native_items_for_shell():
    """네이티브 줄(cc_view.chat): 내 말풍선 → 출력 코드 블록(answer) → 상태 줄(line). 모델 이름·[복사] 줄은 없다. 출력 없으면 상태 줄만."""
    items = cc_view.chat(SHELL_EVENTS, regen=True)
    assert [(i["key"], i["type"]) for i in items] == [("time:1", "time"), ("ev:1", "user"), ("ev:2", "answer"), ("shell:2", "line"),
                                                      ("ev:3", "user"), ("ev:4", "line")]
    code = items[2]["doc"]
    assert len(code) == 1 and code[0]["t"] == "code" and code[0]["text"] == "README.md"
    assert items[3] | {} == {"key": "shell:2", "type": "line", "text": "종료 코드 0 · 1.2초 · 다음 답에 넘겨요", "tone": "muted"}
    assert items[5]["text"] == "출력 없음 · 종료 코드 1 · 0.4초 · 다음 답에 넘겨요" and items[5]["tone"] == "danger"
    assert items[1]["text"] == "! ls"


def test_sdui_nodes_for_shell():
    """SDUI 세션 화면(렌더러 12 chat): 같은 두 줄 — 코드 블록 본문(블록 자체 [코드 복사]는 그대로) + label_small 상태 글.
    답 아래 [답 복사]·[다시 받기] 줄은 없다."""
    nodes = ui.chat(SHELL_EVENTS, regen={"call": "regen"})
    keys = [n.get("key") for n in nodes]
    assert keys == ["time:1", "ev:1", "ev:2", "shell:2", "ev:3", "ev:4"]
    dump = json.dumps(nodes, ensure_ascii=False)
    assert "코드 복사" in dump and "답 복사" not in dump and "다시 받기" not in dump
    status = nodes[3]
    assert status["type"] == "text" and status["style"] == "label_small" and status["color"] == "text_muted"
    assert nodes[5]["color"] == "danger" and nodes[5]["text"].startswith("출력 없음 · 종료 코드 1")
    # 옛 렌더러(conversation → event_node)도 그린다
    assert ui.event_node(SHELL_EVENTS[1])["type"] == "column"


def test_regen_skips_shell_messages():
    """[다시 받기]는 `!` 명령을 에이전트에게 다시 보내지 않는다."""
    evs = [{"seq": 1, "kind": "user", "data": {"text": "안녕"}}, {"seq": 2, "kind": "text", "data": {"text": "네"}},
           {"seq": 3, "kind": "user", "data": {"text": "! ls", "shell": True}},
           {"seq": 4, "kind": "user", "data": {"text": "요약해 줘"}}, {"seq": 5, "kind": "text", "data": {"text": "요약"}}]
    p = regen.plan(evs, fork=False)
    assert [m["text"] for m in p["messages"]] == ["요약해 줘"]
    # `!` 명령만 있고 아직 답이 없으면 다시 받을 것은 앞 질문
    assert regen.plan(evs[:3], fork=False)["after"] == 1


# ── 엔진 끝에서 끝까지 ──

@pytest.fixture
def eng(cfg):  # noqa: F811
    cfg.shell_timeout = 3
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def repo(tmp_path, eng):
    return eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})


def shells(eng, sid):
    return [e["data"] for e in eng.events(sid) if e["kind"] == "shell"]


def send(eng, sid, text):
    eng.post(f"/v1/sessions/{sid}/messages", {"text": text})
    eng.wait_idle(sid)


def test_claude_bang_runs_in_repo_and_feeds_next_turn(eng, repo, tmp_path):
    """`! ls`: claude를 부르지 않고 레포 폴더에서 돈다 → shell 이벤트(turn_end 없음) → 다음 메시지 앞에 결과가 붙는다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "! ls; echo 오류 >&2"})["session"]["id"]
    eng.wait_idle(sid)
    (d,) = shells(eng, sid)
    assert d["command"] == "ls; echo 오류 >&2" and d["exit_code"] == 0 and d["status"] == "done"
    assert "README.md" in d["output"] and "오류" in d["output"] and d["output"].startswith("```")
    ev = eng.events(sid)
    assert [e["kind"] for e in ev if e["kind"] in ("user", "shell", "turn_end", "text")] == ["user", "shell"]
    assert ev[0]["data"] == {"text": "! ls; echo 오류 >&2", "queued": False, "shell": True}
    assert fake_calls(tmp_path) == []  # 에이전트 턴을 시작하지 않는다
    send(eng, sid, "방금 결과 요약해 줘")
    (call,) = fake_calls(tmp_path)
    p = call["prompt"]
    assert p.startswith(bang.NOTE) and "<bash-input>ls; echo 오류 >&2</bash-input>" in p
    assert "<bash-stdout>README.md</bash-stdout><bash-stderr>오류</bash-stderr>" in p and p.endswith("방금 결과 요약해 줘")
    send(eng, sid, "다음")
    assert fake_calls(tmp_path)[-1]["prompt"].endswith("다음") and bang.NOTE not in fake_calls(tmp_path)[-1]["prompt"]  # 한 번만


def test_bang_exit_code_and_empty_output(eng, repo):
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "!false"})["session"]["id"]
    eng.wait_idle(sid)
    (d,) = shells(eng, sid)
    assert d["exit_code"] == 1 and d["output"] == "" and ui.shell_status(d)[0].startswith("출력 없음 · 종료 코드 1 · ")


def test_bang_stop_and_timeout(eng, repo):
    """[중지]·Esc(stop)면 프로세스 그룹을 끝내고 "중지했어요". 시간 제한을 넘으면 멈추고 "시간 제한". 도는 동안 '셸 명령 실행 중'."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "! echo 시작; sleep 30"})["session"]["id"]
    live = eng.wait(lambda: (lv := eng.session(sid)["live"]) and "시작" in lv["text"] and lv, what="흐르는 출력")
    assert live["status"] == bang.LIVE_STATUS and live["text"].startswith("```")
    assert eng.session(sid)["session"]["status"] == "running"
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid, timeout=5)
    (d,) = shells(eng, sid)
    assert d["status"] == "stopped" and d["exit_code"] is None and "시작" in d["output"]
    assert not [e for e in eng.events(sid) if e["kind"] == "notice"]  # 상태 줄이 알린다 — 따로 "중지했어요" 알림 줄은 없다
    send(eng, sid, "! sleep 30")
    d = shells(eng, sid)[-1]
    assert d["status"] == "timeout" and d["limit_s"] == 3 and ui.shell_status(d)[0].startswith("시간 제한(3초)")


def test_bang_waits_behind_running_turn(eng, repo, tmp_path, monkeypatch):
    """에이전트 턴이 도는 중의 `!`는 대기 말풍선([지금 보내기] 없음) → 턴이 끝나면 차례대로: 명령 → 그 뒤 메시지는 결과를 안고 다음 턴."""
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "1.5")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    assert eng.post(f"/v1/sessions/{sid}/messages", {"text": "! echo 끼움"}) == {"queued": True}
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "이어서"})
    w = eng.session(sid)["waiting"]
    assert [i["text"] for i in w["items"]] == ["! echo 끼움", "이어서"] and w["now"] is False
    assert eng.http.post(f"/v1/sessions/{sid}/waiting/now").status_code == 409
    eng.wait_idle(sid)
    prompts = [c["prompt"] for c in fake_calls(tmp_path)]
    assert prompts[0] == "#slow" and len(prompts) == 2
    assert "<bash-input>echo 끼움</bash-input>" in prompts[1] and prompts[1].endswith("이어서")
    order = [(e["kind"], e["data"].get("text")) for e in eng.events(sid) if e["kind"] in ("user", "shell", "turn_end")]
    assert order == [("user", "#slow"), ("turn_end", None), ("user", "! echo 끼움"), ("user", "이어서"), ("shell", None),
                     ("turn_end", None)]


def test_codex_bang(cfg, tmp_path, monkeypatch):  # noqa: F811
    """Codex 세션도 같은 길: 작업 폴더에서 돌고 다음 codex 턴의 프롬프트 앞에 결과가 붙는다."""
    monkeypatch.setenv("MOONLET_FAKE_CODEX_LOG", str(tmp_path / "codex.log"))
    cfg.codex_bin = f"{sys.executable} {FAKE_CODEX}"
    cfg.tf_state_dir = tmp_path / "tfstate"
    cfg.codex_models = tmp_path / "models_cache.json"
    cfg.codex_models.write_text(json.dumps(MODELS_CACHE))
    r = EngineRunner(cfg)
    try:
        path = git_repo(tmp_path / "work/demo")
        rid = r.post("/v1/repos", {"path": str(path), "name": "demo"})["id"]
        sid = r.post("/v1/sessions", {"repo_id": rid, "text": "! pwd", "backend": "codex"})["session"]["id"]
        r.wait_idle(sid)
        (d,) = shells(r, sid)
        assert str(path.resolve()) in d["output"] and d["exit_code"] == 0
        assert not (tmp_path / "codex.log").exists()
        send(r, sid, "결과 봐 줘")
        (call,) = [json.loads(x) for x in (tmp_path / "codex.log").read_text().splitlines()]
        assert "<bash-input>pwd</bash-input>" in call["prompt"] and call["prompt"].rstrip().endswith("결과 봐 줘")
    finally:
        r.stop()


def test_openrouter_bang_in_home(cfg, tmp_path):  # noqa: F811
    """레포 없는 OpenRouter 채팅도: 홈 폴더에서 돌고, 다음 요청의 마지막 user 글 앞에 결과가 붙는다."""
    b, f = BACKENDS["openrouter"], FakeOR()
    import httpx
    b.transport, b.models, b.fetched_at, b._refreshing = httpx.MockTransport(f), [], 0.0, None
    key = tmp_path / "secrets/openrouter.key"
    key.parent.mkdir(parents=True)
    key.write_text(KEY)
    cfg.openrouter_key_file, cfg.openrouter_url = key, "https://openrouter.test/api/v1"
    r = EngineRunner(cfg)
    try:
        sid = r.post("/v1/sessions", {"backend": "openrouter", "text": "! echo 채팅에서"})["session"]["id"]
        r.wait_idle(sid)
        (d,) = shells(r, sid)
        assert "채팅에서" in d["output"] and f.calls == []
        send(r, sid, "안녕?")
        last = f.calls[-1]["body"]["messages"][-1]["content"]
        text = last if isinstance(last, str) else last[0]["text"]
        assert "<bash-input>echo 채팅에서</bash-input>" in text and text.endswith("안녕?")
    finally:
        r.stop()
        b.transport, b.models, b.fetched_at, b._refreshing = None, [], 0.0, None
