"""파일 노바: 찾은 파일 내용으로 답하기 + 요약·두 버전 비교(집주인 지시 LEADER-1362 1번 2단계·2번, 명세 UX-435 · 결정 UP-417 D).

- 읽을 폴더 규칙(서버 files_scope): 가리킨 파일은 늘, 스스로 고른 파일은 기본 세 폴더 + 허락 목록만, 숨김·보호 폴더는 늘 안 읽는다.
- why=pointed 근거는 엔진(filesdesk)이 '보던 화면'·집주인 메시지와 맞대 본다. 목록 바꾸기는 확인 말(owner_said)로만.
- PDF 쪽 이어 읽기 · 한 답에서 한 파일 1MB · compare(바뀐 줄만).
"""

import asyncio
import io
import zipfile
from types import SimpleNamespace

from fastapi.testclient import TestClient

from moonlet_server import files_read, files_scope
from moonlet_server.ccengine import filesdesk
from moonlet_server.rc_local import create_rc_local_app
from test_api import OWNER, login
from test_ccengine import _bare_engine, cfg  # noqa: F401  (fixture 재사용)
from test_files import client  # noqa: F401  (fixture 재사용)

AUTH = {"Authorization": "Bearer " + "t" * 20}


def mem(data: bytes, name: str) -> files_read.Source:
    async def read(o, n):
        return data[o:o + n]
    return files_read.Source(name, "/x/" + name, len(data), 0, read, None)


def pdf(pages: list[bytes]) -> bytes:
    """쪽마다 글 한 줄인 PDF(xref 포함)."""
    n = len(pages)
    objs = [b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[" + b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(n)) + b"]/Count %d>>" % n,
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    for i, words in enumerate(pages):
        body = b"BT /F1 12 Tf 10 50 Td (" + words + b") Tj ET"
        objs.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 100]/Contents %d 0 R/Resources<</Font<</F1 3 0 R>>>>>>" % (5 + 2 * i))
        objs.append(b"<</Length " + str(len(body)).encode() + b">>stream\n" + body + b"\nendstream")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n" % (len(objs) + 1) + str(xref).encode() + b"\n%%EOF"
    return bytes(out)


