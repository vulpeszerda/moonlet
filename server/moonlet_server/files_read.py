"""파일 노바 읽기(집주인 지시 LEADER-1360, 설계 UX-433) — 집주인이 고른 파일과 압축 파일 속을 **읽기만** 한다.

기기마다 할 일은 "바이트 범위 읽기" 하나다(Source.read). 맥미니는 서버가 직접, 연결된 PC는 rc `fs_read`,
이 휴대폰·이 PC(`local`)는 그 대화를 연 앱이 읽어 넘긴다(files_bridge.py). zip·tar·PDF 해석은 여기 한 곳에서 해서
세 기기의 답(특히 zip 진단)이 똑같다. 압축을 기기에 풀어 쓰는 길은 없다(집주인 결정 UP-410 ㄱ).

해석은 스레드에서 돈다: RangeFile이 보통 파일처럼 seek·read를 받아 이벤트 루프의 Source.read를 부른다
(조각 BLOCK 단위로 받아 두고, 받은 양이 Source.budget을 넘거나 시간이 다 되면 멈춘다 — 크기 한도 없이 필요한 자리만 읽는다).
"""

from __future__ import annotations

import asyncio
import base64
import io
import lzma
import struct
import tarfile
import time
import zipfile
import zlib
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

TEXT_MAX = 64 * 1024  # 한 번에 돌려주는 글(바이트) — 길면 offset으로 이어 읽는다
LIST_MAX = 1000  # 압축 목록 줄 수
BLOCK = 512 * 1024  # 기기에서 한 번에 받는 양(웹소켓 프레임 4MB 아래)
CACHE_BLOCKS = 64
SECONDS = 90.0  # 한 도구 호출 안에서 읽는 시간(엔진 훅 기다림 120초 아래)
CD_MAX = 64 * 1024 * 1024  # zip 가운데 목록을 읽는 한도
CHECK_MAX = 20_000  # 진단에서 머리(local header)를 맞대 보는 항목 수
IMAGE_SIDE = 1024

EOCD, CEN, LOC = b"PK\x05\x06", b"PK\x01\x02", b"PK\x03\x04"
Z64_LOC, Z64_END = b"PK\x06\x07", b"PK\x06\x06"
METHODS = {0: "저장(압축 안 함)", 1: "shrink", 6: "implode", 8: "deflate", 9: "deflate64", 12: "bzip2", 14: "LZMA", 93: "zstd",
           95: "xz", 96: "JPEG", 97: "WavPack", 98: "PPMd", 99: "AES 암호"}
READABLE = (0, 8, 12, 14)  # 이 서버가 풀 수 있는 압축 방식(zipfile과 같다)
ZIP_EXT = (".zip", ".cbz", ".jar", ".apk", ".epub", ".docx", ".xlsx", ".pptx", ".odt", ".ipa", ".aar", ".whl")
TAR_EXT = (".tar", ".tgz", ".tar.gz", ".tbz", ".tbz2", ".tar.bz2", ".txz", ".tar.xz")


class Stop(Exception):
    """읽을 양·시간을 다 썼다 — 거기까지 본 것으로 답한다."""


@dataclass
class Source:
    """읽을 파일 하나. read(offset, n)은 그 자리의 바이트(끝이면 짧게). thumb(side)는 그림 축소(못 하면 None)."""
    name: str
    path: str
    size: int
    mtime: int | None
    read: Callable[[int, int], Awaitable[bytes]]
    thumb: Callable[[int], Awaitable[bytes]] | None = None
    budget: int = 64 * 1024 * 1024  # 한 호출에서 기기로부터 받는 양(맥미니는 크게 — 디스크라 싸다)


