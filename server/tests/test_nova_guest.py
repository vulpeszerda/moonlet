"""가족도 자기 기사 토론 노바 대화를 열고 moonlet tf에 보낸다(집주인 결정 LEADER-1177, 설계 UX-353).

- 서버: 가족은 자기 `news.article:<기사>:u<자기>` 대화만 — 새 대화·보내기·열기·목록(REST·SDUI 둘 다). 남의 대화·그리핀 세션·다른 팩 노바는 "없는 대화".
  집주인도 가족 대화에 글을 넣거나 열지 못한다(확인 말 owner_said가 그 사람 것이게).
- 하네스: 가족 대화의 tf 도구는 send·show, 보낸 사람(이름·번호·메뉴)을 싣는다. 안내 끝 줄은 "tf에 보내기 전엔 먼저 물어봐요".
- 갱신 알림: 가족 대화 주제는 그 사람에게만, 집주인에게는 안 간다. 가족 대화로 넘긴 결정은 집주인 푸시에서 빠지지 않는다.
- 엔진: 그 턴 하네스에 없는 tf op는 거절(answer·inbox·cancel), show는 이 대화가 보낸·받은 티켓만, 경유·스레드 노트에 보낸 사람.
"""

import asyncio
from types import SimpleNamespace

from sqlalchemy import select

from moonlet_server import cc, nova_packs
from moonlet_server.ccengine import tflink
from moonlet_server.models import Role, RolePermission, User
from moonlet_server.tf import TfWatcher, load_nodes
from news_fixtures import fill_news
from test_api import OWNER, login
from test_cc import FAMILY
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_nova import _nova, engine
from test_tf import BOARD, _FakeCc, _FakePush, _griffin_events, _link, _set_board_inbox
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

NEW = {"X-Moonlet-UI": "33"}
GUEST_TF = list(nova_packs.GUEST_TF_TOOLS)


def _setup(env):
    """집주인 · 브리핑을 볼 수 있는 가족 · 회차. 가짜 엔진에 가족 기사 대화(801)·집주인 기사 대화(802)·주식 노바(803)·그리핀 노바(804)."""
    client, _ = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    db = client.app.state.db
    with db.open() as s:
        crew = s.get(Role, "crew")
        crew.permissions.append(RolePermission(permission_key="news"))  # 가족이 브리핑 메뉴를 본다
        s.commit()
        oid = s.scalar(select(User.id).where(User.email == OWNER))
    family = login(client, FAMILY)
    with db.open() as s:
        fid = s.scalar(select(User.id).where(User.email == FAMILY))
    world = fill_news(db, oid)["issues"][0]
    mine, theirs = nova_packs.article_target(world, fid), nova_packs.article_target(world, oid)
    e = engine(client, _nova(801, "내 기사 대화", "idle", 60, target=mine), _nova(802, "집주인 기사 대화", "idle", 60, target=theirs),
               _nova(803, "주식 노바", "idle", 60, target="stock"), _nova(804, "그리핀 노바", "idle", 60))
    return SimpleNamespace(client=client, owner=owner, family=family, oid=oid, fid=fid, world=world, mine=mine, theirs=theirs, e=e)


def _ui(t, headers, route, params, action=None, args=None):
    if action is None:
        return t.client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | NEW)
    return t.client.post("/api/ui/action", json={"route": route, "params": params, "action": action, "args": args or {}, "form": {}},
                         headers=headers | NEW)


