"""파일 탐색기(files, 설계 AR-51): 맥미니 대상(tmp_path 디스크)·가짜 데스크톱 기기(웹소켓) ↔ /api/files ↔ files_log."""

import base64
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from moonlet_server import files as files_mod
from moonlet_server.files import CHUNK, Transfers, check_link, sign_link
from moonlet_server.main import create_app
from moonlet_server.ui.screens import remote as remote_screen

from test_api import OWNER, FakeGoogle, login
from test_rc import DEVICE, _settings, answer, call, connect

FS_OPS = ["fs_roots", "fs_list", "fs_stat", "fs_preview", "fs_mkdir", "fs_rename", "fs_trash", "fs_send", "fs_recv"]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(_settings(tmp_path, releases_dir=str(tmp_path / "data" / "releases")), FakeGoogle())) as c:
        trash_dir = tmp_path / "Trash"
        trash_dir.mkdir()
        local = c.app.state.files_local

        def fake_trash(p: Path):
            if "no-trash" in p.name:
                raise files_mod.FilesError("no_trash")
            os.rename(p, trash_dir / p.name)

        local.trash_fn = fake_trash
        local.thumb_fn = lambda p, side: b"\xff\xd8JPEG" + str(side).encode()
        local.protected = (tmp_path / "srv").resolve()
        (tmp_path / "srv").mkdir()
        local.home = tmp_path
        yield c


def api(client, method, path, headers, **kw):
    """서버 앱을 같은 이벤트 루프에서 부른다 — 응답이 가짜 기기의 답(웹소켓)을 기다릴 수 있어서. 결과는 concurrent Future."""

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://moonlet") as c:
            return await c.request(method, path, headers=headers, **kw)

    return client.portal.start_task_soon(go)


def fs_state(conn, enabled=True, ops=None, os_name="windows"):
    conn.send_json({"type": "rc_state", "enabled": enabled, "until": None, "host": "STELLA-PC", "rc_version": 4,
                    "ops": ops if ops is not None else ["shot", "info", *FS_OPS], "os": os_name})
    conn.send_json({"type": "ping"})
    assert conn.receive_json() == {"type": "pong"}


def logs(client):
    return client.app.state.files.recent(500)


# ---- 맥미니 ----

def test_local_list_stat_preview(client, tmp_path):
    owner = login(client, OWNER)
    root = tmp_path / "box"
    root.mkdir()
    (root / "b.txt").write_text("안녕\n" * 10)
    (root / "A.png").write_bytes(b"png")
    (root / ".hidden").write_text("x")
    (root / "sub").mkdir()
    os.symlink(root / "sub", root / "link-to-sub")

    start = client.get("/api/files/server/list", headers=owner).json()
    assert start["home"] == str(tmp_path) and start["sep"] == "/" and start["roots"][0] == {"name": "Macintosh HD", "path": "/"}

    data = client.get("/api/files/server/list", params={"path": str(root)}, headers=owner).json()
    assert [e["name"] for e in data["entries"]] == [".hidden", "A.png", "b.txt", "link-to-sub", "sub"]  # 이름순(대소문자 무시)
    by = {e["name"]: e for e in data["entries"]}
    assert by[".hidden"]["hidden"] and not by["b.txt"]["hidden"]
    assert by["sub"]["kind"] == "dir" and by["link-to-sub"]["kind"] == "link" and by["link-to-sub"]["link"]["kind"] == "dir"
    assert by["b.txt"]["size"] == len("안녕\n".encode()) * 10 and by["b.txt"]["mime"] == "text/plain"
    assert data["parent"] == str(tmp_path) and data["total"] == 5 and not data["truncated"]

    assert client.get("/api/files/server/stat", params={"path": str(root / "b.txt")}, headers=owner).json()["kind"] == "file"
    text = client.get("/api/files/server/preview", params={"path": str(root / "b.txt")}, headers=owner).json()
    assert text["text"].startswith("안녕") and not text["truncated"]
    thumb = client.get("/api/files/server/preview", params={"path": str(root / "A.png"), "kind": "thumb"}, headers=owner)
    assert thumb.headers["content-type"] == "image/jpeg" and thumb.content == b"\xff\xd8JPEG320"
    r = client.get("/api/files/server/preview", params={"path": str(root / "b.txt"), "kind": "thumb"}, headers=owner)
    assert (r.status_code, r.json()["error"]) == (409, "not_image")

    r = client.get("/api/files/server/list", params={"path": str(root / "nope")}, headers=owner)
    assert r.status_code == 404 and r.json() == {"error": "not_found", "detail": "폴더가 없어요"}


def test_local_list_truncates(client, tmp_path, monkeypatch):
    owner = login(client, OWNER)
    monkeypatch.setattr("moonlet_server.files_local.LIST_MAX", 3)
    for i in range(5):
        (tmp_path / f"f{i}").write_text("x")
    box = tmp_path / "many"
    box.mkdir()
    for i in range(5):
        (box / f"f{i}").write_text("x")
    data = client.get("/api/files/server/list", params={"path": str(box)}, headers=owner).json()
    assert (len(data["entries"]), data["total"], data["truncated"]) == (3, 5, True)