def docx(paragraphs: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="x"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


# ---- 폴더 규칙(경로 꼴) ----

def test_default_three_folders_by_path_shape_and_never_read():
    yes = ["/Users/stella/Documents/보험/a.pdf", "/Users/stella/Downloads/a.zip", "/Users/stella/Desktop/a.txt",
           "C:\\Users\\s\\Documents\\a.docx", "C:\\Users\\s\\OneDrive\\Desktop\\a.txt", "/home/s/Downloads/x",
           "/storage/emulated/0/Download/a.zip", "/storage/emulated/0/Documents/b.pdf"]
    no = ["/Users/stella/Pictures/a.jpg", "/Users/stella/a.txt", "D:\\보험\\a.pdf", "/Volumes/x/Documents/a.pdf",
          "/storage/emulated/0/DCIM/a.jpg", "/Users/stella/Documents"]
    assert all(files_scope.default_root(p) for p in yes), [p for p in yes if not files_scope.default_root(p)]
    assert not any(files_scope.default_root(p) for p in no), [p for p in no if files_scope.default_root(p)]
    for p in ("/Users/stella/srv/moonlet/server.env", "/Users/stella/.ssh/id_ed25519", "/Users/stella/Library/Keychains/login.keychain-db",
              "/Users/stella/Documents/.secret/a.txt"):
        assert files_scope.never_read(p), p
    assert not files_scope.never_read("/Users/stella/Documents/.hidden_file_ok.txt")  # 숨김 '폴더'만 — 파일 이름은 아님


def test_server_protected_even_when_pointed(client):  # noqa: F811
    db = client.app.state.db
    for p in ("/Users/stella/srv/moonlet/server.env", "/Users/stella/.ssh/id_ed25519"):
        got = files_scope.check(db, "server", "맥미니", p, "pointed")
        assert got and got["code"] == "protected" and "text" not in got, p


# ---- 맥미니 끝에서 끝(rc_local /files) ----

def _post(client, op, **args):  # noqa: F811
    local = TestClient(create_rc_local_app(client.app, "t" * 20))
    return local.post(f"/files/{op}", json={"target": "files", "args": args}, headers=AUTH).json()["data"]


def test_self_read_outside_defaults_needs_permission_then_allow(client, tmp_path):  # noqa: F811
    login(client, OWNER)
    pics = tmp_path / "Pictures"
    pics.mkdir()
    (pics / "메모.txt").write_text("만기일은 2026년 3월 2일")
    f = str(pics / "메모.txt")
    got = _post(client, "read", target="server", path=f, why="self")
    assert got["ok"] is False and got["need_permission"] == {"device": "맥미니", "target": "server", "folder": str(pics)}
    assert "text" not in got and "만기일" not in str(got) and "읽어 볼까요" in got["error"]
    # 근거 없는 why(빈 값·모르는 값)도 self
    assert _post(client, "read", target="server", path=f)["code"] == "need_permission"
    # 가리킨 파일은 늘 읽는다
    assert "만기일" in _post(client, "read", target="server", path=f, why="pointed")["text"]
    # 허락하면 목록에 남고 그 뒤로 스스로 읽는다(하위 폴더 포함)
    assert _post(client, "allow_folder", device="server", folder=str(pics))["ok"]
    assert "만기일" in _post(client, "read", target="server", path=f, why="self")["text"]
    scope = _post(client, "read_scope")
    mac = next(d for d in scope["devices"] if d["target"] == "server")
    assert mac["allowed"] == [str(pics)] and mac["default"] == "문서·다운로드·데스크톱"
    # 빼면 다시 묻는다
    assert _post(client, "disallow_folder", device="server", folder=str(pics))["ok"]
    assert _post(client, "read", target="server", path=f, why="self")["code"] == "need_permission"
    # 숨김·보호 폴더는 목록에 넣을 수 없다 · 가족 기기·모르는 기기는 안 된다
    assert _post(client, "allow_folder", device="server", folder=str(tmp_path / ".ssh"))["ok"] is False
    assert _post(client, "allow_folder", device="모르는기기", folder="/x")["ok"] is False
    # 링크로 보호 폴더를 가리키면 가리켜도 안 읽는다
    secret = tmp_path / ".ssh"
    secret.mkdir()
    (secret / "id").write_text("KEY")
    (pics / "link").symlink_to(secret / "id")
    got = _post(client, "read", target="server", path=str(pics / "link"), why="pointed")
    assert got["ok"] is False and got["code"] == "protected" and "KEY" not in str(got)


def test_default_folder_can_be_removed_and_inner_allow_wins(client):  # noqa: F811
    db = client.app.state.db
    doc = "/Users/stella/Documents/보험/a.pdf"
    assert files_scope.self_ok(db, "server", doc)
    assert files_scope.disallow(db, "server", "/Users/stella/Documents")["allowed"] is False
    assert not files_scope.self_ok(db, "server", doc) and files_scope.self_ok(db, "server", "/Users/stella/Downloads/a.zip")
    assert not files_scope.self_ok(db, "desktop-1", "/Users/stella/Pictures/a.jpg")
    files_scope.allow(db, "server", "/Users/stella/Documents/보험")  # 더 안쪽 줄이 이긴다
    assert files_scope.self_ok(db, "server", doc) and not files_scope.self_ok(db, "server", "/Users/stella/Documents/b.pdf")
    files_scope.allow(db, "server", "/Users/stella/Documents")  # 되돌리기
    assert files_scope.self_ok(db, "server", "/Users/stella/Documents/b.pdf")
    assert files_scope.disallow(db, "server", "/Users/stella/Music")["ok"] is False  # 목록에 없는 것


# ---- 엔진 훅: why 맞대기 · 확인 말 · 1MB ----

def _engine(cfg, monkeypatch, reply=None):  # noqa: F811
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    calls = []

    def request(url, token_file, method, path, body=None, timeout=None):
        calls.append((path, body["args"]))
        return {"ok": True, "data": reply(path, body["args"]) if reply else {"ok": True}}

    monkeypatch.setattr(filesdesk.link, "request", request)
    sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="files")["id"]
    return e, sid, calls


