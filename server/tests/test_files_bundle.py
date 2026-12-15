"""파일 노바 서류 묶음(집주인 지시 LEADER-1362 4번, 명세 UX-435, 결정 LEADER-1373): 계획 확인 뒤 맥미니에 폴더·PDF로 복사.

엔진(files_mcp → filesdesk: 확인 말) → 서버 로컬 창구 `/files/bundle`(rc_local) → files_nova → files_bundle.
"""

import asyncio
import io
import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader, PdfWriter

from moonlet_server import files_bundle, files_nova, nova_packs
from moonlet_server.ccengine import files_mcp, filesdesk
from moonlet_server.rc_local import _owner_id
from test_api import OWNER, login
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_files import FS_OPS, client, fs_state, logs  # noqa: F401  (fixture 재사용 — 가짜 휴지통·보호 폴더, home = tmp_path)
from test_files_nova import AUTH, _local
from test_rc import DEVICE, answer, connect

DAY = date(2026, 12, 15)


def _pdf(path: Path, pages: int, size=(595, 842)) -> Path:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(*size)
    with open(path, "wb") as f:
        w.write(f)
    return path


def _fake_image_pdf(src: Path, out: Path) -> None:
    """sips 대신: 그림 한 장 → 큰 한 쪽(2000×1500pt) — A4 안으로 줄여 넣는지 본다."""
    if src.read_bytes().startswith(b"broken"):
        raise files_bundle.FilesError("not_image")
    _pdf(out, 1, (2000, 1500))


@pytest.fixture
def box(client, tmp_path, monkeypatch):  # noqa: F811
    login(client, OWNER)
    monkeypatch.setattr(files_bundle, "today", lambda: DAY)
    monkeypatch.setattr(files_bundle, "image_pdf", _fake_image_pdf)
    docs, dl = tmp_path / "Documents" / "병원", tmp_path / "Downloads"
    docs.mkdir(parents=True)
    dl.mkdir()
    files = {
        "med": _pdf(docs / "의료비영수증_2025.pdf", 2),
        "gift": dl / "기부금영수증.jpg",
        "lease": tmp_path / "Documents" / "월세계약서.hwp",
        "card": _pdf(dl / "카드사용내역.pdf", 3),
    }
    files["gift"].write_bytes(b"\xff\xd8jpeg")
    files["lease"].write_bytes(b"hwp")
    local = _local(client)

    def run(op="bundle", **args):
        return local.post(f"/files/{op}", json={"target": "files", "args": args}, headers=AUTH).json()["data"]

    return SimpleNamespace(tmp=tmp_path, files=files, run=run, root=tmp_path / "Documents" / "Moonlet 묶음")


def _items(*paths):
    return [{"target": "server", "path": str(p)} for p in paths]


def test_bundle_copies_into_folder_and_one_pdf_originals_stay(box, client):  # noqa: F811
    f = box.files
    before = {k: p.read_bytes() for k, p in f.items()}
    got = box.run(name="2025 연말정산", items=_items(f["med"], f["gift"], f["lease"], f["card"]), **{"as": "both"})
    folder = box.root / "2025 연말정산 2026-12-15"
    assert got["ok"] and got["place"] == "맥미니 · 문서/Moonlet 묶음/2025 연말정산 2026-12-15/" and got["folder"] == str(folder)
    # 폴더: 복사본 넷 + PDF 하나. 원본은 그대로(옮기거나 지우지 않음)
    assert sorted(p.name for p in folder.iterdir()) == sorted(["의료비영수증_2025.pdf", "기부금영수증.jpg", "월세계약서.hwp",
                                                               "카드사용내역.pdf", "2025 연말정산.pdf"])
    assert {k: p.read_bytes() for k, p in f.items()} == before
    # PDF 쪽 수 = PDF 쪽 합(2 + 3) + 그림 수(1). 순서는 items 순서, 그림 쪽은 A4 안으로
    assert got["files"] == 4 and got["pdf"] == {"name": "2025 연말정산.pdf", "pages": 6}
    pages = PdfReader(str(folder / "2025 연말정산.pdf")).pages
    assert len(pages) == 6
    w, h = float(pages[2].mediabox.width), float(pages[2].mediabox.height)
    assert w <= 595.5 and h <= 842.5 and abs(w / h - 2000 / 1500) < 0.01
    # hwp는 PDF에 못 넣고 폴더에만
    assert got["pdf_skipped"] == [{"name": "월세계약서.hwp", "reason": "PDF에는 못 넣어요(폴더에만)"}] and got["failed"] == []
    # files_log: 묶음 하나에 한 줄(by nova)
    (row,) = [r for r in logs(client) if r["op"] == "bundle"]
    assert (row["path"], row["count"], row["pdf_pages"], row["by"], row["ok"]) == (str(folder), 4, 6, "nova", True)
    assert row["actor"] == f"user:{_owner_id(client.app)}"


