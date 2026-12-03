"""그리핀 내 말 [✎ 수정](LEADER-1228·UX-374): 고른 내 말부터 뒤 대화(내 말·답)를 지우고 고친 말로 새로 잇는다.
[다시 받기](LEADER-641)의 되감기를 고른 말 바로 앞까지로 넓힌 것 — 화면·AI 맥락·목록 미리보기·찾기에서 지운 대화가 없어야 한다."""

from moonlet_server.cc_view import user_item
from moonlet_server.ccengine import regen

from cc_fixtures import FakeEngine
from test_api import OWNER, client, login  # noqa: F401  (client fixture 재사용)
from test_ccengine import cfg, eng, fake_calls, repo  # noqa: F401  (fixture 재사용)


def ev(seq, kind, turn=None, **data):
    return {"seq": seq, "kind": kind, "turn": turn, "at": 1000.0 + seq, "data": data}


def a(seq, t, uuid=None, turn=None, session="S1"):
    return ev(seq, "text", turn, text=t, **({"uuid": uuid, "session": session} if uuid else {}))


TALK = [ev(1, "user", text="첫"), a(2, "첫 답", "u-2", 1), ev(3, "turn_end", 1, status="ok"),
        ev(4, "user", text="둘째"), a(5, "둘째 답", "u-5", 2), ev(6, "turn_end", 2, status="ok"),
        ev(7, "user", text="셋째"), a(8, "셋째 답 앞", "u-8", 3), a(9, "셋째 답 뒤", "u-9", 3), ev(10, "turn_end", 3, status="ok")]


# ── 순수 함수 ──

def test_plan_edit_rewinds_to_answer_before_the_picked_message():
    p = regen.plan_edit(TALK, 4)
    assert p == {"after": 3, "first": 4, "at": "u-2", "session": "S1", "messages": [], "answered": True,
                 "answers": ["둘째 답", "셋째 답 앞\n\n셋째 답 뒤"]}  # 지워질 답 = 턴마다 하나
    # 표지를 남기면 고른 말부터 끝까지 가려진다(화면·엔진 공용 규칙)
    marked = [*TALK, ev(11, "regen", after=p["after"], fork="u-2"), ev(12, "user", text="둘째 고침"), a(13, "새 답", "u-13", 4, "S2")]
    assert [e["seq"] for e in regen.shown(marked)] == [1, 2, 3, 12, 13]


def test_plan_edit_first_message_and_last_message():
    first = regen.plan_edit(TALK, 1)
    assert (first["after"], first["first"], first["at"], first["messages"]) == (0, 1, None, [])  # 앞 답이 없다 — 새 대화
    last = regen.plan_edit(TALK, 7)
    assert (last["after"], last["at"], last["answers"]) == (6, "u-5", ["셋째 답 앞\n\n셋째 답 뒤"])


def test_plan_edit_resends_earlier_messages_of_the_same_turn():
    # 도는 중 줄 서서 한 턴으로 간 말(가·나) 중 나를 고치면, 가는 남고 다시 보낸다(갈라 낸 대화에는 가가 없다)
    events = [ev(1, "user", text="처음"), a(2, "처음 답", "u-2", 1), ev(3, "user", text="가"), ev(4, "user", text="나", queued=True),
              a(5, "가나 답", "u-5", 2), ev(6, "turn_end", 2, status="ok")]
    p = regen.plan_edit(events, 4)
    assert (p["after"], p["first"], p["at"], p["messages"]) == (3, 3, "u-2", [{"text": "가"}])
    assert [e["seq"] for e in regen.shown([*events, ev(7, "regen", after=3)])] == [1, 2, 3]


def test_plan_edit_refuses_what_it_cannot_edit():
    assert regen.plan_edit(TALK, 5) is None  # 답은 고치지 않는다
    assert regen.plan_edit(TALK, 99) is None  # 없는 말
    assert regen.plan_edit([*TALK, ev(11, "regen", after=3)], 7) is None  # 이미 지운 말
    shell = [ev(1, "user", text="!ls", shell=True), ev(2, "turn_end", status="ok")]
    assert regen.plan_edit(shell, 1) is None  # `! 명령`
    old = [ev(1, "user", text="첫"), a(2, "옛 답"), ev(3, "user", text="둘째"), a(4, "답", "u-4")]
    assert regen.plan_edit(old, 3) is None  # claude: 앞 답이 uuid 없는 옛 기록 — 어디서 가를지 모른다
    assert regen.plan_edit(old, 3, fork=False)["first"] == 3  # 갈라 내지 않는 backend는 된다


def test_user_item_keeps_source_text_and_file_ids_for_edit():
    d = {"text": "[답 · 고양이](moonlet://griffin/3?m=9) 이어서", "ooc": "다음 장면은 밤",
         "files": [{"name": "cat.png", "path": "/data/uploads/3/0001-cat.png"}]}
    out = user_item(d, None)
    assert out["src"] == d["text"] and out["text"] != d["text"]  # 칩으로 뺀 링크까지 원문 그대로 되살린다
    assert out["files"][0]["id"] == "0001-cat.png" and out["ooc"] == "다음 장면은 밤"
    assert "src" not in user_item({"text": "그냥 글"}, None)


# ── 엔진: 실제 턴(가짜 claude) ──

def _wait_turns(eng, sid, n):  # noqa: F811
    eng.wait(lambda: sum(e["kind"] == "turn_end" for e in eng.events(sid)) >= n, what=f"턴 끝 {n}개")
    eng.wait_idle(sid)