def test_engine_checks_pointed_against_screen_and_owner_words(cfg, monkeypatch):  # noqa: F811
    e, sid, calls = _engine(cfg, monkeypatch)
    pic = "/Users/stella/Pictures/여행/a.jpg"
    call = lambda op, args: asyncio.run(filesdesk.call(e, sid, 1, op, args))
    e.store.add_event(sid, None, "user", {"text": "작년 보험 증권 만기 언제야?"})
    call("read", {"target": "server", "path": pic, "why": "pointed"})
    assert calls[-1][1]["why"] == "self"  # 대화에 그 경로·이름이 없다 → self
    e.store.add_event(sid, None, "user", {"text": "여행 폴더 a.jpg 봐 줘"})
    call("read", {"target": "server", "path": pic, "why": "pointed"})
    assert calls[-1][1]["why"] == "pointed"
    # '보던 화면'(고른 파일 목록)에 있으면 pointed — 앱이 대신 보낸 말(origin)의 글은 집주인 말이 아니다
    other = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="files")["id"]
    e.store.add_event(other, None, "user", {"text": "노바에게 묻기", "origin": "auto",
                                            "seen": "## 보던 화면\n고른 파일: C:\\Users\\s\\계약\\v2.docx, C:\\Users\\s\\계약\\v1.docx"})
    asyncio.run(filesdesk.call(e, other, 1, "compare", {"a": {"target": "pc", "path": "C:\\Users\\s\\계약\\v1.docx", "why": "pointed"},
                                                         "b": {"target": "pc", "path": "D:\\몰래\\x.docx", "why": "pointed"}}))
    assert calls[-1][1]["a"]["why"] == "pointed" and calls[-1][1]["b"]["why"] == "self"
    # self라고 하면 그대로 self
    call("zip_check", {"target": "server", "path": pic, "why": "self"})
    assert calls[-1][1]["why"] == "self"


def test_engine_list_changes_need_owner_words(cfg, monkeypatch):  # noqa: F811
    e, sid, calls = _engine(cfg, monkeypatch)
    allow = {"device": "server", "folder": "/Users/stella/Pictures"}
    e.store.add_event(sid, None, "user", {"text": "사진 폴더에 있는 영수증 찾아 줘"})
    for said in (None, "", "응 읽어"):
        got = asyncio.run(filesdesk.call(e, sid, 1, "allow_folder", {**allow, **({"owner_said": said} if said is not None else {})}))
        assert got["ok"] is False and "owner_said" in got["error"], said
    assert calls == []
    e.store.add_event(sid, None, "user", {"text": "응 읽어"})
    assert asyncio.run(filesdesk.call(e, sid, 1, "allow_folder", {**allow, "owner_said": "응 읽어"}))["ok"]
    assert asyncio.run(filesdesk.call(e, sid, 1, "disallow_folder", {**allow, "owner_said": "이대로 해"}))["ok"] is False
    assert asyncio.run(filesdesk.call(e, sid, 1, "read_scope", {}))["ok"]  # 보기는 확인 말 없이
    assert [c[0] for c in calls] == ["/files/allow_folder", "/files/read_scope"]


def test_engine_reads_one_file_up_to_1mb_per_answer(cfg, monkeypatch):  # noqa: F811
    e, sid, calls = _engine(cfg, monkeypatch, reply=lambda path, args: {"ok": True, "text": "가" * 100_000, "next_page": 2})
    big = {"target": "server", "path": "/Users/stella/Documents/계약서.pdf", "why": "self"}
    got = [asyncio.run(filesdesk.call(e, sid, 3, "read", big)) for _ in range(5)]  # 한 번 30만 바이트
    assert [g["ok"] for g in got] == [True, True, True, True, False] and "앞 N쪽만 요약했어요" in got[-1]["error"]
    assert len(calls) == 4
    assert asyncio.run(filesdesk.call(e, sid, 3, "read", {**big, "path": "/Users/stella/Documents/다른.pdf"}))["ok"]  # 다른 파일
    assert asyncio.run(filesdesk.call(e, sid, 4, "read", big))["ok"]  # 다음 답은 다시


# ---- PDF 쪽 이어 읽기 · docx · compare ----

