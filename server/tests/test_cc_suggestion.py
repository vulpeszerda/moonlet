"""그리핀 입력어 추천(집주인 지시 LEADER-973, UX-267 A안): Claude Code `--prompt-suggestions`의 `prompt_suggestion` 한 줄을
엔진이 세션의 마지막 추천으로 두고(새 턴·보내기에 지움), 서버 화면이 보일 때만 입력창 `composer.suggestion`에 싣는다.

CLI 2.1.331부터 추천이 result 0.7초쯤 뒤에 온다. stdin이 먼저 닫히면 오지 않는다(#895 실측) — 가짜 claude의 `#suggest`가 그대로 따른다.
"""

import json
import time

from moonlet_server import cc_view
from moonlet_server.ccengine import parser
from moonlet_server.ccengine.backends import BACKENDS
from moonlet_server.ccengine.backends import grok as gb
from moonlet_server.ccengine.backends import kimi as kb
from test_ccengine import EngineRunner, _bare_engine, _sess, cfg, eng, fake_calls, git_repo, repo  # noqa: F401  (fixture 재사용)


def test_parser_reads_prompt_suggestion():
    line = {"type": "prompt_suggestion", "suggestion": "  시험도 돌려 줘\n", "uuid": "u", "session_id": "s"}
    assert parser.parse_line(json.dumps(line)) == [("suggestion", {"text": "시험도 돌려 줘"})]
    assert parser.parse_line(json.dumps({**line, "suggestion": "   "})) == []  # 빈 추천은 버린다
    assert parser.parse_line(json.dumps({**line, "suggestion": None})) == []
    assert parser.parse_line(json.dumps({**line, "parent_tool_use_id": "t1"})) == []  # 하위 작업 안쪽은 본 대화가 아니다


def test_only_claude_argv_asks_for_suggestions(cfg, tmp_path):  # noqa: F811
    """Claude 세션 argv(그리핀 · 노바 같은 소속 대화)에만 붙는다. codex·grok·kimi에는 이 기능이 없다(DV-1428)."""
    e = _bare_engine(cfg)
    e.cfg.data_dir.mkdir(parents=True, exist_ok=True)
    assert "--prompt-suggestions" in e._argv(_sess(), False)
    assert "--prompt-suggestions" in e._argv(_sess(), True)
    h = e._check_harness({"prompt": "p", "model": "opus", "cwd": str(tmp_path), "tools": ["Read"]}, "tf_module")
    assert "--prompt-suggestions" in e._read_argv({"claude_name": "m", "scope": "tf_module"}, h, False)
    others = {"codex": BACKENDS["codex"].argv(e, "p", None, {"model": "gpt-5", "effort": "high"}),
              "grok": gb.build_argv("grok", "p", "", None), "kimi": kb.build_argv("kimi", "p", None)}
    for name, argv in others.items():
        assert "--prompt-suggestions" not in argv, name


def test_engine_keeps_last_suggestion_until_next_turn(eng, repo, tmp_path):  # noqa: F811
    s = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#suggest 고쳐 줘"})["session"]
    sid = s["id"]
    eng.wait_idle(sid)
    assert "--prompt-suggestions" in fake_calls(tmp_path)[-1]["argv"]
    assert eng.session(sid)["session"]["suggestion"] == "시험도 돌려 줘"
    # 추천은 대화 줄에 남지 않는다
    assert "suggestion" not in [e["kind"] for e in eng.events(sid)]
    # 보내면(새 턴) 지운다 — 이번 턴은 추천을 내지 않는다
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "그냥 답해"})
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["suggestion"] is None
    # 다음 턴이 또 추천을 내면 그것이 마지막 추천
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#suggest 한 번 더"})
    eng.wait_idle(sid)
    assert eng.session(sid)["session"]["suggestion"] == "시험도 돌려 줘"


def _start(eng, repo, text):  # noqa: F811
    return eng.post("/v1/sessions", {"repo_id": repo["id"], "text": text})["session"]["id"]


def _waiting_suggestion(eng, sid):  # noqa: F811
    """답은 나왔고 추천을 기다리는 턴이 될 때까지."""
    eng.wait(lambda: (t := eng.engine.turns.get(sid)) and t.suggest_timer, what="추천 기다림")


def _turn_ends(eng, sid):  # noqa: F811
    return [e["data"] for e in eng.events(sid) if e["kind"] == "turn_end"]


def test_no_suggestion_closes_after_grace(eng, repo):  # noqa: F811
    """추천이 안 오면 suggest_grace 뒤 닫는다(#895) — 기다리는 동안은 도는 중, 상한을 넘기지 않는다."""
    eng.engine.cfg.suggest_grace = 1.0
    sid = _start(eng, repo, "#suggest:none 고쳐 줘")
    _waiting_suggestion(eng, sid)
    began = time.time()
    assert eng.session(sid)["session"]["status"] == "running"
    eng.wait_idle(sid)
    assert 0.5 < time.time() - began < 2.5
    assert eng.session(sid)["session"]["suggestion"] is None
    assert [d["status"] for d in _turn_ends(eng, sid)] == ["ok"]


