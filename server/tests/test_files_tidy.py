"""파일 노바 주간 정리안(집주인 지시 LEADER-1362 3번, 명세 UX-435 · 결정 LEADER-1372 — 알림 + 파일 첫 화면 줄, 일요일 10시).

예약(files_tidy.TidyScheduler) → 다운로드·데스크톱 목록(이름·크기·날짜·종류만) → AI 한 번 → files_tidy 한 줄 + 집주인 Android 알림.
실행은 노바가 기존 쓰기 도구로(owner_said) — 앱이 대신 보낸 "이번 주 정리안 보여 줘"는 확인 말이 아니다.
"""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select

from moonlet_server import files_tidy
from moonlet_server.ccengine import filesdesk
from moonlet_server.files_tidy import KST, TidyScheduler
from moonlet_server.models import FilesTidy, User
from moonlet_server.rc_local import create_rc_local_app
from test_api import OWNER, login
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_files import client  # noqa: F401  (fixture 재사용 — 맥미니 홈 = tmp_path)

AUTH = {"Authorization": "Bearer " + "t" * 20}
SECRET = "속-내용-비밀-0xC0FFEE"


class Messenger:
    def __init__(self):
        self.sent = []

    def send(self, user_id, title, body, **kw):
        self.sent.append((user_id, title, body, kw))
        return SimpleNamespace(id="m1")


def _home(tmp_path):
    dl, desk, docs = tmp_path / "Downloads", tmp_path / "Desktop", tmp_path / "Documents"
    for d in (dl, desk, docs):
        d.mkdir()
    (dl / "보고서.pdf").write_text(SECRET)
    (dl / "setup (1).exe").write_text(SECRET)
    (dl / ".DS_Store").write_text("x")
    (desk / "옛 사진").mkdir()
    (desk / "옛 사진" / "안쪽.jpg").write_text(SECRET)
    return dl, desk, docs


def _devices(client, monkeypatch, rows):  # noqa: F811
    monkeypatch.setattr(client.app.state.rc, "devices", lambda: rows)


def _dev(id_, host, reason, online=True, ops=("fs_list", "fs_move")):
    return {"id": id_, "host": host, "alias": None, "reason": reason, "online": online, "ops": list(ops)}


def _sched(client, ask, messenger=None):  # noqa: F811
    async def broadcast(msg, user_ids=None):
        return None
    client.app.state.hub.broadcast = broadcast
    return TidyScheduler(client.app, client.app.state.db, messenger, ask=ask)


def _owner_id(client):  # noqa: F811
    with client.app.state.db.open() as s:
        return s.scalar(select(User.id).where(User.email == OWNER))


