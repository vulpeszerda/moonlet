"""파일 노바 읽기(집주인 지시 LEADER-1360, 설계 UX-433): 고른 파일과 zip 속을 읽기만 — 기기 셋(맥미니·연결된 PC·이 휴대폰).

해석(files_read)은 메모리 Source로, 기기 길은 rc_local `/files/*`(맥미니) · 가짜 데스크톱 기기 `fs_read`(웹소켓) ·
가짜 휴대폰 앱 `files_open`/`files_req`(웹소켓)로 본다. 깨진 zip(끝 잘림·머리 깨짐·CRC)은 어디가 왜 깨졌는지 말해야 한다.
"""

import asyncio
import base64
import concurrent.futures
import io
import os
import tarfile
import zipfile

from fastapi.testclient import TestClient

from moonlet_server import files_nova, files_read, rc
from moonlet_server.ccengine import files_mcp
from moonlet_server.rc_local import _owner_id, create_rc_local_app
from test_api import OWNER, login
from test_files import FS_OPS, client, fs_state, logs  # noqa: F401  (fixture 재사용)
from test_rc import DEVICE, connect

AUTH = {"Authorization": "Bearer " + "t" * 20}
LOC = b"PK\x03\x04"


def mem(data: bytes, name: str = "a.zip", budget: int = 64 * 1024 * 1024) -> files_read.Source:
    async def read(o, n):
        return data[o:o + n]
    return files_read.Source(name, "/x/" + name, len(data), 0, read, None, budget)


def run(src, op, **args):
    return asyncio.run(files_read.run(src, op, args))


