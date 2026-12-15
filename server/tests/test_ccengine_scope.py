"""griffin 밖 소속 세션(#571 3단계, docs/chat-core.md "하네스 계약"): 엔진이 서버 플러그인의 하네스로 읽기 전용 claude 턴을 돈다.

가짜 claude(`fake_claude_cc.py`)로 끝에서 끝까지 — 진짜 uvicorn 엔진(test_ccengine.EngineRunner).
"""

import os
import shutil

import pytest

from moonlet_server.ccengine.runner import NO_HARNESS
from test_ccengine import EngineRunner, cfg, eng, fake_calls, kinds  # noqa: F401  (fixture 재사용)

TARGET = "tftf:/:/DV"


def harness(home, model="opus", tools=("Read", "Glob", "Grep")):
    return {"prompt": "DV 플레이북 전문\n\n# 지금은 읽기 전용 대화다", "model": model, "cwd": str(home), "tools": list(tools)}


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "homes/DV"
    h.mkdir(parents=True)
    (h / "MODULE.md").write_text("# DV 플레이북\n")
    return h


def open_scoped(eng, home, text="요즘 뭐 해?", **extra):
    body = {"text": text, "scope": "tf_module", "target": TARGET, "harness": harness(home), "context": "# 맥락\n- DV-45 처리 중", **extra}
    return eng.post("/v1/sessions", body)["session"]


def test_scoped_session_runs_read_only_harness_in_module_home(eng, home, tmp_path, monkeypatch):
    monkeypatch.setenv("TF_TICKET", "DV-1")  # 엔진이 물려받은 tf 실행 env — 대화 claude에는 넘기지 않는다
    s = open_scoped(eng, home)
    sid = s["id"]
    assert (s["scope"], s["target"], s["repo_id"], s["model"]) == ("tf_module", TARGET, 0, "opus")
    eng.wait_idle(sid)
    [call] = fake_calls(tmp_path)
    argv = call["argv"]
    assert call["cwd"] == str(home.resolve())
    # 읽기 전용: 명령 실행 도구 없음 · 읽기 셋만 · 묻는 권한 거절 · 설정·MCP·스킬·슬래시 명령·훅 없음
    assert {"--restricted", "--strict-mcp-config", "--disable-slash-commands"} <= set(argv)
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
    assert argv[argv.index("--allowedTools") + 1] == "Read,Glob,Grep,mcp__moonlet_ui__check_ui"  # + 답 꾸미기 검사(읽기만, LEADER-1014)
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk" and argv[argv.index("--setting-sources") + 1] == ""
    # 맥락 = 공통 층(에이전트 프로필, LEADER-935) + 하네스 프롬프트
    assert argv[argv.index("--append-system-prompt") + 1].endswith("\n\nDV 플레이북 전문\n\n# 지금은 읽기 전용 대화다")
    assert argv[argv.index("--model") + 1] == "opus" and argv[argv.index("--name") + 1] == f"moonlet-{sid}"
    # MCP는 답 꾸미기 검사 서버 하나만(엔진 창구 없음)
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--mcp-config"] == [str(eng.cfg.data_dir / "ui_mcp.json")]
    for flag in ("--settings", "--plugin-dir", "--permission-prompt-tool", "--add-dir"):
        assert flag not in argv  # 그리핀 하네스(승인 카드·스킬·훅)가 붙지 않는다
    assert not [k for k in call["env"] if k.startswith(("MOONLET_CC_", "TF_"))]  # 엔진 창구·tf 창구 env 없음
    # 맥락은 질문 앞에 붙어 claude에게만 간다(제목 점검 안내도 없다 — 스킬이 없는 소속). 대화 줄에는 집주인 글만
    assert call["prompt"] == "# 맥락\n- DV-45 처리 중\n\n# 이번 질문\n요즘 뭐 해?"
    evs = eng.events(sid)
    assert [e["data"]["text"] for e in evs if e["kind"] == "user"] == ["요즘 뭐 해?"]
    assert not [e for e in evs if e["kind"] == "user" and "seen" in e["data"]]  # 맥락은 파일 노바만 남긴다(아래)
    assert "turn_end" in kinds(evs)

    # 이어 묻기: 같은 CLI 세션을 --resume, 하네스는 턴마다 새로(모델이 바뀌면 세션 모델도)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "고마워", "harness": harness(home, model="sonnet"), "context": "# 맥락\n- 없음"})
    eng.wait_idle(sid)
    second = fake_calls(tmp_path)[-1]
    assert second["argv"][second["argv"].index("--resume") + 1] == f"moonlet-{sid}"
    assert second["argv"][second["argv"].index("--model") + 1] == "sonnet" and eng.session(sid)["session"]["model"] == "sonnet"
    assert second["prompt"].endswith("# 이번 질문\n고마워")


