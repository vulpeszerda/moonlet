"""파일 휴지통 목록·되살리기·되돌리기(LEADER-1361 9번, UX-434, UP-416 = C).

맥미니(tmp_path 디스크 + 가짜 휴지통)·가짜 데스크톱 기기(웹소켓) ↔ /api/files/…/trash · /api/files/undo ↔ file_trash · files_log.
"""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from moonlet_server import files_nova
from moonlet_server.files_local import moved_to
from moonlet_server.models import FileTrash

from test_api import OWNER, login
from test_files import FS_OPS, api, client, fs_state, logs  # noqa: F401
from test_rc import DEVICE, answer, connect


def _trash_into(client, tmp_path):
    """가짜 휴지통이 휴지통 안 경로를 돌려주게(실제 `/usr/bin/trash -v`처럼). 같은 이름이면 뒤에 번호."""
    bin_ = tmp_path / "Trash"

    def fake(p: Path):
        dest, n = bin_ / p.name, 2
        while dest.exists():
            dest = bin_ / f"{p.name} {n}"
            n += 1
        os.rename(p, dest)
        return str(dest)

    client.app.state.files_local.trash_fn = fake
    return bin_


def _owner_id(app):
    from sqlalchemy import select

    from moonlet_server.models import User
    with app.state.db.open() as s:
        return s.scalar(select(User.id).where(User.email == OWNER))


def test_moved_to_reads_trash_v_output():
    assert moved_to('# Moved "/Users/s/a.txt" to "/Users/s/.Trash/a.txt"\n') == "/Users/s/.Trash/a.txt"
    assert moved_to('# Moved "/a/say "hi".txt" to "/Users/s/.Trash/say "hi" 12.31.02.txt"') == '/Users/s/.Trash/say "hi" 12.31.02.txt'
    assert moved_to("") is None and moved_to("trash: error") is None


def test_trash_list_restore_and_undo(client, tmp_path):
    owner = login(client, OWNER)
    _trash_into(client, tmp_path)
    docs = tmp_path / "문서" / "가족"
    docs.mkdir(parents=True)
    (docs / "a.txt").write_text("a")
    (docs / "b.txt").write_text("b")
    r = client.post("/api/files/server/trash", json={"paths": [str(docs / "a.txt"), str(docs / "b.txt")]}, headers=owner).json()
    assert r["done"] == [str(docs / "a.txt"), str(docs / "b.txt")] and isinstance(r["log_id"], int)
    assert r["items"][0] == {"path": str(docs / "a.txt"), "trash_path": str(tmp_path / "Trash" / "a.txt")}

    # 기기 카드 줄 개수 · 휴지통 목록(최근 것부터)
    assert client.get("/api/files/trash", headers=owner).json() == {"counts": {"server": 2}}
    items = client.get("/api/files/server/trash", headers=owner).json()["items"]
    assert [(i["name"], i["by"], i["restorable"]) for i in items] == [("b.txt", "owner", True), ("a.txt", "owner", True)]

    # [되돌리기] — 한 번에 둘 다 원래 자리로, 다시 눌러도 두 번 하지 않는다
    u = client.post("/api/files/undo", json={"log_id": r["log_id"]}, headers=owner).json()
    assert (u["done"], u["failed"], u["already"]) == (2, [], False)
    assert (docs / "a.txt").read_text() == "a" and (docs / "b.txt").read_text() == "b"
    assert client.get("/api/files/server/trash", headers=owner).json()["items"] == []
    assert client.post("/api/files/undo", json={"log_id": r["log_id"]}, headers=owner).json()["already"] is True
    undo_row = [x for x in logs(client) if x["op"] == "undo"][0]
    assert (undo_row["of"], undo_row["count"]) == (r["log_id"], 2)
    assert [x["op"] for x in logs(client)].count("restore") == 2

    # 휴지통 목록에서 되살리기: 같은 이름이 있으면 "이름 (2)", 원래 폴더가 없어졌으면 만든다
    client.post("/api/files/server/trash", json={"paths": [str(docs / "a.txt")]}, headers=owner)
    (docs / "a.txt").write_text("new a")
    (row,) = client.get("/api/files/server/trash", headers=owner).json()["items"]
    got = client.post(f"/api/files/server/trash/{row['id']}/restore", headers=owner).json()
    assert got["path"] == str(docs / "a (2).txt") and (docs / "a (2).txt").read_text() == "a" and (docs / "a.txt").read_text() == "new a"
    client.post("/api/files/server/trash", json={"paths": [str(docs / "b.txt")]}, headers=owner)
    for f in list(docs.iterdir()):
        f.unlink()
    docs.rmdir()
    (row,) = client.get("/api/files/server/trash", headers=owner).json()["items"]
    assert client.post(f"/api/files/server/trash/{row['id']}/restore", headers=owner).json()["path"] == str(docs / "b.txt")
    assert (docs / "b.txt").read_text() == "b"
    # 없는 줄 · 다른 기기 줄
    assert client.post(f"/api/files/server/trash/{row['id']}/restore", headers=owner).json()["error"] == "not_found"