def test_run_sends_names_only_keeps_known_paths_and_tells_owner(client, tmp_path, monkeypatch):  # noqa: F811
    owner = login(client, OWNER)
    uid = _owner_id(client)
    dl, desk, docs = _home(tmp_path)
    # 집주인의 꺼진 PC · 옛 앱 PC · 가족 PC(아예 안 보인다)
    _devices(client, monkeypatch, [_dev("pc-1", "작업 PC", "offline", online=False), _dev("pc-2", "거실 PC", "files_only", ops=("fs_list",)),
                                   _dev("kid-1", "아이 PC", "not_owner")])
    asked = []

    def ask(system, prompt):
        asked.append((system, prompt))
        return {"items": [
            {"device": "맥미니", "path": str(dl / "보고서.pdf"), "action": "move", "to": str(docs), "reason": "회사 문서"},
            {"device": "맥미니", "path": str(dl / "setup (1).exe"), "action": "trash", "reason": "설치 파일"},
            {"device": "맥미니", "path": str(dl / "setup (1).exe"), "action": "trash", "reason": "겹침"},  # 같은 경로 두 번 → 하나
            {"device": "맥미니", "path": "/etc/passwd", "action": "trash", "reason": "목록에 없음"},  # 본 목록 밖 → 버림
            {"device": "맥미니", "path": str(desk / "옛 사진" / "안쪽.jpg"), "action": "trash", "reason": "하위 폴더 안"},  # 안은 안 봤다 → 버림
            {"device": "아이 PC", "path": "C:\\a.txt", "action": "trash", "reason": "가족 기기"},  # 살핀 기기 아님 → 버림
            {"device": "맥미니", "path": str(desk / "옛 사진"), "action": "move", "to": "/tmp/밖", "reason": "홈 밖"},  # 홈 밖으로 → 버림
            {"device": "맥미니", "path": str(desk / "옛 사진"), "action": "delete", "reason": "모르는 동작"},
        ]}

    m = Messenger()
    tid = asyncio.run(_sched(client, ask, m).run(uid, datetime(2026, 12, 20, 10, 0, tzinfo=KST)))
    assert tid is not None
    # AI에 간 글: 이름·크기·날짜·종류만 — 파일 내용·숨김 파일·하위 폴더 안·가족 기기 없음
    (_, prompt), = asked
    assert SECRET not in prompt and ".DS_Store" not in prompt and "안쪽.jpg" not in prompt and "아이 PC" not in prompt
    sent = json.loads(prompt)
    (mac,) = sent["devices"]
    assert mac["device"] == "맥미니" and "Documents" in mac["home_folders"]
    folders = {f["folder"]: f for f in mac["folders"]}
    assert sorted(e["name"] for e in folders["다운로드"]["entries"]) == ["setup (1).exe", "보고서.pdf"]
    assert folders["데스크톱"]["entries"][0] | {"modified": None} == {"name": "옛 사진", "path": str(desk / "옛 사진"), "kind": "dir",
                                                                     "size": None, "modified": None}
    assert set(folders["다운로드"]["entries"][0]) == {"name", "path", "kind", "size", "modified"}
    # 저장: 본 목록의 경로만, 한 경로에 한 줄
    with client.app.state.db.open() as s:
        row = s.get(FilesTidy, tid)
        items, notes = row.items_json["items"], row.items_json["notes"]
        assert row.state == "open" and row.user_id == uid
        assert row.summary == "2건 — 문서로 옮기기 1 · 휴지통 1"
    assert [(i["action"], i["path"]) for i in items] == [("move", str(dl / "보고서.pdf")), ("trash", str(dl / "setup (1).exe"))]
    assert all(i["target"] == "server" for i in items)
    assert notes == ["작업 PC — 꺼져 있어 이번 주는 못 봤어요", "거실 PC — 그 PC의 Moonlet을 업데이트해야 해요"]
    # 알림: 집주인 Android 한 통, 누르면 파일 메뉴의 노바 새 대화 + 앱이 대신 보낼 말
    (uid_sent, title, body, kw), = m.sent
    assert (uid_sent, title, body) == (uid, "이번 주 정리안", "2건 — 문서로 옮기기 1 · 휴지통 1")
    assert kw["platforms"] == {"android"} and kw["link"]["menu"] == "files" and kw["link"]["route"] == "chat/new"
    assert json.loads(kw["link"]["params"]) == {"scope": "nova", "target": "files", "ctx": f"정리안 id: {tid}", "auto": "이번 주 정리안 보여 줘"}
    # 파일 첫 화면 줄
    assert client.get("/api/files/tidy", headers=owner).json() == {"tidy": {"id": tid, "count": 2, "summary": row.summary}}
    # 새 정리안이 나오면 앞의 열린 것은 dismissed
    tid2 = asyncio.run(_sched(client, ask, m).run(uid, notify=False))
    with client.app.state.db.open() as s:
        assert s.get(FilesTidy, tid).state == "dismissed" and s.get(FilesTidy, tid2).state == "open"
    assert len(m.sent) == 1  # notify=False는 알리지 않는다