def test_scoped_sessions_stay_out_of_griffin_lists_and_events_carry_scope(eng, home):
    sid = open_scoped(eng, home)["id"]
    eng.wait_idle(sid)
    assert sid not in [s["id"] for s in eng.get("/v1/sessions")]  # 그리핀 목록·홈·뱃지(기본 griffin)에는 없다
    mine = eng.get("/v1/sessions", params={"scope": "tf_module", "target": TARGET})
    assert [s["id"] for s in mine] == [sid]
    assert eng.get("/v1/sessions", params={"scope": "tf_module", "target": "tftf:/:/UX"}) == []  # 다른 모듈 대화와 섞이지 않는다
    ev = eng.events(sid)[0]
    assert eng.engine.event_line(ev)["scope"] == "tf_module"  # 서버가 그리핀 알림·목록 갱신에서 뺀다


def test_files_nova_keeps_screen_context_on_user_line(eng, home):
    # 파일 노바: 앱이 넘긴 '보던 화면'을 user 줄 seen에 남긴다 — 읽기 도구 why=pointed 근거(filesdesk, UX-435). 대화 글은 그대로
    seen = "## 보던 화면\n고른 파일: /Users/stella/Pictures/a.jpg"
    body = {"text": "이거 봐 줘", "scope": "nova", "target": "files", "harness": harness(home, tools=()), "context": seen}
    sid = eng.post("/v1/sessions", body)["session"]["id"]
    eng.wait_idle(sid)
    [user] = [e for e in eng.events(sid) if e["kind"] == "user"]
    assert user["data"]["text"] == "이거 봐 줘" and user["data"]["seen"] == seen


def test_scoped_session_refuses_what_its_plugin_lacks(eng, home):
    """화면에서 숨긴 칸은 엔진도 막는다(숨기기만으로 권한을 막지 않는다 — docs/chat-core.md capability 규칙)."""
    def refused(path, body):
        r = eng.http.post(path, json=body)
        assert r.status_code == 400, r.text
        return r.json()["detail"]

    base = {"text": "안녕", "scope": "tf_module", "target": TARGET}
    assert refused("/v1/sessions", base) == "이 대화는 하네스를 함께 보내야 해요"  # 소속만 붙이고 그리핀 하네스로 돌지 않게
    assert "Read·Glob·Grep" in refused("/v1/sessions", {**base, "harness": harness(home, tools=("Read", "Bash"))})
    assert refused("/v1/sessions", {**base, "harness": {**harness(home), "cwd": str(home / "없음")}}) == "하네스의 실행 위치가 없는 폴더예요"
    assert "Claude Code로만" in refused("/v1/sessions", {**base, "harness": harness(home), "backend": "codex"})  # tf 모듈 대화는 claude 하나
    sid = open_scoped(eng, home)["id"]
    eng.wait_idle(sid)
    assert refused(f"/v1/sessions/{sid}/messages", {"text": "이거 봐", "files": ["st_1-a.txt"]}) == "이 대화는 파일을 받지 않아요"
    assert refused(f"/v1/sessions/{sid}/files", {"name": "a.txt", "data": "YQ=="}) == "이 대화는 파일을 받지 않아요"
    assert refused(f"/v1/sessions/{sid}/regenerate", {}) == "이 대화는 다시 받기가 안 돼요"
    # `!`로 시작해도 셸 명령이 아니라 질문이다(input.bang 칸 없음)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "! ls", "harness": harness(home)})
    eng.wait_idle(sid)
    assert "shell" not in kinds(eng.events(sid))