def test_edit_forks_before_the_message_and_hides_the_rest(eng, repo, tmp_path):  # noqa: F811
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "첫 질문"})["session"]["id"]
    _wait_turns(eng, sid, 1)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "이름은 토리야"})
    _wait_turns(eng, sid, 2)
    eng.post(f"/v1/sessions/{sid}/messages", {"text": "셋째 질문"})
    _wait_turns(eng, sid, 3)
    assert eng.session(sid)["session"]["edit"] is True
    first = next(e for e in eng.events(sid) if e["kind"] == "text")["data"]
    second = [e for e in eng.events(sid) if e["kind"] == "user"][1]["seq"]

    r = eng.post(f"/v1/sessions/{sid}/edit", {"seq": second, "text": "이름은 비밀이야", "ooc": "장면: 밤", "cid": "c-1"})
    assert r == {"ok": True, "fork": True}
    _wait_turns(eng, sid, 4)
    c = fake_calls(tmp_path)[-1]
    argv = c["argv"]
    # 고른 말 앞 답(첫 답)에서 갈라 낸다 — 지운 "토리"·셋째 질문은 새 대화에 없다
    assert argv[argv.index("--resume") + 1] == first["session"]
    assert argv[argv.index("--resume-session-at") + 1] == first["uuid"] and "--fork-session" in argv
    assert "토리" not in c["prompt"] and "셋째" not in c["prompt"]
    assert "장면: 밤" in c["prompt"] and "이름은 비밀이야" in c["prompt"]  # OOC 지시는 보내기와 같은 꼴로
    said = [(e["kind"], e["data"]["text"]) for e in regen.shown(eng.events(sid)) if e["kind"] in ("user", "text")]
    assert said[:2] == [("user", "첫 질문"), ("text", "받은 글: 첫 질문")] and said[2] == ("user", "이름은 비밀이야")
    assert len(said) == 4 and said[3][0] == "text" and "토리" not in said[3][1]
    mine = [e for e in regen.shown(eng.events(sid)) if e["kind"] == "user"][-1]["data"]
    assert mine["ooc"] == "장면: 밤" and mine["cid"] == "c-1"

    # 목록 미리보기·찾기에도 지운 대화가 없다
    assert eng.session(sid)["session"]["last_line"] == said[3][1].splitlines()[0][:120]
    store = eng.engine.store
    assert store.search_sessions(["토리"], [sid]) == {} and store.search_sessions(["셋째"], [sid]) == {}
    assert sid in store.search_sessions(["비밀"], [sid])

    # 같은 cid로 다시 오면(응답을 잃은 앱) 또 되감지 않는다
    n = len(eng.events(sid))
    assert eng.post(f"/v1/sessions/{sid}/edit", {"seq": second, "text": "이름은 비밀이야", "cid": "c-1"})["ok"] is True
    assert len(eng.events(sid)) == n
    # 이미 지운 말은 고칠 수 없다
    r = eng.http.post(f"/v1/sessions/{sid}/edit", json={"seq": second, "text": "또"})
    assert r.status_code == 409 and r.json()["error"] == "no_edit"


def test_edit_first_message_starts_fresh(eng, repo, tmp_path):  # noqa: F811
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "처음 말"})["session"]["id"]
    _wait_turns(eng, sid, 1)
    seq = next(e for e in eng.events(sid) if e["kind"] == "user")["seq"]
    assert eng.post(f"/v1/sessions/{sid}/edit", {"seq": seq, "text": "고친 처음 말"}) == {"ok": True, "fork": False}
    _wait_turns(eng, sid, 2)
    c = fake_calls(tmp_path)[-1]
    assert "--resume" not in c["argv"] and c["prompt"] == "고친 처음 말"
    assert [e["data"]["text"] for e in regen.shown(eng.events(sid)) if e["kind"] == "user"] == ["고친 처음 말"]


def test_edit_refused_while_running(eng, repo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "2")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow 천천히"})["session"]["id"]
    eng.wait(lambda: eng.session(sid)["session"]["status"] == "running", what="running")
    assert eng.session(sid)["session"]["edit"] is True  # 버튼은 뜨되 앱이 흐리게 — 서버는 거절
    seq = next(e for e in eng.events(sid) if e["kind"] == "user")["seq"]
    r = eng.http.post(f"/v1/sessions/{sid}/edit", json={"seq": seq, "text": "고침"})
    assert r.status_code == 409 and r.json()["error"] == "busy"
    _wait_turns(eng, sid, 1)


# ── 화면 데이터·동작(가짜 엔진) ──

def test_native_view_flag_and_edit_op(client):  # noqa: F811
    owner = login(client, OWNER)
    fake = client.app.state.cc = FakeEngine()
    assert client.get("/api/cc/sessions/21", headers=owner).json()["edit"] is True  # 쉬는 그리핀 claude 세션
    assert "edit" not in client.get("/api/cc/sessions/15", headers=owner).json()  # bash: 되감을 대화가 없다(없으면 앱은 false)
    fake.calls.clear()
    args = {"seq": 4, "text": "고친 말", "ooc": "밤 장면", "cid": "c-9", "files": [{"file_id": "0001-cat.png", "name": "cat.png"}]}
    r = client.post("/api/cc/sessions/21/op/edit", json={"args": args}, headers=owner)
    assert r.status_code == 200, r.text
    assert ("edit", 21, 4, "고친 말", ["0001-cat.png"], "밤 장면", "c-9") in fake.calls
    bad = client.post("/api/cc/sessions/21/op/edit", json={"args": {"seq": "x", "text": "고친 말"}}, headers=owner)
    assert bad.status_code == 400