def test_nothing_to_tidy_makes_no_plan_and_no_message(client, tmp_path, monkeypatch):  # noqa: F811
    login(client, OWNER)
    _home(tmp_path)
    _devices(client, monkeypatch, [])
    m = Messenger()
    assert asyncio.run(_sched(client, lambda s, p: {"items": []}, m).run(_owner_id(client))) is None
    assert asyncio.run(_sched(client, lambda s, p: (_ for _ in ()).throw(TimeoutError("한도")), m).run(_owner_id(client))) is None
    assert m.sent == []
    with client.app.state.db.open() as s:
        assert s.scalars(select(FilesTidy)).all() == []


def test_plan_is_capped_at_100_and_new_folder_lines_come_first():
    home = "/Users/s"
    entries = [{"name": f"f{i}.tmp", "path": f"{home}/Downloads/f{i}.tmp", "kind": "file", "size": 1, "modified": "2026-01-01"} for i in range(130)]
    scanned = [{"device": "맥미니", "target": "server", "home": home, "sep": "/", "home_folders": [],
                "folders": [{"folder": "다운로드", "path": f"{home}/Downloads", "entries": entries, "more": 0}]}]
    answer = {"items": [{"device": "맥미니", "path": e["path"], "action": "trash", "reason": "임시"} for e in entries]
              + [{"device": "맥미니", "path": f"{home}/문서/영수증", "action": "mkdir", "reason": "새 폴더"}]}
    items, more = files_tidy.parse(answer, scanned)
    assert len(items) == 100 and more == 31 and items[0]["action"] == "mkdir"
    assert files_tidy.summary(items) == "99건 — 휴지통 99"
    # 받침 있는 폴더는 '으로'
    assert files_tidy.group_label({"action": "move", "to": "/Users/s/사진"}) == "사진으로 옮기기"
    assert files_tidy.group_label({"action": "move", "to": "C:\\Users\\s\\문서\\"}) == "문서로 옮기기"
    assert files_tidy.group_label({"action": "move", "to": "/Users/s/음악"}) == "음악으로 옮기기"


def test_tick_runs_once_on_the_set_day_and_hour_and_schedule_can_change(client, monkeypatch):  # noqa: F811
    login(client, OWNER)
    ran = []
    sched = _sched(client, lambda s, p: {"items": []})

    async def run(uid, now=None, notify=True):
        ran.append(now.isoformat())
        return None

    sched.run = run
    tick = lambda *a: asyncio.run(sched.tick(datetime(*a, tzinfo=KST)))
    tick(2026, 12, 19, 23, 0)  # 토요일
    tick(2026, 12, 20, 9, 59)  # 일요일 10시 전
    assert ran == []
    tick(2026, 12, 20, 13, 5)  # 서버가 10시에 꺼져 있었어도 그날 안이면 한 번
    tick(2026, 12, 20, 15, 0)  # 같은 날 다시는 안 돈다
    assert ran == ["2026-12-20T13:05:00+09:00"]
    # 노바 도구로 토요일 8시로 바꾸면 그때
    assert files_tidy.tool(client.app.state.db, 1, "tidy_schedule", {"weekday": 5, "hour": 8}) == \
        {"ok": True, "weekday": 5, "hour": 8, "when": "매주 토요일 오전 8시"}
    tick(2026, 12, 26, 8, 0)
    assert ran[-1] == "2026-12-26T08:00:00+09:00"
    assert files_tidy.tool(client.app.state.db, 1, "tidy_schedule", {"weekday": 7, "hour": 8})["ok"] is False


