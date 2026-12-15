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
    assert nova_packs.greeting(files).split("\n")[0] == "보고 있는 폴더·파일을 알고 있어요. 바꾸기 전에 먼저 보여 주고 물어봐요."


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

    def request(url, token_file, method, path, body=None):
        calls.append((method, path, body))
        return {"ok": True, "data": {"ok": True}}

    monkeypatch.setattr(filesdesk.link, "request", request)
    target = "files:dir:server:/Users/stella/Downloads"
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target=target)["id"]
    # 읽기는 확인 말 없이
    assert asyncio.run(filesdesk.call(e, sid, 1, "list_dir", {"target": "server", "path": "/Users/stella/Downloads"}))["ok"]
    assert calls == [("POST", "/files/list_dir", {"target": target, "args": {"target": "server", "path": "/Users/stella/Downloads"}})]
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
    post = lambda target, args: local.post("/files/list_dir", json={"target": target, "args": args}, headers=AUTH).json()["data"]
    got = post("files:dir:local:/storage/emulated/0/Download", {"target": "local", "path": "/storage/emulated/0/Download"})
    assert got["ok"] is False and "이 휴대폰·이 PC 파일은 아직 바꿀 수 없어요" in got["error"]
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
