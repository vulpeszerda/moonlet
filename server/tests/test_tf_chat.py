"""tf 모듈 대화 플러그인(#571 3단계, UX-184 안 A — 집주인 결정 UP-247): 모듈 화면 ⋮ → 대화 목록(없으면 새 대화) → 대화.

목록·새 대화·대화는 그리핀 화면 데이터 꼴 그대로이고, 칸은 tf_module 플러그인 선언만 채운다(UX-184 5절 표).
엔진 쪽(읽기 전용 하네스로 도는 세션)은 test_ccengine_scope.
"""

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server import cc, tf_module
from moonlet_server.config import Settings
from moonlet_server.ui.compat import TF_CHAT_RENDERER

from test_api import OWNER, login
from test_cc import _FakePush
from test_tf_module import make_home, module_page
from test_ui import action, screen, walk
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

TARGET = fx.TF_MODULE_TARGET
P = {"scope": "tf_module", "target": TARGET}
RUNNING, UNREAD, IDLE, ARCHIVED, OTHER = fx.TF_CHAT_RUNNING, fx.TF_CHAT_UNREAD, fx.TF_CHAT_OLD, fx.TF_CHAT_ARCHIVED, fx.TF_CHAT_OTHER


def engine(client, *rows) -> FakeEngine:
    e = FakeEngine()
    e.scoped_ = list(rows)
    client.app.state.cc = e
    return e


def menu_item(data) -> dict:
    return next(n for n in walk(data["actions"][0]["action"]["body"]) if n.get("headline") == "이 모듈과 대화하기")


def test_menu_opens_module_chat_list_or_new_and_old_app_gets_update_note(env):
    client, bin_dir = env
    make_home(client, bin_dir)
    owner = login(client, OWNER)
    engine(client)
    item = menu_item(module_page(client, owner, {"X-Moonlet-UI": str(TF_CHAT_RENDERER)}))
    assert item["action"] == {"type": "call", "name": "chat_open", "args": {}}  # 자리·문구 그대로(LEADER-733), 누른 때 고른다
    opened = lambda: action(client, owner, "tf/module", "chat_open", params={"node": "tftf:/", "addr": "/DV"}).json()["effects"]  # noqa: E731
    # 대화가 하나도 없으면 목록을 건너뛰고 새 대화(UP-247 안 A)
    assert [(e["type"], e["route"], e["params"]) for e in opened()] == [("navigate", "admin.cc/new", P)]
    engine(client, ARCHIVED)  # 보관한 것만 있어도 목록(보관함 입구가 거기)
    assert [(e["route"], e["params"]) for e in opened()] == [("admin.cc", P)]
    engine(client, OTHER)  # 다른 모듈의 대화는 세지 않는다
    assert [e["route"] for e in opened()] == ["admin.cc/new"]
    # 옛 앱(그리핀 화면을 tf 스택에 못 그림): 옛 화면 → 업데이트 안내
    old = menu_item(module_page(client, owner, {"X-Moonlet-UI": str(TF_CHAT_RENDERER - 1)}))
    assert old["action"]["route"] == "tf/module/chat"
    shown = [n.get("text") for n in walk(screen(client, owner, "tf/module/chat", node="tftf:/", addr="/DV").json()["body"])]
    assert "앱을 업데이트하면 대화를 쓸 수 있어요" in shown