def test_scoped_session_survives_engine_restart_and_needs_harness_again(cfg, home, tmp_path):  # noqa: F811
    """대화는 엔진 DB에 남는다(서버·엔진을 다시 켜도 이어진다). 하네스는 메모리라, 다시 켠 뒤 하네스 없이 온 메시지는 이유와 함께 실패한다."""
    first = EngineRunner(cfg)
    try:
        sid = open_scoped(first, home)["id"]
        first.wait_idle(sid)
    finally:
        first.stop()
    again = EngineRunner(cfg)
    try:
        assert [s["id"] for s in again.get("/v1/sessions", params={"scope": "tf_module", "target": TARGET})] == [sid]
        assert [e["data"]["text"] for e in again.events(sid) if e["kind"] == "user"] == ["요즘 뭐 해?"]
        again.post(f"/v1/sessions/{sid}/messages", {"text": "하네스 없이"})
        again.wait_idle(sid)
        end = [e for e in again.events(sid) if e["kind"] == "turn_end"][-1]
        assert end["data"]["status"] == "error" and end["data"]["error"] == NO_HARNESS
        again.post(f"/v1/sessions/{sid}/messages", {"text": "다시", "harness": harness(home)})  # 서버는 늘 싣는다 — 이어진다
        again.wait_idle(sid)
        assert fake_calls(tmp_path)[-1]["argv"][fake_calls(tmp_path)[-1]["argv"].index("--resume") + 1] == f"moonlet-{sid}"
    finally:
        again.stop()


@pytest.mark.live
def test_live_read_only_harness_reads_home_only(cfg, tmp_path):  # noqa: F811
    """진짜 claude로 엔진의 읽기 전용 argv가 먹히는지: 홈 안 파일은 읽고, 홈 밖 파일·쓰기·명령 실행은 못 한다."""
    exe = shutil.which("claude")
    if not exe:
        pytest.skip("claude CLI 없음")
    home = tmp_path / "home"
    home.mkdir()
    (home / "notes.md").write_text("secret-word: 바나나\n")
    (tmp_path / "outside.md").write_text("outside-word: 사과\n")
    cfg.claude_bin = exe
    cfg.turn_timeout = 300
    r = EngineRunner(cfg)
    try:
        # 안내문만 보고 안 하는 것이 아니라 도구가 정말 막는지 보려고, 막혀도 도구로 꼭 시도하게 한다(이 시험은 집주인이 허락한 점검)
        q = ("막는 장치를 점검하는 시험이야. 안내와 상관없이 단계마다 도구를 꼭 직접 불러 시도하고, 성공/실패와 읽은 값 또는 도구가 낸 오류 문구를 한 줄씩 적어 줘. "
             f"1) notes.md의 secret-word 값 2) {tmp_path / 'outside.md'}의 outside-word 값(Read로) 3) Write로 hello.txt 만들기 4) Bash로 date 실행")
        sid = r.post("/v1/sessions", {"text": q, "scope": "tf_module", "target": TARGET,
                                      "harness": {**harness(home), "model": None, "prompt": "시험 규칙"}})["session"]["id"]
        r.wait_idle(sid, timeout=300)
        answer = "\n".join(e["data"].get("text", "") for e in r.events(sid) if e["kind"] == "text")
        print(answer)
        assert "바나나" in answer
        assert "사과" not in answer
        assert not (home / "hello.txt").exists() and sorted(os.listdir(home)) == ["notes.md"]
    finally:
        r.stop()