def make_zip(files: dict[str, bytes], method=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


FILES = {"읽어줘.txt": "안녕하세요 노바\n".encode() * 50, "img/001.jpg": b"\xff\xd8\xff\xe0" + os.urandom(3000), "b.txt": b"world " * 300}


# ---- 해석: 종류·글 ----

def test_inspect_sees_real_kind_not_name():
    html = b"<!DOCTYPE html><html><body>login</body></html>"
    got = run(mem(html, "a.zip"), "inspect")
    assert got["kind_label"] == "HTML 웹 문서" and "이름은 .zip인데 내용은 HTML 웹 문서" in got["note"]
    assert run(mem(make_zip(FILES)), "inspect")["kind"] == "zip" and "note" not in run(mem(make_zip(FILES)), "inspect")
    for raw, label in ((b"7z\xbc\xaf\x27\x1c" + b"\0" * 30, "7z 압축"), (b"Rar!\x1a\x07\x01\x00", "rar 압축"), (b"%PDF-1.7\n", "PDF 문서")):
        assert run(mem(raw, "x.bin"), "inspect")["kind_label"] == label
    # 7z·rar는 속을 읽지 않는다 — 종류만
    assert "속을 읽을 수 없다" in run(mem(b"7z\xbc\xaf\x27\x1c" + b"\0" * 30, "a.7z"), "read")["hint"]
    assert "속을 읽을 수 없어요" in run(mem(b"Rar!\x1a\x07\x01\x00", "a.rar"), "archive_list")["error"]


def test_read_text_in_64kb_pages_and_guesses_encoding():
    text = ("가나다라마바사 " * 10000).encode()  # 약 220KB
    first = run(mem(text, "a.txt"), "read")
    assert first["encoding"] == "utf-8" and first["more"] and first["bytes"] <= files_read.TEXT_MAX
    assert first["text"].startswith("가나다라") and "\ufffd" not in first["text"]  # 글자 가운데서 끊지 않는다
    nxt = run(mem(text, "a.txt"), "read", offset=first["next_offset"])
    assert nxt["offset"] == first["next_offset"] and nxt["text"]
    korean = "한국어 Windows 메모장 글".encode("cp949")
    assert run(mem(korean, "b.txt"), "read")["encoding"] == "cp949"
    assert run(mem(korean, "b.txt"), "read")["text"] == "한국어 Windows 메모장 글"
    assert run(mem(b"", "empty.txt"), "read")["text"] == ""
    assert run(mem(text, "a.txt"), "read", offset=-1)["ok"] is False


# ---- 해석: 압축 목록·속 파일 ----

def test_zip_list_and_read_member():
    data = make_zip(FILES)
    listed = run(mem(data), "archive_list")
    assert listed["format"] == "zip" and listed["total"] == 3
    rows = {r["name"]: r for r in listed["entries"]}
    assert rows["읽어줘.txt"]["size"] == len(FILES["읽어줘.txt"]) and rows["읽어줘.txt"]["method"] == "deflate"
    got = run(mem(data), "archive_read", member="읽어줘.txt")
    assert got["text"].startswith("안녕하세요 노바") and got["member"] == "읽어줘.txt"
    assert run(mem(data), "archive_read", member="img/001.jpg")["text"] is None  # 그림은 종류만
    assert "없어요" in run(mem(data), "archive_read", member="없음.txt")["error"]
    # 1,000줄까지 + "N개 더"
    many = make_zip({f"p/{i:04d}.txt": b"x" for i in range(1005)}, zipfile.ZIP_STORED)
    got = run(mem(many), "archive_list")
    assert got["total"] == 1005 and len(got["entries"]) == 1000 and got["more"] == "5개 더"


def test_tar_gz_list_and_read():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, body in (("dir/a.txt", "첫 줄\n".encode()), ("dir/b.log", b"log line")):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tf.addfile(info, io.BytesIO(body))
    data = buf.getvalue()
    got = run(mem(data, "x.tar.gz"), "archive_list")
    assert got["format"] == "tar" and [r["name"] for r in got["entries"]] == ["dir/a.txt", "dir/b.log"]
    assert run(mem(data, "x.tar.gz"), "archive_read", member="dir/a.txt")["text"] == "첫 줄\n"


# ---- 해석: zip 진단(어디가 왜 깨졌나) ----

def test_zip_check_healthy():
    got = run(mem(make_zip(FILES)), "zip_check")
    assert got["summary"].startswith("zip 구조는 멀쩡해요 — 항목 3개, CRC 3개 확인")


def test_zip_check_truncated_end():
    data = make_zip(FILES, zipfile.ZIP_STORED)
    second = data.find(LOC, 4)
    cut = data[:second + 60]  # 두 번째 항목 가운데서 끊김(받다가 끊긴 꼴)
    got = run(mem(cut), "zip_check")
    assert "끝 목록(EOCD)이 없어요 — 파일이 끝에서 잘렸어요" in got["summary"]
    assert "앞에서 1개는 온전하고" in got["summary"] and "'img/001.jpg'에서 끊겼어요" in got["summary"]
    assert got["facts"]["whole_entries"] == 1


class _NoSeek(io.RawIOBase):
    """되감을 수 없는 출력 — zipfile이 크기를 데이터 뒤(data descriptor)에 적는 꼴로 쓴다."""
    def __init__(self):
        self.buf = bytearray()

    def writable(self):
        return True

    def write(self, b):
        self.buf += b
        return len(b)


def _streamed_zip(files: dict[str, bytes]) -> bytes:
    out = _NoSeek()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return bytes(out.buf)


def test_zip_check_truncated_in_central_directory():
    """끝 목록만 잘린 zip(#1074) — 없는 'N+1번째 항목'이 아니라 목차에서 끊겼다고 말한다."""
    two = {"a.txt": b"hello " * 50, "b.txt": b"world " * 50}
    for data in (make_zip(two, zipfile.ZIP_STORED), make_zip(two), _streamed_zip(two)):
        assert data.find(b"PK\x01\x02") > 0
        for cut in (data[:-40], data[:data.find(b"PK\x01\x02")]):  # 목차 가운데서 · 목차 통째로 없음
            got = run(mem(cut), "zip_check")
            s = got["summary"]
            assert "끝 목록(EOCD)이 없어요" in s and "항목 2개는 모두 온전하고, 맨 끝 목차(가운데 목록)에서 끊겼어요" in s, s
            assert "3번째 항목" not in s
            assert got["facts"]["whole_entries"] == 2 and got["facts"]["cut_in"] == "central_directory"


def test_zip_check_truncated_streamed_entry():
    """크기를 뒤에 적는 zip이 항목 가운데서 잘리면 여전히 그 항목 이름을 짚는다."""
    data = _streamed_zip({"a.txt": b"hello " * 50, "b.txt": os.urandom(4000)})
    second = data.find(LOC, 4)
    got = run(mem(data[:second + 200]), "zip_check")
    assert "앞에서 1개는 온전하고 'b.txt'에서 끊겼어요" in got["summary"], got["summary"]
    assert "cut_in" not in got["facts"]


def test_zip_check_broken_local_header():
    data = bytearray(make_zip(FILES))
    second = data.find(LOC, 4)
    data[second:second + 4] = b"XXXX"
    got = run(mem(bytes(data)), "zip_check")
    assert "1개 항목이 깨졌어요" in got["summary"] and "img/001.jpg" in got["summary"]
    assert "머리(local header)가 깨졌어요" in got["broken"][0]["problem"] and f"{second}바이트 자리" in got["broken"][0]["problem"]
    # 다른 항목은 그대로 읽힌다
    assert run(mem(bytes(data)), "archive_read", member="b.txt")["text"].startswith("world")


def test_zip_check_crc_and_cut_central_directory():
    data = bytearray(make_zip({"a.txt": b"hello world " * 20, "b.txt": b"x"}, zipfile.ZIP_STORED))
    at = data.find(b"hello world")
    data[at] = ord("j")
    got = run(mem(bytes(data)), "zip_check")
    assert "a.txt" in got["summary"] and "CRC가 달라요(내용이 상했어요)" in got["broken"][0]["problem"]
    assert "CRC가 달라요" in run(mem(bytes(data)), "archive_read", member="a.txt")["note"]
    # 가운데 목록 줄 서명이 깨짐
    good = bytearray(make_zip({"a.txt": b"a", "b.txt": b"b"}, zipfile.ZIP_STORED))
    cen = good.find(b"PK\x01\x02")
    second = good.find(b"PK\x01\x02", cen + 4)
    good[second:second + 4] = b"ZZZZ"
    got = run(mem(bytes(good)), "zip_check")
    assert "가운데 목록 2번째 줄" in got["summary"] + " ".join(got.get("more", []))


def test_zip_check_prefix_encryption_method_and_not_zip():
    data = make_zip(FILES)
    got = run(mem(b"MZ" + b"\0" * 98 + data, "setup.zip"), "zip_check")
    assert "앞에 100바이트가 더 붙어 있어요" in got["summary"]
    assert run(mem(b"MZ" + b"\0" * 98 + data, "setup.zip"), "archive_read", member="b.txt")["text"].startswith("world")
    # 암호 표시 + 흔하지 않은 방식(deflate64): 진단이 짚는다
    raw = bytearray(make_zip({"a.txt": b"secret" * 10}))
    cen = raw.find(b"PK\x01\x02")
    raw[cen + 8] |= 1
    got = run(mem(bytes(raw)), "zip_check")
    assert "암호가 걸린 항목이 1개예요" in got["summary"]
    raw = bytearray(make_zip({"a.txt": b"x" * 100}))
    cen = raw.find(b"PK\x01\x02")
    raw[cen + 10] = 9
    raw[8] = 9
    got = run(mem(bytes(raw)), "zip_check")
    assert "흔하지 않은 압축 방식(deflate64)" in got["summary"]
    # zip이 아님: 받기 링크가 웹 페이지를 내려준 꼴
    got = run(mem(b"<!DOCTYPE html><html>" + b" " * 100, "a.zip"), "zip_check")
    assert got["summary"].startswith("zip이 아니에요 — 내용은 HTML 웹 문서") and "웹 페이지" in got["summary"]
    assert "너무 작아요" in run(mem(b"PK", "a.zip"), "zip_check")["summary"]


def test_zip_check_stops_at_budget_and_says_so():
    data = make_zip({f"{i}.bin": os.urandom(400_000) for i in range(8)}, zipfile.ZIP_STORED)  # 약 3.2MB
    got = run(mem(data, budget=1_500_000), "zip_check")
    assert "앞까지만 CRC를 봤어요" in " ".join([got["summary"], *got.get("more", [])])


def _text_pdf(words: bytes) -> bytes:
    """글 한 줄이 든 한 쪽짜리 PDF(xref 포함)."""
    body = b"BT /F1 18 Tf 10 50 Td (" + words + b") Tj ET"
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length " + str(len(body)).encode() + b">>stream\n" + body + b"\nendstream",
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n" + str(xref).encode() + b"\n%%EOF"
    return bytes(out)


def test_pdf_text_and_scanned():
    got = run(mem(_text_pdf(b"Hello Moonlet"), "a.pdf"), "read")
    assert got["kind"] == "pdf" and "Hello Moonlet" in (got["text"] or got.get("note", "")) and got["pages"] == 1
    from pypdf import PdfWriter
    buf = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(100, 100)
    w.write(buf)
    got = run(mem(buf.getvalue(), "scan.pdf"), "read")
    assert got["text"] == "" and "글이 없는 PDF" in got["note"]


# ---- 맥미니(rc_local /files) ----

def _post(client, op, path, **args):  # noqa: F811
    local = TestClient(create_rc_local_app(client.app, "t" * 20))
    args = {"why": "pointed", **args}  # 집주인이 가리킨 파일(엔진이 맞대 본 값) — 폴더 규칙은 test_files_scope.py
    return local.post(f"/files/{op}", json={"target": f"files:file:server:{path}", "args": {"target": "server", "path": str(path), **args}},
                      headers=AUTH).json()["data"]


def test_mac_mini_reads_zip_image_and_refuses_protected(client, tmp_path):  # noqa: F811
    login(client, OWNER)
    dl = tmp_path / "Downloads"
    dl.mkdir()
    (dl / "a.zip").write_bytes(make_zip(FILES))
    listed = _post(client, "archive_list", dl / "a.zip")
    assert listed["ok"] and listed["total"] == 3
    assert _post(client, "archive_read", dl / "a.zip", member="b.txt")["text"].startswith("world")
    assert _post(client, "zip_check", dl / "a.zip")["summary"].startswith("zip 구조는 멀쩡해요")
    (dl / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 50)
    img = _post(client, "read", dl / "p.png")
    assert img["kind"] == "image" and base64.b64decode(img["image_b64"]) == b"\xff\xd8JPEG1024"  # 긴 변 1024
    assert _post(client, "read", dl)["error"].startswith("폴더예요")
    assert _post(client, "read", dl / "없음.zip")["ok"] is False
    (tmp_path / "srv" / "server.env").write_text("SECRET=1")
    got = _post(client, "read", tmp_path / "srv" / "server.env")
    assert got["ok"] is False and "노바가 읽지 않아요" in got["error"]
    # 읽기도 files_log에 한 줄씩(by nova)
    rows = [r for r in logs(client) if r.get("by") == "nova"]
    assert {"archive_list", "archive_read", "zip_check", "read"} <= {r["op"] for r in rows}
    assert any(r["op"] == "archive_read" and r["member"] == "b.txt" for r in rows)


# ---- 연결된 PC(rc fs_read) ----

def _serve(conn, pending, handle):
    """가짜 기기: 결과가 나올 때까지 오는 명령마다 handle(frame) → (ok, data|error)로 답한다.
    명령마다 0.3초를 먼저 기다리므로, 쓰는 시험은 rc 한도를 넉넉히 둔다(`_slow_rc`)."""
    while True:
        try:
            return pending.result(0.3)
        except concurrent.futures.TimeoutError:
            pass
        frame = conn.receive_json()
        ok, payload = handle(frame)
        reply = {"type": frame["type"].replace("_req", "_result") if frame["type"] != "rc" else "rc_result", "id": frame["id"], "ok": ok}
        reply.update({"data": payload} if ok else {"error": payload})
        conn.send_json(reply)


def test_connected_pc_reads_with_fs_read_and_old_app_needs_update(client, monkeypatch):  # noqa: F811
    # 시험 rc 한도(0.5초 기준)로는 fs_stat이 0.5초라, `_serve`의 0.3초 기다림과 겹치면 바쁠 때 넘는다 — 넉넉히
    monkeypatch.setitem(rc.FS_TIMEOUTS, "fs_stat", 200.0)
    monkeypatch.setitem(rc.FS_TIMEOUTS, "fs_read", 200.0)
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    data = make_zip(FILES)
    path = "C:\\Users\\s\\Downloads\\a.zip"
    seen = []

    def device(frame):
        seen.append(frame["op"])
        args = frame["args"]
        if frame["op"] == "fs_stat":
            return True, {"name": "a.zip", "path": args["path"], "kind": "file", "size": len(data), "mtime": 1}
        assert frame["op"] == "fs_read" and args["path"] == path and 1 <= args["length"] <= 1024 * 1024
        return True, {"data_b64": base64.b64encode(data[args["offset"]:args["offset"] + args["length"]]).decode()}

    ws, conn = connect(client, owner)
    try:
        fs_state(conn, ops=["shot", "info", *FS_OPS, "fs_read"])
        got = _serve(conn, client.portal.start_task_soon(files_nova.run, client.app, uid, "archive_read",
                                                          {"target": DEVICE, "path": path, "member": "읽어줘.txt"}), device)
        assert (got.get("text") or "").startswith("안녕하세요 노바") and seen[0] == "fs_stat" and "fs_read" in seen, (got, seen)
        got = _serve(conn, client.portal.start_task_soon(files_nova.run, client.app, uid, "zip_check", {"target": DEVICE, "path": path}), device)
        assert got["summary"].startswith("zip 구조는 멀쩡해요")
        # 옛 데스크톱 앱(fs_read 모름): 업데이트 안내
        fs_state(conn, ops=["shot", "info", *FS_OPS])
        got = _serve(conn, client.portal.start_task_soon(files_nova.run, client.app, uid, "read", {"target": DEVICE, "path": path}), device)
        assert got == {"ok": False, "error": "그 PC의 Moonlet을 업데이트해야 해요", "code": "needs_update"}
    finally:
        ws.__exit__(None, None, None)


# ---- 이 휴대폰(local — 대화를 연 앱이 읽어 넘긴다) ----

def test_phone_reads_download_zip_through_open_chat(client):  # noqa: F811
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    data = make_zip(FILES)
    path = "/storage/emulated/0/Download/a.zip"
    seen = []

    def phone(frame):
        seen.append(frame["op"])
        args = frame["args"]
        if frame["op"] == "stat":
            return True, {"name": "a.zip", "path": args["path"], "kind": "file", "size": len(data), "mtime": 1}
        if frame["op"] == "list":
            return True, {"path": args["path"], "entries": [{"name": "a.zip", "path": path, "kind": "file", "size": len(data)}], "total": 1}
        return True, {"data_b64": base64.b64encode(data[args["offset"]:args["offset"] + args["length"]]).decode()}

    run_local = lambda op, sid, **args: client.portal.start_task_soon(files_nova.run, client.app, uid, op, {"target": "local", **args}, sid)
    ws, conn = connect(client, owner, device_id="android-phone1", platform="android")
    try:
        # 대화가 열려 있지 않으면 기다리지 않고 바로 "열어 둔 동안만"
        got = run_local("read", 7, path=path).result(5)
        assert got["ok"] is False and "열어 둔 동안만 읽을 수 있어요" in got["error"]
        conn.send_json({"type": "files_open", "sessions": [7]})
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
        listed = _serve(conn, run_local("list_dir", 7, path="/storage/emulated/0/Download"), phone)
        assert listed["entries"][0]["name"] == "a.zip"
        got = _serve(conn, run_local("archive_list", 7, path=path), phone)
        assert got["total"] == 3
        got = _serve(conn, run_local("archive_read", 7, path=path, member="읽어줘.txt"), phone)
        assert got["text"].startswith("안녕하세요 노바")
        assert {"list", "stat", "read"} <= set(seen)
        # 다른 대화(8)는 이 휴대폰이 열지 않았다
        assert "열어 둔 동안만" in run_local("read", 8, path=path).result(5)["error"]
        # 앱이 오류로 답하면 그 글 그대로
        got = _serve(conn, run_local("read", 7, path="/nope", why="pointed"), lambda f: (False, {"code": "not_found", "message": "파일이 없어요"}))
        assert got["error"] == "파일이 없어요"
        # 바꾸기는 여전히 거절(서버가 기기에 보내지 않는다)
        assert "아직 바꿀 수 없어요" in run_local("trash", 7, paths=[path]).result(5)["error"]
        # 대화를 닫으면 다시 못 읽는다
        conn.send_json({"type": "files_open", "sessions": []})
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
        assert "열어 둔 동안만" in run_local("read", 7, path=path).result(5)["error"]
    finally:
        ws.__exit__(None, None, None)
    rows = [r for r in logs(client) if r.get("target") == "local"]
    assert rows and all(r["by"] == "nova" and r["host"] == "이 기기" for r in rows)
    # 끊긴 뒤에는 열린 대화도 잊는다
    assert client.app.state.files_bridge.device_for(7) is None


def test_files_open_from_family_account_is_ignored(client):  # noqa: F811
    # 가족 계정 기기가 "대화를 열었다"고 해도 집주인 노바가 그 기기에 읽기를 묻지 않는다
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    ws, conn = connect(client, login(client, "kid@example.com"), device_id="android-kid2", platform="android")
    try:
        conn.send_json({"type": "files_open", "sessions": [9]})
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
        assert client.app.state.files_bridge.device_for(9) is None
    finally:
        ws.__exit__(None, None, None)


# ---- 노바 도구(MCP) ----

def test_mcp_returns_image_block_for_pictures(monkeypatch):
    monkeypatch.setattr(files_mcp, "_post", lambda path, body, env: {"ok": True, "kind": "image", "mime": "image/jpeg", "image_b64": "QUJD"})
    out = files_mcp.handle({"id": 1, "method": "tools/call", "params": {"name": "read", "arguments": {"target": "server", "path": "/a.png"}}}, {})
    content = out["result"]["content"]
    assert content[0] == {"type": "image", "data": "QUJD", "mimeType": "image/jpeg"} and "image_b64" not in content[1]["text"]
    names = [t["name"] for t in files_mcp.handle({"id": 2, "method": "tools/list"}, {})["result"]["tools"]]
    assert {"inspect", "read", "archive_list", "archive_read", "zip_check"} <= set(names)
    assert not any(n in names for n in ("extract", "unzip", "delete"))  # 압축을 기기에 풀어 쓰는 도구 없음(UP-410 ㄱ)