def test_list_is_griffin_session_list_with_only_module_slots(env):
    client, bin_dir = env
    make_home(client, bin_dir)
    owner = login(client, OWNER)
    engine(client, *fx.TF_CHATS)
    d = client.get("/api/cc/list", params=P, headers=owner).json()
    assert (d["title"], d["subtitle"]) == ("구축과 대화", "읽기만 해요 · opus")
    # 앱 바 아이콘은 보관함만 · [+ 새 대화] — 둘 다 소속을 실어 연다
    assert [(a["label"], a["do"]) for a in d["actions"]] == [("보관함", {"route": "admin.cc/archive", "params": P})]
    assert d["fab"]["label"] == "새 대화" and d["fab"]["do"] == {"route": "admin.cc/new", "params": P}
    rows = {r["id"]: r for r in d["sessions"]}
    assert set(rows) == {31, 32, 35}  # 이 모듈의 열린 대화만
    # 줄: 상태 점 · 제목 · (상태) 마지막 활동 — 레포·backend·worktree 없음(UX-184 A-1)
    # 마지막 활동 글은 시험 데이터 시각(fx.NOW, 불러올 때 정함)에서 센다 — 나란히 도는 긴 묶음에서는 '방금'이 '1분 전'이 될 수 있다
    assert rows[31]["detail"].startswith("답하는 중 · ") and rows[31]["state"] == "running"
    assert (rows[32]["detail"], rows[32]["state"]) == ("안 읽음 · 2시간 전", "unread")
    assert (rows[35]["detail"], rows[35]["state"]) == ("3일 전", "done")
    # 줄 ⋮: 제목 바꾸기·대화 링크 복사(LEADER-1230, DV-5907)·보관하기 · 밀어서 보관(답하는 중은 그리핀처럼 밀지 않는다)
    assert [i["icon"] for i in rows[35]["menu"]] == ["edit", "link", "archive"] and rows[35]["swipe"]["do"]["op"] == "archive"
    assert rows[31]["swipe"] is None and rows[31]["do"] == {"route": "admin.cc/session", "params": {"s": "31"}}
    assert d["topics"] == [cc.scope_topic("tf_module")]
    arch = client.get("/api/cc/list", params={**P, "archive": 1}, headers=owner).json()
    assert [r["id"] for r in arch["sessions"]] == [33] and [i["icon"] for i in arch["sessions"][0]["menu"]] == ["edit", "link", "unarchive"]
    # 그리핀 목록·홈에는 나오지 않는다(엔진 목록 기본 griffin)
    home = client.get("/api/cc/list", params={"v": 4}, headers=owner).json()
    assert not {31, 32, 35} & {s["id"] for s in home["sessions"]}
    assert client.get("/api/cc/list", params={"scope": "nope"}, headers=owner).status_code == 400


def test_new_chat_has_greeting_and_send_only_composer(env):
    client, bin_dir = env
    make_home(client, bin_dir)
    owner = login(client, OWNER)
    engine(client)
    d = client.get("/api/cc/new", params=P, headers=owner).json()
    assert d["title"] == "새 대화" and d["greeting"]["title"] == "구축에게 물어봐요" and d["greeting"]["icon"] == "chat"
    assert d["greeting"]["note"].split("\n") == ["일할 때와 같은 규칙·모델(opus)로 답해요", "읽기만 해요 · 파일·티켓은 바꾸지 못해요"]
    # 보내기만: [+] 사진·파일·모델 칩·브랜치 칩 없음, 예시 질문 버튼도 없음
    assert d["composer"] == {"placeholder": "메시지를 적어요"} and d["start"] == P
    assert client.get("/api/cc/new", params={"scope": "nope"}, headers=owner).status_code == 400


