"""롤플레이 메뉴(집주인 지시 LEADER-1210 정정, 설계 AR-64, 화면 UX 명세 DV-5532): 롤플레이는 그리핀 밖 메뉴 `roleplay`(집주인만)에 보인다.

- 엔진: 롤플레이 레포(git 설정 `ikran.nova = rp`) 세션은 `/v1/repos`·`/v1/sessions` 기본(griffin)에서 빠지고 `menu=roleplay`일 때만 나온다.
  요약·이벤트 줄에 `menu: "roleplay"`. moonlet-sessions list에서 빠지고, 다른 세션이 읽으면 거절(자기 읽기는 둔다). 노바 그리핀 팩 찾기·읽기에서 빠진다.
- 서버: 메뉴 '미디어' 서재 다음 · 목록·보관함·새 롤플레이(앱 화면·SDUI) · 대화 화면에서 뺄 칸 · 알림 글 · 갱신 주제 · CLI 업데이트 턴 수.
"""

import asyncio
import json
import time

import pytest

import cc_fixtures as fx
from moonlet_server import catalog, cc, cc_view
from moonlet_server.agent_updates import AgentUpdates
from moonlet_server.ccengine import menus
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.ui import icons
from test_api import OWNER, login
from test_cc import FAMILY
from test_ccengine import _bare_engine, git_repo
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import eng  # noqa: F401  (fixture 재사용)
from test_nova import engine
from test_rp_nova import rp_repo
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

RP_REPO = {"id": 61, "name": "roleplay", "path": "/Users/stella/workspace/roleplay", "created_at": fx.NOW, "rp": True}
L = {"list": "roleplay"}


def _rp(sid, title, status="idle", ago=60):
    return {**fx._s(sid, title, status, "", ago), "repo_id": 61, "repo_name": "roleplay", "repo_path": RP_REPO["path"],
            "backend": "grok", "model": "grok-4.7", "menu": "roleplay"}


def _engine(client):
    # fx.NOW는 시험 모듈을 불러온 시각이라 전체 실행이 길면 "1분 전"이 "2분 전"이 된다(issue #1036).
    # 목록 줄 시각(338)은 지금 기준 90초 전 — 분 경계에서 먼 값으로 둔다.
    now_row = {**_rp(338, "비 오는 포장마차"), "updated_at": time.time() - 90}
    e = engine(client, now_row, _rp(339, "보관한 상황극", "closed"), _rp(340, "도는 상황극", "running", 5))
    e.repos_.append(RP_REPO)
    return e


# ── 엔진 ──

def test_engine_lists_split_by_menu(eng, tmp_path):  # noqa: F811
    dev = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})
    rp = eng.post("/v1/repos", {"path": str(rp_repo(tmp_path / "work/roleplay")), "name": "roleplay"})
    plain = eng.post("/v1/repos", {"path": str(rp_repo(tmp_path / "work/other", mark="news")), "name": "other"})  # 다른 표시는 롤플레이가 아니다
    a = eng.post("/v1/sessions", {"repo_id": dev["id"], "text": "hi"})["session"]["id"]
    b = eng.post("/v1/sessions", {"repo_id": rp["id"], "text": "상황극"})["session"]["id"]
    for sid in (a, b):
        eng.wait_idle(sid)
    assert {r["name"] for r in eng.get("/v1/repos")} == {"demo", "other"}
    assert [r["name"] for r in eng.get("/v1/repos", params={"menu": "roleplay"})] == ["roleplay"]
    assert {r["name"] for r in eng.get("/v1/repos", params={"menu": "all"})} == {"demo", "roleplay", "other"}
    assert [s["id"] for s in eng.get("/v1/sessions")] == [a]
    got = eng.get("/v1/sessions", params={"menu": "roleplay"})
    assert [(s["id"], s["menu"]) for s in got] == [(b, "roleplay")]
    assert "menu" not in eng.session(a)["session"] and eng.session(b)["session"]["menu"] == "roleplay"
    assert {s["id"] for s in eng.get("/v1/sessions", params={"menu": "all"})} == {a, b}
    assert eng.get("/v1/sessions", params={"repo_id": rp["id"]}) == []  # 그리핀 레포 목록 길(repo_id)로도 안 보인다
    assert eng.http.get("/v1/sessions", params={"menu": "nope"}).json()["error"] == "bad_menu"
    assert eng.http.get("/v1/repos", params={"menu": "nope"}).status_code == 400
    assert plain  # 등록은 된다


