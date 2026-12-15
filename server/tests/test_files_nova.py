"""파일 노바 쓰기(집주인 지시 LEADER-1361 3번, 명세 UX-434): 계획을 먼저 보이고 확인 말을 받은 뒤 이름 바꾸기·옮기기·휴지통·새 폴더.

엔진(files_mcp → filesdesk: 대상·최근 확인 말) → 서버 로컬 창구 `/files/*`(rc_local) → files_nova(파일 화면과 같은 길, files_log by nova).
"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from moonlet_server import files_nova, nova_packs
from moonlet_server.ccengine import files_mcp, filesdesk, profile
from moonlet_server.ccengine.errors import EngineError
from moonlet_server.rc_local import _owner_id, create_rc_local_app
from test_api import OWNER, login
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_files import FS_OPS, client, fs_state, logs  # noqa: F401  (fixture 재사용 — 가짜 휴지통·보호 폴더)
from test_rc import DEVICE, answer, connect

AUTH = {"Authorization": "Bearer " + "t" * 20}


# ---- 팩·엔진 허용 ----

def test_pack_tools_match_engine_and_library_stays_read_only():
    files, library = nova_packs.pack("files"), nova_packs.pack("library")
    assert nova_packs.FILES_TOOLS == files_mcp.TOOLS
    assert files.own_tools == files_mcp.TOOLS and library.own_tools == ()
    assert "읽기만 한다" not in files.prompt and "읽기만 한다" in library.prompt
    # 계획 → 확인 말 → 도구, 진짜 지우기 없음, 이 휴대폰 파일은 아직 못 바꿈
    for phrase in ("정리 계획 —", "owner_said", "확인 말 없이 부르지 마라", "진짜로 지우는 도구는 없다", "이 휴대폰 파일은 아직 바꿀 수 없어요"):
        assert phrase in files.prompt, phrase
    # 한 문장에 한 줄(UX-438 — 360dp에서 문장이 줄 끝에서 섞여 접히지 않게) + tf 줄
    assert nova_packs.greeting(files).split("\n") == [
        "이름을 몰라도 물어보면 찾아요", "보고 있는 폴더·파일을 알고 있어요", "바꾸기 전에 먼저 보여 주고 물어봐요", nova_packs.NOTE]
    # 찾기 규칙(UX-435): find로 찾고, 위치 꼴, 꺼진 기기 알림. 내용은 이제 read로 읽는다(LEADER-1360)
    for phrase in ("find로 찾는다", "위치 줄은 늘 기기 이름부터: `<기기> · <폴더> · <이름> (<날짜>)`", "3개까지 번호로", "꺼져 있어 거기는 못 봤어요",
                   "맞을 법한 파일 1~3개만 읽어", "근거 파일 위치를 답 끝에 적는다"):
        assert phrase in files.prompt, phrase
    assert "파일 내용은 아직 못 읽는다" not in files.prompt
    assert "find" not in " ".join(library.own_tools)  # 서재 노바엔 없다
    # 파일 읽기(LEADER-1360, UX-433): 보던 화면 + 도구로 읽은 것만 근거, 압축을 기기에 풀어 쓰는 도구 없음, "풀어 줘"는 속을 보여 주고 파일 화면 안내
    for phrase in ("'보던 화면'과 도구로 읽은 것만 근거로 쓴다", "압축을 기기에 풀어 쓰는 도구는 없다", "파일 화면에서 직접 하는 길", "zip_check", "후보"):
        assert phrase in files.prompt, phrase
    assert "'보던 화면'·도구 결과에 있는 이름·크기·날짜만 쓴다" not in files.prompt
    # 요약·비교 답 꼴(issue #1080, UX-435 3절): 첫 줄은 내용 요약(읽은 과정 말 없이), 핵심 5줄까지, N = 번호 줄 수
    for phrase in ("첫 줄에는 읽은 과정·쪽 수·검사 결과", "핵심은 5줄을 넘기지 않는다",
                   "N은 아래 번호 줄 수(바뀐 항목 수)다", "도구의 changes(붙어 있는 줄 묶음 수)를 그대로 쓰지 않는다",
                   "`1. 1쪽 제2조 월세 80만 원 → 85만 원`"):
        assert phrase in files.prompt, phrase
    # 서재 노바는 그대로(도구 없음, 원문에 없고 "안 읽은 내용을 미리 말하지 않는다"와 부딪힌다)
    assert "zip_check" not in library.prompt and "archive_read" not in library.prompt


def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def test_engine_allows_files_tools_only_for_files_targets(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    for target in ("files", "files:dir:server:/Users/stella/Downloads", "files:file:desktop-1:C:\\a.txt"):
        assert e._check_harness(_h(home, profile.FILES_TOOLS), "nova", target)["tools"] == list(profile.FILES_TOOLS)
    for scope, target in (("nova", "library"), ("nova", "library:dir:server:/a"), ("nova", "files:x"), ("nova", "files:dir:server:"),
                          ("nova", "stock"), ("griffin", "files"), ("tf_module", "files")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, profile.FILES_TOOLS[:1]), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    p = profile.of("nova").with_harness(e._check_harness(_h(home, nova_packs.pack("files").tools), "nova", "files"), {})
    assert "moonlet_files" in p.servers() and p.env == profile.MCP_ENV
    assert e.engine_servers(("moonlet_files",))["moonlet_files"]["args"] == ["-m", "moonlet_server.ccengine.files_mcp"]


def test_mcp_server_relays_tools(monkeypatch):
    seen = []
    monkeypatch.setattr(files_mcp, "_post", lambda path, body, env: seen.append((path, body)) or {"ok": True})
    listed = files_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert tuple(t["name"] for t in listed) == files_mcp.OPS
    assert all("owner_said" in t["inputSchema"]["required"] for t in listed if t["name"] in files_mcp.WRITE_OPS)
    assert not any("owner_said" in t["inputSchema"]["properties"] for t in listed if t["name"] in files_mcp.READ_OPS)
    assert "delete" not in " ".join(files_mcp.OPS)  # 진짜 지우기 도구 없음
    files_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "list_dir", "arguments": {"target": "server"}}}, {})
    assert seen == [("/v1/hook/files", {"op": "list_dir", "args": {"target": "server"}})]
    assert files_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "delete"}}, {})["error"]["code"] == -32602


# ---- 엔진 훅: 확인 말 ----

def test_engine_hook_needs_owner_said_in_latest_owner_message(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    waits = []

    def request(url, token_file, method, path, body=None, timeout=None):
        calls.append((method, path, body))
        waits.append(timeout)
        return {"ok": True, "data": {"ok": True}}

    monkeypatch.setattr(filesdesk.link, "request", request)
    target = "files:dir:server:/Users/stella/Downloads"
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target=target)["id"]
    # 읽기는 확인 말 없이. 대화 번호(session)를 함께 넘긴다 — 이 휴대폰 파일 읽기가 그 대화를 연 기기를 찾는다(LEADER-1360)
    assert asyncio.run(filesdesk.call(e, sid, 1, "list_dir", {"target": "server", "path": "/Users/stella/Downloads"}))["ok"]
    assert calls == [("POST", "/files/list_dir", {"target": target, "args": {"target": "server", "path": "/Users/stella/Downloads"},
                                                  "session": sid})]
    # 파일 읽기 도구도 확인 말 없이, 더 오래 기다린다(zip 진단은 서버가 90초까지 읽는다)
    assert asyncio.run(filesdesk.call(e, sid, 1, "zip_check", {"target": "server", "path": "/Users/stella/Downloads/a.zip"}))["ok"]
    assert calls.pop()[1] == "/files/zip_check" and waits[-1] == filesdesk.READ_WAIT > waits[0]
    trash = {"target": "server", "paths": ["/Users/stella/Downloads/setup (1).exe"]}
    e.store.add_event(sid, None, "user", {"text": "다운로드에서 설치 파일 정리해 줘"})
    # 계획만 보인 단계: 확인 말 없음 · 대화에 없는 말 → 거절(서버에 안 감)
    for said in ("", "이대로 해"):
        got = asyncio.run(filesdesk.call(e, sid, 1, "trash", {**trash, "owner_said": said}))
        assert got["ok"] is False and "owner_said" in got["error"], said
    assert len(calls) == 1
    e.store.add_event(sid, None, "user", {"text": "이대로 해"})
    assert asyncio.run(filesdesk.call(e, sid, 1, "trash", {**trash, "owner_said": "이대로 해"}))["ok"]
    assert calls[-1][1] == "/files/trash"
    # 계획이 바뀌어 새 말이 오면 앞선 확인은 더는 안 된다(가장 최근 집주인 말만)
    e.store.add_event(sid, None, "user", {"text": "3번은 빼 줘"})
    assert asyncio.run(filesdesk.call(e, sid, 1, "trash", {**trash, "owner_said": "이대로 해"}))["ok"] is False
    # 100건 넘으면 거절
    many = {"target": "server", "paths": [f"/a/{i}" for i in range(101)], "owner_said": "3번은 빼 줘"}
    assert "100건" in asyncio.run(filesdesk.call(e, sid, 1, "trash", many))["error"]
    # 파일 대상이 아닌 대화는 읽기도 안 된다
    for scope, t in (("griffin", ""), ("nova", "library:dir:server:/a"), ("nova", "stock")):
        other = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope=scope, target=t)["id"]
        assert asyncio.run(filesdesk.call(e, other, 1, "list_dir", {"target": "server"}))["ok"] is False
    assert len(calls) == 2


# ---- 서버: 맥미니 ----

def _local(client):  # noqa: F811
    return TestClient(create_rc_local_app(client.app, "t" * 20))


def test_plan_runs_on_mac_mini_and_logs_by_nova(client, tmp_path, monkeypatch):  # noqa: F811
    login(client, OWNER)
    local = _local(client)
    told = []

    async def broadcast(msg, user_ids=None):
        told.append((msg, user_ids))

    monkeypatch.setattr(client.app.state.hub, "broadcast", broadcast)
    dl = tmp_path / "Downloads"
    dl.mkdir()
    (dl / "보고서.pdf").write_text("r")
    (dl / "IMG_0012.jpg").write_text("i")
    (dl / "setup (1).exe").write_text("s")
    (tmp_path / "문서").mkdir()
    (tmp_path / "문서" / "dup.txt").write_text("old")
    (dl / "dup.txt").write_text("new")
    target = f"files:dir:server:{dl}"
    run = lambda op, **args: local.post(f"/files/{op}", json={"target": target, "args": {"target": "server", **args}},
                                        headers=AUTH).json()["data"]
    listed = run("list_dir", path=str(dl))
    assert listed["ok"] and {e["name"] for e in listed["entries"]} == {"보고서.pdf", "IMG_0012.jpg", "setup (1).exe", "dup.txt"}
    assert set(listed["entries"][0]) <= {"name", "path", "kind", "size", "mtime", "hidden"}
    company = tmp_path / "문서" / "회사"
    assert run("mkdir", path=str(company)) == {"ok": True, "made": str(company)}
    moved = run("move", paths=[str(dl / "보고서.pdf"), str(dl / "dup.txt"), str(dl / "없음.txt")], to_dir=str(tmp_path / "문서"))
    assert moved["done"] == [{"path": str(dl / "보고서.pdf"), "to": str(tmp_path / "문서" / "보고서.pdf")}]
    assert moved["failed"] == [{"path": str(dl / "dup.txt"), "error": "같은 이름이 이미 있어요"},
                               {"path": str(dl / "없음.txt"), "error": "파일이 없어요"}]
    assert (tmp_path / "문서" / "dup.txt").read_text() == "old" and (dl / "dup.txt").read_text() == "new"  # 덮지 않음
    assert run("rename", path=str(dl / "IMG_0012.jpg"), name="2026-12 가족여행 01.jpg")["to"] == str(dl / "2026-12 가족여행 01.jpg")
    assert run("rename", path=str(dl / "dup.txt"), name="../x")["ok"] is False
    trashed = run("trash", paths=[str(dl / "setup (1).exe")])
    assert trashed == {"ok": True, "done": [str(dl / "setup (1).exe")], "failed": []}
    assert (tmp_path / "Trash" / "setup (1).exe").exists()  # 진짜로 지우지 않고 휴지통
    # 보호 폴더(도는 서버)는 파일 화면과 같이 막힌다
    assert run("mkdir", path=str(tmp_path / "srv" / "x"))["error"] == "Moonlet 서버가 쓰는 폴더라 바꿀 수 없어요"
    # files_log: 모든 쓰기 한 줄씩 by nova, 휴지통 줄에는 원래 경로
    rows = [r for r in logs(client) if r.get("by") == "nova"]
    ops = [r["op"] for r in rows]
    for op in ("list", "mkdir", "move", "rename", "trash"):
        assert op in ops, op
    (t,) = [r for r in rows if r["op"] == "trash"]
    assert t["paths"] == [str(dl / "setup (1).exe")] and t["ok"] and t["actor"] == f"user:{_owner_id(client.app)}"
    (m,) = [r for r in rows if r["op"] == "move"]
    assert (m["to_dir"], m["count"], m["failed"]) == (str(tmp_path / "문서"), 3, 2)
    # 성공한 쓰기마다 집주인 앱에 폴더 다시 읽기 알림(읽기·실패는 안 보냄): mkdir · move · rename · trash
    oid = _owner_id(client.app)
    assert told == [({"type": "ui", "topics": ["files"]}, {oid})] * 4


def test_local_device_library_and_other_targets_are_refused(client):  # noqa: F811
    login(client, OWNER)
    local = _local(client)
    post = lambda target, args, op="list_dir": local.post(f"/files/{op}", json={"target": target, "args": args}, headers=AUTH).json()["data"]
    # 이 휴대폰 파일: 바꾸기는 거절, 보기는 그 대화를 연 앱이 있어야(없으면 지어내지 않고 바로 "열어 둔 동안만" — LEADER-1360)
    got = post("files:dir:local:/storage/emulated/0/Download", {"target": "local", "path": "/storage/emulated/0/Download/a", "name": "b",
                                                                "owner_said": "해"}, "rename")
    assert got["ok"] is False and "이 휴대폰·이 PC 파일은 아직 바꿀 수 없어요" in got["error"]
    got = post("files:dir:local:/storage/emulated/0/Download", {"target": "local", "path": "/storage/emulated/0/Download"})
    assert got["ok"] is False and "열어 둔 동안만 읽을 수 있어요" in got["error"]
    for target in ("library", "library:dir:server:/a", "stock", ""):
        assert post(target, {"target": "server", "path": "/"})["ok"] is False, target
    assert post("files", {"target": "nope-device", "path": "/"})["error"] == "기기가 없어요"
    many = local.post("/files/trash", json={"target": "files", "args": {"target": "server", "paths": [f"/a/{i}" for i in range(101)]}},
                      headers=AUTH).json()["data"]
    assert many["ok"] is False and "100" in many["error"]


# ---- 서버: 연결된 PC(fs_move) ----

def test_remote_move_uses_fs_move_and_old_app_needs_update(client):  # noqa: F811
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    run = lambda op, args: client.portal.start_task_soon(files_nova.run, client.app, uid, op, {"target": DEVICE, **args})
    ws, conn = connect(client, owner)
    try:
        fs_state(conn, ops=["shot", "info", *FS_OPS, "fs_move"])
        pending = run("move", {"paths": ["C:\\Users\\s\\Downloads\\a.pdf", "C:\\Users\\s\\Downloads\\b.pdf"], "to_dir": "C:\\Users\\s\\문서"})
        frame = answer(conn, {"path": "C:\\Users\\s\\문서\\a.pdf"})
        assert (frame["op"], frame["args"]) == ("fs_move", {"path": "C:\\Users\\s\\Downloads\\a.pdf", "to_dir": "C:\\Users\\s\\문서"})
        answer(conn, ok=False, error={"code": "exists", "message": "File exists"})
        got = pending.result(5)
        assert got["done"] == [{"path": "C:\\Users\\s\\Downloads\\a.pdf", "to": "C:\\Users\\s\\문서\\a.pdf"}]
        assert got["failed"] == [{"path": "C:\\Users\\s\\Downloads\\b.pdf", "error": "같은 이름이 이미 있어요"}]
        # 옛 데스크톱 앱(fs_move 모름): 모든 줄이 "업데이트해야 해요" — 기기에 보내지 않는다
        fs_state(conn, ops=["shot", "info", *FS_OPS])
        got = run("move", {"paths": ["C:\\a", "C:\\b"], "to_dir": "C:\\d"}).result(5)
        assert got["done"] == [] and [f["error"] for f in got["failed"]] == ["그 PC의 Moonlet을 업데이트해야 해요"] * 2
        # 이름 바꾸기·휴지통·새 폴더는 옛 앱도 된다(지금 fs_* 그대로)
        pending = run("trash", {"paths": ["C:\\a"]})
        assert answer(conn, {"done": ["C:\\a"], "failed": []})["op"] == "fs_trash"
        assert pending.result(5) == {"ok": True, "done": ["C:\\a"], "failed": []}
    finally:
        ws.__exit__(None, None, None)
    assert [r["by"] for r in logs(client) if r["op"] == "move"] == ["nova", "nova"]


# ---- find: 이름을 몰라도 모든 기기에서 찾기(LEADER-1362 1번 1단계, UX-435) ----

def _at(path, day):
    import os
    from datetime import datetime
    t = datetime.fromisoformat(day).timestamp()
    os.utime(path, (t, t))


def test_find_on_mac_mini_filters_and_never_shows_secrets(client, tmp_path):  # noqa: F811
    login(client, OWNER)
    local_files = client.app.state.files_local
    local_files.volumes = tmp_path / "no-volumes"
    docs = tmp_path / "문서" / "보험"
    docs.mkdir(parents=True)
    policy, old, photo = docs / "2025_자동차보험_증권.pdf", docs / "2019_보험.hwp", docs / "보험카드.jpg"
    memo = docs / "memo.txt"
    for p, day in ((policy, "2025-03-04"), (old, "2019-05-01"), (photo, "2025-06-01"), (memo, "2025-04-01")):
        p.write_text("x")
        _at(p, day)
    secret = tmp_path / "srv" / "moonlet" / "server.env"
    secret.parent.mkdir(parents=True)
    secret.write_text("x")
    ssh = tmp_path / ".ssh" / "보험_key"
    ssh.parent.mkdir()
    ssh.write_text("x")
    # Spotlight가 비밀 자리까지 내도(이름·내용) 노바 결과에는 없다
    local_files.spotlight_fn = lambda q, root, s: ([str(secret), str(ssh), str(tmp_path / "srv" / "moonlet"), str(policy), str(old),
                                                    str(photo), str(memo)], False)
    run = lambda **args: _local(client).post("/files/find", json={"target": "files:dir:server:/x", "args": args}, headers=AUTH).json()["data"]
    got = run(query="보험")
    assert got["ok"] and got["query"] == "보험"
    names = [r["name"] for r in got["results"]]
    assert names == ["2025_자동차보험_증권.pdf", "2019_보험.hwp", "보험카드.jpg", "memo.txt"]  # 이름에 든 것 먼저
    assert not any("srv" in r["path"] or ".ssh" in r["path"] for r in got["results"])
    first = got["results"][0]
    assert first == {"device": "맥미니", "target": "server", "name": "2025_자동차보험_증권.pdf", "path": str(policy), "kind": "file",
                     "size": 1, "modified": "2025-03-04", "content_match": False}
    assert got["results"][3]["content_match"] is True  # memo.txt는 내용으로만 맞음
    # 이 휴대폰/이 PC는 1단계에서 못 찾는다(skipped)
    assert {"device": "이 휴대폰/이 PC", "reason": files_nova.LOCAL_SKIP} in got["skipped"]
    # 종류·날짜로 좁히기(작년 서류)
    got = run(query="보험", kind="document", modified_after="2025-01-01", modified_before="2025-12-31")
    assert [r["name"] for r in got["results"]] == ["2025_자동차보험_증권.pdf", "memo.txt"]
    assert [r["name"] for r in run(query="보험", kind="image")["results"]] == ["보험카드.jpg"]
    # 맥미니만 고르면 이 휴대폰 줄도 없다
    assert run(query="보험", devices=["server"])["skipped"] == []
    for bad in ({"query": "보"}, {"query": "보험", "kind": "music"}, {"query": "보험", "modified_after": "작년"}):
        assert run(**bad)["ok"] is False, bad
    # files_log: 파일 화면 찾기와 같은 줄(op search), by nova
    rows = [r for r in logs(client) if r["op"] == "search"]
    assert rows and all(r["by"] == "nova" and r["target"] == "server" for r in rows)


def test_find_reaches_owner_pcs_and_reports_skipped(client, monkeypatch):  # noqa: F811
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    client.app.state.files_local.spotlight_fn = lambda q, root, s: ([], False)
    rc = client.app.state.rc
    real = rc.devices
    # 가족 계정 기기(not_owner)는 대상에도 skipped에도 없다
    monkeypatch.setattr(rc, "devices", lambda: [*real(), {"id": "family-1", "host": "가족 PC", "reason": "not_owner", "ops": FS_OPS}])
    find = lambda **args: client.portal.start_task_soon(files_nova.run, client.app, uid, "find", {"query": "보험", **args})
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)  # fs_search를 모르는 옛 앱 — 기기에 묻지 않고 skipped
        got = find().result(5)
        assert {"device": "STELLA-PC", "reason": files_nova.NEEDS_UPDATE} in got["skipped"]
        fs_state(conn, ops=["shot", "info", *FS_OPS, "fs_search"])
        pending = find()
        frame = answer(conn, {"entries": [{"name": "KB손해보험_가입안내.pdf", "path": "C:\\Users\\s\\Downloads\\KB손해보험_가입안내.pdf",
                                           "kind": "file", "size": 9, "mtime": 1740614400000},
                                          {"name": "id_보험", "path": "C:\\Users\\s\\.ssh\\id_보험", "kind": "file", "size": 1}],
                              "truncated": True, "timed_out": False})
        assert (frame["op"], frame["args"]["q"]) == ("fs_search", "보험")
        got = pending.result(5)
        assert [(r["device"], r["target"], r["name"]) for r in got["results"]] == [("STELLA-PC", DEVICE, "KB손해보험_가입안내.pdf")]
        assert got["notes"] == ["STELLA-PC: 50개가 넘어 앞 50개만 봤다 — 낱말을 좁혀 다시 찾아라"]
        assert not any(s["device"] in ("가족 PC", "family-1") for s in got["skipped"])
    finally:
        ws.__exit__(None, None, None)
    # 꺼진 PC는 skipped에 이유와 함께(노바가 "꺼져 있어 못 봤어요"라고 전한다)
    got = find().result(5)
    assert {"device": "STELLA-PC", "reason": "기기가 꺼져 있어요"} in got["skipped"]
    # 가족 기기를 콕 집어도 닿지 않는다
    got = find(devices=["family-1"]).result(5)
    assert got["results"] == [] and got["skipped"][0]["device"] == "family-1"


def test_engine_hook_allows_five_finds_per_answer(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []
    monkeypatch.setattr(filesdesk.link, "request", lambda url, tf, method, path, body=None, wait=None: calls.append(path) or {"ok": True, "data": {"ok": True}})
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="files")["id"]
    got = [asyncio.run(filesdesk.call(e, sid, 7, "find", {"query": f"낱말{i}"}))["ok"] for i in range(6)]
    assert got == [True] * 5 + [False] and calls == ["/files/find"] * 5
    assert asyncio.run(filesdesk.call(e, sid, 8, "find", {"query": "다음 답"}))["ok"]  # 다음 답은 다시 5번
    assert asyncio.run(filesdesk.call(e, sid, 7, "list_dir", {"target": "server"}))["ok"]  # 다른 읽기 도구는 세지 않는다