def test_start_opens_engine_session_with_module_harness_and_context(env):
    client, bin_dir = env
    home = make_home(client, bin_dir)
    owner = login(client, OWNER)
    e = engine(client)
    r = client.post("/api/cc/sessions", json={"text": "UP-10은 왜 이렇게 했어?", "cid": "c1", **P}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json() == {"session": {"id": 9}}
    [(name, repo_id, text, files, extra)] = [c for c in e.calls if c[0] == "create_session"]
    assert (repo_id, text, files, extra["scope"], extra["target"]) == (0, "UP-10은 왜 이렇게 했어?", [], "tf_module", TARGET)
    assert extra["cid"].endswith(":c1")
    # 하네스: tf가 실행 때 쓰는 프롬프트·모델·홈 + 읽기 도구 셋(엔진이 읽기 전용으로 고정한다)
    h = extra["harness"]
    assert (h["cwd"], h["tools"], h["model"]) == (str(home), ["Read", "Glob", "Grep"], "opus")
    assert h["prompt"].endswith(tf_module.CHAT_NOTE) and "운영 반장" in h["prompt"] and tf_module._OAUTH not in h["prompt"]
    # 맥락: 이 모듈의 지금 티켓 + 질문에 나온 티켓(읽기 명령) — 대화 줄에는 안 보이고 claude에게만
    assert "## 지금 맡은 티켓 (/DV)" in extra["context"] and "## 티켓 UP-10" in extra["context"]
    r = client.post("/api/cc/sessions", json={"text": "이거 봐", "files": ["st_1-a.png"], **P}, headers=owner)
    assert r.status_code == 400 and r.json()["detail"] == "이 대화는 파일을 받지 않아요"


def test_session_view_fills_only_module_slots_and_send_carries_harness(env):
    client, bin_dir = env
    home = make_home(client, bin_dir)
    owner = login(client, OWNER)
    e = engine(client, RUNNING)
    v = client.get("/api/cc/sessions/31", headers=owner).json()
    # 앱 바 아래 줄: <상태> · 읽기만 해요 · <모델>
    assert v["subtitle"] == "답하는 중 · 읽기만 해요 · opus"
    c = v["composer"]
    # 입력창: 보내기·중지·대기열 — [+]·칩·`!` 없음
    assert (c["attach"], c["tools"], c["plus"], c["bang"], c["stop"], c["queues"]) == (None, None, [], False, True, True)
    # ⋮: 제목 바꾸기·대화 링크 복사(LEADER-1230, DV-5907)·보관하기 · 칩 줄·tf 띠 없음
    assert [i["icon"] for i in v["menu"]] == ["edit", "link", "archive"] and v["chips"] == [] and v["band"] is None
    r = client.post("/api/cc/sessions/31/op/send", json={"args": {"text": "고마워", "cid": "m1"}}, headers=owner)
    assert r.status_code == 200, r.text
    [send] = [x for x in e.calls if x[0] == "send"]
    assert send[1:5] == (31, "고마워", [], "m1")
    assert send[5]["harness"]["cwd"] == str(home) and "## 지금 맡은 티켓 (/DV)" in send[5]["context"]
    # [중지]도 그리핀과 같은 길 — 응답 state가 이 소속의 칸(상태 글·칩 없음)으로 바뀐 상태를 싣는다(DV-1080)
    r = client.post("/api/cc/sessions/31/op/stop", json={"args": {}}, headers=owner).json()
    assert r["state"]["subtitle"] == v["subtitle"] and r["state"]["composer"]["tools"] is None
    # 그리핀 대화의 보내기는 그대로(하네스 없음)
    client.post("/api/cc/sessions/3/op/send", json={"args": {"text": "안녕"}}, headers=owner)
    assert [x for x in e.calls if x[0] == "send"][-1] == ("send", 3, "안녕", [])
    # 쉬는 대화(시안 A-3): 아래 줄 '답 끝 · 읽기만 해요 · opus', 타임라인은 그리핀 그대로(도구 줄·답), 중지·대기열 없음
    engine(client, UNREAD)
    v = client.get("/api/cc/sessions/32", headers=owner).json()
    assert v["subtitle"] == "답 끝 · 읽기만 해요 · opus" and v["title"] == "DV-938은 왜 멈췄어?"
    assert [i["type"] for i in v["items"]][:3] == ["time", "user", "tools"] and v["composer"]["stop"] is False
    assert not any(i.get("regen") for i in v["items"])  # 다시 답하기 없음(엔진이 된다고 해도)


def test_watcher_keeps_module_chat_events_out_of_griffin():
    """소속 세션 이벤트(엔진이 scope를 싣는다)는 그 대화·그 소속 목록만 갱신하고, 그리핀 목록 주제·그리핀 알림에는 넣지 않는다."""
    w = cc.CcWatcher(Settings(_env_file=None), db=None, hub=None, push=_FakePush())
    w.handle({"type": "event", "seq": 1, "session": 31, "kind": "turn_end", "scope": "tf_module", "data": {"status": "ok", "result": "답"}})
    assert w.pending == {cc.session_topic(31), "chat:scope:tf_module"} and w.notices == {}
    w.handle({"type": "event", "seq": 2, "session": 3, "kind": "turn_end", "data": {"status": "ok", "result": "답"}})
    assert cc.TOPIC in w.pending and list(w.notices) == ["cc:3"]