def _two(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    dev = e.store.add_repo("demo", str(git_repo(tmp_path / "work/demo")))
    rp = e.store.add_repo("roleplay", str(rp_repo(tmp_path / "work/roleplay")))
    return e, e.store.add_session(dev["id"], "개발", None, None)["id"], e.store.add_session(rp["id"], "상황극", None, None, backend="grok")["id"]


def test_engine_event_line_and_peers(cfg, tmp_path):  # noqa: F811
    e, dev, play = _two(cfg, tmp_path)
    line = e.event_line({"session": play, "seq": 1, "kind": "turn_end", "data": {}})
    assert line["menu"] == "roleplay" and "scope" not in line
    assert "menu" not in e.event_line({"session": dev, "seq": 2, "kind": "turn_end", "data": {}})
    e._live_turn = lambda *a: None
    e.hook_call = lambda *a, **k: None
    e._peer_notice = lambda *a, **k: None
    assert [s["id"] for s in e.peers(dev, 1, "list", None, 10)["sessions"]] == [dev]  # 개발 세션 목록에 롤플레이 없음
    with pytest.raises(EngineError) as no:
        e.peers(dev, 1, "read", play, 10)
    assert no.value.status == 403
    assert e.peers(play, 1, "read", play, 10)["ok"]  # rp turn의 자기 읽기는 둔다(AR-63 판단 2)
    assert e.peers(play, 1, "read", dev, 10)["ok"]  # 롤플레이가 개발 세션을 읽는 길은 막지 않는다(그리핀 그대로)


def test_nova_griffin_pack_does_not_see_roleplay(cfg, tmp_path):  # noqa: F811
    from moonlet_server.ccengine.nova_mcp import Reader
    e, dev, play = _two(cfg, tmp_path)
    r = Reader(e.store)
    assert [s["id"] for s in r._griffin(None)] == [dev]
    assert "error" in r.read_session(play) and "error" not in r.read_session(dev)


def test_menu_cache_reads_git_once(tmp_path, monkeypatch):
    path = str(rp_repo(tmp_path / "rp"))
    calls = []
    real = menus._git_sync
    monkeypatch.setattr(menus, "_git_sync", lambda *a: calls.append(a) or real(*a))
    assert menus.is_rp_path(path) and menus.is_rp_path(path)
    assert len(calls) == 1 and not menus.is_rp_path("") and not menus.is_rp_path(str(tmp_path / "nope"))


# ── 서버: 메뉴 ──

def test_menu_entry_is_owner_only_after_library():
    f = catalog.OWNER_FEATURES_BY_KEY["roleplay"]
    assert (f.title, f.group, f.order, f.icon, f.pin) == ("롤플레이", "media", 24, "theater_comedy", None)
    assert "roleplay" not in catalog.FEATURE_KEYS  # 역할 권한 메뉴가 아니다 — 다른 사람에게는 생기지 않는다
    order = [x.key for x in catalog.ALL_FEATURES]
    assert order.index("roleplay") == order.index("library") + 1
    assert icons.ICON_PATHS["theater_comedy"].startswith("M2,16.5")


# ── 서버: 목록·보관함·새 롤플레이·대화 ──

def test_roleplay_list_archive_new_start(env):
    client, _ = env
    owner = login(client, OWNER)
    e = _engine(client)
    d = client.get("/api/cc/list", params=L, headers=owner).json()
    assert (d["title"], d["subtitle"], d["topics"]) == ("롤플레이", None, [cc.ROLEPLAY_TOPIC])
    assert [s["id"] for s in d["sessions"]] == [338, 340]
    row = d["sessions"][0]
    assert row["detail"] == "1분 전"  # 마지막 활동만 — 작업 위치·backend 글 없음
    assert [m["title"] for m in row["menu"]] == ["제목 바꾸기", "대화 링크 복사", "보관하기"]  # 링크 줄도(LEADER-1230, DV-5907)
    assert row["swipe"] and row["do"] == {"route": "admin.cc/session", "params": {"s": "338"}}
    assert d["actions"] == [{"icon": "archive", "label": "보관함", "do": {"route": "admin.cc/archive", "params": L}}]
    assert d["fab"] == {"label": "새 롤플레이", "icon": "add", "do": {"route": "admin.cc/new", "params": L}}
    # 새 이름을 아는 앱(렌더러 31+)은 chat/… 이름으로 받는다
    new_names = client.get("/api/cc/list", params=L, headers={**owner, "X-Moonlet-UI": "40"}).json()
    assert new_names["fab"]["do"]["route"] == "chat/new"
    a = client.get("/api/cc/list", params={**L, "archive": 1}, headers=owner).json()
    assert [s["id"] for s in a["sessions"]] == [339] and a["intro"].startswith("보관한 롤플레이의 대화는")
    # 빈 목록
    engine(client).repos_.append(RP_REPO)
    empty = client.get("/api/cc/list", params=L, headers=owner).json()
    assert empty["empty"] == {"title": "아직 롤플레이가 없어요\n[새 롤플레이]로 상황을 정해 시작해요", "icon": "theater_comedy"}
    # 새 롤플레이: 레포 고르기·브랜치 칩 없음, 모델 칩만(grok 기본)
    client.app.state.cc = e
    n = client.get("/api/cc/new", params=L, headers=owner).json()
    assert (n["title"], n["start"], n["greeting"]["title"]) == ("새 롤플레이", L, "어떤 이야기를 해 볼까요?")
    assert n["greeting"]["note"] == "누가, 어디서, 무엇을 하는지 적어 보내요"
    assert "repo_line" not in n and "repos" not in n
    [chip] = n["composer"]["tools"]
    assert (chip["type"], chip["op"], chip["model"]) == ("model", "draft", "") and "grok-4.7" in [c["id"] for c in chip["choices"]]
    assert ("repo_git", 61) not in [c[:2] for c in e.calls]
    r = client.post("/api/cc/sessions", json={"text": "비 오는 밤, 포장마차", "list": "roleplay", "cid": "c1"}, headers=owner)
    assert r.status_code == 200, r.text
    [call] = [c for c in e.calls if c[0] == "create_session"]
    assert call[1:4] == (61, "비 오는 밤, 포장마차", []) and call[4]["backend"] == "grok" and "scope" not in call[4]


def test_roleplay_session_drops_dev_slots(env):
    client, _ = env
    owner = login(client, OWNER)
    _engine(client)
    v = client.get("/api/cc/sessions/338", headers=owner).json()
    assert v["subtitle"] == "내 차례"  # 맥락 글(backend·레포·worktree) 없이 상태만
    assert [t["type"] for t in v["composer"]["tools"]] == ["ooc", "model"]  # 브랜치 칩 없음 · OOC 칩이 맨 앞(UX-371)
    assert v["composer"]["plus"] == [] and v["composer"]["bang"] is False
    assert v["band"] is None and v["chips"] == []
    # [⋮]: 제목 바꾸기 · 대화 링크 복사(그리핀과 같은 줄 — LEADER-1230, DV-5907) · 디렉터 · 세이브·불러오기(DV-14883) · 보관하기
    assert [m["title"] for m in v["menu"]] == ["제목 바꾸기", "대화 링크 복사", "디렉터", "세이브·불러오기", "보관하기"]
    assert v["menu"][1]["do"] == {"copy": "moonlet://griffin/338", "message": "대화 링크를 복사했어요"}
    c = cc_view.slots(_rp(1, "x"))
    assert {"input.model", "input.stop", "input.queues", "session.regen", "session.menu", "session.link", "input.attach"} <= c
    assert c.isdisjoint(cc_view.ROLEPLAY_DROP)


def test_griffin_lists_have_no_roleplay(env):
    client, _ = env
    owner = login(client, OWNER)
    _engine(client)
    home = client.get("/api/cc/list", params={"v": 4}, headers=owner).json()
    assert "roleplay" not in [r["name"] for r in home["repos"]]
    assert not {338, 339, 340} & {s["id"] for s in home["sessions"]}
    assert not {338, 339, 340} & {s["id"] for s in client.get("/api/cc/list", params={"archive": 1}, headers=owner).json()["sessions"]}
    st = client.get("/api/cc/state", headers=owner).json()
    assert 61 not in [int(r["id"]) for r in st["repos"]] and not {338, 340} & {s["id"] for s in st["sessions"]}


def test_family_cannot_open_roleplay(env):
    client, _ = env
    owner = login(client, OWNER)
    _engine(client)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "captain"}, headers=owner)  # Captain도 안 된다(집주인만)
    fam = login(client, FAMILY)
    assert client.get("/api/cc/list", params=L, headers=fam).status_code == 403
    assert client.get("/api/cc/new", params=L, headers=fam).status_code == 403
    assert client.post("/api/cc/sessions", json={"text": "x", "list": "roleplay"}, headers=fam).status_code == 403
    assert client.post("/api/ui/screen", json={"route": "roleplay", "params": {}}, headers=fam).status_code == 403