def test_family_opens_own_article_nova_and_its_harness(env):
    t = _setup(env)
    c, fam = t.client, t.family
    # 기사 상세: 가족도 노바 칸(nova true · 자기 대상)
    r = _ui(t, fam, "news/article", {"id": str(t.world)}, "article")
    assert r.status_code == 200, r.text
    [a] = r.json()["effects"]
    assert a["nova"] is True and a["target"] == t.mine and a["session"] == 801
    # 새 대화 화면: 가족 tf 줄
    p = {"scope": "nova", "target": t.mine}
    d = c.get("/api/cc/new", params=p, headers=fam)
    assert d.status_code == 200, d.text
    assert d.json()["greeting"]["note"] == f"이 기사에 대해 무엇이든 물어봐요\n{nova_packs.GUEST_NOTE}"
    # 첫 메시지로 연다 — 하네스 tf 도구는 send·show, 보낸 사람, '집주인이 아니다' 프롬프트
    r = c.post("/api/cc/sessions", json={"text": "이 기사 요약해 줘", "cid": "g1", "backend": "claude", **p}, headers=fam)
    assert r.status_code == 200, r.text
    [(_, _, _, _, extra)] = [x for x in t.e.calls if x[0] == "create_session"]
    h = extra["harness"]
    assert h["tools"] == GUEST_TF and extra["target"] == t.mine
    assert h["sender"] == {"id": t.fid, "name": "Tester", "menu": "기사 토론"}  # 표시 이름(개발용 로그인 이름) — 메일은 싣지 않는다
    assert FAMILY not in str(h)
    assert nova_packs.GUEST_PROMPT in h["prompt"]
    # 같은 cid로 결과 보기(응답을 잃은 앱) — 연 대화가 자기 기사 대화일 때만
    t.e.commands.update({f"{t.fid}:g2": 801, f"{t.fid}:g3": 802})
    assert c.get("/api/cc/commands/g2", headers=fam).json()["session"]["id"] == 801
    assert c.get("/api/cc/commands/g3", headers=fam).status_code == 400
    # 목록·대화·보내기(REST)
    assert c.get("/api/cc/list", params=p, headers=fam).status_code == 200
    assert c.get("/api/cc/sessions/801", headers=fam).status_code == 200
    r = c.post("/api/cc/sessions/801/op/send", json={"args": {"text": "확인, 보내 줘"}}, headers=fam)
    assert r.status_code == 200, r.text
    [send] = [x for x in t.e.calls if x[0] == "send"]
    assert send[1:3] == (801, "확인, 보내 줘") and send[-1]["harness"]["tools"] == GUEST_TF
    # SDUI(옛 앱): 대화 화면·보내기·이전 대화·새 대화 첫 메시지
    assert _ui(t, fam, "admin.cc/session", {"s": "801"}).status_code == 200
    assert _ui(t, fam, "admin.cc/session", {"s": "801"}, "send", {}).status_code == 400  # 빈 글(들어가서 검사까지 감)
    assert _ui(t, fam, "admin.cc", p).status_code == 200
    r = _ui(t, fam, "admin.cc/new", p, "start", {"scope": "nova", "target": t.mine})
    assert r.status_code in (200, 400), r.text  # 글이 없어 400이어도 문은 지났다
    # 집주인 대화 안내는 그대로(답하기까지)
    owner_new = c.get("/api/cc/new", params={"scope": "nova", "target": t.theirs}, headers=t.owner).json()
    assert owner_new["greeting"]["note"].endswith(nova_packs.NOTE)