def _upload(client, owner, dir, name, body: bytes, on_conflict="fail", chunk=None):
    r = client.post("/api/files/server/upload", json={"dir": str(dir), "name": name, "size": len(body), "on_conflict": on_conflict},
                    headers=owner)
    assert r.status_code == 200, r.text
    xfer = r.json()["xfer"]
    step = chunk or r.json()["chunk"]
    for off in range(0, len(body), step):
        r = client.put(f"/api/files/xfer/{xfer['id']}", params={"offset": off}, content=body[off:off + step], headers=owner)
        assert r.status_code == 200, r.text
    return client.get(f"/api/files/xfer/{xfer['id']}", headers=owner).json()["xfer"]


def test_local_upload_chunks(client, tmp_path):
    owner = login(client, OWNER)
    body = os.urandom(1000)
    r = client.post("/api/files/server/upload", json={"dir": str(tmp_path), "name": "a.bin", "size": len(body)}, headers=owner)
    assert r.json()["chunk"] == CHUNK == 8 * 1024 * 1024
    xid = r.json()["xfer"]["id"]
    put = lambda off, data: client.put(f"/api/files/xfer/{xid}", params={"offset": off}, content=data, headers=owner)
    assert put(0, body[:400]).json()["received"] == 400
    assert put(0, body[:400]).json()["received"] == 400  # 같은 조각 다시 — 안전
    r = put(800, body[800:])
    assert (r.status_code, r.json()["error"], r.json()["received"]) == (409, "offset", 400)
    assert put(400, body[400:]).json() == {"received": 1000, "state": "done"}
    assert (tmp_path / "a.bin").read_bytes() == body
    assert not list((tmp_path / "data" / "files-tmp").iterdir())  # 끝나면 임시 조각을 지운다

    r = client.post("/api/files/server/upload", json={"dir": str(tmp_path), "name": "a.bin", "size": 3}, headers=owner)
    assert (r.status_code, r.json()["error"]) == (409, "exists")
    done = _upload(client, owner, tmp_path, "a.bin", b"new", on_conflict="rename")
    assert done["state"] == "done" and done["path"] == str(tmp_path / "a (2).bin") and (tmp_path / "a (2).bin").read_bytes() == b"new"
    done = _upload(client, owner, tmp_path, "a.bin", b"replaced", on_conflict="replace")
    assert done["state"] == "done" and (tmp_path / "a.bin").read_bytes() == b"replaced"
    assert (tmp_path / "Trash" / "a.bin").read_bytes() == body  # 있던 파일은 휴지통으로(덮어쓰지 않음)

    (tmp_path / "no-trash.txt").write_text("keep")
    done = _upload(client, owner, tmp_path, "no-trash.txt", b"x", on_conflict="replace")
    assert (done["state"], done["error"]) == ("failed", "no_trash") and (tmp_path / "no-trash.txt").read_text() == "keep"

    big = 3 * 1024 + 7
    done = _upload(client, owner, tmp_path, "many.bin", b"z" * big, chunk=1024)  # 조각 여럿
    assert done["state"] == "done" and (tmp_path / "many.bin").stat().st_size == big
    assert _upload(client, owner, tmp_path, "empty.txt", b"")["state"] == "done" and (tmp_path / "empty.txt").exists()


def test_backup_log_one_line_per_run(client):
    """휴대폰 자동 백업(LEADER-1361 8번): 파일은 올리기 API로 가고, 한 번 돌 때마다 files_log에 op=backup 한 줄(개수 포함)."""
    owner = login(client, OWNER)
    r = client.post("/api/files/backup-log", json={"device": "갤럭시 S24", "trigger": "now", "count": 24, "skipped": 3, "ms": 1200},
                    headers=owner)
    assert r.json() == {"ok": True}
    r = client.post("/api/files/backup-log", json={"device": "갤럭시 S24", "count": 2, "failed": 1, "error": "맥미니에 닿지 않아요"},
                    headers=owner)
    assert r.status_code == 200
    rows = [x for x in logs(client) if x["op"] == "backup"]
    assert [(x["device"], x["trigger"], x["count"], x["ok"], x["error"]) for x in rows] == [
        ("갤럭시 S24", "auto", 2, False, "맥미니에 닿지 않아요"), ("갤럭시 S24", "now", 24, True, None)]
    assert rows[1]["skipped"] == 3 and rows[1]["target"] == "server" and "failed" not in rows[1] and rows[0]["failed"] == 1

    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    r = client.post("/api/files/backup-log", json={"device": "x", "count": 1}, headers=kid)
    assert (r.status_code, r.json()["error"]) == (403, "not_owner")


def test_local_mkdir_rename_trash(client, tmp_path):
    owner = login(client, OWNER)
    post = lambda op, **body: client.post(f"/api/files/server/{op}", json=body, headers=owner)
    assert post("mkdir", path=str(tmp_path / "새 폴더")).json()["kind"] == "dir"
    assert post("mkdir", path=str(tmp_path / "새 폴더")).json()["error"] == "exists"
    (tmp_path / "x.txt").write_text("x")
    (tmp_path / "y.txt").write_text("y")
    assert post("rename", path=str(tmp_path / "x.txt"), name="y.txt").json()["error"] == "exists"
    assert post("rename", path=str(tmp_path / "x.txt"), name="../z").json()["error"] == "bad_name"
    assert post("rename", path=str(tmp_path / "x.txt"), name="z.txt").json()["name"] == "z.txt"
    (tmp_path / "no-trash.bin").write_text("n")
    r = post("trash", paths=[str(tmp_path / "z.txt"), str(tmp_path / "gone"), str(tmp_path / "no-trash.bin")]).json()
    assert r["done"] == [str(tmp_path / "z.txt")]
    assert [(f["code"], f["message"]) for f in r["failed"]] == [("not_found", "파일이 없어요"),
                                                                 ("no_trash", "휴지통에 넣을 수 없는 곳이에요(지우지 않았어요)")]
    assert (tmp_path / "Trash" / "z.txt").exists() and (tmp_path / "no-trash.bin").exists()


