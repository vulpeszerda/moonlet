"""파일 탐색기 — 맥미니 대상(`target="server"`): 서버가 자기 디스크를 직접 다룬다(설계 AR-51 2·4·6절).

- 보기·받기는 디스크 전체. 쓰기(올리기·새 폴더·이름 바꾸기·휴지통)는 `~/srv/moonlet/` 안이면 `protected`
  (도는 서버·DB·배포 클론을 실수로 휴지통에 넣으면 Moonlet 전체가 멈춘다). 검사는 realpath로 — 링크로 우회 못 한다.
- 지우기는 휴지통만(`/usr/bin/trash`). 못 넣으면 `no_trash` — 영구 삭제 길은 없다.
- 파일 일은 스레드에서(이벤트 루프를 막지 않게).
"""

from __future__ import annotations  # 메서드 이름 list가 클래스 안에서 내장 list를 가린다

import asyncio
import mimetypes
import os
import platform
import shutil
import stat as statmod
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import files_storage
from .files import (LIST_MAX, PAGE_SIDE, PDF_EXT, SEARCH_MAX, SEARCH_SECONDS, TEXT_MAX, THUMB_SIDE, VIDEO_EXT, FilesError,
                    Transfers, Xfer, check_name, check_path, check_query, is_within, numbered, search_skip)

PROTECTED = Path.home() / "srv" / "moonlet"
TRASH_BIN = "/usr/bin/trash"
SIPS = "/usr/bin/sips"
QLMANAGE = "/usr/bin/qlmanage"
MDFIND = "/usr/bin/mdfind"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"}
UF_HIDDEN = getattr(statmod, "UF_HIDDEN", 0x8000)


def system_trash(path: Path) -> str | None:
    """macOS 휴지통(`/usr/bin/trash`, macOS 15부터 기본). 실패하면 예외 — 지우지 않는다.
    휴지통 안 경로를 돌려준다(`-v`가 `# Moved "<원래>" to "<휴지통 안>"`을 찍는다 — 되살리기가 쓴다, LEADER-1361 9번). 못 읽으면 None."""
    if not Path(TRASH_BIN).exists():
        raise FilesError("no_trash")
    result = subprocess.run([TRASH_BIN, "-v", str(path)], capture_output=True, timeout=60)
    if result.returncode != 0:
        raise FilesError("no_trash")
    return moved_to(result.stdout.decode("utf-8", errors="replace"))


def moved_to(out: str) -> str | None:
    """`trash -v` 출력에서 휴지통 안 경로. 이름에 따옴표가 있어도 되게 마지막 `" to "`로 자른다."""
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("# Moved ") and line.endswith('"') and '" to "' in line:
            return line[line.rindex('" to "') + 6:-1] or None
    return None