def test_bundle_same_name_gets_number_and_as_folder_or_pdf(box):
    f = box.files
    items = _items(f["med"], f["gift"], f["lease"])
    assert box.run(name="연말정산", items=items, **{"as": "folder"})["ok"]
    got = box.run(name="연말정산", items=items, **{"as": "folder"})
    # 같은 이름 폴더가 있으면 ' (2)' — 덮지 않음
    assert got["place"].endswith("연말정산 2026-12-15 (2)/") and "pdf" not in got and got["files"] == 3
    assert not any(p.suffix == ".pdf" and p.name.startswith("연말정산") for p in (box.root / "연말정산 2026-12-15 (2)").iterdir())
    # PDF로만: PDF에 들어간 복사본은 폴더에서 빠지고, PDF에 못 넣은 hwp만 남는다
    got = box.run(name="연말정산", items=items, **{"as": "pdf"})
    folder = Path(got["folder"])
    assert folder.name == "연말정산 2026-12-15 (3)"
    assert sorted(p.name for p in folder.iterdir()) == ["연말정산.pdf", "월세계약서.hwp"] and got["files"] == 1
    assert got["pdf"]["pages"] == 3
    # 같은 이름 파일 둘(다른 폴더)도 덮지 않는다
    other = box.tmp / "Downloads" / "의료비영수증_2025.pdf"
    _pdf(other, 1)
    got = box.run(name="같은 이름", items=_items(f["med"], other), **{"as": "folder"})
    assert sorted(p.name for p in Path(got["folder"]).iterdir()) == ["의료비영수증_2025 (2).pdf", "의료비영수증_2025.pdf"]


def test_bundle_limits_refuse_before_making_anything(box, monkeypatch):
    f = box.files
    # 101개 → 거절, 아무것도 안 만든다
    got = box.run(name="많음", items=_items(*[f["med"]] * 101), **{"as": "both"})
    assert got["ok"] is False and "100" in got["error"]
    # 합계 1GB 넘음 → 거절(한도를 줄여 본다)
    monkeypatch.setattr(files_bundle, "BYTES_MAX", 10)
    got = box.run(name="큼", items=_items(f["med"], f["card"]), **{"as": "both"})
    assert got["ok"] is False and "1GB" in got["error"]
    assert not box.root.exists()
    # 이름·as 꼴
    for bad in ({"name": "", "as": "both"}, {"name": "a/b", "as": "both"}, {"name": "a", "as": "zip"}):
        assert box.run(items=_items(f["med"]), **bad)["ok"] is False, bad
    assert not box.root.exists()