def test_trash_list_hides_after_30_days_and_needs_owner(client, tmp_path):
    owner = login(client, OWNER)
    with client.app.state.db.open() as s:
        s.add(FileTrash(target="server", orig_path="/old.txt", trash_path="/T/old.txt", by="owner",
                        trashed_at=datetime.now(UTC) - timedelta(days=31)))
        s.add(FileTrash(target="server", orig_path="/new.txt", trash_path="/T/new.txt", by="nova",
                        trashed_at=datetime.now(UTC) - timedelta(days=29)))
        s.commit()
    assert [i["name"] for i in client.get("/api/files/server/trash", headers=owner).json()["items"]] == ["new.txt"]
    assert client.get("/api/files/trash", headers=owner).json() == {"counts": {"server": 1}}
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    assert client.get("/api/files/server/trash", headers=kid).json()["error"] == "not_owner"
    assert client.post("/api/files/undo", json={"log_id": 1}, headers=kid).json()["error"] == "not_owner"


def test_undo_rename_and_empty_mkdir(client, tmp_path):
    owner = login(client, OWNER)
    _trash_into(client, tmp_path)
    (tmp_path / "x.txt").write_text("x")
    r = client.post("/api/files/server/rename", json={"path": str(tmp_path / "x.txt"), "name": "y.txt"}, headers=owner).json()
    assert r["name"] == "y.txt" and isinstance(r["log_id"], int)
    assert client.post("/api/files/undo", json={"log_id": r["log_id"]}, headers=owner).json()["done"] == 1
    assert (tmp_path / "x.txt").exists() and not (tmp_path / "y.txt").exists()
    # 새 폴더: 비어 있으면 휴지통으로, 무언가 들었으면 그대로
    m = client.post("/api/files/server/mkdir", json={"path": str(tmp_path / "빈 폴더")}, headers=owner).json()
    assert client.post("/api/files/undo", json={"log_id": m["log_id"]}, headers=owner).json()["done"] == 1
    assert not (tmp_path / "빈 폴더").exists() and (tmp_path / "Trash" / "빈 폴더").is_dir()
    m = client.post("/api/files/server/mkdir", json={"path": str(tmp_path / "찬 폴더")}, headers=owner).json()
    (tmp_path / "찬 폴더" / "a").write_text("a")
    u = client.post("/api/files/undo", json={"log_id": m["log_id"]}, headers=owner).json()
    assert u["done"] == 0 and u["failed"][0]["code"] == "not_empty" and (tmp_path / "찬 폴더" / "a").exists()
    assert client.post("/api/files/undo", json={"log_id": 999999}, headers=owner).json()["error"] == "not_found"


def test_nova_batch_undo_all_at_once(client, tmp_path):
    """노바가 한 번 확인(owner_said)에 한 여러 건(새 폴더·옮기기·이름 바꾸기·휴지통)을 [되돌리기] 한 번에 되돌린다."""
    owner = login(client, OWNER)
    _trash_into(client, tmp_path)
    uid = _owner_id(client.app)
    dl = tmp_path / "Downloads"
    dl.mkdir()
    for n in ("보고서.pdf", "IMG_1.jpg", "setup.exe", "메모.txt"):
        (dl / n).write_text(n)
    said = "응 그렇게 해"

    def run(op, **args):
        return client.portal.start_task_soon(files_nova.run, client.app, uid, op,
                                             {"target": "server", "owner_said": said, **args}, 7).result(5)

    company = tmp_path / "문서" / "회사"
    company.parent.mkdir()
    assert run("mkdir", path=str(company))["ok"]
    assert run("move", paths=[str(dl / "보고서.pdf"), str(dl / "메모.txt")], to_dir=str(company))["done"]
    assert run("rename", path=str(dl / "IMG_1.jpg"), name="가족여행 01.jpg")["ok"]
    assert run("trash", paths=[str(dl / "setup.exe")])["ok"]
    # 다른 확인 말로 한 것은 다른 묶음
    (dl / "other.txt").write_text("o")
    other = client.portal.start_task_soon(files_nova.run, client.app, uid, "rename",
                                          {"target": "server", "owner_said": "이것도", "path": str(dl / "other.txt"), "name": "o2.txt"}, 7).result(5)
    assert other["ok"]

    rows = [r for r in logs(client) if r.get("by") == "nova"]
    assert len({r["batch"] for r in rows}) == 2
    items = client.get("/api/files/server/trash", headers=owner).json()["items"]
    assert [(i["name"], i["by"]) for i in items] == [("setup.exe", "nova")]

    last = client.get("/api/files/undo/nova", headers=owner).json()["last"]
    assert (last["count"], last["undone"]) == (1, False)  # 마지막 묶음 = "이것도"(한 건)
    first_batch = next(r for r in rows if r["op"] == "mkdir")
    log_id = _log_id_of(client, first_batch)
    u = client.post("/api/files/undo", json={"log_id": log_id}, headers=owner).json()
    assert (u["done"], u["failed"]) == (5, [])  # 휴지통 1 + 이름 1 + 옮기기 2 + 새 폴더 1
    assert sorted(p.name for p in dl.iterdir()) == ["IMG_1.jpg", "o2.txt", "setup.exe", "메모.txt", "보고서.pdf"]
    assert not company.exists()  # 비게 된 새 폴더는 휴지통으로
    assert client.get("/api/files/server/trash", headers=owner).json()["items"] == []