def test_error_result_closes_at_once(eng, repo):  # noqa: F811
    eng.engine.cfg.suggest_grace = 30
    sid = _start(eng, repo, "#suggest:error 고쳐 줘")
    eng.wait_idle(sid, 10)
    assert [d["status"] for d in _turn_ends(eng, sid)] == ["error"]


def test_send_now_while_waiting_suggestion_keeps_stdin(eng, repo, tmp_path):  # noqa: F811
    """추천을 기다리는 사이 [지금 보내기]: 앞 답 몫의 닫기가 새 답을 끊지 않고 같은 턴이 잇는다."""
    eng.engine.cfg.suggest_grace = 1.0
    sid = _start(eng, repo, "#suggest:none 고쳐 줘")
    _waiting_suggestion(eng, sid)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "이것도"})
    assert eng.post(f"/v1/sessions/{sid}/waiting/now") == {"ok": True}
    eng.wait_idle(sid)
    assert [d["result"] for d in _turn_ends(eng, sid)] == ["이어서 답했어요"]
    assert len(fake_calls(tmp_path)) == 1


def test_new_job_while_waiting_suggestion_keeps_stdin(eng, repo):  # noqa: F811
    """추천을 기다리는 사이 새 작업이 생기면 닫지 않고 답 끝으로 두어 그 작업까지 읽는다."""
    eng.engine.cfg.suggest_grace = 0.6
    sid = _start(eng, repo, "#suggest:job 고쳐 줘")
    eng.wait(lambda: (eng.session(sid)["live"] or {}).get("answered"), what="답 끝")
    eng.wait_idle(sid)
    assert [d["result"] for d in _turn_ends(eng, sid)] == ["늦은 작업이 끝났어요"]


def test_stop_while_waiting_suggestion(eng, repo):  # noqa: F811
    eng.engine.cfg.suggest_grace = 30
    sid = _start(eng, repo, "#suggest:none 고쳐 줘")
    _waiting_suggestion(eng, sid)
    eng.post(f"/v1/sessions/{sid}/stop")
    eng.wait_idle(sid, 10)
    assert "중지했어요" in [e["data"].get("text") for e in eng.events(sid) if e["kind"] == "notice"]


def test_waiting_message_skips_suggestion(eng, repo, tmp_path, monkeypatch):  # noqa: F811
    """이어서 보낼 메시지가 이미 기다리면 추천을 기다리지 않고 바로 닫아 다음 턴으로 간다."""
    eng.engine.cfg.suggest_grace = 30
    monkeypatch.setenv("MOONLET_FAKE_CC_SUGGEST_AFTER", "1.5")
    sid = _start(eng, repo, "#suggest:none 고쳐 줘")
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "다음 것"})
    eng.wait_idle(sid, 15)
    assert [c["prompt"].splitlines()[0] for c in fake_calls(tmp_path)] == ["#suggest:none 고쳐 줘", "다음 것"]


BASE = {"id": 3, "status": "idle", "backend": "claude", "pending": 0, "suggestion": "시험도 돌려 줘"}


def test_view_shows_suggestion_only_when_turn_is_over():
    """서버 쪽 조건: Claude · 턴 끝(실행 중·대기열 아님) · 대기 글 없음 · 질문 없음 · 보관 아님 · 엔진에 닿음."""
    assert cc_view.suggestion_of(BASE, [], False) == "시험도 돌려 줘"
    hidden = {
        "실행 중": ({**BASE, "status": "running"}, [], False),
        "대기열": ({**BASE, "status": "queued"}, [], False),
        "대기 글": ({**BASE, "pending": 1}, [], False),
        "보관": ({**BASE, "status": "closed"}, [], False),
        "셸(bash)": ({**BASE, "backend": "bash"}, [], False),
        "codex": ({**BASE, "backend": "codex"}, [], False),
        "grok": ({**BASE, "backend": "grok"}, [], False),
        "kimi": ({**BASE, "backend": "kimi"}, [], False),
        "질문": (BASE, [{"kind": "choice"}], False),
        "다시 연결 중": (BASE, [], True),
        "추천 없음": ({**BASE, "suggestion": None}, [], False),
    }
    for name, args in hidden.items():
        assert cc_view.suggestion_of(*args) is None, name


def test_head_composer_carries_suggestion():
    s = {**BASE, "title": "t", "workspace": "main", "repo_name": "demo", "model": None, "answered": False}
    c = cc_view.head_data(s, None, [], None, False, None, None)["composer"]
    assert c["suggestion"] == "시험도 돌려 줘"
    assert cc_view.head_data({**s, "status": "running"}, None, [], None, False, None, None)["composer"]["suggestion"] is None
