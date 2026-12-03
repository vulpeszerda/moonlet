"""그리핀 대화 마지막 답 [다시 받기](LEADER-641): 앞 답에서 갈라 낸 대화로 같은 질문을 다시 보내고, 옛 답 대신 새 답을 보인다."""

from moonlet_server.cc import shown_events
from moonlet_server.ccengine import parser, regen
from moonlet_server.ui.nodes import call
from moonlet_server.ui.screens.cc import chat

from cc_fixtures import FakeEngine
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_cc import _screen, action
from test_ccengine import cfg, eng, fake_calls, repo  # noqa: F401  (fixture 재사용)
from test_ui import walk


def ev(seq, kind, **data):
    return {"seq": seq, "kind": kind, "at": 1000.0 + seq, "data": data}


def a(seq, t, uuid=None, session="S1"):
    return ev(seq, "text", text=t, **({"uuid": uuid, "session": session} if uuid else {}))


# ── 순수 함수 ──

def test_parser_keeps_answer_uuid_and_session():
    line = '{"type":"assistant","uuid":"u-1","session_id":"S1","message":{"content":[{"type":"text","text":"답"}]}}'
    assert parser.parse_line(line) == [("text", {"text": "답", "uuid": "u-1", "session": "S1"})]


def test_plan_forks_at_answer_before_last_question():
    events = [ev(1, "user", text="첫 질문"), a(2, "첫 답", "u-2"), ev(3, "turn_end", status="ok"),
              ev(4, "user", text="둘째 질문"), ev(5, "tool", name="Read"), a(6, "둘째 답", "u-6"), ev(7, "turn_end", status="ok")]
    assert regen.plan(events) == {"after": 4, "first": 4, "at": "u-2", "session": "S1", "messages": [{"text": "둘째 질문"}],
                                  "answered": True, "answers": ["둘째 답"]}


def test_plan_first_turn_and_queued_questions():
    # 첫 턴: 앞 답이 없으니 새 대화로. 도는 중 줄 선 질문(한 턴으로 간 것)은 함께 다시 보낸다
    events = [ev(1, "user", text="가"), ev(2, "user", text="나", queued=True), a(3, "답", "u-3")]
    assert regen.plan(events) == {"after": 2, "first": 1, "at": None, "session": None,
                                  "messages": [{"text": "가"}, {"text": "나", "queued": True}], "answered": True, "answers": ["답"]}


def test_plan_refuses_without_answer_or_uuid():
    assert regen.plan([]) is None
    assert regen.plan([ev(1, "user", text="질문")]) is None  # 아직 답이 없다
    assert regen.plan([a(1, "옛 답"), ev(2, "user", text="질문"), a(3, "답", "u-3")]) is None  # 앞 답이 이 기능 전 기록


def test_plan_without_fork_ignores_uuid():
    # grok·Codex·Kimi Code·OpenCode·OpenRouter 답에는 uuid가 없다 — 갈라 내지 않으니 막지 않는다(LEADER-642)
    events = [ev(1, "user", text="첫"), a(2, "첫 답"), ev(3, "user", text="둘째"), a(4, "둘째 답")]
    assert regen.plan(events, fork=False) == {"after": 3, "first": 3, "at": None, "session": None, "messages": [{"text": "둘째"}],
                                              "answered": True, "answers": ["둘째 답"]}
    assert regen.plan(events) is None  # claude라면 갈라 낼 자리를 몰라 막는다


def test_shown_hides_replaced_answer_and_regen_again():
    events = [ev(1, "user", text="첫"), a(2, "첫 답", "u-2"), ev(3, "user", text="둘째"), a(4, "옛 답", "u-4"),
              ev(5, "turn_end", status="ok"), ev(6, "regen", after=3, fork="u-2"), a(7, "새 답", "u-7", "S2")]
    assert [e["seq"] for e in regen.shown(events)] == [1, 2, 3, 7]
    assert shown_events(events) == regen.shown(events)  # 서버 화면 쪽 사본도 같은 규칙
    # 또 누르면 앞 답(첫 답)은 옛 대화 S1에 있다 — 그 대화에서 다시 갈라 낸다
    assert regen.plan(events) == {"after": 3, "first": 3, "at": "u-2", "session": "S1", "messages": [{"text": "둘째"}],
                                  "answered": True, "answers": ["새 답"]}