def test_nova_tools_show_close_and_the_home_row_goes_away(client, tmp_path, monkeypatch):  # noqa: F811
    owner = login(client, OWNER)
    uid = _owner_id(client)
    dl, _, docs = _home(tmp_path)
    _devices(client, monkeypatch, [_dev("pc-1", "작업 PC", "offline", online=False)])
    items = [{"device": "맥미니", "path": str(dl / "보고서.pdf"), "action": "move", "to": str(docs), "reason": "회사 문서"}]
    tid = asyncio.run(_sched(client, lambda s, p: {"items": items}).run(uid, notify=False))
    local = TestClient(create_rc_local_app(client.app, "t" * 20))
    call = lambda op, **args: local.post(f"/files/{op}", json={"target": "files", "args": args}, headers=AUTH).json()["data"]
    plan = call("tidy_plan")
    assert plan["id"] == tid and plan["state"] == "open" and plan["notes"] == ["작업 PC — 꺼져 있어 이번 주는 못 봤어요"]
    assert plan["items"] == [{"n": 1, "device": "맥미니", "target": "server", "path": str(dl / "보고서.pdf"), "action": "move", "to": str(docs),
                              "reason": "회사 문서", "name": "보고서.pdf", "group": "문서로 옮기기"}]
    assert call("tidy_plan", id=tid)["id"] == tid
    # 정리안을 보는 것만으로는 아무것도 바뀌지 않는다
    assert (dl / "보고서.pdf").exists()
    assert call("tidy_close", id=tid, state="finished")["ok"] is False
    assert call("tidy_close", id=tid, state="done") == {"ok": True, "id": tid, "state": "done"}
    assert client.get("/api/files/tidy", headers=owner).json() == {"tidy": None}
    assert call("tidy_plan") == {"ok": True, "none": True, "message": "열린 정리안이 없어요"}
    assert "이미 끝난" in call("tidy_plan", id=tid)["note"]
    # 다른 메뉴 대상은 안 된다
    assert local.post("/files/tidy_plan", json={"target": "library", "args": {}}, headers=AUTH).json()["data"]["ok"] is False


PHONE_HOME = "/storage/emulated/0"
PHONE_DL = PHONE_HOME + "/Download"


class FakePhone:
    """files_bridge 대신: 대화 7을 연 기기(기본 Android). 바꾸기 명령은 받은 대로 적는다."""

    def __init__(self, platform="android", entries=None):
        self.platform, self.calls = platform, []
        self.entries = entries if entries is not None else [
            {"name": "setup.apk", "path": PHONE_DL + "/setup.apk", "kind": "file", "size": 9, "mtime": 1},
            {"name": "보험증권.pdf", "path": PHONE_DL + "/보험증권.pdf", "kind": "file", "size": 5, "mtime": 1},
            {"name": ".nomedia", "path": PHONE_DL + "/.nomedia", "kind": "file", "size": 0, "mtime": 1}]

    def device_for(self, session):
        return SimpleNamespace(platform=self.platform) if session == 7 else None

    async def call(self, session, op, args):
        assert session == 7
        self.calls.append((op, args))
        if op == "roots":
            return {"home": PHONE_HOME, "sep": "/", "roots": []}
        if op == "list" and args["path"] == PHONE_HOME:
            return {"path": PHONE_HOME, "entries": [{"name": n, "path": f"{PHONE_HOME}/{n}", "kind": "dir"} for n in ("Download", "Documents")]}
        if op == "list" and args["path"] == PHONE_DL:
            return {"path": PHONE_DL, "entries": self.entries}
        if op == "move" and args["path"].endswith("dup.pdf"):
            raise files_tidy.FilesError("exists", "같은 이름이 이미 있어요")
        if op in ("move", "mkdir", "rename"):
            return {"path": args.get("to_dir") or args["path"]}
        raise AssertionError(op)