def test_protected(client, tmp_path):
    owner = login(client, OWNER)
    srv = tmp_path / "srv"
    (srv / "app").mkdir()
    (srv / "db.sqlite").write_text("db")
    os.symlink(srv, tmp_path / "sneaky")
    post = lambda op, **body: client.post(f"/api/files/server/{op}", json=body, headers=owner)
    for r in (post("mkdir", path=str(srv / "new")), post("mkdir", path=str(tmp_path / "sneaky" / "new")),  # 링크로 우회해도
              post("rename", path=str(srv / "db.sqlite"), name="x"),
              client.post("/api/files/server/upload", json={"dir": str(srv), "name": "a", "size": 1}, headers=owner)):
        assert (r.status_code, r.json()["error"]) == (409, "protected"), r.text
    r = post("trash", paths=[str(srv / "db.sqlite"), str(tmp_path / "sneaky" / "app")]).json()
    assert [f["code"] for f in r["failed"]] == ["protected", "protected"] and (srv / "db.sqlite").exists()
    # 보기·받기는 막지 않는다(디스크 전체)
    assert client.get("/api/files/server/list", params={"path": str(srv)}, headers=owner).status_code == 200
    assert client.post("/api/files/server/download", json={"path": str(srv / "db.sqlite")}, headers=owner).json()["xfer"]["state"] == "ready"


def test_download_link(client, tmp_path):
    owner = login(client, OWNER)
    (tmp_path / "보고서.pdf").write_bytes(b"0123456789")
    xfer = client.post("/api/files/server/download", json={"path": str(tmp_path / "보고서.pdf")}, headers=owner).json()["xfer"]
    assert (xfer["state"], xfer["size"]) == ("ready", 10) and xfer["url"].startswith("/api/files/dl?")
    r = client.get(xfer["url"])  # 로그인 헤더 없이
    assert r.status_code == 200 and r.content == b"0123456789" and "attachment" in r.headers["content-disposition"]
    r = client.get(xfer["url"], headers={"Range": "bytes=4-"})
    assert r.status_code == 206 and r.content == b"456789"

    q = {k: v[0] for k, v in parse_qs(urlsplit(xfer["url"]).query).items()}
    bad = client.get("/api/files/dl", params={**q, "sig": "0" * 64})
    assert (bad.status_code, bad.json()["error"]) == (403, "bad_link")
    old = time.time() - 3600
    assert not check_link("s", 1, "x", int(q["exp"]) - 3600 * 2, sign_link("s", 1, "x", old).split("sig=")[1])
    assert client.post("/api/files/server/download", json={"path": str(tmp_path)}, headers=owner).json()["error"] == "is_dir"

    # 집주인이 아닌 계정: 앞 길은 403, 남이 받은 링크를 바꿔 쓰면 서명이 안 맞는다
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    r = client.get("/api/files/targets", headers=kid)
    assert (r.status_code, r.json()) == (403, {"error": "not_owner", "detail": "집주인만 쓸 수 있어요"})
    assert client.get("/api/files/dl", params={**q, "u": 2}).json()["error"] == "bad_link"
    assert client.get("/api/files/targets").status_code == 401  # 로그인 없이

    client.delete(f"/api/files/xfer/{xfer['id']}", headers=owner)
    assert client.get(xfer["url"]).json()["error"] == "not_found"  # 취소하면 링크도 닫힌다


def test_limits_and_cleanup(client, tmp_path):
    owner = login(client, OWNER)
    transfers: Transfers = client.app.state.files
    up = lambda size, name="a": client.post("/api/files/server/upload", json={"dir": str(tmp_path), "name": name, "size": size},
                                            headers=owner)
    r = up(10 * 1024**3 + 1)
    assert (r.status_code, r.json()["error"]) == (413, "too_large")
    transfers.free_space = lambda p: 10 * 1024**3 + 100
    r = up(200)
    assert (r.status_code, r.json()["error"]) == (507, "no_space")
    transfers.free_space = lambda p: 100 * 1024**3
    ids = [up(10, f"n{i}").json()["xfer"]["id"] for i in range(4)]
    assert up(10, "n5").json()["error"] == "busy"  # 집주인 한 명 동시 4개

    now = [time.monotonic()]
    transfers.clock = lambda: now[0]
    transfers.items[ids[0]].touched = now[0]
    now[0] += 16 * 60
    transfers.sweep()  # 15분 무소식은 failed, 조각 지움
    x = client.get(f"/api/files/xfer/{ids[0]}", headers=owner).json()["xfer"]
    assert (x["state"], x["error"]) == ("failed", "timeout")
    assert not (transfers.tmp_dir / f"{ids[0]}.part").exists()

    (transfers.tmp_dir / "left-over.part").write_bytes(b"x")
    transfers.reset()  # 서버 시작 때 비우기
    assert not list(transfers.tmp_dir.iterdir())


# ---- 데스크톱 기기 ----