def test_sdui_roleplay_screens(env):
    """옛 앱·앱 배포 전 틈: 같은 route를 SDUI로 — 그리핀 SDUI 세션 목록과 같은 꼴."""
    client, _ = env
    owner = login(client, OWNER)
    e = _engine(client)
    s = client.post("/api/ui/screen", json={"route": "roleplay", "params": {}}, headers=owner).json()
    dump = json.dumps(s, ensure_ascii=False)
    assert s["title"] == "롤플레이" and "비 오는 포장마차" in dump and "보관한 상황극" not in dump and "대화 링크 복사" not in dump
    assert "새 롤플레이" in dump and s["topics"] == [cc.ROLEPLAY_TOPIC]
    a = client.post("/api/ui/screen", json={"route": "admin.cc/archive", "params": L}, headers=owner).json()
    assert "보관한 상황극" in json.dumps(a, ensure_ascii=False) and "비 오는 포장마차" not in json.dumps(a, ensure_ascii=False)
    n = client.post("/api/ui/screen", json={"route": "admin.cc/new", "params": L}, headers=owner).json()
    assert n["title"] == "새 롤플레이" and "레포" not in json.dumps(n.get("body"), ensure_ascii=False)
    r = client.post("/api/ui/action", json={"route": "admin.cc/new", "params": L, "action": "start", "args": L,
                                            "form": {"text": "첫 장면"}}, headers=owner)
    assert r.status_code == 200, r.text
    assert [c for c in e.calls if c[0] == "create_session"][0][1] == 61