def test_family_is_refused_everywhere_else(env):
    t = _setup(env)
    c, fam = t.client, t.family
    gone = "없는 대화예요"
    # 남의 기사 대화 · 그리핀 세션 · 다른 팩 노바 — REST
    for sid in (802, 803, 804, 2):
        r = c.get(f"/api/cc/sessions/{sid}", headers=fam)
        assert r.status_code == 403, sid
        assert c.post(f"/api/cc/sessions/{sid}/op/send", json={"args": {"text": "응"}}, headers=fam).status_code == 403, sid
    assert c.get("/api/cc/sessions/802", headers=fam).json()["detail"] == gone
    for target in (t.theirs, "stock", "stock:005930", "calc", "news", "admin.cc"):
        p = {"scope": "nova", "target": target}
        assert c.get("/api/cc/new", params=p, headers=fam).status_code == 403, target
        assert c.get("/api/cc/list", params=p, headers=fam).status_code == 403, target
        r = c.post("/api/cc/sessions", json={"text": "x", "backend": "claude", **p}, headers=fam)
        assert r.status_code == 403, target
    # 그리핀 길 자체(소속 없이)
    assert c.get("/api/cc/list", headers=fam).status_code == 403
    assert c.post("/api/cc/sessions", json={"text": "x", "repo_id": 1}, headers=fam).status_code == 403
    # 자기 대화라도 집주인 몫 동작(tf 답하기·파일·git)은 막는다
    for op in ("tf_answer", "tf_upload", "upload", "git", "strict", "answer", "dismiss"):
        assert c.post(f"/api/cc/sessions/801/op/{op}", json={"args": {}}, headers=fam).status_code == 403, op
    # SDUI: 남의 대화 · 소속 없는 그리핀 화면 · 표에 없는 액션 · args 소속이 노바가 아닌 첫 메시지
    assert _ui(t, fam, "admin.cc/session", {"s": "802"}).status_code == 403
    assert _ui(t, fam, "admin.cc/session", {"s": "2"}).status_code == 403
    assert _ui(t, fam, "admin.cc", {}).status_code == 403
    assert _ui(t, fam, "admin.cc/repos", {}).status_code == 403
    assert _ui(t, fam, "admin.cc/session", {"s": "801"}, "tf_answer", {"ticket": "UP-1", "choice": "채택"}).status_code == 403
    p = {"scope": "nova", "target": t.mine}
    assert _ui(t, fam, "admin.cc/new", p, "start", {"target": t.mine}).status_code == 403
    assert _ui(t, fam, "admin.cc/new", p, "start", {"scope": "nova", "target": t.theirs}).status_code == 403
    # 자기 목록 화면에서 남의 세션 번호를 args로 보관
    assert _ui(t, fam, "admin.cc", p, "archive", {"s": 802}).status_code == 403
    assert not [x for x in t.e.calls if x[0] in ("close", "create_session")]


def test_owner_cannot_write_into_family_conversation(env):
    """확인 검사(owner_said)는 그 세션 사람 메시지와 맞댄다 — 집주인도 가족 대화에 글을 넣거나 열지 못해야 그 말이 그 가족 것이다."""
    t = _setup(env)
    c, owner = t.client, t.owner
    r = c.post("/api/cc/sessions/801/op/send", json={"args": {"text": "응 보내"}}, headers=owner)
    assert r.status_code == 400 and r.json()["detail"] == "없는 대화예요"
    assert c.get("/api/cc/sessions/801", headers=owner).status_code == 400
    assert _ui(t, owner, "admin.cc/session", {"s": "801"}).status_code == 400
    assert not [x for x in t.e.calls if x[0] == "send"]
    # 집주인 자기 기사 대화는 그대로
    assert c.get("/api/cc/sessions/802", headers=owner).status_code == 200


def test_greeting_lines():
    art = nova_packs.pack("news.article:1:u1")
    assert nova_packs.greeting(art) == f"{art.greeting}\n{nova_packs.NOTE}"
    from dataclasses import replace
    assert nova_packs.greeting(replace(art, tf_tools=nova_packs.GUEST_TF_TOOLS)) == "이 기사에 대해 무엇이든 물어봐요\ntf에 보내기 전엔 먼저 물어봐요"
    assert nova_packs.guest_target("news.article:3:u7", 7) and not nova_packs.guest_target("news.article:3:u7", 8)
    for other in ("stock", "calc", "news", "admin.cc", "stock:005930"):
        assert not nova_packs.guest_target(other, 7), other


class _Hub:
    def __init__(self):
        self.sent: list[tuple[dict, set | None]] = []

    async def broadcast(self, payload, user_ids=None):
        self.sent.append((payload, set(user_ids) if user_ids is not None else None))