def test_phone_download_joins_the_plan_once_when_opened_on_android(client, tmp_path, monkeypatch):  # noqa: F811
    """Android에서 정리안 대화를 열면 이 휴대폰 Download를 한 번 더한다 — AI에는 이름·크기·날짜·종류만, 휴지통 없음, 100건은 전체에(DV-14463)."""
    login(client, OWNER)
    uid = _owner_id(client)
    dl, _, docs = _home(tmp_path)
    _devices(client, monkeypatch, [])
    mac = [{"device": "맥미니", "path": str(dl / "보고서.pdf"), "action": "move", "to": str(docs), "reason": "회사 문서"}]
    tid = asyncio.run(_sched(client, lambda s, p: {"items": mac}).run(uid, notify=False))
    asked = []

    def ask(system, prompt):
        asked.append((system, prompt))
        return {"items": [
            {"device": "이 휴대폰", "path": PHONE_DL + "/setup.apk", "action": "trash", "reason": "설치 파일"},  # 휴대폰엔 휴지통 없음 → 버림
            {"device": "이 휴대폰", "path": PHONE_HOME + "/Documents/보험", "action": "mkdir", "reason": "새 폴더"},
            {"device": "이 휴대폰", "path": PHONE_DL + "/보험증권.pdf", "action": "move", "to": PHONE_HOME + "/Documents/보험", "reason": "보험 서류"},
            {"device": "맥미니", "path": str(dl / "setup (1).exe"), "action": "trash", "reason": "휴대폰 목록 밖"}]}  # 본 목록 밖 → 버림

    monkeypatch.setattr(client.app.state, "files_tidy", SimpleNamespace(ask=lambda: ask))
    phone = FakePhone()
    monkeypatch.setattr(client.app.state, "files_bridge", phone)
    local = TestClient(create_rc_local_app(client.app, "t" * 20))
    call = lambda op, sid=7, **args: local.post(f"/files/{op}", json={"target": "files", "args": args, "session": sid}, headers=AUTH).json()["data"]
    plan = call("tidy_plan", id=tid)
    (system, prompt), = asked
    assert "trash는 쓰지 않는다" in system and ".nomedia" not in prompt
    assert json.loads(prompt)["devices"][0]["folders"][0]["folder"] == "다운로드"
    assert [(i["n"], i["device"], i["target"], i["action"]) for i in plan["items"]] == [
        (1, "맥미니", "server", "move"), (2, "이 휴대폰", "local", "mkdir"), (3, "이 휴대폰", "local", "move")]
    assert plan["items"][2]["group"] == "보험으로 옮기기"
    with client.app.state.db.open() as s:
        assert s.get(FilesTidy, tid).summary == "2건 — 문서로 옮기기 1 · 보험으로 옮기기 1"
    # 다시 보면 AI를 또 부르지 않는다(한 정리안에 한 번)
    assert call("tidy_plan", id=tid)["items"] == plan["items"] and len(asked) == 1
    # 실행: 정리안 줄 그대로만 앱에 넘긴다(확인 말은 엔진이 맞댄다)
    assert call("mkdir", target="local", path=PHONE_HOME + "/Documents/보험")["ok"]
    got = call("move", target="local", paths=[PHONE_DL + "/보험증권.pdf"], to_dir=PHONE_HOME + "/Documents/보험")
    assert got == {"ok": True, "done": [PHONE_DL + "/보험증권.pdf"], "failed": []}
    writes = [c for c in phone.calls if c[0] in ("mkdir", "move", "rename")]
    assert writes == [("mkdir", {"path": PHONE_HOME + "/Documents/보험"}),
                      ("move", {"path": PHONE_DL + "/보험증권.pdf", "to_dir": PHONE_HOME + "/Documents/보험"})]
    # 정리안에 없는 휴대폰 바꾸기(다른 폴더로·다른 파일·휴지통)는 여전히 안 된다 — 앱에 보내지 않는다
    for op, args in (("move", {"paths": [PHONE_DL + "/보험증권.pdf"], "to_dir": PHONE_HOME + "/Music"}),
                     ("move", {"paths": [PHONE_DL + "/setup.apk"], "to_dir": PHONE_HOME + "/Documents/보험"}),
                     ("trash", {"paths": [PHONE_DL + "/setup.apk"]}), ("rename", {"path": PHONE_DL + "/setup.apk", "name": "a.apk"})):
        assert "아직 바꿀 수 없어요" in call(op, target="local", **args)["error"], op
    assert len([c for c in phone.calls if c[0] in ("mkdir", "move", "rename")]) == 2
    # 정리안을 끝내면 그 줄도 더는 실행되지 않는다
    call("tidy_close", id=tid, state="done")
    assert "아직 바꿀 수 없어요" in call("mkdir", target="local", path=PHONE_HOME + "/Documents/보험")["error"]