def test_bundle_skips_local_hidden_protected_and_broken(box):
    f = box.files
    secret = box.tmp / "srv" / "moonlet" / "server.env"
    secret.parent.mkdir(parents=True)
    secret.write_text("x")
    dot = box.tmp / "Documents" / ".env"
    dot.write_text("x")
    broken = box.tmp / "Downloads" / "깨진.png"
    broken.write_bytes(b"broken")
    items = [*_items(f["med"], secret, dot, broken, box.tmp / "없음.pdf"),
             {"target": "local", "path": "/storage/emulated/0/Download/교육비.pdf"}]
    got = box.run(name="연말정산", items=items, **{"as": "both"})
    assert got["ok"] and got["files"] == 2 and got["pdf"]["pages"] == 2
    errors = {x["path"]: (x["device"], x["error"]) for x in got["failed"]}
    assert errors[str(secret)][1] == errors[str(dot)][1] == "숨김·보호 폴더(설정·비밀)라 묶지 않아요"
    assert errors[str(box.tmp / "없음.pdf")] == ("맥미니", "파일이 없어요")
    # 이 휴대폰 파일인데 그 대화를 연 앱이 없으면(세션 없음) 그 줄만 "아직 못 가져와요"
    assert errors["/storage/emulated/0/Download/교육비.pdf"] == (
        "이 휴대폰", f"{files_bundle.LOCAL_SKIP} — {files_bundle.LOCAL_CLOSED}")
    assert got["pdf_skipped"] == [{"name": "깨진.png", "reason": "열 수 없어 PDF에는 못 넣었어요(폴더에만)"}]
    assert not any("server.env" in p.name or p.name == ".env" for p in Path(got["folder"]).iterdir())
    # 가져올 것이 하나도 없으면 폴더를 만들지 않는다
    got = box.run(name="빈 묶음", items=_items(secret), **{"as": "both"})
    assert got["ok"] is False and not (box.root / "빈 묶음 2026-12-15").exists()


def test_bundle_brings_pc_files_by_send_path_and_says_when_pc_is_off(box, client):  # noqa: F811
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    body = os.urandom(2500)
    pc_path = "C:\\Users\\s\\Documents\\교육비납입증명서.pdf"
    items = [*_items(box.files["med"]), {"target": DEVICE, "path": pc_path}]
    go = lambda: client.portal.start_task_soon(files_nova.run, client.app, uid, "bundle", {"name": "연말정산", "items": items, "as": "folder"})
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)
        pending = go()
        frame = answer(conn, {"name": "교육비납입증명서.pdf", "path": pc_path, "kind": "file", "size": len(body), "mtime": 0})
        assert (frame["op"], frame["args"]) == ("fs_stat", {"path": pc_path})
        # 기기끼리 보내기 길: fs_send → 기기가 조각 PUT → 맥미니 묶음 폴더로
        frame = answer(conn, {"size": len(body), "name": "교육비납입증명서.pdf"})
        assert frame["op"] == "fs_send" and frame["args"]["path"] == pc_path
        dev = {**owner, "X-Moonlet-Xfer": frame["args"]["token"]}
        xid = frame["args"]["xfer"]
        client.put(f"/api/files/xfer/{xid}", params={"offset": 0}, content=body, headers=dev)
        got = pending.result(10)
    finally:
        ws.__exit__(None, None, None)
    folder = Path(got["folder"])
    assert got["ok"] and got["files"] == 2 and got["failed"] == []
    assert (folder / "교육비납입증명서.pdf").read_bytes() == body
    # 묶음 하나에 한 줄 — 보내기(copy) 줄은 따로 남지 않는다
    rows = logs(client)
    assert [r["op"] for r in rows].count("bundle") == 1 and "copy" not in [r["op"] for r in rows]
    # 꺼진 PC: 그 줄만 "꺼져 있어 못 가져와요", 나머지는 묶는다
    got = go().result(10)
    assert got["ok"] and got["files"] == 1
    assert got["failed"] == [{"device": "STELLA-PC", "path": pc_path, "error": "STELLA-PC가 꺼져 있어 못 가져와요"}]