def test_chat_icon_only_on_last_answer_next_to_copy():
    events = [ev(1, "user", text="첫"), a(2, "첫 답", "u-2"), ev(3, "turn_end", status="ok"),
              ev(4, "user", text="둘째"), a(5, "둘째 답", "u-5"), ev(6, "turn_end", status="ok")]
    out = chat(events, regen=call("regen"))
    rows = [n for n in out if n.get("key", "").startswith("copy:")]
    assert [[c.get("description") for c in r["children"]] for r in rows] == [["답 복사"], ["답 복사", "다시 받기"]]
    assert rows[1]["children"][1]["click"] == call("regen") and rows[1]["children"][1]["name"] == "refresh"
    assert [r["key"] for r in rows] == ["copy:3", "copy:6"]  # key는 그대로(AR-41)
    # 끝에 내 말이 왔으면(답을 기다리는 중) 어느 답에도 없다. regen이 없으면(도는 중 등) 복사만
    assert not [n for n in walk({"body": chat([*events, ev(7, "user", text="셋째")], regen=call("regen"))})
                if n.get("description") == "다시 받기"]
    assert not [n for n in walk({"body": chat(events)}) if n.get("description") == "다시 받기"]
    # 코드 블록 하나뿐인 답은 [답 복사]가 없다 — [다시 받기]만 그 자리에
    code = chat([ev(1, "user", text="ls"), a(2, "```\nls\n```", "u-2"), ev(3, "turn_end", status="ok")], regen=call("regen"))
    assert [n.get("description") for n in walk({"body": code}) if n.get("name") in ("content_copy", "refresh")] == ["코드 복사", "다시 받기"]


# ── 화면: 실제 세션 화면 정의(가짜 엔진) ──

def test_session_screen_shows_regen_only_when_idle(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    talk = [{**e, "session": 21} for e in (ev(1, "user", text="알림 문구 다듬어 줘"), a(2, "다듬었어요", "u-2"), ev(3, "turn_end", status="ok"),
                                           ev(4, "user", text="더 짧게"), a(5, "다 고쳤어요", "u-5"), ev(6, "turn_end", status="ok"))]
    events = fake.events
    fake.events = lambda sid, limit=30: talk if sid in (21, 1, 3) else events(sid, limit)  # 같은 대화를 쉰·보관·도는 세션에

    def icons(sid):
        page = _screen(client, owner, "admin.cc/session", {"s": str(sid)}, "12").json()
        return [n for n in walk(page) if n.get("description") in ("답 복사", "다시 받기")]
    assert [n["description"] for n in icons(21)] == ["답 복사", "답 복사", "다시 받기"]  # 마지막 답의 [복사] 옆에만
    assert icons(21)[-1]["click"] == call("regen")
    assert [n["description"] for n in icons(3)] == ["답 복사", "답 복사"]  # 도는 중
    assert [n["description"] for n in icons(1)] == ["답 복사", "답 복사"]  # 보관함
    fake.calls.clear()
    r = action(client, owner, "admin.cc/session", "regen", {"s": "21"})
    assert r.status_code == 200 and ("regenerate", 21) in fake.calls


# ── 엔진: 실제 턴(가짜 claude) ──

def _wait_turns(eng, sid, n):  # noqa: F811
    eng.wait(lambda: sum(e["kind"] == "turn_end" for e in eng.events(sid)) >= n, what=f"턴 끝 {n}개")
    eng.wait_idle(sid)


def test_regenerate_forks_and_continues_on_new_session(eng, repo, tmp_path):  # noqa: F811
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "첫 질문"})["session"]["id"]
    _wait_turns(eng, sid, 1)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘째 질문"})
    _wait_turns(eng, sid, 2)
    assert eng.session(sid)["session"]["regen"] is True  # 화면이 아이콘을 붙일지 이 값으로 본다
    first = next(e for e in eng.events(sid) if e["kind"] == "text")["data"]
    assert first["uuid"] and first["session"] == f"uuid-moonlet-{sid}"

    assert eng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": True}
    _wait_turns(eng, sid, 3)
    call_ = fake_calls(tmp_path)[-1]
    argv = call_["argv"]
    assert argv[argv.index("--resume") + 1] == first["session"]
    assert argv[argv.index("--resume-session-at") + 1] == first["uuid"] and "--fork-session" in argv
    assert "--name" not in argv and call_["prompt"] == "둘째 질문"
    s = eng.session(sid)["session"]
    new_id = eng.engine.store.session(sid)["claude_session_id"]
    assert new_id.startswith("fork-") and eng.engine.store.session(sid)["claude_name"] == new_id

    texts = [e["data"]["text"] for e in regen.shown(eng.events(sid)) if e["kind"] in ("user", "text")]
    assert texts == ["첫 질문", "받은 글: 첫 질문", "둘째 질문", "받은 글: 둘째 질문"]  # 옛 답 하나가 새 답 하나로
    assert sum(e["kind"] == "user" for e in eng.events(sid)) == 2  # 질문 말풍선은 다시 쌓지 않는다

    eng.post(f"/v1/sessions/{sid}/messages", {"text": "셋째"})  # 다음 턴은 갈라 낸 새 대화를 잇는다
    _wait_turns(eng, sid, 4)
    argv = fake_calls(tmp_path)[-1]["argv"]
    assert argv[argv.index("--resume") + 1] == new_id and "--fork-session" not in argv
    assert s["status"] == "idle"