def test_family_conversation_updates_go_to_that_person_only(env):
    t = _setup(env)
    hub = _Hub()
    w = cc.CcWatcher(t.client.app.state.settings, t.client.app.state.db, hub, engine=t.e)
    for sid in (801, 802):
        w.handle({"type": "event", "seq": sid, "session": sid, "kind": "text", "data": {"text": "답"}, "scope": "nova"})
    w.handle({"type": "live", "session": 801})
    t.client.portal.call(w.flush)
    ui = [(set(m["topics"]), who) for m, who in hub.sent if m["type"] == "ui"]
    to_owner = next(tp for tp, who in ui if who == {t.oid})
    to_family = next(tp for tp, who in ui if who == {t.fid})
    assert cc.session_topic(801) not in to_owner and cc.session_topic(802) in to_owner
    assert cc.session_topic(801) in to_family and cc.session_topic(802) not in to_family
    assert "chat:scope:nova" in to_family and "admin.cc:scope:nova" not in to_family | to_owner  # 옛 주제는 걷었다(DV-5189)
    # 가족 요청이 바꾼 주제(SDUI·REST 동작)도 그 사람 기기에만
    t.client.app.state.hub = hub
    hub.sent.clear()
    assert t.client.post("/api/cc/sessions/801/op/rename", json={"args": {"title": "새 제목"}}, headers=t.family).status_code == 200
    assert hub.sent and all(who == {t.fid} for _, who in hub.sent)


def test_decision_sent_to_family_conversation_still_pushes_owner(env):
    """가족 대화로 넘긴 결정은 가족이 답할 수 없다 — 대화엔 알림 줄, 집주인은 지금처럼 tf 푸시로 받는다. 보고는 대화로만."""
    client, bin_dir = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    assert client.put("/api/devices", json={"device_id": "android-0001", "platform": "android", "push_token": "tok"},
                      headers=owner).status_code == 204
    app = client.app
    with app.state.db.open() as s:
        fid = s.scalar(select(User.id).where(User.email == FAMILY))
    app.state.settings.cc_tf_node = "tftf:/"
    root = next(n for n in load_nodes(app.state.settings) if n.id == "tftf:/")
    link = {**_link(1, 7, "LEADER-9"), "session_scope": "nova", "session_target": nova_packs.article_target(1, fid)}
    fake, push = _FakeCc([link]), _FakePush()
    watcher = TfWatcher(app.state.settings, app.state.db, app.state.hub, push, cc=fake)
    asyncio.run(watcher.notify_asks(root))
    _set_board_inbox(bin_dir, [*BOARD["inbox"], dict(BOARD["inbox"][2], id="UP-11", title="배포할까요"),
                               dict(BOARD["inbox"][0], id="UP-13", title="PR 머지")])
    for ev in _griffin_events():
        watcher._collect(root, ev)
    asyncio.run(watcher._flush())
    assert [i["ticket"] for _, items in fake.notified for i in items] == ["UP-11", "UP-13"]  # 둘 다 가족 대화로 넘어간다
    assert "UP-11" in [d["ticket"] for _, d in push.sent]  # 결정은 집주인 푸시에 남는다(그리핀 대화였으면 빠졌다)


# ── 엔진 ──

def _guest_engine(cfg, sender=True):
    e = _bare_engine(cfg)
    sid = e.store.add_session(0, "기사 대화", "claude-sonnet-5", None, "claude", scope="nova", target="news.article:1:u7")["id"]
    e.harnesses[sid] = {"prompt": "p", "model": None, "cwd": "/tmp", "tools": GUEST_TF if sender else list(nova_packs.TF_TOOLS),
                        **({"sender": {"id": 7, "name": "엄마", "menu": "기사 토론"}} if sender else {})}
    calls: list = []

    async def run(n, action, *args, via=None, stdin=None):
        calls.append((action, args, via))
        if action == "send":
            return {"id": "LEADER-5"}
        if action == "show":
            tid = args[-1]
            same = tid.split(".", 1)[-1] in ("UP-6", "LEADER-5")
            return {"id": tid, "title": "t", "trace": "/:moonlet.LEADER-5" if same else "/:LEADER-99"}
        return {}

    e.tf.run = run
    e.tf.node = lambda sid=None, instance="": {"id": "moonlet:/", "path": "/x", "cli": "tf"}
    e.emit = lambda *a, **k: None
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    return e, sid, calls


def _tool(e, sid, op, args):
    return asyncio.run(e.tf.tool(sid, 1, op, args))