def test_phone_part_is_skipped_or_noted_off_android_and_capped_at_100(client, tmp_path, monkeypatch):  # noqa: F811
    login(client, OWNER)
    uid = _owner_id(client)
    dl, _, docs = _home(tmp_path)
    _devices(client, monkeypatch, [])
    mac = [{"device": "맥미니", "path": str(dl / "보고서.pdf"), "action": "move", "to": str(docs), "reason": "회사 문서"}]
    tid = asyncio.run(_sched(client, lambda s, p: {"items": mac}).run(uid, notify=False))
    asked = []
    monkeypatch.setattr(client.app.state, "files_tidy", SimpleNamespace(ask=lambda: lambda s, p: asked.append(p) or {"items": []}))
    local = TestClient(create_rc_local_app(client.app, "t" * 20))
    call = lambda sid=7: local.post("/files/tidy_plan", json={"target": "files", "args": {"id": tid}, "session": sid}, headers=AUTH).json()["data"]
    # 데스크톱(이 PC)에서 연 대화: 휴대폰 몫 없음(PC는 연결 PC로 이미 본다)
    monkeypatch.setattr(client.app.state, "files_bridge", FakePhone(platform="desktop"))
    assert len(call()["items"]) == 1 and asked == []
    # 대화를 연 앱이 없으면(iOS·웹에서 열었거나 닫음): 말없이 넘기고 표시하지 않아 다음에 다시
    monkeypatch.setattr(client.app.state, "files_bridge", FakePhone())
    assert call(sid=8)["notes"] == [] and asked == []
    # 100건 한도는 정리안 전체에: 맥미니 1건 + 휴대폰 120건 → 100건, 나머지는 다음 주
    many = [{"name": f"f{i}.tmp", "path": f"{PHONE_DL}/f{i}.tmp", "kind": "file", "size": 1, "mtime": 1} for i in range(120)]
    monkeypatch.setattr(client.app.state, "files_bridge", FakePhone(entries=many))
    monkeypatch.setattr(client.app.state, "files_tidy", SimpleNamespace(ask=lambda: lambda s, p: {"items": [
        {"device": "이 휴대폰", "path": e["path"], "action": "move", "to": PHONE_HOME + "/Documents", "reason": "임시"} for e in many]}))
    plan = call()
    assert len(plan["items"]) == 100 and plan["more"] == "나머지 21건은 다음 주에"


def test_app_sent_message_is_not_owner_said(cfg, monkeypatch):  # noqa: F811
    """앱이 대신 보낸 "이번 주 정리안 보여 줘"(origin auto)는 확인 말 후보에서 빠진다 — 집주인이 직접 친 말만."""
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    e.enqueue = lambda sid, prompt, *a: False
    calls = []
    monkeypatch.setattr(filesdesk.link, "request", lambda url, tf, method, path, body=None, wait=None: calls.append(path) or {"ok": True, "data": {"ok": True}})
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="files")["id"]
    e._scopes[sid] = "nova"
    e.harnesses[sid] = {"prompt": "", "model": None, "cwd": "/", "tools": []}
    e.send_message(sid, "이번 주 정리안 보여 줘", context="정리안 id: 1", origin="auto")
    (ev,) = e.store.events_of(sid, ("user",))
    assert ev["data"]["origin"] == "auto" and ev["data"]["text"] == "이번 주 정리안 보여 줘"
    for op, args in (("trash", {"target": "server", "paths": ["/a"]}), ("tidy_schedule", {"weekday": 5, "hour": 10})):
        got = asyncio.run(filesdesk.call(e, sid, 1, op, {**args, "owner_said": "이번 주 정리안 보여 줘"}))
        assert got["ok"] is False and "owner_said" in got["error"], op
    assert calls == []
    e.send_message(sid, "이대로 해")
    assert asyncio.run(filesdesk.call(e, sid, 1, "trash", {"target": "server", "paths": ["/a"], "owner_said": "이대로 해"}))["ok"]
    # 읽기·끝내기는 확인 말 없이
    assert asyncio.run(filesdesk.call(e, sid, 1, "tidy_plan", {"id": 1}))["ok"]
    assert calls == ["/files/trash", "/files/tidy_plan"]