class FakePhoneBridge:
    """files_bridge 대신: 대화 7을 연 Android 앱. 읽기는 1MB씩 — 앱이 실제로 넘기는 크기."""

    def __init__(self, files: dict[str, bytes], fail: set[str] = frozenset()):
        self.files, self.fail, self.reads = files, fail, []

    def device_for(self, session):
        return SimpleNamespace(platform="android") if session == 7 else None

    async def call(self, session, op, args):
        if session != 7:
            raise files_bundle.FilesError("not_open", "열어 둔 동안만")
        path = args["path"]
        if op == "stat":
            if path.endswith("/사진"):
                return {"name": "사진", "path": path, "kind": "dir"}
            if path not in self.files:
                raise files_bundle.FilesError("not_found", "파일이 없어요")
            return {"name": path.rsplit("/", 1)[-1], "path": path, "kind": "file", "size": len(self.files[path])}
        raise AssertionError(op)

    async def read(self, session, path, offset, length):
        assert 1 <= length <= files_bundle.LOCAL_CHUNK
        self.reads.append((path, offset, length))
        if path in self.fail and offset > 0:
            raise files_bundle.FilesError("disconnected", "휴대폰 연결이 끊겼어요")
        return self.files[path][offset:offset + length]


def test_bundle_brings_phone_files_through_open_chat(box, client, monkeypatch):  # noqa: F811
    """이 휴대폰 파일(local)은 그 대화를 연 앱이 1MB씩 읽어 넘겨 묶음 폴더에 쓴다(DV-14463, UX-435 4번). 원본은 읽기만."""
    login(client, OWNER)
    uid = _owner_id(client.app)
    big = os.urandom(files_bundle.LOCAL_CHUNK * 2 + 123)  # 세 번에 나눠 온다
    scan = _pdf(box.tmp / "scan.pdf", 2).read_bytes()
    ph = "/storage/emulated/0/Download/"
    bridge = FakePhoneBridge({ph + "교육비납입증명서.pdf": scan, ph + "영수증사진.bin": big, ph + "끊김.pdf": scan}, fail={ph + "끊김.pdf"})
    bridge.files[ph + "끊김.pdf"] = os.urandom(files_bundle.LOCAL_CHUNK + 5)
    monkeypatch.setattr(client.app.state, "files_bridge", bridge)
    items = [*_items(box.files["med"]), {"target": "local", "path": ph + "교육비납입증명서.pdf"}, {"target": "local", "path": ph + "영수증사진.bin"},
             {"target": "local", "path": ph + "끊김.pdf"}, {"target": "local", "path": ph + "사진"}, {"target": "local", "path": ph + "없음.pdf"}]
    go = lambda sid: client.portal.call(files_nova.run, client.app, uid, "bundle", {"name": "연말정산", "items": items, "as": "both"}, sid)
    got = go(7)
    folder = Path(got["folder"])
    assert got["ok"] and got["files"] == 3, got
    assert (folder / "교육비납입증명서.pdf").read_bytes() == scan and (folder / "영수증사진.bin").read_bytes() == big
    assert [r[1:] for r in bridge.reads if r[0].endswith("영수증사진.bin")] == [
        (0, files_bundle.LOCAL_CHUNK), (files_bundle.LOCAL_CHUNK, files_bundle.LOCAL_CHUNK), (files_bundle.LOCAL_CHUNK * 2, 123)]
    # PDF에는 맥미니 2쪽 + 휴대폰 PDF 2쪽(bin은 폴더에만)
    assert got["pdf"]["pages"] == 4
    errors = {x["path"]: (x["device"], x["error"]) for x in got["failed"]}
    # 읽다 끊기면 그 줄만, 쓰던 조각은 남기지 않는다
    assert errors[ph + "끊김.pdf"] == ("이 휴대폰", "이 휴대폰 파일은 아직 못 가져와요 — 휴대폰 연결이 끊겼어요")
    assert not (folder / "끊김.pdf").exists()
    assert errors[ph + "사진"][1].startswith("이 휴대폰 파일은 아직 못 가져와요 — 폴더는 묶을 수 없어요")
    assert errors[ph + "없음.pdf"] == ("이 휴대폰", "이 휴대폰 파일은 아직 못 가져와요 — 파일이 없어요")
    # 앱이 닫혀 있으면(다른 대화) 휴대폰 줄은 모두 "아직 못 가져와요", 맥미니 파일은 묶는다
    got = go(8)
    assert got["ok"] and got["files"] == 1
    assert {x["error"] for x in got["failed"]} == {f"{files_bundle.LOCAL_SKIP} — {files_bundle.LOCAL_CLOSED}"}