def test_engine_guest_tools_said_check_via_and_note(cfg):  # noqa: F811
    e, sid, calls = _guest_engine(cfg)
    for op in ("answer", "inbox", "cancel"):
        got = _tool(e, sid, op, {"ticket": "UP-1", "choice": "채택", "owner_said": "응"})
        assert got["ok"] is False and f"tf {op}를 쓸 수 없다" in got["error"], op
    body = {"title": "다크 모드 요청", "body": "본문", "owner_said": "응 보내 줘"}
    # 그 세션 사람 메시지에 없는 확인 말은 거절 — 깨우기 글(origin)·다른 세션의 말로도 안 된다
    other = e.store.add_session(0, "집주인 기사", "claude-sonnet-5", None, "claude", scope="nova", target="news.article:1:u1")["id"]
    e.store.add_event(other, None, "user", {"text": "응 보내 줘"})
    e.store.add_event(sid, None, "user", {"text": "응 보내 줘", "origin": "tf_wake"})
    assert "owner_said" in _tool(e, sid, "send", body)["error"]
    e.store.add_event(sid, None, "user", {"text": "응 보내 줘"})
    got = _tool(e, sid, "send", body)
    assert got["ok"] is True and got["ticket"] == "LEADER-5"
    via = f"노바 대화 {sid} · 기사 토론 · 엄마"
    assert [(a, v) for a, _, v in calls] == [("send", via), ("note", via)]
    assert calls[1][1][-1] == f"보낸 사람 확인(엄마(u7), 기사 토론 노바 대화 {sid} 원문): 응 보내 줘"


def test_engine_guest_show_only_own_tickets_and_no_decision_card(cfg):  # noqa: F811
    e, sid, calls = _guest_engine(cfg)
    e.store.add_tf_link(sid, "moonlet:/", "LEADER-5", "다크 모드", "send")
    assert _tool(e, sid, "show", {"ticket": "LEADER-5"})["ok"] is True
    assert _tool(e, sid, "show", {"ticket": "moonlet.UP-6"})["ok"] is True  # 같은 trace 뿌리
    got = _tool(e, sid, "show", {"ticket": "UP-77"})
    assert got["ok"] is False and "이 대화에서 보낸 티켓만" in got["error"]
    # 결정이 오면 카드는 띄우지 않고 알림 줄만 · 깨우기 글은 '집주인이 tf 메뉴에서 정한다'
    cards = []
    e.tf.ask_card = lambda *a, **k: cards.append(a)
    e.tf._collect = lambda *a: None
    e.tf.notify(sid, [{"ticket": "UP-6", "kind": "decision", "title": "배포할까요"}])
    assert cards == []
    assert _tool(e, sid, "show", {"ticket": "UP-6"})["ok"] is True  # 넘어온 소식의 티켓
    text = tflink.wake_prompt([{"ticket": "UP-6", "kind": "decision", "title": "배포할까요"}], guest=True)
    assert "집주인이 Moonlet tf 메뉴에서 정한다" in text and "mcp__moonlet_tf__answer" not in text
    assert "mcp__moonlet_tf__answer" in tflink.wake_prompt([{"ticket": "UP-6", "kind": "decision", "title": "x"}])


def test_engine_owner_article_keeps_everything(cfg):  # noqa: F811
    e, sid, calls = _guest_engine(cfg, sender=False)
    assert e.tf._via(sid) == f"노바 대화 {sid}"
    assert e.tf._said_line(sid, "응") == "집주인 확인(노바 대화 원문): 응"
    e.store.add_event(sid, None, "user", {"text": "응 그렇게 답해"})
    assert "쓸 수 없다" not in str(_tool(e, sid, "inbox", {}).get("error"))
    # 엔진 하네스 검사: 보낸 사람은 노바에서만 남기고 다듬는다
    h = e._check_harness({"prompt": "p", "cwd": "/tmp", "tools": GUEST_TF, "sender": {"id": 7, "name": " 엄마  ", "menu": "기사 토론"}},
                         "nova", "news.article:1:u7")
    assert h["sender"] == {"id": 7, "name": "엄마", "menu": "기사 토론"}
    assert "sender" not in e._check_harness({"prompt": "p", "cwd": "/tmp", "tools": []}, "nova", "news")