# ── 서버: 알림·갱신·업데이트 ──

def test_roleplay_notice_and_topics():
    ev = {"type": "event", "session": 338, "seq": 5, "kind": "turn_end", "data": {"status": "ok", "result": "비가 그쳤다.\n둘째 줄"},
          "menu": "roleplay"}
    p = cc.notice_payload(ev)
    assert (p["title"], p["body"], p["menu"], json.loads(p["params"])) == ("롤플레이: 답이 끝났어요", "비가 그쳤다.", "roleplay", {"s": 338})
    assert cc.notice_payload({**ev, "data": {"status": "error", "error": "끊김"}})["title"] == "롤플레이: 답을 못 받았어요"
    ask = cc.notice_payload({**ev, "kind": "ask", "data": {"kind": "choice", "question": "어느 쪽?"}})
    assert ask["title"] == "롤플레이: 골라 달라고 해요"
    assert cc.notice_payload({**ev, "kind": "text", "data": {}}) is None
    w = cc.CcWatcher(None, None, None)
    w.handle(ev)
    assert w.pending == {cc.ROLEPLAY_TOPIC, cc.session_topic(338)}  # 그리핀 목록·뱃지 주제(admin.cc)에는 넣지 않는다
    w.pending.clear()
    w.handle({**ev, "menu": None, "session": 2})
    assert cc.TOPIC in w.pending


def test_cli_update_counts_roleplay_turns():
    seen = []

    class Eng:
        def sessions(self, status=None, limit=50, backend=None, scope=None, menu=None):
            seen.append((scope, menu))
            return [{"id": 340}] if (menu, status) == ("roleplay", "running") else []

    u = AgentUpdates.__new__(AgentUpdates)
    u.engine = Eng()
    assert u.turns("grok") == 1 and ("griffin", "roleplay") in seen


def test_watcher_flush_sends_roleplay_topic_to_owner(env):
    """롤플레이 목록 주제는 그리핀 cc 이벤트(changes)를 만들지 않고 ui 알림으로만 간다."""
    client, _ = env
    sent = []

    class Hub:
        async def broadcast(self, payload, user_ids=None):
            sent.append(payload)

    w = cc.CcWatcher(client.app.state.settings, client.app.state.db, Hub())
    w.changes = lambda full: pytest.fail("그리핀 목록 갱신을 만들면 안 된다")
    w.pending = {cc.ROLEPLAY_TOPIC}
    asyncio.run(w.flush())
    assert sent == [{"type": "ui", "topics": [cc.ROLEPLAY_TOPIC]}]