def test_nova_phone_writes_are_not_offered_for_undo(client):
    """이 휴대폰(target local) 노바 쓰기는 그 휴대폰 앱이 한 일 — 서버가 되돌릴 수 없어 스낵바·undo에 넣지 않는다(#1088과 맞물림)."""
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    client.app.state.files.record({"op": "move", "target": "local", "host": "이 기기", "path": "/storage/Download/a.pdf",
                                   "to_dir": "/storage/Documents", "by": "nova", "ok": True, "error": None, "ms": 1}, user_id=uid)
    assert client.get("/api/files/undo/nova", headers=owner).json()["last"] is None
    row = next(r for r in logs(client) if r.get("target") == "local")
    u = client.post("/api/files/undo", json={"log_id": _log_id_of(client, row)}, headers=owner).json()
    assert (u["done"], u["already"]) == (0, True)


def _log_id_of(client, data):
    from sqlalchemy import select

    from moonlet_server.files import LOG_COLLECTION
    from moonlet_server.models import Record
    with client.app.state.db.open() as s:
        for r in s.scalars(select(Record).where(Record.collection == LOG_COLLECTION)):
            if r.data == data:
                return r.id
    raise AssertionError("기록 없음")


def test_remote_trash_keeps_trash_path_and_restore_uses_fs_restore(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn, ops=["shot", "info", *FS_OPS, "fs_restore"])
        pending = api(client, "POST", f"/api/files/{DEVICE}/trash", owner, json={"paths": ["C:\\Users\\s\\a.txt"]})
        answer(conn, {"done": ["C:\\Users\\s\\a.txt"], "failed": [],
                      "items": [{"path": "C:\\Users\\s\\a.txt", "trash_path": "C:\\$Recycle.Bin\\S-1\\$RAB12.txt"}]})
        r = pending.result(5).json()
        (row,) = client.get(f"/api/files/{DEVICE}/trash", headers=owner).json()["items"]
        assert (row["name"], row["restorable"]) == ("a.txt", True)
        pending = api(client, "POST", f"/api/files/undo", owner, json={"log_id": r["log_id"]})
        frame = answer(conn, {"name": "a.txt", "path": "C:\\Users\\s\\a.txt", "kind": "file"})
        assert (frame["op"], frame["args"]) == ("fs_restore", {"trash_path": "C:\\$Recycle.Bin\\S-1\\$RAB12.txt", "path": "C:\\Users\\s\\a.txt"})
        assert pending.result(5).json()["done"] == 1

        # 옛 앱: fs_trash가 items를 안 보낸다 → 목록에는 보이지만 되살리기는 "업데이트해야 해요"
        fs_state(conn, ops=["shot", "info", *FS_OPS])
        pending = api(client, "POST", f"/api/files/{DEVICE}/trash", owner, json={"paths": ["C:\\Users\\s\\b.txt"]})
        answer(conn, {"done": ["C:\\Users\\s\\b.txt"], "failed": []})
        pending.result(5)
        (row,) = client.get(f"/api/files/{DEVICE}/trash", headers=owner).json()["items"]
        assert row["restorable"] is False
        got = client.post(f"/api/files/{DEVICE}/trash/{row['id']}/restore", headers=owner).json()
        assert got == {"error": "needs_update", "detail": "그 PC의 Moonlet을 업데이트해야 해요"}
    finally:
        ws.__exit__(None, None, None)


def test_remote_old_app_restore_needs_update(client):
    """trash_path는 있는데(새 앱으로 지움) 지금 붙은 앱이 fs_restore를 모르면 같은 안내."""
    owner = login(client, OWNER)
    with client.app.state.db.open() as s:
        s.add(FileTrash(target=DEVICE, orig_path="C:\\a.txt", trash_path="C:\\$Recycle.Bin\\$R1.txt", by="owner"))
        s.commit()
    ws, conn = connect(client, owner)
    try:
        fs_state(conn, ops=["shot", "info", *FS_OPS])
        (row,) = client.get(f"/api/files/{DEVICE}/trash", headers=owner).json()["items"]
        got = api(client, "POST", f"/api/files/{DEVICE}/trash/{row['id']}/restore", owner).result(5).json()
        assert got == {"error": "needs_update", "detail": "그 PC의 Moonlet을 업데이트해야 해요"}
    finally:
        ws.__exit__(None, None, None)