class RangeFile(io.RawIOBase):
    """Source를 보통 파일처럼(스레드에서). 받은 조각은 CACHE_BLOCKS개까지 둔다."""

    def __init__(self, src: Source, loop: asyncio.AbstractEventLoop, seconds: float = SECONDS):
        self.src, self.loop = src, loop
        self.pos = 0
        self.fetched = 0
        self.deadline = time.monotonic() + seconds
        self.cache: OrderedDict[int, bytes] = OrderedDict()

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = max(0, offset if whence == 0 else self.pos + offset if whence == 1 else self.src.size + offset)
        return self.pos

    def _block(self, i: int) -> bytes:
        if i in self.cache:
            self.cache.move_to_end(i)
            return self.cache[i]
        if self.fetched >= self.src.budget or time.monotonic() > self.deadline:
            raise Stop()
        start = i * BLOCK
        n = min(BLOCK, self.src.size - start)
        if n <= 0:
            return b""
        data = asyncio.run_coroutine_threadsafe(self.src.read(start, n), self.loop).result(max(1.0, self.deadline - time.monotonic() + 15))
        self.fetched += len(data)
        self.cache[i] = data
        if len(self.cache) > CACHE_BLOCKS:
            self.cache.popitem(last=False)
        return data

    def pread(self, offset: int, n: int) -> bytes:
        out = bytearray()
        while n > 0 and offset < self.src.size:
            b = self._block(offset // BLOCK)
            piece = b[offset % BLOCK: offset % BLOCK + n]
            if not piece:
                break
            out += piece
            offset += len(piece)
            n -= len(piece)
        return bytes(out)

    def readinto(self, b) -> int:
        data = self.pread(self.pos, len(b))
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


async def _in_thread(src: Source, fn: Callable[[RangeFile], dict]) -> dict:
    f = RangeFile(src, asyncio.get_running_loop())
    return await asyncio.to_thread(fn, f)


# ---- 종류 알아보기(앞 64바이트 서명) ----

def sniff(head: bytes) -> tuple[str, str]:
    """(종류 키, 한국어 이름). 이름(확장자)이 아니라 내용으로 본다."""
    h = head[:64]
    low = h.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    table = (
        (h.startswith(LOC) or h.startswith(EOCD) or h.startswith(b"PK\x07\x08"), "zip", "zip 압축"),
        (h.startswith(b"7z\xbc\xaf\x27\x1c"), "7z", "7z 압축"),
        (h.startswith(b"Rar!\x1a\x07"), "rar", "rar 압축"),
        (h.startswith(b"\x1f\x8b"), "gzip", "gzip 압축(tar.gz일 수 있음)"),
        (h.startswith(b"BZh"), "bzip2", "bzip2 압축"),
        (h.startswith(b"\xfd7zXZ\x00"), "xz", "xz 압축"),
        (h.startswith(b"\x28\xb5\x2f\xfd"), "zstd", "zstd 압축"),
        (h.startswith(b"%PDF"), "pdf", "PDF 문서"),
        (h.startswith(b"\x89PNG\r\n\x1a\n"), "image", "PNG 그림"),
        (h.startswith(b"\xff\xd8\xff"), "image", "JPEG 그림"),
        (h.startswith(b"GIF8"), "image", "GIF 그림"),
        (h[:4] == b"RIFF" and h[8:12] == b"WEBP", "image", "WebP 그림"),
        (h[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypavif"), "image", "HEIC·AVIF 그림"),
        (h.startswith(b"BM") and len(h) > 14, "image", "BMP 그림"),
        (h[4:8] == b"ftyp", "media", "MP4·MOV 동영상"),
        (h.startswith(b"ID3") or h[:2] in (b"\xff\xfb", b"\xff\xf3"), "media", "MP3 소리"),
        (h.startswith(b"SQLite format 3\x00"), "binary", "SQLite 데이터베이스"),
        (h.startswith(b"MZ"), "binary", "Windows 실행 파일(exe·dll)"),
        (h.startswith(b"\x7fELF"), "binary", "리눅스 실행 파일"),
        (h[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"), "binary", "맥 실행 파일"),
        (low.startswith(b"<!doctype html") or low.startswith(b"<html"), "text", "HTML 웹 문서"),
        (low.startswith(b"<?xml"), "text", "XML 문서"),
    )
    for hit, key, label in table:
        if hit:
            return key, label
    if len(head) >= 262 and head[257:262] == b"ustar":
        return "tar", "tar 묶음"
    if not h:
        return "empty", "빈 파일"
    if _looks_text(head):
        return "text", "글"
    return "binary", "알 수 없는 바이너리"


def _looks_text(raw: bytes) -> bool:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    return raw.count(b"\x00") <= len(raw) // 100 and _decode(raw)[1] != "binary"


def _decode(raw: bytes, cut_ok: bool = True) -> tuple[str, str]:
    """(글, 인코딩). UTF-8 → BOM UTF-16 → CP949(한국어 Windows) → Shift-JIS 순으로 짐작. 끝이 글자 가운데서 잘렸으면 그 몇 바이트만 버린다."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace"), "utf-8(BOM)"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    for enc in ("utf-8", "cp949", "shift_jis"):
        for cut in range(4 if cut_ok else 1):
            try:
                return raw[:len(raw) - cut].decode(enc), enc
            except UnicodeDecodeError:
                continue
    return raw.decode("latin-1"), "binary"


def _ext_note(name: str, key: str, label: str) -> str | None:
    low = name.lower()
    expect = "zip" if low.endswith(ZIP_EXT) else "pdf" if low.endswith(".pdf") else "7z" if low.endswith(".7z") else \
        "rar" if low.endswith(".rar") else None
    if expect and key != expect:
        return f"이름은 .{low.rsplit('.', 1)[-1]}인데 내용은 {label}이에요 — 그래서 {expect} 프로그램으로 안 열릴 수 있어요"
    return None


async def inspect(src: Source) -> dict[str, Any]:
    head = await src.read(0, 512) if src.size else b""
    key, label = sniff(head)
    out = {"ok": True, "name": src.name, "path": src.path, "size": src.size, "mtime": src.mtime, "kind": key, "kind_label": label,
           "head_hex": head[:64].hex(" ")}
    if note := _ext_note(src.name, key, label):
        out["note"] = note
    return out


# ---- 글·PDF·그림 ----

async def read(src: Source, offset: int = 0, page: int = 1) -> dict[str, Any]:
    """종류를 보고 글(offset부터 64KB) · PDF 글(page쪽부터 64KB, LEADER-1362 2번 이어 읽기) · docx 글(offset부터) · 그림 축소 한 장.
    압축·바이너리는 종류만(목록은 archive_list·zip_check)."""
    info = await inspect(src)
    key = info["kind"]
    if key in ("text", "empty") or (key == "binary" and offset > 0):
        return await _text(src, offset, info)
    if key == "pdf":
        return {**info, **await _in_thread(src, lambda f: _pdf(f, page))}
    if key == "zip" and src.name.lower().endswith(".docx"):
        return {**info, **await _in_thread(src, lambda f: _docx_part(f, offset))}
    if key == "image":
        return {**info, **await _image(src)}
    hint = {"zip": "속은 archive_list로 보고, 왜 안 열리는지는 zip_check로 본다",
            "gzip": "tar.gz면 archive_list로 속을 본다", "tar": "속은 archive_list로 본다",
            "7z": "7z는 속을 읽을 수 없다 — 크기와 종류만 안다", "rar": "rar는 속을 읽을 수 없다 — 크기와 종류만 안다"}.get(key, "글이 아니라 내용을 보이지 않는다")
    return {**info, "text": None, "hint": hint}


async def _text(src: Source, offset: int, info: dict) -> dict[str, Any]:
    offset = max(0, min(int(offset), src.size))
    raw = await src.read(offset, min(TEXT_MAX, src.size - offset)) if src.size > offset else b""
    text, enc = _decode(raw)
    end = offset + len(raw)
    out = {**info, "offset": offset, "bytes": len(raw), "encoding": enc, "text": text, "more": end < src.size}
    if end < src.size:
        out["next_offset"] = end
    return out


def _pdf_reader(f: RangeFile):
    """→ (reader, None) 또는 (None, 못 읽는 까닭 note)."""
    from pypdf import PdfReader  # 서버에서만 쓰는 무거운 꾸러미 — 처음 부를 때 읽는다

    reader = PdfReader(f, strict=False)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return None, "암호가 걸린 PDF라 글을 꺼낼 수 없어요"
    return reader, None


def _pdf(f: RangeFile, start: int = 1) -> dict[str, Any]:
    """start쪽(1부터)부터 글 64KB. 다 못 담았으면 next_page(그 쪽부터 다시 부르면 이어진다)."""
    try:
        reader, note = _pdf_reader(f)
        if reader is None:
            return {"text": None, "pages": None, "note": note}
        pages = len(reader.pages)
        start = max(1, min(int(start), pages or 1))
        parts: list[str] = []
        size, last, note = 0, start - 1, None
        for i in range(start - 1, pages):
            t = (reader.pages[i].extract_text() or "").strip()
            part = f"[{i + 1}쪽]\n{t}" if t else ""
            if parts and size + len(part.encode()) > TEXT_MAX:
                break  # 이 쪽은 다음 부름에 통째로
            if part:
                parts.append(part)
                size += len(part.encode()) + 2
            last = i + 1
            if size >= TEXT_MAX:
                break
        text = "\n\n".join(parts)
        if not text and start == 1:
            return {"text": "", "pages": pages, "note": f"글이 없는 PDF예요({pages}쪽) — 스캔한 그림으로만 된 것 같아요"}
        if len(text.encode()) > TEXT_MAX:  # 한 쪽이 64KB를 넘었다 — 그 쪽은 앞부분만
            text = text.encode()[:TEXT_MAX].decode("utf-8", errors="ignore")
            note = f"{last}쪽이 길어 앞부분만 담았어요"
        out: dict[str, Any] = {"text": text, "pages": pages, "page": start, "to_page": last, "more": last < pages}
        if last < pages:
            out["next_page"] = last + 1
        if note:
            out["note"] = note
        return out
    except Stop:
        return {"text": None, "note": "PDF가 커서 정해진 양 안에 다 못 읽었어요"}
    except Exception as e:  # 깨진 PDF — 어떤 오류인지만 짧게
        return {"text": None, "note": f"PDF를 읽지 못했어요(깨졌을 수 있어요): {type(e).__name__}: {str(e)[:200]}"}


def _docx_text(f: RangeFile) -> str:
    """docx(zip 속 word/document.xml)의 글만 — 문단마다 한 줄. 표 칸은 탭으로."""
    import html
    import re as _re
    with zipfile.ZipFile(f) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    xml = _re.sub(r"</w:p>", "\n", xml)
    xml = _re.sub(r"<w:tab/>|</w:tc>", "\t", xml)
    xml = _re.sub(r"<w:br/>", "\n", xml)
    return html.unescape(_re.sub(r"<[^>]+>", "", xml)).strip()


def _docx_part(f: RangeFile, offset: int) -> dict[str, Any]:
    try:
        raw = _docx_text(f).encode()
    except Stop:
        return {"text": None, "note": "문서가 커서 정해진 양 안에 다 못 읽었어요"}
    except Exception as e:
        return {"text": None, "note": f"docx 글을 꺼내지 못했어요(깨졌을 수 있어요): {type(e).__name__}"}
    offset = max(0, min(offset, len(raw)))
    cut = raw[offset:offset + TEXT_MAX].decode("utf-8", errors="ignore")
    end = offset + len(cut.encode())
    out = {"offset": offset, "bytes": len(cut.encode()), "text": cut, "more": end < len(raw)}
    if end < len(raw):
        out["next_offset"] = end
    return out


# ---- 두 버전 비교(LEADER-1362 2번, 명세 UX-435 3절) ----

COMPARE_TEXT_MAX = 1024 * 1024  # 한 파일에서 뽑는 글(바이트) — 한 답에서 한 파일 1MB와 같다
NO_TEXT = "글을 뽑을 수 없어요"


def _lines_of(f: RangeFile, key: str, name: str) -> tuple[list[str], list[int | None], bool]:
    """비교할 줄들과 줄마다 쪽(PDF만, 아니면 None), 1MB에서 잘렸나. 글이 없으면 ValueError(까닭)."""
    if key == "pdf":
        reader, note = _pdf_reader(f)
        if reader is None:
            raise ValueError(note)
        lines: list[str] = []
        pages: list[int | None] = []
        size, cut = 0, False
        for i, page in enumerate(reader.pages):
            for ln in (page.extract_text() or "").splitlines():
                if size >= COMPARE_TEXT_MAX:
                    cut = True
                    break
                lines.append(ln.rstrip())
                pages.append(i + 1)
                size += len(ln.encode()) + 1
            if cut:
                break
        if not any(x.strip() for x in lines):
            raise ValueError(f"{NO_TEXT} — 글이 없는 PDF(스캔한 그림)예요")
        return lines, pages, cut
    if key == "zip" and name.lower().endswith(".docx"):
        raw = _docx_text(f).encode()
    elif key in ("text", "empty"):
        raw = f.pread(0, COMPARE_TEXT_MAX + 1)
    else:
        raise ValueError(f"{NO_TEXT} — 글·PDF·docx만 비교해요")
    cut = len(raw) > COMPARE_TEXT_MAX
    text = _decode(raw[:COMPARE_TEXT_MAX])[0]
    lines = [ln.rstrip() for ln in text.splitlines()]
    return lines, [None] * len(lines), cut


async def text_lines(src: Source) -> tuple[list[str], list[int | None], bool]:
    """비교용 글 뽑기 — 못 뽑으면 ValueError(한국어 까닭)."""
    head = await src.read(0, 512) if src.size else b""
    key = sniff(head)[0]
    if key not in ("pdf", "text", "empty", "zip") or (key == "zip" and not src.name.lower().endswith(".docx")):
        if src.name.lower().endswith((".hwp", ".hwpx")):
            raise ValueError(f"{NO_TEXT} — 한글(hwp) 문서는 아직 글을 못 꺼내요")
        raise ValueError(f"{NO_TEXT} — 글·PDF·docx만 비교해요")

    def run(f: RangeFile):
        try:
            return _lines_of(f, key, src.name)
        except Stop:
            raise ValueError("파일이 커서 정해진 양 안에 다 못 읽었어요") from None
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"{NO_TEXT} — 깨졌을 수 있어요({type(e).__name__})") from None

    return await _in_thread(src, run)


def _where(pages: list[int | None], i: int) -> str:
    if i < len(pages) and pages[i] is not None:
        return f"{pages[i]}쪽"
    return f"{i + 1}줄"


def diff(a: tuple[list[str], list[int | None]], b: tuple[list[str], list[int | None]]) -> dict[str, Any]:
    """줄 단위 차이 — 바뀐 곳(앞뒤 한 줄씩)만. 64KB까지, 넘으면 앞부분만과 남은 곳 수."""
    import difflib
    (la, pa), (lb, pb) = a, b
    groups = list(difflib.SequenceMatcher(None, la, lb, autojunk=False).get_grouped_opcodes(1))
    hunks: list[str] = []
    size, shown = 0, 0
    for g in groups:
        i1, j1 = g[0][1], g[0][3]
        lines = [f"@@ 전 {_where(pa, i1)} → 후 {_where(pb, j1)}"]
        for tag, a1, a2, b1, b2 in g:
            if tag == "equal":
                lines += [f"  {x}" for x in la[a1:a2]]
            else:
                lines += [f"- {x}" for x in la[a1:a2]] + [f"+ {x}" for x in lb[b1:b2]]
        block = "\n".join(lines)
        if size + len(block.encode()) > TEXT_MAX and shown:
            break
        hunks.append(block)
        size += len(block.encode()) + 1
        shown += 1
    out: dict[str, Any] = {"changes": len(groups), "diff": "\n".join(hunks)}
    if shown < len(groups):
        out["more"] = len(groups) - shown
        out["note"] = f"바뀐 곳이 많아 앞부분 {shown}곳만 — 남은 곳 {len(groups) - shown}곳"
    return out


async def _image(src: Source) -> dict[str, Any]:
    if src.thumb is None:
        return {"note": "이 기기에서는 그림을 줄여 볼 수 없어요"}
    try:
        jpeg = await src.thumb(IMAGE_SIDE)
    except Exception as e:
        return {"note": f"그림을 줄이지 못했어요: {getattr(e, 'detail', None) or e}"}
    return {"mime": "image/jpeg", "image_b64": base64.b64encode(jpeg).decode()}


# ---- zip 구조(가운데 목록) ----

@dataclass
class Entry:
    name: str
    flags: int
    method: int
    crc: int
    csize: int
    usize: int
    loff: int
    dostime: int
    cd_at: int

    @property
    def encrypted(self) -> bool:
        return bool(self.flags & 1) or self.method == 99

    @property
    def is_dir(self) -> bool:
        return self.name.endswith("/")


def _name(raw: bytes, flags: int) -> tuple[str, str]:
    if flags & 0x800:
        return raw.decode("utf-8", errors="replace"), "utf-8"
    for enc in ("utf-8", "cp949"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("cp437"), "cp437"


def _dos(t: int) -> str:
    d, tm = t >> 16, t & 0xFFFF
    return f"{(d >> 9) + 1980:04d}-{(d >> 5) & 15:02d}-{d & 31:02d} {tm >> 11:02d}:{(tm >> 5) & 63:02d}"


def _u(fmt: str, b: bytes, at: int = 0) -> tuple:
    return struct.unpack_from(fmt, b, at)


@dataclass
class ZipDir:
    entries: list[Entry]
    problems: list[str]
    facts: dict[str, Any]
    base: int  # 앞에 붙은 바이트(목록 자리를 이만큼 밀어 읽음)
    fatal: bool


def _find_eocd(f: RangeFile) -> tuple[int, bytes] | None:
    size = f.src.size
    span = min(size, 22 + 65535)
    tail = f.pread(size - span, span)
    pos = tail.rfind(EOCD)
    while pos >= 0:
        if pos + 22 <= len(tail) and pos + 22 + _u("<H", tail, pos + 20)[0] <= len(tail):
            return size - span + pos, tail[pos:]
        pos = tail.rfind(EOCD, 0, pos)
    return None


def read_dir(f: RangeFile) -> ZipDir:
    """끝 목록(EOCD) → (zip64) → 가운데 목록(central directory). 어디가 어긋났는지 problems에 한국어로."""
    size = f.src.size
    problems: list[str] = []
    facts: dict[str, Any] = {}
    found = _find_eocd(f)
    if found is None:
        return ZipDir([], [], facts, 0, True)
    eocd_at, rec = found
    disk, cd_disk, _n_disk, n_total, cd_size, cd_off, clen = _u("<HHHHIIH", rec, 4)
    facts["eocd_at"] = eocd_at
    trailing = len(rec) - 22 - clen
    if trailing > 0:
        problems.append(f"끝 목록(EOCD) 뒤에 {trailing}바이트가 더 붙어 있어요(받을 때 뒤에 다른 것이 붙었을 수 있어요)")
    if disk or cd_disk:
        problems.append("여러 조각으로 나눈 zip(분할 압축)의 한 조각이에요 — 나머지 조각(.z01 등)이 같은 폴더에 있어야 열려요")
    cd_end = eocd_at
    if eocd_at >= 20 and (loc := f.pread(eocd_at - 20, 20))[:4] == Z64_LOC:
        facts["zip64"] = True
        z64_at = _u("<Q", loc, 8)[0]
        z = f.pread(z64_at, 56)
        if z[:4] != Z64_END:
            # 앞에 붙은 바이트가 있으면 zip64 자리도 밀린다 — 로케이터 바로 앞을 본다
            guess = f.pread(max(0, eocd_at - 20 - 56), 56)
            if guess[:4] == Z64_END:
                z, z64_at = guess, eocd_at - 20 - 56
            else:
                problems.append("zip64 끝 목록이 가리키는 자리가 깨졌어요 — 4GB·65,535개를 넘는 zip의 끝부분이 상했어요")
                return ZipDir([], problems, facts, 0, True)
        n_total, cd_size, cd_off = _u("<QQQ", z, 32)
        cd_end = z64_at
    elif 0xFFFF in (n_total,) or 0xFFFFFFFF in (cd_size, cd_off):
        problems.append("zip64가 필요한 크기인데 zip64 끝 목록이 없어요 — 끝부분이 상했어요")
    facts["entries_said"] = n_total
    base = cd_end - (cd_off + cd_size)
    if base > 0:
        problems.append(f"파일 앞에 {base}바이트가 더 붙어 있어요(자동 풀림 exe나 다른 파일이 앞에 붙은 꼴) — 목록 자리를 그만큼 밀어서 읽었어요")
    elif base < 0:
        problems.append(f"가운데 목록(central directory)이 끝 목록이 말한 자리와 맞지 않아요({-base}바이트 모자람) — 파일 앞이나 가운데가 잘렸어요")
    cd_at = cd_off + base
    if cd_at < 0 or cd_size > size:
        problems.append("가운데 목록이 파일 밖을 가리켜요 — 목록을 읽을 수 없어요")
        return ZipDir([], problems, facts, base, True)
    if cd_size > CD_MAX:
        problems.append(f"가운데 목록이 너무 커서({cd_size}바이트) 앞 {CD_MAX // (1024 * 1024)}MB만 봤어요")
    cd = f.pread(cd_at, min(cd_size, CD_MAX))
    entries: list[Entry] = []
    encodings: set[str] = set()
    p = 0
    while len(entries) < n_total and p + 46 <= len(cd):
        if cd[p:p + 4] != CEN:
            problems.append(f"가운데 목록 {len(entries) + 1}번째 줄(파일의 {cd_at + p}바이트 자리)이 깨졌어요 — 그 뒤 항목은 이름을 알 수 없어요")
            break
        (_vm, _vn, flags, method, mtime, mdate, crc, csize, usize, nlen, xlen, klen, _ds, _ia, _ea, loff) = _u("<HHHHHHIIIHHHHHII", cd, p + 4)
        name, enc = _name(cd[p + 46:p + 46 + nlen], flags)
        encodings.add(enc)
        extra = cd[p + 46 + nlen:p + 46 + nlen + xlen]
        if 0xFFFFFFFF in (csize, usize, loff):
            q = 0
            while q + 4 <= len(extra):
                hid, hlen = _u("<HH", extra, q)
                if hid == 1:
                    vals = list(_u(f"<{hlen // 8}Q", extra, q + 4)) if hlen >= 8 else []
                    if usize == 0xFFFFFFFF and vals:
                        usize = vals.pop(0)
                    if csize == 0xFFFFFFFF and vals:
                        csize = vals.pop(0)
                    if loff == 0xFFFFFFFF and vals:
                        loff = vals.pop(0)
                    break
                q += 4 + hlen
        entries.append(Entry(name, flags, method, crc, csize, usize, loff, (mdate << 16) | mtime, cd_at + p))
        p += 46 + nlen + xlen + klen
    if len(entries) < n_total and not any("깨졌어요" in x for x in problems):
        problems.append(f"끝 목록은 {n_total}개라는데 가운데 목록에서 {len(entries)}개만 읽혔어요 — 목록이 잘렸어요")
    facts["name_encodings"] = sorted(encodings)
    return ZipDir(entries, problems, facts, base, False)


def _entry_row(e: Entry) -> dict[str, Any]:
    row = {"name": e.name, "size": e.usize, "packed": e.csize, "method": METHODS.get(e.method, f"방식 {e.method}")}
    if e.encrypted:
        row["encrypted"] = True
    if e.is_dir:
        row["dir"] = True
    row["mtime"] = _dos(e.dostime)
    return row


def _data_at(f: RangeFile, e: Entry, base: int) -> tuple[int | None, str | None]:
    """항목 데이터가 시작하는 자리 — 머리(local header)를 맞대 본다. 틀리면 (None, 이유)."""
    at = e.loff + base
    if at < 0 or at + 30 > f.src.size:
        return None, "머리(local header) 자리가 파일 밖이에요"
    lh = f.pread(at, 30)
    if lh[:4] != LOC:
        return None, f"머리(local header)가 깨졌어요 — {at}바이트 자리에 PK\\3\\4 서명이 없어요(실제 {lh[:4].hex(' ')})"
    _v, _fl, method, _t, _d, _c, _cs, _us, nlen, xlen = _u("<HHHHHIIIHH", lh, 4)
    if method != e.method:
        return None, f"머리의 압축 방식({method})이 목록({e.method})과 달라요"
    start = at + 30 + nlen + xlen
    if start + e.csize > f.src.size:
        return None, f"데이터가 파일 끝을 넘어요 — {start + e.csize - f.src.size}바이트가 잘렸어요"
    return start, None


def _decompressor(method: int):
    if method == 0:
        return None
    return zipfile._get_decompressor(method)  # deflate·bzip2·LZMA(zip 꼴 머리 포함) — zipfile과 같은 풀기


def _inflate(f: RangeFile, e: Entry, start: int, want: int | None, step: int = 256 * 1024) -> tuple[bytes, int, bool]:
    """항목을 풀어 앞 want바이트(None이면 끝까지 — CRC만 센다). (앞 want바이트, CRC, 끝까지 봤나)."""
    dec = _decompressor(e.method)
    crc, kept, got = 0, bytearray(), 0
    pos, end = start, start + e.csize
    while pos < end:
        chunk = f.pread(pos, min(step, end - pos))
        if not chunk:
            break
        pos += len(chunk)
        out = chunk if dec is None else dec.decompress(chunk)
        crc = zlib.crc32(out, crc)
        got += len(out)
        if want is not None and len(kept) < want:
            kept += out[:want - len(kept)]
            if len(kept) >= want:
                return bytes(kept), crc, False
    if dec is not None and hasattr(dec, "flush"):
        tail = dec.flush()
        crc = zlib.crc32(tail, crc)
        if want is not None:
            kept += tail[:max(0, want - len(kept))]
    return bytes(kept), crc, True


def zip_check(f: RangeFile) -> dict[str, Any]:
    """zip이 왜 안 열리는지 — 끝 목록·가운데 목록·머리·압축 방식·암호·zip64·항목별 CRC를 차례로 본다. "안 열림"으로 끝내지 않는다."""
    size = f.src.size
    head = f.pread(0, 512)
    key, label = sniff(head)
    facts: dict[str, Any] = {"size": size, "kind": label}
    if size < 22:
        return _verdict(f"zip이 되기엔 너무 작아요({size}바이트) — 끝 목록(EOCD) 22바이트도 없어요. 받다가 거의 다 끊긴 것 같아요", [], facts, [])
    try:
        z = read_dir(f)
    except Stop:
        return _verdict("파일 끝부분을 정해진 시간 안에 다 읽지 못했어요 — 다시 해 보세요", [], facts, [])
    facts.update(z.facts)
    if z.fatal and not z.problems:
        if key != "zip":
            why = f"zip이 아니에요 — 내용은 {label}이에요(앞 바이트 {head[:8].hex(' ')})"
            if key == "text" or label.startswith("HTML"):
                why += ". 받기 링크가 파일 대신 웹 페이지(로그인·오류 화면)를 내려준 것 같아요"
            return _verdict(why, [], facts, [])
        return _truncated(f, facts)
    if z.fatal:
        return _verdict(z.problems[-1], z.problems[:-1], facts, [])
    problems = list(z.problems)
    entries = z.entries
    facts["entries"] = len(entries)
    methods: dict[str, int] = {}
    for e in entries:
        methods[METHODS.get(e.method, f"방식 {e.method}")] = methods.get(METHODS.get(e.method, f"방식 {e.method}"), 0) + 1
    facts["methods"] = methods
    enc = [e for e in entries if e.encrypted]
    if enc:
        facts["encrypted"] = len(enc)
        problems.append(f"암호가 걸린 항목이 {len(enc)}개예요(예: {enc[0].name}) — 암호를 넣어야 풀려요"
                        + (" · AES 암호는 옛 Windows 탐색기가 못 풀어요" if any(e.method == 99 for e in enc) else ""))
    odd = sorted({e.method for e in entries if e.method not in READABLE and e.method != 99})
    if odd:
        names = ", ".join(METHODS.get(m, f"방식 {m}") for m in odd)
        problems.append(f"흔하지 않은 압축 방식({names})을 써요 — 이 방식을 모르는 앱(휴대폰 기본 앱·Windows 탐색기 등)은 못 풀어요")
    if "cp949" in facts.get("name_encodings", []):
        problems.append("파일 이름이 한국어 Windows 방식(CP949)으로 적혀 있어요 — 맥·휴대폰에서는 이름이 깨져 보이거나 풀다 멈출 수 있어요")
    bad: list[dict[str, Any]] = []
    checked = crc_ok = 0
    stopped = None
    for e in entries[:CHECK_MAX]:
        try:
            start, why = _data_at(f, e, z.base)
            if why:
                bad.append({"name": e.name, "problem": why})
                continue
            if e.is_dir or e.encrypted or e.method not in READABLE:
                continue
            _, crc, done = _inflate(f, e, start, None)
            checked += 1
            if done and crc != e.crc:
                bad.append({"name": e.name, "problem": f"CRC가 달라요(내용이 상했어요) — 적힌 값 {e.crc:08x}, 실제 {crc:08x}"})
            else:
                crc_ok += 1
        except Stop:
            stopped = e.name
            break
        except (zlib.error, lzma.LZMAError, OSError, EOFError, ValueError, NotImplementedError) as err:
            checked += 1
            bad.append({"name": e.name, "problem": f"풀다 실패했어요(내용이 상했어요): {err}"})
    facts["crc_checked"] = checked
    if stopped is not None:
        facts["crc_stopped_at"] = stopped
        problems.append(f"정해진 양·시간 안에서 '{stopped}' 앞까지만 CRC를 봤어요(앞 {checked}개)")
    elif len(entries) > CHECK_MAX:
        problems.append(f"항목이 많아 앞 {CHECK_MAX}개만 맞대 봤어요")
    if bad:
        first = bad[0]
        head_line = f"{len(bad)}개 항목이 깨졌어요 — 첫 번째: {first['name']}: {first['problem']}"
        return _verdict(head_line, problems, facts, bad[:50])
    if problems:
        return _verdict(problems[0], problems[1:], facts, [])
    return _verdict(f"zip 구조는 멀쩡해요 — 항목 {len(entries)}개, CRC {crc_ok}개 확인. 안 열린다면 여는 앱 쪽 문제(지원 안 하는 기능·저장 공간)일 수 있어요",
                    [], facts, [])


def _truncated(f: RangeFile, facts: dict[str, Any]) -> dict[str, Any]:
    """끝 목록이 없다 = 끝에서 잘렸다. 앞에서부터 머리를 따라가며 온전한 항목 수와 잘린 자리를 찾는다."""
    size, at, whole, last = f.src.size, 0, 0, None
    try:
        while at + 30 <= size:
            lh = f.pread(at, 30)
            if lh[:4] != LOC:
                break
            _v, flags, method, _t, _d, _c, csize, _us, nlen, xlen = _u("<HHHHHIIIHH", lh, 4)
            name, _ = _name(f.pread(at + 30, nlen), flags)
            last = name
            if flags & 8 and csize == 0:  # 크기를 데이터 뒤에 적는 꼴 — 다음 머리를 찾아 건너뛴다
                start = at + 30 + nlen + xlen
                nxt = _scan(f, start)
                if nxt is None:
                    # 다음 자리가 없어도 파일 끝 16바이트가 이 항목의 꼬리표(PK\x07\x08 + 크기)면 항목은 온전하다
                    tail = f.pread(size - 16, 16) if size - 16 >= start else b""
                    if tail[:4] != b"PK\x07\x08" or _u("<I", tail, 8)[0] != size - 16 - start:
                        break
                    nxt = size
                whole += 1
                at = nxt
                last = None
                continue
            end = at + 30 + nlen + xlen + csize
            if end > size:
                break
            whole += 1
            at = end + (16 if flags & 8 else 0)
            last = None
        # 멈춘 자리가 가운데 목록이거나 항목 바로 뒤에서 파일이 끝났으면 항목은 모두 온전하고 목차에서 잘린 것(#1074)
        in_dir = last is None and whole > 0 and (at >= size or (at + 4 <= size and f.pread(at, 4) == CEN))
    except Stop:
        in_dir = False
    facts["whole_entries"] = whole
    if in_dir:
        facts["cut_in"] = "central_directory"
        where = f"항목 {whole}개는 모두 온전하고, 맨 끝 목차(가운데 목록)에서 끊겼어요"
    else:
        cut = f"'{last}'" if last else f"{whole + 1}번째 항목"
        where = f"앞에서 {whole}개는 온전하고 {cut}에서 끊겼어요"
    return _verdict(f"zip 끝 목록(EOCD)이 없어요 — 파일이 끝에서 잘렸어요(받다가 끊긴 것 같아요). {where}"
                    f"(파일 크기 {size}바이트)", ["끝 목록이 없어서 보통 앱은 아예 못 열어요 — 원본을 다시 받는 것이 가장 확실해요"], facts, [])


def _scan(f: RangeFile, start: int) -> int | None:
    pos = start
    while pos < f.src.size:
        chunk = f.pread(pos, BLOCK + 3)
        hit = [i for i in (chunk.find(LOC), chunk.find(CEN)) if i >= 0]
        if hit:
            return pos + min(hit)  # 다음 머리 또는 가운데 목록 자리 — 어느 쪽인지는 부르는 쪽이 본다
        if len(chunk) <= 3:
            return None
        pos += len(chunk) - 3
    return None


def _verdict(summary: str, more: list[str], facts: dict[str, Any], bad: list[dict]) -> dict[str, Any]:
    out = {"ok": True, "summary": summary, "facts": facts}
    if more:
        out["more"] = more
    if bad:
        out["broken"] = bad
    return out


# ---- 압축 목록·속 파일 ----

def _is_tar(f: RangeFile, key: str) -> bool:
    return key in ("tar", "gzip", "bzip2", "xz") or f.src.name.lower().endswith(TAR_EXT)


def archive_list(f: RangeFile) -> dict[str, Any]:
    key, label = sniff(f.pread(0, 512))
    if key == "zip" or (key != "zip" and _find_eocd(f) is not None and not _is_tar(f, key)):
        z = read_dir(f)
        if z.fatal:
            return {"ok": False, "error": "zip 목록을 읽을 수 없어요 — zip_check로 어디가 깨졌는지 본다"}
        rows = [_entry_row(e) for e in z.entries[:LIST_MAX]]
        out = {"ok": True, "format": "zip", "total": len(z.entries), "entries": rows}
        if len(z.entries) > LIST_MAX:
            out["more"] = f"{len(z.entries) - LIST_MAX}개 더"
        if z.problems:
            out["problems"] = z.problems
        return out
    if _is_tar(f, key):
        return _tar_list(f)
    if key in ("7z", "rar"):
        return {"ok": False, "error": f"{label}은 속을 읽을 수 없어요 — 크기와 종류만 알아요"}
    return {"ok": False, "error": f"압축 파일이 아니에요(내용은 {label})"}


def _tar_open(f: RangeFile) -> tarfile.TarFile:
    return tarfile.open(fileobj=io.BufferedReader(f, 64 * 1024), mode="r|*")


def _tar_list(f: RangeFile) -> dict[str, Any]:
    rows, total, stopped = [], 0, False
    try:
        with _tar_open(f) as tf:
            for m in tf:
                total += 1
                if len(rows) < LIST_MAX:
                    rows.append({"name": m.name + ("/" if m.isdir() else ""), "size": m.size,
                                 "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(m.mtime))})
    except Stop:
        stopped = True
    except (tarfile.TarError, EOFError, OSError, zlib.error, lzma.LZMAError) as e:
        if not rows:
            return {"ok": False, "error": f"tar 묶음을 읽지 못했어요(깨졌을 수 있어요): {e}"}
        return {"ok": True, "format": "tar", "total": total, "entries": rows, "problems": [f"{total}개 뒤에서 깨졌어요: {e}"]}
    out = {"ok": True, "format": "tar", "total": total, "entries": rows}
    if total > LIST_MAX:
        out["more"] = f"{total - LIST_MAX}개 더"
    if stopped:
        out["problems"] = [f"정해진 양·시간 안에서 앞 {total}개까지만 봤어요(압축된 tar는 처음부터 차례로 읽어야 해요)"]
    return out


def archive_read(f: RangeFile, member: str, offset: int = 0) -> dict[str, Any]:
    """압축 속 파일 하나를 '글 읽기'와 같은 꼴로(offset부터 64KB). 기기에 풀어 쓰지 않고 서버 메모리에서만 푼다."""
    key, _ = sniff(f.pread(0, 512))
    offset = max(0, int(offset))
    if _is_tar(f, key) and key != "zip":
        return _tar_read(f, member, offset)
    z = read_dir(f)
    if z.fatal:
        return {"ok": False, "error": "zip 목록을 읽을 수 없어요 — zip_check로 어디가 깨졌는지 본다"}
    e = next((x for x in z.entries if x.name == member), None) or next((x for x in z.entries if x.name.rstrip("/").endswith("/" + member)), None)
    if e is None:
        return {"ok": False, "error": f"압축 속에 '{member}'가 없어요 — archive_list의 name을 그대로 준다"}
    if e.is_dir:
        return {"ok": False, "error": "폴더예요 — 그 안의 파일 이름을 준다"}
    if e.encrypted:
        return {"ok": False, "error": "암호가 걸린 항목이라 읽을 수 없어요"}
    if e.method not in READABLE:
        return {"ok": False, "error": f"이 서버가 모르는 압축 방식({METHODS.get(e.method, e.method)})이라 읽을 수 없어요"}
    start, why = _data_at(f, e, z.base)
    if why:
        return {"ok": False, "error": why}
    try:
        data, crc, done = _inflate(f, e, start, offset + TEXT_MAX)
    except Stop:
        return {"ok": False, "error": "정해진 양·시간 안에 그 자리까지 풀지 못했어요"}
    except (zlib.error, lzma.LZMAError, EOFError, ValueError) as err:
        return {"ok": False, "error": f"풀다 실패했어요(내용이 상했어요): {err}"}
    out = _member_out(e.name, e.usize, data, offset)
    if done and crc != e.crc:
        out["note"] = f"CRC가 달라요 — 이 항목 내용이 상했어요(적힌 값 {e.crc:08x}, 실제 {crc:08x})"
    return out


def _tar_read(f: RangeFile, member: str, offset: int) -> dict[str, Any]:
    try:
        with _tar_open(f) as tf:
            for m in tf:
                if m.name == member or m.name.endswith("/" + member):
                    if not m.isfile():
                        return {"ok": False, "error": "파일이 아니에요(폴더·링크)"}
                    fh = tf.extractfile(m)
                    data = fh.read(offset + TEXT_MAX) if fh else b""
                    return _member_out(m.name, m.size, data, offset)
    except Stop:
        return {"ok": False, "error": "정해진 양·시간 안에 그 항목까지 가지 못했어요"}
    except (tarfile.TarError, EOFError, OSError, zlib.error, lzma.LZMAError) as e:
        return {"ok": False, "error": f"tar 묶음을 읽지 못했어요: {e}"}
    return {"ok": False, "error": f"압축 속에 '{member}'가 없어요"}


def _member_out(name: str, size: int, data: bytes, offset: int) -> dict[str, Any]:
    key, label = sniff(data[:512])
    piece = data[offset:offset + TEXT_MAX]
    out: dict[str, Any] = {"ok": True, "member": name, "size": size, "kind": key, "kind_label": label}
    if key not in ("text", "empty") and offset == 0:
        return {**out, "text": None, "hint": "글이 아니라 내용을 보이지 않는다 — 종류와 크기만 전한다"}
    text, enc = _decode(piece)
    end = offset + len(piece)
    out.update(offset=offset, bytes=len(piece), encoding=enc, text=text, more=end < size)
    if end < size:
        out["next_offset"] = end
    return out


# ---- 바깥에서 부르는 것(files_nova.py) ----

async def run(src: Source, op: str, args: dict[str, Any]) -> dict[str, Any]:
    offset = args.get("offset") or 0
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return {"ok": False, "error": "offset은 0 이상 정수(바이트 자리)다"}
    page = args.get("page")
    page = 1 if page is None else page
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        return {"ok": False, "error": "page는 1 이상 정수(PDF 쪽 — 앞 결과의 next_page)다"}
    match op:
        case "inspect":
            return await inspect(src)
        case "read":
            return await read(src, offset, page)
        case "zip_check":
            return await _in_thread(src, zip_check)
        case "archive_list":
            return await _in_thread(src, archive_list)
        case "archive_read":
            member = args.get("member")
            if not isinstance(member, str) or not member:
                return {"ok": False, "error": "member(압축 속 파일 이름 — archive_list의 name)를 줘라"}
            return await _in_thread(src, lambda f: archive_read(f, member, offset))
    return {"ok": False, "error": "모르는 읽기 도구"}


__all__ = ["Source", "run", "sniff", "zip_check", "archive_list", "archive_read", "RangeFile", "text_lines", "diff"]