def sips_thumb(path: Path, side: int) -> bytes:
    """macOS `sips`로 긴 변 side px JPEG."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "t.jpg"
        result = subprocess.run([SIPS, "-Z", str(side), "-s", "format", "jpeg", str(path), "--out", str(out)],
                                capture_output=True, timeout=30)
        if result.returncode != 0 or not out.exists():
            raise FilesError("not_image")
        return out.read_bytes()


def ql_thumb(path: Path, side: int) -> bytes:
    """macOS Quick Look(`qlmanage -t`)으로 동영상 한 장면 그림 → `sips`로 JPEG. 못 만들면 not_image(앱은 아이콘)."""
    if not Path(QLMANAGE).exists():
        raise FilesError("not_image")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run([QLMANAGE, "-t", "-s", str(side), "-o", tmp, str(path)], capture_output=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise FilesError("not_image") from None
        made = next(Path(tmp).glob("*.png"), None)
        if made is None:
            raise FilesError("not_image")
        return sips_thumb(made, side)


def pdf_page(path: Path, n: int, side: int) -> tuple[bytes, int]:
    """PDF [n]쪽(1부터)을 긴 변 [side]px JPEG로(PDFium). (그림, 전체 쪽 수). 쪽이 없으면 not_found, 못 읽으면 not_image."""
    import io

    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(str(path))
    except (pdfium.PdfiumError, OSError):
        raise FilesError("not_image", "PDF를 열 수 없어요") from None
    try:
        pages = len(doc)
        if not 1 <= n <= pages:
            raise FilesError("not_found", "그 쪽이 없어요")
        page = doc[n - 1]
        w, h = page.get_size()
        image = page.render(scale=side / max(w, h, 1), fill_color=(255, 255, 255, 255)).to_pil().convert("RGB")
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=85)
        return buf.getvalue(), pages
    finally:
        doc.close()


def pdf_pages(path: Path) -> int:
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(str(path))
    except (pdfium.PdfiumError, OSError):
        raise FilesError("not_image", "PDF를 열 수 없어요") from None
    try:
        return len(doc)
    finally:
        doc.close()


def spotlight(q: str, root: Path, seconds: float) -> tuple[list[str], bool] | None:
    """macOS Spotlight(`mdfind`)로 [root] 아래에서 이름(일부) 또는 글 내용(낱말 앞부분)에 [q]가 든 것. (경로들, 시간 넘김).
    mdfind가 없거나 실패하면 None — 부른 쪽이 이름만 직접 찾는다."""
    if not Path(MDFIND).exists():
        return None
    e = q.replace("\\", "\\\\").replace('"', '\\"').replace("*", "\\*")
    query = f'kMDItemFSName == "*{e}*"cd || kMDItemTextContent == "{e}*"cdw'
    try:
        proc = subprocess.Popen([MDFIND, "-onlyin", str(root), query], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=max(seconds, 0.1))
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()  # 그때까지 나온 줄은 쓴다
        timed_out = True
    if proc.returncode not in (0, None) and not timed_out:
        return None
    return [line for line in out.decode("utf-8", errors="replace").splitlines() if line], timed_out


def walk_names(q: str, roots: list[Path], max_count: int, deadline: float,
               skip: Path | None = None) -> tuple[list[Path], bool, bool]:
    """이름에 [q]가 든 것을 폭 우선으로(Spotlight가 없을 때). (찾은 경로, 넘침, 시간 넘김). [skip] 아래는 보지 않는다."""
    low = q.casefold()
    queue, seen, found = list(roots), {str(r) for r in roots}, []
    while queue:
        if time.monotonic() >= deadline:
            return found, False, True
        d = queue.pop(0)
        try:
            items = sorted(os.scandir(d), key=lambda x: x.name.casefold())
        except OSError:
            continue
        for it in items:
            if it.name.startswith(".") or (skip is not None and is_within(it.path, skip)):
                continue
            if low in it.name.casefold():
                if len(found) >= max_count:
                    return found, True, False
                found.append(Path(it.path))
            try:
                is_dir = it.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir and not search_skip(it.name) and it.path not in seen:
                seen.add(it.path)
                queue.append(Path(it.path))
    return found, False, False


def entry(path: Path) -> dict[str, Any]:
    """목록·stat 항목 하나(링크는 따라가지 않고 링크 자체 + 대상 종류)."""
    st = path.lstat()
    link = None
    if statmod.S_ISLNK(st.st_mode):
        kind = "link"
        try:
            target_st = path.stat()
            link = {"target": os.readlink(path), "kind": "dir" if statmod.S_ISDIR(target_st.st_mode) else "file"}
            size = target_st.st_size if statmod.S_ISREG(target_st.st_mode) else 0
        except OSError:
            link = {"target": os.readlink(path), "kind": "other"}
            size = 0
    elif statmod.S_ISDIR(st.st_mode):
        kind, size = "dir", 0
    elif statmod.S_ISREG(st.st_mode):
        kind, size = "file", st.st_size
    else:
        kind, size = "other", 0
    flags = getattr(st, "st_flags", 0)
    name = path.name or str(path)
    return {
        "name": name,
        "path": str(path),
        "kind": kind,
        "size": size,
        "mtime": int(st.st_mtime * 1000),
        "hidden": name.startswith(".") or bool(flags & UF_HIDDEN),
        "mime": mimetypes.guess_type(name)[0] if kind != "dir" else None,
        "link": link,
        "readable": os.access(path, os.R_OK),
        "writable": os.access(path, os.W_OK),
    }


def _oserror(e: OSError) -> FilesError:
    if isinstance(e, FileNotFoundError):
        return FilesError("not_found")
    if isinstance(e, PermissionError):
        return FilesError("permission")
    if isinstance(e, FileExistsError):
        return FilesError("exists")
    if isinstance(e, NotADirectoryError):
        return FilesError("not_dir")
    return FilesError("failed", "파일을 다루다 실패했어요")


class LocalFiles:
    kind = "server"

    def __init__(self, transfers: Transfers, protected: Path = PROTECTED,
                 trash: Callable[[Path], str | None] = system_trash, thumb: Callable[[Path, int], bytes] = sips_thumb,
                 home: Path | None = None):
        self.transfers = transfers
        self.protected = Path(os.path.realpath(protected))
        self.trash_fn = trash
        self.thumb_fn = thumb
        self.video_thumb_fn = ql_thumb
        self.pdf_fn = pdf_page
        self.spotlight_fn = spotlight
        self.home = home or Path.home()
        self.volumes = Path("/Volumes")

    @staticmethod
    async def _run(fn, *args):
        try:
            return await asyncio.to_thread(fn, *args)
        except OSError as e:
            raise _oserror(e) from None

    # ---- 보호 ----

    def _guard(self, path: Path) -> None:
        """쓰기 작업 전에. 링크·..로 우회하지 못하게 realpath로 본다(아직 없는 경로는 부모 기준)."""
        real = Path(os.path.realpath(path))
        if real == self.protected or is_within(real, self.protected):
            raise FilesError("protected")

    @staticmethod
    def _abs(path: str) -> Path:
        p = Path(check_path(path))
        if not p.is_absolute():
            raise FilesError("bad_args", "절대 경로여야 해요")
        return p

    # ---- 보기 ----

    async def roots(self) -> dict[str, Any]:
        def go():
            roots = [{"name": "Macintosh HD", "path": "/"}]
            volumes = Path("/Volumes")
            if volumes.is_dir():
                for v in sorted(volumes.iterdir()):
                    try:
                        if os.path.realpath(v) == "/":  # 'Macintosh HD' 링크
                            continue
                        if v.is_dir():
                            roots.append({"name": v.name, "path": str(v)})
                    except OSError:
                        continue
            return {"home": str(self.home), "roots": roots, "sep": "/", "os": "macos" if platform.system() == "Darwin" else platform.system().lower()}
        return await self._run(go)

    async def list(self, path: str) -> dict[str, Any]:
        p = self._abs(path)

        def go():
            if not p.exists():
                raise FilesError("not_found", "폴더가 없어요")
            if not p.is_dir():
                raise FilesError("not_dir")
            names = sorted(os.listdir(p), key=lambda n: (n.casefold(), n))
            entries = []
            for n in names[:LIST_MAX]:
                try:
                    entries.append(entry(p / n))
                except OSError:
                    continue
            return {"path": str(p), "parent": str(p.parent) if p.parent != p else None, "entries": entries,
                    "total": len(names), "truncated": len(names) > LIST_MAX}
        return await self._run(go)

    async def stat(self, path: str) -> dict[str, Any]:
        p = self._abs(path)
        return await self._run(entry, p)

    async def preview(self, path: str, kind: str, n: int = 1) -> dict[str, Any] | bytes:
        """kind: text(앞 64KB) · thumb(그림·PDF 첫 장·동영상 한 장면 — LEADER-1361 6번) · page(PDF n쪽 큰 그림) · pages(PDF 쪽 수)."""
        p = self._abs(path)

        def go():
            if not p.is_file():
                raise FilesError("not_found") if not p.exists() else FilesError("is_dir", "폴더는 미리 볼 수 없어요")
            ext = p.suffix.lower()
            if kind == "thumb":
                if ext in PDF_EXT:
                    return self.pdf_fn(p, 1, THUMB_SIDE)[0]
                if ext in VIDEO_EXT:
                    return self.video_thumb_fn(p, THUMB_SIDE)
                if ext not in IMAGE_EXT:
                    raise FilesError("not_image")
                return self.thumb_fn(p, THUMB_SIDE)
            if kind in ("page", "pages"):
                if ext not in PDF_EXT:
                    raise FilesError("not_image", "PDF가 아니에요")
                return self.pdf_fn(p, n, PAGE_SIDE)[0] if kind == "page" else {"pages": pdf_pages(p)}
            size = p.stat().st_size
            with p.open("rb") as f:
                raw = f.read(TEXT_MAX)
            return {"text": raw.decode("utf-8", errors="replace"), "bytes": size, "truncated": size > TEXT_MAX, "encoding": "utf-8"}
        return await self._run(go)

    async def search(self, q: str) -> dict[str, Any]:
        """홈과 바깥 드라이브(/Volumes) 아래에서 이름 + 글 내용(Spotlight)으로 찾는다(UX-434 4번). 50개·10초까지.
        Spotlight가 없으면 이름만 직접. 줄마다 match = name(이름에 듦) | content(내용으로만 맞음).
        숨김(`~/.ssh` 등)·`~/Library`(Keychains 등)는 search_skip이, `~/srv/moonlet/`(운영 데이터·비밀 값)은 protected로 뺀다(UX-435)."""
        q = check_query(q)

        def go():
            deadline = time.monotonic() + SEARCH_SECONDS
            roots = [self.home]
            try:
                roots += [v for v in sorted(self.volumes.iterdir()) if v.is_dir() and os.path.realpath(v) != "/"]
            except OSError:
                pass
            paths: list[Path] = []
            truncated = timed_out = False
            for i, root in enumerate(roots):
                left = deadline - time.monotonic()
                if left <= 0:
                    timed_out = True
                    break
                got = self.spotlight_fn(q, root, left)
                if got is None:  # Spotlight 없음 — 남은 곳은 이름만
                    found, truncated, timed_out = walk_names(q, roots[i:], SEARCH_MAX + 1 - len(paths), deadline, self.protected)
                    paths += found
                    break
                lines, late = got
                timed_out = timed_out or late
                for line in lines:
                    p = Path(line)
                    try:
                        rel = p.relative_to(root).parts
                    except ValueError:
                        continue
                    if rel and not any(search_skip(part) for part in rel) and not is_within(p, self.protected):
                        paths.append(p)
                if late:
                    break
            low = q.casefold()
            # 이름으로 맞은 것 먼저(내용으로 맞은 것이 수천 개여도 이름 맞은 것이 잘리지 않게). 같은 무리 안 순서는 그대로
            paths.sort(key=lambda p: low not in p.name.casefold())
            truncated = truncated or len(paths) > SEARCH_MAX
            entries = []
            for p in paths[:SEARCH_MAX]:
                try:
                    e = entry(p)
                except OSError:
                    continue
                e["match"] = "name" if low in p.name.casefold() else "content"
                entries.append(e)
            return {"entries": entries, "truncated": truncated, "timed_out": timed_out}
        return await self._run(go)

    # ---- 저장 공간(파일 메뉴 개선 10번, files_storage.py) ----

    async def usage(self) -> dict[str, int]:
        """홈이 있는 디스크의 {total, used, free}."""
        return await self._run(files_storage.usage, self.home)

    async def scan(self, path: str | None, kind: str, seconds: float = files_storage.SCAN_SECONDS) -> dict[str, Any]:
        """[path](없으면 홈) 아래 큰 파일·중복 파일. 운영 폴더(protected)는 들어가지 않는다."""
        root = self._abs(path) if path else self.home

        def go():
            if not root.exists():
                raise FilesError("not_found", "폴더가 없어요")
            if not root.is_dir():
                raise FilesError("not_dir")
            return files_storage.scan(root, kind, seconds, skip=self.protected)
        return await self._run(go)

    # ---- 쓰기 ----

    async def mkdir(self, path: str) -> dict[str, Any]:
        p = self._abs(path)
        self._guard(p)

        def go():
            if p.exists() or p.is_symlink():
                raise FilesError("exists")
            p.mkdir()
            return entry(p)
        return await self._run(go)

    async def rename(self, path: str, name: str) -> dict[str, Any]:
        p = self._abs(path)
        if p.parent == p:
            raise FilesError("bad_args", "드라이브 이름은 바꿀 수 없어요")
        new = p.with_name(check_name(name))
        self._guard(p)
        self._guard(new)

        def go():
            if not (p.exists() or p.is_symlink()):
                raise FilesError("not_found")
            if new.exists() or new.is_symlink():
                raise FilesError("exists")
            p.rename(new)
            return entry(new)
        return await self._run(go)

    async def move(self, paths: list[str], to_dir: str) -> dict[str, Any]:
        """같은 기기 안 다른 폴더로 옮기기(파일 노바, LEADER-1361 3번). 같은 이름이 있으면 덮지 않고 그 줄만 `exists`."""
        d = self._abs(to_dir)
        done, failed = [], []
        for raw in paths:
            try:
                p = self._abs(raw)
                if p.parent == p:
                    raise FilesError("bad_args", "드라이브는 옮길 수 없어요")
                new = d / p.name
                self._guard(p)
                self._guard(new)

                def go(p=p, new=new):
                    if not (p.exists() or p.is_symlink()):
                        raise FilesError("not_found")
                    if not d.is_dir():
                        raise FilesError("not_dir", "옮길 곳이 폴더가 아니에요")
                    if os.path.realpath(d) == os.path.realpath(p) or Path(os.path.realpath(d)).is_relative_to(os.path.realpath(p)):
                        raise FilesError("bad_args", "폴더를 자기 안으로 옮길 수 없어요")
                    if new.exists() or new.is_symlink():
                        raise FilesError("exists")
                    shutil.move(str(p), str(new))
                    return str(new)
                done.append({"path": raw, "to": await self._run(go)})
            except FilesError as e:
                failed.append({"path": raw, "code": e.code, "message": e.detail})
        return {"done": done, "failed": failed}

    async def trash(self, paths: list[str]) -> dict[str, Any]:
        """done = 보낸 원래 경로들(옛 앱 그대로) · items = [{path, trash_path}](되살리기용, trash_path는 못 알면 None)."""
        done, items, failed = [], [], []
        for raw in paths:
            try:
                p = self._abs(raw)
                self._guard(p)
                if not (p.exists() or p.is_symlink()):
                    raise FilesError("not_found")
                moved = await self._run(self.trash_fn, p)
                done.append(raw)
                items.append({"path": raw, "trash_path": moved if isinstance(moved, str) else None})
            except FilesError as e:
                failed.append({"path": raw, "code": e.code, "message": e.detail})
        return {"done": done, "items": items, "failed": failed}

    async def restore(self, trash_path: str, path: str) -> dict[str, Any]:
        """휴지통 안 [trash_path]를 원래 자리 [path]로(LEADER-1361 9번). 같은 이름이 있으면 "이름 (2)", 원래 폴더가 없으면 만든다."""
        src, dest = self._abs(trash_path), self._abs(path)
        self._guard(dest)

        def go():
            if not (src.exists() or src.is_symlink()):
                raise FilesError("not_found", "휴지통에서 찾지 못했어요(휴지통을 비웠을 수 있어요)")
            dest.parent.mkdir(parents=True, exist_ok=True)
            target, n = dest, 2
            while target.exists() or target.is_symlink():
                target = dest.with_name(numbered(dest.name, n))
                n += 1
            shutil.move(str(src), str(target))
            return entry(target)
        return await self._run(go)

    # ---- 전송 ----

    async def readable(self, path: str) -> tuple[Path, int]:
        """보낼 수 있는 파일인가(받기·보내기) — (절대 경로, 크기)."""
        p = self._abs(path)

        def go():
            if not p.exists():
                raise FilesError("not_found")
            if p.is_dir():
                raise FilesError("is_dir")
            if not os.access(p, os.R_OK):
                raise FilesError("permission", "이 파일을 읽을 권한이 없어요")
            return p.stat().st_size
        return p, await self._run(go)

    async def writable(self, dir: str, name: str, on_conflict: str) -> str:
        """[dir]에 [name]을 쓸 수 있나(올리기·보내기 받는 쪽, 조각을 보내기 전에) — 최종 경로(충돌 처리 전)."""
        d = self._abs(dir)
        check_name(name)
        self._guard(d / name)

        def go():
            if not d.is_dir():
                raise FilesError("not_found", "폴더가 없어요")
            if not os.access(d, os.W_OK):
                raise FilesError("permission", "이 폴더에 쓸 권한이 없어요")
            if on_conflict == "fail" and ((d / name).exists() or (d / name).is_symlink()):
                raise FilesError("exists")
        await self._run(go)
        return str(d / name)

    async def copy_in(self, xfer: Xfer) -> None:
        """보내기(copy) 받는 쪽이 맥미니: 맥미니 원본이면 임시 파일로 복사한 뒤, 기기 원본이면 모인 조각을 그대로 제자리로."""
        if xfer.tmp is None and xfer.source is not None:
            xfer.tmp = self.transfers.tmp_dir / f"{xfer.id}.part"
            try:
                await self._run(shutil.copyfile, xfer.source, xfer.tmp)
            except FilesError as e:  # _run이 OSError를 FilesError로 바꾼다
                self.transfers.end(xfer, "failed", e.code, e.detail)
                return
        await self.finish_upload(xfer)

    async def download(self, user_id: int, path: str) -> Xfer:
        p, size = await self.readable(path)
        self.transfers.reserve(size, user_id, "server", needs_tmp=False)
        xfer = self.transfers.create(user_id=user_id, target="server", dir="down", path=str(p), name=p.name, size=size,
                                     source=p, host="맥미니")
        xfer.received = size
        self.transfers.mark_ready(xfer)
        return xfer

    async def upload(self, user_id: int, dir: str, name: str, size: int, on_conflict: str) -> Xfer:
        final = await self.writable(dir, name, on_conflict)
        self.transfers.reserve(size, user_id, "server")
        xfer = self.transfers.create(user_id=user_id, target="server", dir="up", path=final, name=name, size=size,
                                     on_conflict=on_conflict, host="맥미니")
        if size == 0:
            await self.finish_upload(xfer)
        return xfer

    async def finish_upload(self, xfer: Xfer) -> None:
        """조각을 다 받았다: 충돌을 다시 보고(그 사이 생겼을 수 있다) 제자리로 옮긴다."""
        final = Path(xfer.dest or xfer.path)  # 보내기(copy)는 dest, 올리기는 path

        def go():
            target = final
            if target.exists() or target.is_symlink():
                if xfer.on_conflict == "rename":
                    n = 2
                    while (target := final.with_name(numbered(final.name, n))).exists() or target.is_symlink():
                        n += 1
                elif xfer.on_conflict == "replace":
                    self._guard(target)
                    self.trash_fn(target)  # 있던 파일은 휴지통으로. 못 넣으면 no_trash로 실패(덮어쓰지 않는다)
                else:
                    raise FilesError("exists")
            self._guard(target)
            shutil.move(str(xfer.tmp), str(target))
            return target
        try:
            target = await self._run(go)
        except FilesError as e:
            self.transfers.end(xfer, "failed", e.code, e.detail)
            return
        xfer.final = str(target)
        self.transfers.end(xfer, "done")