def test_targets_and_remote_blockers(client):
    owner = login(client, OWNER)
    assert [t["id"] for t in client.get("/api/files/targets", headers=owner).json()] == ["server"]
    ws, conn = connect(client, owner)
    try:
        t = lambda: client.get("/api/files/targets", headers=owner).json()[1]
        assert (t()["reason"], t()["ready"]) == ("unsupported", False)  # rc_state 없는 옛 앱(지금 macOS 앱)
        r = api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": "C:\\"}).result(5)
        assert (r.status_code, r.json()) == (409, {"error": "unsupported", "detail": "이 기기는 Moonlet 앱 업데이트가 필요해요"})
        fs_state(conn, ops=["shot", "info", "powershell"])  # 지금 Windows 앱(rc_version 3)
        assert (t()["reason"], t()["detail"]) == ("needs_update", "이 기기는 Moonlet 앱 업데이트가 필요해요")
        assert api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": "C:\\"}).result(5).json()["error"] == "needs_update"
        fs_state(conn, enabled=False)
        assert t()["reason"] == "disabled"
        assert api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": "C:\\"}).result(5).json()["error"] == "disabled"
        fs_state(conn)
        assert (t()["ready"], t()["name"], t()["os"]) == (True, "STELLA-PC", "windows")
    finally:
        ws.__exit__(None, None, None)
    assert client.get("/api/files/targets", headers=owner).json()[1]["reason"] == "offline"
    r = api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": "C:\\"}).result(5)
    assert (r.status_code, r.json()["detail"]) == (409, "기기가 꺼져 있어요")
    assert api(client, "GET", "/api/files/nope-device/list", owner, params={"path": "/"}).result(5).json()["error"] == "not_found"

    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    ws, conn = connect(client, login(client, "kid@example.com"), device_id="desktop-kid1")
    try:
        fs_state(conn)
        assert "desktop-kid1" not in [t["id"] for t in client.get("/api/files/targets", headers=owner).json()]
    finally:
        ws.__exit__(None, None, None)


def test_target_names_survive_offline_and_restart(client, tmp_path):
    """꺼진 기기도, 서버를 다시 켜도 기기가 알린 이름·OS로 보인다. 별칭이 먼저, 빈 글이면 원래 이름(LEADER-1361 1번)."""
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
    finally:
        ws.__exit__(None, None, None)
    client.app.state.rc._last_state.clear()  # 서버 재시작처럼 메모리 기억을 비운다
    t = client.get("/api/files/targets", headers=owner).json()[1]
    assert (t["online"], t["name"], t["host"], t["alias"], t["os"]) == (False, "STELLA-PC", "STELLA-PC", None, "windows")
    assert t["last_seen"] and t["last_seen"].endswith("+00:00")
    server = client.get("/api/files/targets", headers=owner).json()[0]
    assert (server["name"], server["alias"], server["host"], server["last_seen"]) == ("맥미니", None, "맥미니", None)

    rename = lambda target, name: client.post(f"/api/files/targets/{target}/name", json={"name": name}, headers=owner)
    r = rename(DEVICE, "  거실 PC ")
    assert (r.status_code, r.json()["name"], r.json()["alias"], r.json()["host"]) == (200, "거실 PC", "거실 PC", "STELLA-PC")
    assert rename("server", "집 맥미니").json()["name"] == "집 맥미니"
    names = [x["name"] for x in client.get("/api/files/targets", headers=owner).json()]
    assert names == ["집 맥미니", "거실 PC"]
    assert rename("server", "").json()["name"] == "맥미니"  # 빈 글이면 별칭 지움
    assert rename(DEVICE, "").json()["name"] == "STELLA-PC"
    r = rename(DEVICE, "가" * 41)
    assert (r.status_code, r.json()["error"], r.json()["detail"]) == (400, "bad_name", "이름은 40자까지예요")
    assert rename("nope-device", "x").json()["error"] == "not_found"

    # 다시 켜진 기기가 새 이름을 알리면 저장된 이름도 바뀐다(별칭은 그대로)
    rename(DEVICE, "거실 PC")
    ws, conn = connect(client, owner)
    try:
        conn.send_json({"type": "rc_state", "enabled": True, "until": None, "host": "NEW-PC", "rc_version": 4,
                        "ops": ["shot", "info", *FS_OPS], "os": "windows"})
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
    finally:
        ws.__exit__(None, None, None)
    client.app.state.rc._last_state.clear()
    t = client.get("/api/files/targets", headers=owner).json()[1]
    assert (t["name"], t["host"]) == ("거실 PC", "NEW-PC")

    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    assert client.post("/api/files/targets/server/name", json={"name": "x"}, headers=kid).json()["error"] == "not_owner"


