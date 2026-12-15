"""파일 미리보기 PDF·동영상(LEADER-1361 6번, UX-434 — 결정 UP-413 C): 그림(thumb)·PDF 쪽(page·pages)·앱 안 재생 링크(stream)."""

import base64
import os
from urllib.parse import parse_qs, urlsplit

import pypdfium2 as pdfium

from moonlet_server.files import check_stream, sign_link, sign_stream

from test_api import OWNER, login
from test_files import api, client, fs_state  # noqa: F401 — client는 fixture
from test_rc import DEVICE, answer, connect


def make_pdf(path, pages=3):
    doc = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(200, 300)
    doc.save(str(path))
    doc.close()


def test_local_pdf_and_video_pictures(client, tmp_path):
    owner = login(client, OWNER)
    make_pdf(tmp_path / "보고서.pdf", 3)
    (tmp_path / "여행.mp4").write_bytes(b"\0" * 100)
    (tmp_path / "a.txt").write_text("x")
    client.app.state.files_local.video_thumb_fn = lambda p, side: b"\xff\xd8VIDEO" + str(side).encode()
    get = lambda name, **q: client.get("/api/files/server/preview", params={"path": str(tmp_path / name), **q}, headers=owner)

    thumb = get("보고서.pdf", kind="thumb")  # 첫 장 — 진짜 PDFium으로 그린다
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg" and thumb.content[:2] == b"\xff\xd8"
    assert get("여행.mp4", kind="thumb").content == b"\xff\xd8VIDEO320"
    assert get("보고서.pdf", kind="pages").json() == {"pages": 3}
    page = get("보고서.pdf", kind="page", n=2)
    assert page.status_code == 200 and page.content[:2] == b"\xff\xd8" and len(page.content) > 0
    r = get("보고서.pdf", kind="page", n=4)
    assert (r.status_code, r.json()["error"]) == (404, "not_found")
    for r in (get("a.txt", kind="page", n=1), get("a.txt", kind="pages"), get("a.txt", kind="thumb")):
        assert (r.status_code, r.json()["error"]) == (409, "not_image")
    (tmp_path / "깨짐.pdf").write_bytes(b"not a pdf")
    assert get("깨짐.pdf", kind="thumb").json()["error"] == "not_image"  # 못 그리면 앱은 아이콘
    assert get("보고서.pdf", kind="page", n=0).status_code == 422


def test_stream_link_local_range_inline(client, tmp_path):
    owner = login(client, OWNER)
    body = os.urandom(5000)
    (tmp_path / "영상.mp4").write_bytes(body)
    xfer = client.post("/api/files/server/download", json={"path": str(tmp_path / "영상.mp4")}, headers=owner).json()["xfer"]
    assert xfer["stream"].startswith("/api/files/stream?")
    r = client.get(xfer["stream"], headers={"Range": "bytes=1000-1999"})  # 로그인 헤더 없이
    assert r.status_code == 206 and r.content == body[1000:2000] and r.headers["content-type"] == "video/mp4"
    assert "inline" in r.headers["content-disposition"]

    q = {k: v[0] for k, v in parse_qs(urlsplit(xfer["stream"]).query).items()}
    assert client.get("/api/files/stream", params={**q, "sig": "0" * 64}).json()["error"] == "bad_link"
    # 받기 링크의 서명은 재생 길에 못 쓴다(목적이 다르다)
    dl = {k: v[0] for k, v in parse_qs(urlsplit(xfer["url"]).query).items()}
    assert client.get("/api/files/stream", params=dl).json()["error"] == "bad_link"
    assert check_stream("s", 1, "x", int(sign_stream("s", 1, "x").split("exp=")[1].split("&")[0]),
                        sign_stream("s", 1, "x").split("sig=")[1])
    assert not check_stream("s", 1, "x", 0, sign_link("s", 1, "x").split("sig=")[1])
    client.delete(f"/api/files/xfer/{xfer['id']}", headers=owner)
    assert client.get(xfer["stream"]).json()["error"] == "not_found"  # 취소하면 재생 링크도 닫힌다


def test_stream_link_device_passes_chunks_as_they_come(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
        body = os.urandom(3000)
        pending = api(client, "POST", f"/api/files/{DEVICE}/download", owner, json={"path": "C:\\v.mp4"})
        frame = answer(conn, {"size": len(body), "name": "v.mp4"})
        xfer = pending.result(5).json()["xfer"]
        assert xfer["state"] == "receiving" and xfer["stream"].startswith("/api/files/stream?")
        dev = {**owner, "X-Moonlet-Xfer": frame["args"]["token"]}
        xid = frame["args"]["xfer"]
        client.put(f"/api/files/xfer/{xid}", params={"offset": 0}, content=body[:1000], headers=dev)
        # 온 데까지는 바로
        r = client.get(xfer["stream"], headers={"Range": "bytes=0-999"})
        assert r.status_code == 206 and r.content == body[:1000] and r.headers["content-range"] == "bytes 0-999/3000"
        # 아직 안 온 곳은 조각이 닿기를 기다렸다가 넘긴다
        waiting = api(client, "GET", xfer["stream"], {"Range": "bytes=500-2499"})
        client.put(f"/api/files/xfer/{xid}", params={"offset": 1000}, content=body[1000:2000], headers=dev)
        client.put(f"/api/files/xfer/{xid}", params={"offset": 2000}, content=body[2000:], headers=dev)
        r = waiting.result(10)
        assert r.status_code == 206 and r.content == body[500:2500]
        r = client.get(xfer["stream"], headers={"Range": "bytes=-100"})  # 끝에서 100바이트(mp4 moov)
        assert r.status_code == 206 and r.content == body[-100:]
        assert client.get(xfer["stream"], headers={"Range": "bytes=5000-"}).status_code == 416
    finally:
        ws.__exit__(None, None, None)


def test_remote_pdf_preview_and_old_app(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
        pending = api(client, "GET", f"/api/files/{DEVICE}/preview", owner, params={"path": "C:\\a.pdf", "kind": "page", "n": 2})
        frame = answer(conn, {"jpeg_b64": base64.b64encode(b"\xff\xd8P2").decode(), "pages": 5})
        assert frame["args"] == {"path": "C:\\a.pdf", "kind": "page", "n": 2, "max_side": 1600}
        assert pending.result(5).content == b"\xff\xd8P2"
        pending = api(client, "GET", f"/api/files/{DEVICE}/preview", owner, params={"path": "C:\\a.pdf", "kind": "pages"})
        answer(conn, {"pages": 5})
        assert pending.result(5).json() == {"pages": 5}
        # 쪽을 모르는 옛 앱은 글 답을 보낸다 → 업데이트 필요
        for kind in ("page", "pages"):
            pending = api(client, "GET", f"/api/files/{DEVICE}/preview", owner, params={"path": "C:\\a.pdf", "kind": kind})
            answer(conn, {"text_b64": "", "bytes": 0, "truncated": False})
            assert pending.result(5).json()["error"] == "needs_update"
    finally:
        ws.__exit__(None, None, None)