def test_regenerate_fail_then_retry_forks_at_same_answer(eng, repo, tmp_path, monkeypatch):  # noqa: F811
    """[다시 받기]가 실패해 답 없이 오류만 남아도 다시 누를 수 있고(LEADER-657), 다시 눌러도 같은 앞 답에서 갈라 낸다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "첫 질문"})["session"]["id"]
    _wait_turns(eng, sid, 1)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "둘째 질문"})
    _wait_turns(eng, sid, 2)
    first = next(e for e in eng.events(sid) if e["kind"] == "text")["data"]
    once = tmp_path / "fail-once"
    once.write_text("1")
    monkeypatch.setenv("MOONLET_FAKE_CC_FAIL_ONCE", str(once))
    assert eng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": True}
    _wait_turns(eng, sid, 3)
    assert not once.exists() and [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["data"]["status"] == "error"
    # 옛 답은 가려지고 새 답이 없다 — 그래도 다시 받기는 된다. 화면은 오류 줄 바로 아래에 아이콘
    assert [e["data"]["text"] for e in regen.shown(eng.events(sid)) if e["kind"] == "text"] == ["받은 글: 첫 질문"]
    assert eng.session(sid)["session"]["regen"] is True
    out = chat(regen.shown(eng.events(sid)), regen=call("regen"))
    end = [e for e in eng.events(sid) if e["kind"] == "turn_end"][-1]["seq"]
    assert [n.get("key") for n in out[-2:]] == [f"ev:{end}", f"copy:{end}"]
    assert [c.get("description") for c in out[-1]["children"]] == ["다시 받기"]

    assert eng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": True}
    _wait_turns(eng, sid, 4)
    argv = fake_calls(tmp_path)[-1]["argv"]
    assert argv[argv.index("--resume") + 1] == first["session"]  # 실패한 시도의 대화가 아니라 처음 대화
    assert argv[argv.index("--resume-session-at") + 1] == first["uuid"] and "--fork-session" in argv
    texts = [e["data"]["text"] for e in regen.shown(eng.events(sid)) if e["kind"] in ("user", "text")]
    assert texts == ["첫 질문", "받은 글: 첫 질문", "둘째 질문", "받은 글: 둘째 질문"]
    assert not [n for n in walk({"body": chat(regen.shown(eng.events(sid)), regen=call("regen"))})
                if n.get("name") == "error"]  # 성공한 새 답만 보이고 실패한 시도의 오류 줄은 가려진다


def test_regenerate_after_plain_turn_error(eng, repo, tmp_path):  # noqa: F811
    """보통 턴이 답 없이 실패해도(LEADER-657 2) 다시 받기 — 그 질문 앞 답에서 갈라 같은 질문을 다시 보낸다."""
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "첫 질문"})["session"]["id"]
    _wait_turns(eng, sid, 1)
    first = next(e for e in eng.events(sid) if e["kind"] == "text")["data"]
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "#error 둘째"})
    _wait_turns(eng, sid, 2)
    assert eng.session(sid)["session"]["regen"] is True
    assert eng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": True}
    _wait_turns(eng, sid, 3)
    c = fake_calls(tmp_path)[-1]
    assert c["argv"][c["argv"].index("--resume-session-at") + 1] == first["uuid"] and c["prompt"] == "#error 둘째"


def test_plan_after_failed_turn():
    # 답 없이 끝난 턴(오류)도 다시 받는다 — 기준점은 그 질문 앞 답. 턴 끝이 아직 없으면(도는 중) 아니다
    base = [ev(1, "user", text="첫"), a(2, "첫 답", "u-2"), ev(3, "turn_end", status="ok"), ev(4, "user", text="둘째")]
    assert regen.plan(base) is None
    failed = [*base, ev(5, "turn_end", status="error", error="boom")]
    p = regen.plan(failed)
    assert (p["after"], p["first"], p["at"], p["answered"]) == (4, 4, "u-2", False)
    # 다시 받기 → 실패 → 또: 표지가 둘 쌓여도 같은 앞 답(u-2, S1)에서
    tries = [*failed, ev(6, "regen", after=4, fork="u-2"), ev(7, "turn_end", status="error", error="boom")]
    assert regen.plan(tries) == p
    tries += [ev(8, "regen", after=4, fork="u-2"), a(9, "새 답", "u-9", "S2"), ev(10, "turn_end", status="ok")]
    assert {**regen.plan(tries), "answered": False, "answers": []} == p
    assert [e["seq"] for e in regen.shown(tries)] == [1, 2, 3, 4, 9, 10]  # 실패한 시도의 오류는 가려진다
    # 화면: 실패한 마지막 턴은 오류 줄 바로 아래에 [다시 받기]만, 앞 답 [복사]에는 없다
    out = chat(regen.shown(failed + []), regen=call("regen"))
    keys = [n.get("key") for n in out]
    assert keys[-2:] == ["ev:5", "copy:5"] and [c["description"] for c in out[-1]["children"]] == ["다시 받기"]
    assert [c["description"] for c in out[keys.index("copy:3")]["children"]] == ["답 복사"]


def test_regenerate_first_turn_starts_fresh(eng, repo, tmp_path):  # noqa: F811
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "하나뿐인 질문"})["session"]["id"]
    _wait_turns(eng, sid, 1)
    assert eng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": False}
    _wait_turns(eng, sid, 2)
    call_ = fake_calls(tmp_path)[-1]
    assert "--resume" not in call_["argv"] and call_["argv"][call_["argv"].index("--name") + 1].startswith(f"moonlet-{sid}-r")
    assert call_["prompt"] == "하나뿐인 질문"


def test_every_agent_backend_has_a_regen_way_except_bash():
    # 다른 에이전트(LEADER-642): 흐름·화면은 하나, 다시 요청하는 방법(regen)만 backend마다
    from moonlet_server.ccengine.backends import BACKENDS
    assert sorted(n for n, b in BACKENDS.items() if hasattr(b, "regen")) == ["claude", "codex", "grok", "kimi", "opencode", "openrouter"]
    assert [n for n, b in BACKENDS.items() if getattr(b, "regen_fork", False)] == ["claude"]


def test_session_screen_shows_regen_on_other_agents_not_bash(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    talk = [ev(1, "user", text="로그인 문구 고쳐 줘"), a(2, "고쳤어요"), ev(3, "turn_end", status="ok"),
            ev(4, "user", text="더 짧게"), a(5, "줄였어요"), ev(6, "turn_end", status="ok")]
    events = fake.events
    fake.events = lambda sid, limit=30: [{**e, "session": sid} for e in talk] if sid in (23, 16, 17, 15) else events(sid, limit)

    def icons(sid):
        page = _screen(client, owner, "admin.cc/session", {"s": str(sid)}, "12").json()
        return [n["description"] for n in walk(page) if n.get("description") in ("답 복사", "다시 받기")]
    for sid in (23, 16, 17):  # Codex · grok · OpenCode — 마지막 답의 [복사] 옆에만, Claude Code와 같은 모양
        assert icons(sid) == ["답 복사", "답 복사", "다시 받기"], sid
    assert icons(15) == ["답 복사", "답 복사"]  # bash: 엔진이 다시 받기를 안 준다
    fake.calls.clear()
    assert action(client, owner, "admin.cc/session", "regen", {"s": "23"}).status_code == 200 and ("regenerate", 23) in fake.calls


def test_regenerate_refused_while_running(eng, repo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "2")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow 천천히"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    assert eng.session(sid)["session"]["regen"] is False
    r = eng.http.post(f"/v1/sessions/{sid}/regenerate")
    assert r.status_code == 409 and r.json()["error"] == "busy"
    _wait_turns(eng, sid, 1)