def test_remote_round_trip(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
        pending = api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": "C:\\Users"})
        frame = answer(conn, {"path": "C:\\Users", "parent": "C:\\", "entries": [{"name": "stella", "kind": "dir"}],
                              "total": 1, "truncated": False})
        assert (frame["op"], frame["args"]) == ("fs_list", {"path": "C:\\Users", "max": 5000})
        assert pending.result(5).json()["entries"][0]["name"] == "stella"

        pending = api(client, "GET", f"/api/files/{DEVICE}/preview", owner, params={"path": "C:\\a.txt"})
        answer(conn, {"text_b64": base64.b64encode("가나다".encode()).decode(), "bytes": 9, "truncated": False})
        assert pending.result(5).json()["text"] == "가나다"

        pending = api(client, "GET", f"/api/files/{DEVICE}/stat", owner, params={"path": "C:\\gone"})
        answer(conn, ok=False, error={"code": "not_found", "message": "File not found"})
        r = pending.result(5)
        assert (r.status_code, r.json()) == (404, {"error": "not_found", "detail": "파일이 없어요"})

        # 받기: fs_send → 기기가 조각을 PUT(xfer 토큰) → ready + 서명 링크
        body = os.urandom(2500)
        pending = api(client, "POST", f"/api/files/{DEVICE}/download", owner, json={"path": "C:\\a.bin"})
        frame = answer(conn, {"size": len(body), "name": "a.bin"})
        assert frame["op"] == "fs_send" and frame["args"]["url"] == f"/api/files/xfer/{frame['args']['xfer']}"
        xfer = pending.result(5).json()["xfer"]
        assert (xfer["state"], xfer["size"]) == ("receiving", 2500)
        xid, token = frame["args"]["xfer"], frame["args"]["token"]
        r = client.put(f"/api/files/xfer/{xid}", params={"offset": 0}, content=body[:1000], headers=owner)  # 토큰 없음
        assert (r.status_code, r.json()["error"]) == (403, "bad_token")
        dev = {**owner, "X-Moonlet-Xfer": token}
        for off in (0, 1000, 2000):
            client.put(f"/api/files/xfer/{xid}", params={"offset": off}, content=body[off:off + 1000], headers=dev)
        xfer = client.get(f"/api/files/xfer/{xid}", headers=owner).json()["xfer"]
        assert xfer["state"] == "ready" and client.get(xfer["url"]).content == body

        # 올리기: 앱이 조각을 PUT → fs_recv → 기기가 data를 받고 finish
        pending = api(client, "POST", f"/api/files/{DEVICE}/upload", owner,
                      json={"dir": "C:\\Users\\stella", "name": "b.bin", "size": len(body)})
        assert answer(conn, {"kind": "dir"})["args"] == {"path": "C:\\Users\\stella"}  # 폴더 확인
        assert answer(conn, ok=False, error={"code": "not_found", "message": "없음"})["args"] == {"path": "C:\\Users\\stella\\b.bin"}
        xfer = pending.result(5).json()["xfer"]
        pending = api(client, "PUT", f"/api/files/xfer/{xfer['id']}", owner, params={"offset": 0}, content=body)
        frame = answer(conn, {})
        assert frame["op"] == "fs_recv" and frame["args"]["path"] == "C:\\Users\\stella\\b.bin" and frame["args"]["size"] == 2500
        assert pending.result(5).json() == {"received": 2500, "state": "delivering"}
        dev = {**owner, "X-Moonlet-Xfer": frame["args"]["token"]}
        r = client.get(frame["args"]["url"], headers={**dev, "Range": "bytes=1000-"})
        assert r.status_code == 206 and r.content == body[1000:]
        assert client.get(frame["args"]["url"], headers=owner).status_code == 403  # xfer 토큰 없이
        mid = client.get(f"/api/files/xfer/{xfer['id']}", headers=owner).json()["xfer"]
        assert (mid["received"], mid["delivered"]) == (2500, 2500)
        done = client.post(f"/api/files/xfer/{xfer['id']}/finish", json={"ok": True}, headers=dev).json()["xfer"]
        assert done["state"] == "done"

        # 같은 이름이 있으면 바로 exists(조각을 올리기 전에)
        pending = api(client, "POST", f"/api/files/{DEVICE}/upload", owner, json={"dir": "C:\\", "name": "b.bin", "size": 1})
        answer(conn, {"kind": "dir"})
        answer(conn, {"kind": "file"})
        assert pending.result(5).json()["error"] == "exists"
    finally:
        ws.__exit__(None, None, None)


# ---- 기기끼리 보내기(LEADER-1361 7번) ----

def _tmp_files(tmp_path):
    return list((tmp_path / "data" / "files-tmp").iterdir())


def test_copy_server_to_server(client, tmp_path):
    owner = login(client, OWNER)
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Documents").mkdir()
    src = tmp_path / "Downloads" / "보고서.pdf"
    src.write_bytes(b"report")
    copy = lambda **kw: client.post("/api/files/copy", json={"from_target": "server", "path": str(src), "to_target": "server",
                                                            "dir": str(tmp_path / "Documents"), **kw}, headers=owner)
    xfer = copy().json()["xfer"]
    assert (xfer["dir"], xfer["state"], xfer["to_target"], xfer["to"]) == ("copy", "done", "server", str(tmp_path / "Documents" / "보고서.pdf"))
    assert (tmp_path / "Documents" / "보고서.pdf").read_bytes() == b"report" and src.read_bytes() == b"report"  # 원본은 그대로
    r = copy()
    assert (r.status_code, r.json()["error"]) == (409, "exists")  # 같은 이름 — 앱이 묻고 다시 부른다
    assert copy(on_conflict="rename").json()["xfer"]["to"] == str(tmp_path / "Documents" / "보고서 (2).pdf")
    assert not _tmp_files(tmp_path)
    entry = logs(client)[0]
    assert (entry["op"], entry["target"], entry["to_target"], entry["path"], entry["to"], entry["ok"]) == \
        ("copy", "server", "server", str(src), str(tmp_path / "Documents" / "보고서 (2).pdf"), True)
    assert copy(dir=str(tmp_path / "nope")).json()["error"] == "not_found"

    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    r = client.post("/api/files/copy", json={"from_target": "server", "path": str(src), "to_target": "server", "dir": str(tmp_path)},
                    headers=kid)
    assert (r.status_code, r.json()["error"]) == (403, "not_owner")  # 집주인만


def test_copy_with_devices(client, tmp_path):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
        body = os.urandom(2500)
        (tmp_path / "Documents").mkdir()

        # 기기 → 맥미니: 받는 폴더 확인 → fs_send → 기기가 조각 PUT → 제자리로(앱은 끼지 않음)
        pending = api(client, "POST", "/api/files/copy", owner,
                      json={"from_target": DEVICE, "path": "C:\\Users\\stella\\a.bin", "to_target": "server", "dir": str(tmp_path / "Documents")})
        frame = answer(conn, {"size": len(body), "name": "a.bin"})
        assert frame["op"] == "fs_send" and frame["args"]["path"] == "C:\\Users\\stella\\a.bin"
        xfer = pending.result(5).json()["xfer"]
        assert (xfer["state"], xfer["size"], xfer["to"]) == ("receiving", 2500, str(tmp_path / "Documents" / "a.bin"))
        dev = {**owner, "X-Moonlet-Xfer": frame["args"]["token"]}
        assert client.put(f"/api/files/xfer/{xfer['id']}", params={"offset": 0}, content=body[:10], headers=owner).json()["error"] == "bad_token"
        for off in (0, 1000, 2000):
            client.put(f"/api/files/xfer/{xfer['id']}", params={"offset": off}, content=body[off:off + 1000], headers=dev)
        done = client.get(f"/api/files/xfer/{xfer['id']}", headers=owner).json()["xfer"]
        assert done["state"] == "done" and (tmp_path / "Documents" / "a.bin").read_bytes() == body
        assert done["url"] is None and not _tmp_files(tmp_path)  # 받기 링크 없음 · 임시 파일 지움

        # 맥미니 → 기기: 폴더·같은 이름 확인 → fs_recv → 기기가 원본을 바로 받아 감(임시 파일 없음) → finish
        src = tmp_path / "Documents" / "a.bin"
        pending = api(client, "POST", "/api/files/copy", owner,
                      json={"from_target": "server", "path": str(src), "to_target": DEVICE, "dir": "C:\\Users\\stella\\Documents"})
        assert answer(conn, {"kind": "dir"})["args"] == {"path": "C:\\Users\\stella\\Documents"}
        assert answer(conn, ok=False, error={"code": "not_found", "message": "없음"})["args"] == {"path": "C:\\Users\\stella\\Documents\\a.bin"}
        frame = answer(conn, {})
        assert frame["op"] == "fs_recv" and frame["args"]["path"] == "C:\\Users\\stella\\Documents\\a.bin" and frame["args"]["size"] == 2500
        xfer = pending.result(5).json()["xfer"]
        assert xfer["state"] == "delivering" and not _tmp_files(tmp_path)
        dev = {**owner, "X-Moonlet-Xfer": frame["args"]["token"]}
        assert client.get(frame["args"]["url"], headers=dev).content == body
        done = client.post(f"/api/files/xfer/{xfer['id']}/finish", json={"ok": True, "path": "C:\\Users\\stella\\Documents\\a.bin"},
                           headers=dev).json()["xfer"]
        assert done["state"] == "done" and src.read_bytes() == body  # 원본은 그대로

        # 기기 → 기기(같은 기기 다른 폴더도): 조각이 다 모이면 받는 기기에 fs_recv, 받아 가면 임시 파일을 지운다
        pending = api(client, "POST", "/api/files/copy", owner,
                      json={"from_target": DEVICE, "path": "C:\\a.bin", "to_target": DEVICE, "dir": "D:\\"})
        answer(conn, {"kind": "dir"})
        answer(conn, ok=False, error={"code": "not_found", "message": "없음"})
        frame = answer(conn, {"size": len(body), "name": "a.bin"})
        assert frame["op"] == "fs_send"
        xfer = pending.result(5).json()["xfer"]
        dev = {**owner, "X-Moonlet-Xfer": frame["args"]["token"]}
        pending = api(client, "PUT", f"/api/files/xfer/{xfer['id']}", dev, params={"offset": 0}, content=body)
        frame = answer(conn, {})
        assert frame["op"] == "fs_recv" and frame["args"]["path"] == "D:\\a.bin"
        assert pending.result(5).json() == {"received": 2500, "state": "delivering"}
        assert client.get(frame["args"]["url"], headers=dev).content == body
        client.post(f"/api/files/xfer/{xfer['id']}/finish", json={"ok": True}, headers=dev)
        assert client.get(f"/api/files/xfer/{xfer['id']}", headers=owner).json()["xfer"]["state"] == "done"
        assert not _tmp_files(tmp_path)
        entry = logs(client)[0]
        assert (entry["op"], entry["target"], entry["to_target"], entry["path"], entry["to"]) == ("copy", DEVICE, DEVICE, "C:\\a.bin", "D:\\a.bin")

        # 받는 기기에 같은 이름 — 조각을 보내기 전에 exists
        pending = api(client, "POST", "/api/files/copy", owner,
                      json={"from_target": "server", "path": str(src), "to_target": DEVICE, "dir": "C:\\"})
        answer(conn, {"kind": "dir"})
        answer(conn, {"kind": "file"})
        assert pending.result(5).json()["error"] == "exists"
    finally:
        ws.__exit__(None, None, None)


def test_log(client, tmp_path, monkeypatch):
    owner = login(client, OWNER)
    client.get("/api/files/server/list", params={"path": str(tmp_path)}, headers=owner)
    (tmp_path / "q.txt").write_text("q")
    client.post("/api/files/server/download", json={"path": str(tmp_path / "q.txt")}, headers=owner)
    client.post("/api/files/server/trash", json={"paths": [str(tmp_path / "q.txt")]}, headers=owner)
    entries = logs(client)
    assert [e["op"] for e in entries[:3]] == ["trash", "download", "list"]
    assert entries[0]["paths"] == [str(tmp_path / "q.txt")] and entries[0]["count"] == 1 and entries[0]["actor"] == "user:1"
    assert entries[1]["bytes"] == 1 and entries[2]["ok"] is True
    rc_log = call(client, "GET", "/rc/log?n=50").result(5).json()
    assert not [e for e in rc_log if str(e.get("op", "")).startswith("fs_")]  # rc_log에는 안 남는다

    monkeypatch.setattr(files_mod, "LOG_KEEP", 3)
    for _ in range(4):
        client.get("/api/files/server/list", params={"path": str(tmp_path)}, headers=owner)
    assert len(logs(client)) == 3

    screen = client.post("/api/ui/screen", json={"route": "admin.remote", "params": {}}, headers={**owner, "X-Moonlet-UI": "31"}).json()
    # 파일 기록은 [모두 끊기] 바로 아래 접힌 한 줄 — 건수·마지막 시각(최신 줄)이 제목에, 펼치면 목록(#767)
    body = screen["body"]
    at = next(i for i, n in enumerate(body) if n.get("type") == "button" and n.get("label") == "모두 끊기")
    files_row, log_head = body[at + 1], body[at + 2]
    latest = remote_screen._kst(logs(client)[0]["at"], "%m/%d %H:%M")
    assert files_row["type"] == "disclosure" and files_row["title"] == f"파일 기록 최근 3건 · 마지막 {latest}"
    assert files_row["remember"] == "remote.files"  # 15초마다 다시 받아도 펼친 상태 그대로
    assert [k.get("variant") for k in files_row["children"]] == ["list"] and len(files_row["children"][0]["children"]) == 3
    assert log_head["type"] == "section" and log_head["title"].startswith("최근 기록")


# ---- 모든 기기에서 찾기(UX-434 4번) ----

def test_local_search_spotlight_name_and_content(client, tmp_path):
    owner = login(client, OWNER)
    local = client.app.state.files_local
    local.volumes = tmp_path / "no-volumes"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "2024 보고서.pdf").write_bytes(b"x")
    (tmp_path / "docs" / "memo.txt").write_text("이번 보고서는 ...")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "보고서.js").write_text("x")
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache" / "보고서.tmp").write_text("x")
    asked = []

    def fake_spotlight(q, root, seconds):
        asked.append((q, root, seconds))
        return [str(tmp_path / "docs" / "memo.txt"), str(tmp_path / "docs" / "2024 보고서.pdf"),
                str(tmp_path / "node_modules" / "보고서.js"), str(tmp_path / ".cache" / "보고서.tmp"), "/elsewhere/보고서"], False

    local.spotlight_fn = fake_spotlight
    r = client.get("/api/files/server/search", params={"q": " 보고서 "}, headers=owner).json()
    assert [(e["name"], e["match"]) for e in r["entries"]] == [("2024 보고서.pdf", "name"), ("memo.txt", "content")]
    assert (r["truncated"], r["timed_out"]) == (False, False)
    assert asked[0][0] == "보고서" and asked[0][1] == tmp_path and 0 < asked[0][2] <= 10
    assert r["entries"][0]["path"] == str(tmp_path / "docs" / "2024 보고서.pdf") and r["entries"][0]["kind"] == "file"

    # 50개를 넘으면 50개 + truncated
    many = tmp_path / "many"
    many.mkdir()
    for i in range(60):
        (many / f"보고서{i}.txt").write_text("x")
    local.spotlight_fn = lambda q, root, s: ([str(p) for p in sorted(many.iterdir())], False)
    r = client.get("/api/files/server/search", params={"q": "보고서"}, headers=owner).json()
    assert len(r["entries"]) == 50 and r["truncated"]

    r = client.get("/api/files/server/search", params={"q": "보"}, headers=owner)
    assert (r.status_code, r.json()["error"]) == (400, "bad_args")
    assert logs(client)[0]["op"] == "search" and logs(client)[1]["count"] == 50 and logs(client)[1]["q"] == "보고서"