@pytest.mark.skipif(not Path(files_bundle.SIPS).exists(), reason="macOS sips 없음")
def test_real_sips_makes_one_a4_page_per_image(tmp_path):
    import struct
    import zlib

    def png(w, h):
        raw = b"".join(b"\x00" + bytes(v for x in range(w) for v in (x % 256, y % 256, 90)) for y in range(h))

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

    img = tmp_path / "사진.png"
    img.write_bytes(png(3000, 2000))
    doc = _pdf(tmp_path / "a.pdf", 2)
    used, skipped, pages = files_bundle.build_pdf([doc, img], tmp_path / "out.pdf")
    assert (used, skipped, pages) == ([doc, img], [], 3)
    page = PdfReader(io.BytesIO((tmp_path / "out.pdf").read_bytes())).pages[2]
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    assert w <= 595.5 and h <= 842.5 and abs(w / h - 1.5) < 0.02


# ---- 엔진: 확인 말 · 팩 ----

def test_engine_bundle_needs_owner_said_and_waits_long(cfg, monkeypatch):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None, timeout=None):
        calls.append((path, timeout))
        return {"ok": True, "data": {"ok": True}}

    monkeypatch.setattr(filesdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="files")["id"]
    args = {"name": "2025 연말정산", "items": [{"target": "server", "path": "/Users/s/Documents/a.pdf"}], "as": "both"}
    e.store.add_event(sid, None, "user", {"text": "연말정산 서류 모아 줘"})
    # 계획만 보인 단계: 확인 말이 없거나 대화에 없으면 서버에 안 간다(아무것도 생기지 않는다)
    for said in ("", "이대로 해"):
        assert asyncio.run(filesdesk.call(e, sid, 1, "bundle", {**args, "owner_said": said}))["ok"] is False
    assert calls == []
    e.store.add_event(sid, None, "user", {"text": "이대로 해"})
    assert asyncio.run(filesdesk.call(e, sid, 2, "bundle", {**args, "owner_said": "이대로 해"}))["ok"]
    assert calls == [("/files/bundle", files_mcp.BUNDLE_WAIT)]
    many = {**args, "items": args["items"] * 101, "owner_said": "이대로 해"}
    assert "100개" in asyncio.run(filesdesk.call(e, sid, 2, "bundle", many))["error"]


def test_bundle_tool_only_in_files_pack_and_prompt_has_plan_shape():
    assert "mcp__moonlet_files__bundle" in nova_packs.FILES_TOOLS and nova_packs.FILES_TOOLS == files_mcp.TOOLS
    (tool,) = [t for t in files_mcp._TOOLS if t["name"] == "bundle"]
    assert set(tool["inputSchema"]["required"]) == {"name", "items", "as", "owner_said"}
    prompt = nova_packs.pack("files").prompt
    for phrase in ("묶음 계획 — 2025 연말정산 (7개)", "폴더로, PDF로, 둘 다?", "PDF에는 못 넣어요(폴더에만)", "작업 PC가 꺼져 있어 못 가져와요",
                   "이 휴대폰 파일은 아직 못 가져와요", "계획을 보인 답에서는 bundle을 부르지 않는다", "묶었어요 — <place>",
                   # issue #1084: 계획이 moonlet-ui 카드로 나오고, 'PDF로만'이면 hwp를 계획에서 뺐다
                   "계획은 위 꼴 그대로 글 줄로 쓴다 — moonlet-ui 카드로 바꾸지 않는다",
                   "\"PDF로만\"이어도 PDF에 못 넣는 파일은 빼지 말고"):
        assert phrase in prompt, phrase
    # 서재·다른 노바에는 싣지 않는다
    for key in ("library", "cooking"):
        p = nova_packs.pack(key)
        assert "bundle" not in " ".join(p.own_tools) and "서류 묶음" not in p.prompt