def test_pdf_reads_on_from_next_page(monkeypatch):
    monkeypatch.setattr(files_read, "TEXT_MAX", 40)
    src = mem(pdf([b"page one text", b"page two text", b"page three"]), "long.pdf")
    first = asyncio.run(files_read.run(src, "read", {}))
    assert "page one" in first["text"] and "page three" not in first["text"] and first["next_page"] >= 2
    rest = asyncio.run(files_read.run(src, "read", {"page": first["next_page"]}))
    assert "page three" in rest["text"] and rest["more"] is False and "next_page" not in rest
    assert asyncio.run(files_read.run(src, "read", {"page": 0}))["ok"] is False


def test_docx_read_and_compare_only_changed_lines():
    got = asyncio.run(files_read.run(mem(docx(["제1조 목적", "보증금 1000만 원"]), "c.docx"), "read", {}))
    assert got["text"] == "제1조 목적\n보증금 1000만 원"
    old = mem(docx(["제1조 목적", "제2조 기간 1년", "제3조 보증금 1000만 원", "제4조 해지", "제5조 기타"]), "v1.docx")
    new = mem(docx(["제1조 목적", "제2조 기간 1년", "제3조 보증금 1500만 원", "제4조 해지", "제5조 기타"]), "v2.docx")
    a, b = asyncio.run(files_read.text_lines(old)), asyncio.run(files_read.text_lines(new))
    out = files_read.diff(a[:2], b[:2])
    assert out["changes"] == 1
    assert out["diff"] == "@@ 전 2줄 → 후 2줄\n  제2조 기간 1년\n- 제3조 보증금 1000만 원\n+ 제3조 보증금 1500만 원\n  제4조 해지"
    assert "제1조" not in out["diff"] and "제5조" not in out["diff"]  # 앞뒤 한 줄씩만


def test_compare_pdf_pages_and_no_text_kinds(monkeypatch):
    a = asyncio.run(files_read.text_lines(mem(pdf([b"Term 1 year", b"Deposit 10", b"End"]), "v1.pdf")))
    b = asyncio.run(files_read.text_lines(mem(pdf([b"Term 1 year", b"Deposit 15", b"End"]), "v2.pdf")))
    out = files_read.diff(a[:2], b[:2])
    assert out["changes"] == 1 and out["diff"].startswith("@@ 전 1쪽 → 후 1쪽") and "- Deposit 10" in out["diff"] and "+ Deposit 15" in out["diff"]
    for data, name in ((b"\xd0\xcf\x11\xe0" + b"\0" * 600, "a.hwp"), (b"\x89PNG\r\n\x1a\n" + b"\0" * 50, "a.png")):
        try:
            asyncio.run(files_read.text_lines(mem(data, name)))
            raise AssertionError(name)
        except ValueError as e:
            assert "글을 뽑을 수 없어요" in str(e), name
    # 바뀐 곳이 많으면 앞부분만 + 남은 수
    monkeypatch.setattr(files_read, "TEXT_MAX", 60)
    many = files_read.diff(([f"줄 {i}" for i in range(0, 100, 1)], [None] * 100), ([f"줄 {i}" if i % 10 else f"바뀜 {i}" for i in range(100)], [None] * 100))
    assert many["changes"] == 10 and many["more"] >= 1 and "바뀐 곳이 많아 앞부분" in many["note"]


def test_mac_mini_compare_end_to_end(client, tmp_path):  # noqa: F811
    login(client, OWNER)
    (tmp_path / "v1.txt").write_text("가\n나\n다\n라\n")
    (tmp_path / "v2.txt").write_text("가\n나\n다다\n라\n")
    side = lambda n, why="pointed": {"target": "server", "path": str(tmp_path / n), "why": why}
    got = _post(client, "compare", a=side("v1.txt"), b=side("v2.txt"))
    assert got["ok"] and got["changes"] == 1 and "- 다\n+ 다다" in got["diff"] and got["a"].startswith("맥미니 · ")
    # 한쪽이 폴더 규칙에 걸리면 내용 없이 그쪽만 알린다
    got = _post(client, "compare", a=side("v1.txt"), b=side("v2.txt", "self"))
    assert got["ok"] is False and got["side"] == "b" and got["code"] == "need_permission" and "다다" not in str(got)