def test_local_search_without_spotlight_walks_names(client, tmp_path):
    owner = login(client, OWNER)
    local = client.app.state.files_local
    local.volumes = tmp_path / "no-volumes"
    local.spotlight_fn = lambda q, root, s: None
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "Report-final.docx").write_text("x")
    (tmp_path / "a" / "reports").mkdir()
    (tmp_path / "Library").mkdir()
    (tmp_path / "Library" / "report.plist").write_text("x")
    (tmp_path / "a" / "content-only.txt").write_text("report")
    (tmp_path / "srv" / "report-db").mkdir()  # 보호 폴더(~/srv/moonlet — 운영 데이터·비밀 값)는 찾지 않는다(UX-435)
    r = client.get("/api/files/server/search", params={"q": "REPORT"}, headers=owner).json()
    assert sorted((e["name"], e["kind"], e["match"]) for e in r["entries"]) == [
        ("Report-final.docx", "file", "name"), ("reports", "dir", "name")]


def test_local_search_skips_protected_server_folder(client, tmp_path):
    """~/srv/moonlet(운영 DB·server.env)은 Spotlight가 내도 결과에 없다 — 파일 첫 화면 찾기와 노바 find 모두(UX-435)."""
    owner = login(client, OWNER)
    local = client.app.state.files_local
    local.volumes = tmp_path / "no-volumes"
    (tmp_path / "srv" / "data").mkdir()
    (tmp_path / "srv" / "data" / "보험.db").write_text("x")
    (tmp_path / "보험.pdf").write_text("x")
    local.spotlight_fn = lambda q, root, s: ([str(tmp_path / "srv"), str(tmp_path / "srv" / "data" / "보험.db"),
                                              str(tmp_path / "보험.pdf")], False)
    r = client.get("/api/files/server/search", params={"q": "보험"}, headers=owner).json()
    assert [e["name"] for e in r["entries"]] == ["보험.pdf"]


def test_remote_search(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)  # fs_search를 모르는 옛 앱
        r = api(client, "GET", f"/api/files/{DEVICE}/search", owner, params={"q": "보고서"}).result(5)
        assert (r.status_code, r.json()["error"]) == (409, "needs_update")
        fs_state(conn, ops=["shot", "info", *FS_OPS, "fs_search"])
        pending = api(client, "GET", f"/api/files/{DEVICE}/search", owner, params={"q": "보고서"})
        frame = answer(conn, {"entries": [{"name": "보고서.hwp", "path": "C:\\Users\\s\\보고서.hwp", "kind": "file", "size": 3}],
                              "truncated": False, "timed_out": True})
        assert (frame["op"], frame["args"]) == ("fs_search", {"q": "보고서", "max": 50, "timeout_ms": 10000})
        r = pending.result(5).json()
        assert r["entries"][0]["match"] == "name" and r["timed_out"] and not r["truncated"]
    finally:
        ws.__exit__(None, None, None)
    r = api(client, "GET", f"/api/files/{DEVICE}/search", owner, params={"q": "보고서"}).result(5)
    assert r.json()["error"] == "offline"


def test_mac_files_only_device_is_not_picked_for_screen_control(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner, device_id="desktop-mac01")
    try:
        fs_state(conn, ops=FS_OPS, os_name="macos")  # macOS 앱: 파일 명령만
        target = client.get("/api/files/targets", headers=owner).json()[1]
        assert (target["ready"], target["os"]) == (True, "macos")
        [device] = call(client, "GET", "/rc/devices").result(5).json()
        assert (device["controllable"], device["reason"]) == (False, "files_only")
        assert call(client, "POST", "/rc/devices/-/do", {"op": "shot"}).result(5).json()["error"] == "no_device"
        screen = client.post("/api/ui/screen", json={"route": "admin.remote", "params": {}}, headers=owner).json()
        assert "파일만 허용" in str(screen)
    finally:
        ws.__exit__(None, None, None)


def test_ai_local_port_refuses_fs_ops(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
        r = call(client, "POST", f"/rc/devices/{DEVICE}/do", {"op": "fs_list", "args": {"path": "C:\\"}}).result(5)
        assert (r.status_code, r.json()["error"]) == (400, "bad_op")
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}  # 기기에는 아무것도 가지 않았다
    finally:
        ws.__exit__(None, None, None)


def test_menu_only_for_apps_with_files_screen(client):
    owner = login(client, OWNER)
    keys = lambda v: [m["key"] for m in client.get("/api/me", headers={**owner, "X-Moonlet-UI": str(v)}).json()["menus"]]
    assert "files" not in keys(31)
    new = keys(32)
    assert new.index("files") == new.index("admin.remote") - 1  # '기기·연결' 묶음 맨 앞
    menu = {m["key"]: m for m in client.get("/api/me", headers={**owner, "X-Moonlet-UI": "32"}).json()["menus"]}["files"]
    assert (menu["title"], menu["group"], menu["icon"], menu["pin"]) == ("파일", "device", "folder", None)


def test_library_menu_for_owner_apps_with_library_screen(client):
    """'서재'(UX-304 안 B): 집주인만, 그 화면을 아는 앱(렌더러 37)에만, 묶음 '미디어'의 브리핑 다음. 막대 고정 없음."""
    owner = login(client, OWNER)
    keys = lambda v: [m["key"] for m in client.get("/api/me", headers={**owner, "X-Moonlet-UI": str(v)}).json()["menus"]]
    assert "library" not in keys(36)
    new = keys(37)
    assert new.index("library") == new.index("news") + 1
    menu = {m["key"]: m for m in client.get("/api/me", headers={**owner, "X-Moonlet-UI": "37"}).json()["menus"]}["library"]
    assert (menu["title"], menu["group"], menu["icon"], menu["pin"]) == ("서재", "media", "menu_book", None)
    assert menu["icon_path"].startswith("M21,5")
    # 역할 권한이 아니다 — 가족 역할에 켤 수 없다(가족에게 열려면 따로 결정)
    assert "library" not in {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    assert client.patch("/api/admin/roles/crew", json={"permissions": ["home", "library"]}, headers=owner).status_code == 400
