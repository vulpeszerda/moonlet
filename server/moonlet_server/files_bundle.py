"""파일 노바 서류 묶음(집주인 지시 LEADER-1362 4번, 명세 UX-435 4번, 결정 LEADER-1373) — 도구 `bundle`.

"연말정산 서류 모아 줘" → 노바가 find·read로 고른 파일(기기·경로)을 맥미니 `~/Documents/Moonlet 묶음/<이름> <YYYY-MM-DD>/`에
**복사**하고, 고르면 같은 폴더에 `<이름>.pdf` 하나로 잇는다(폴더로 · PDF로 · 둘 다 — 집주인 답 UP-420).
- 원본은 옮기거나 지우지 않는다(복사만). 같은 이름 폴더가 있으면 ` (2)`를 붙인다(덮지 않음).
- 한도: 한 번에 100개 · 합계 1GB — 넘으면 아무것도 만들지 않고 거절한다.
- 연결된 PC 파일은 기기끼리 보내기 길(routers/files.start_copy, LEADER-1361 7번)로 가져온다. 이 휴대폰·이 PC(local)는 아직 못 가져온다.
- PDF: PDF는 쪽 그대로, 그림(jpg·png·heic 등)은 한 장을 한 쪽으로(macOS `sips` — 썸네일·요리 사진과 같은 도구), 순서는 items 순서.
  hwp·docx·xlsx 등은 PDF에 넣지 않고 폴더에만 둔다(pdf_skipped). "PDF로"만 골랐으면 PDF에 들어간 복사본은 폴더에서 뺀다.
- files_log에는 묶음 하나에 한 줄(op bundle, by nova). 엔진이 owner_said(계획을 본 뒤 집주인이 확인한 말)를 맞대 본 뒤에만 온다.
"""

from __future__ import annotations

import asyncio
import io
import os
import shutil
import subprocess
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import FastAPI

from . import files_scope
from .files import ENDED, ERRORS, FilesError, check_name, check_path, numbered

SERVER = "server"
LOCAL = "local"
ITEMS_MAX = 100
BYTES_MAX = 1024**3
ROOT = ("Documents", "Moonlet 묶음")
SHOWN_ROOT = "문서/Moonlet 묶음"
AS = ("folder", "pdf", "both")
PDF_EXT = {".pdf"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
IMAGE_SIDE = 2000  # 그림 한 쪽의 긴 변(px) — 휴대폰 사진 원본을 그대로 넣어 PDF가 너무 커지지 않게
PAGE = (595.0, 842.0)  # A4(pt) — 그림 쪽은 이 안에 맞춘다
DEADLINE = 540.0  # PC에서 가져오기를 기다리는 한도(초) — 엔진 훅 기다림(600초)보다 짧게
POLL = 0.2
SIPS = "/usr/bin/sips"
LOCAL_SKIP = "이 휴대폰·이 PC 파일은 아직 못 가져와요"


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def sips_pdf(src: Path, out: Path) -> None:
    """그림 한 장 → 한 쪽 PDF(macOS `sips`, 긴 변 IMAGE_SIDE px로 줄여). 실패하면 FilesError(not_image)."""
    result = subprocess.run([SIPS, "-Z", str(IMAGE_SIDE), "-s", "format", "pdf", str(src), "--out", str(out)],
                            capture_output=True, timeout=60)
    if result.returncode != 0 or not out.exists():
        raise FilesError("not_image")


image_pdf = sips_pdf  # 시험은 이것을 바꿔 끼운다(sips 없는 곳)


def _name(app: FastAPI, target: str) -> str:
    if target == SERVER:
        return "맥미니"
    d = next((d for d in app.state.rc.devices() if d["id"] == target), None)
    return (d.get("alias") or d.get("host") or f"기기 {target[:8]}") if d else f"기기 {target[:8]}"


def _message(e: FilesError, device: str) -> str:
    if e.code == "offline":
        return f"{device}가 꺼져 있어 못 가져와요"
    if e.code in ("needs_update", "unsupported"):
        return "그 PC의 Moonlet을 업데이트해야 해요"
    return e.detail or ERRORS.get(e.code, (0, "실패했어요"))[1]


def _folder(root: Path, base: str) -> Path:
    """새 묶음 폴더 — 같은 이름이 있으면 ` (2)`, ` (3)` …(덮지 않음)."""
    root.mkdir(parents=True, exist_ok=True)
    n, d = 1, root / base
    while True:
        try:
            d.mkdir()
            return d
        except FileExistsError:
            n += 1
            d = root / f"{base} ({n})"


def _copy_server(src: Path, folder: Path) -> Path:
    """맥미니 파일 하나를 묶음 폴더로 복사(같은 이름이면 ` (2)`). 원본은 그대로."""
    dest, n = folder / src.name, 1
    while dest.exists() or dest.is_symlink():
        n += 1
        dest = folder / numbered(src.name, n)
    shutil.copy2(src, dest)
    return dest


def build_pdf(files: list[Path], out: Path, image_pdf=sips_pdf) -> tuple[list[Path], list[dict], int]:
    """files를 차례로 이은 PDF 하나. (PDF에 넣은 파일, 못 넣은 것 [{name, reason}], 쪽 수). 넣은 것이 없으면 PDF를 만들지 않는다."""
    from pypdf import PdfReader, PdfWriter
    writer, used, skipped = PdfWriter(), [], []
    with tempfile.TemporaryDirectory() as tmp:
        for i, f in enumerate(files):
            ext = f.suffix.lower()
            try:
                if ext in PDF_EXT:
                    reader = PdfReader(str(f))
                    if reader.is_encrypted and not reader.decrypt(""):
                        skipped.append({"name": f.name, "reason": "암호가 걸린 PDF라 PDF에는 못 넣어요(폴더에만)"})
                        continue
                    pages = list(reader.pages)
                elif ext in IMAGE_EXT:
                    one = Path(tmp) / f"{i}.pdf"
                    image_pdf(f, one)
                    pages = list(PdfReader(io.BytesIO(one.read_bytes())).pages)
                else:
                    skipped.append({"name": f.name, "reason": "PDF에는 못 넣어요(폴더에만)"})
                    continue
                for p in pages:
                    added = writer.add_page(p)
                    w, h = float(added.mediabox.width), float(added.mediabox.height)
                    # 그림 쪽은 A4 안에 맞춘다(작은 그림은 그대로). pypdf 7은 writer에 붙인 쪽만 바꿀 수 있다
                    if ext in IMAGE_EXT and w > 0 and h > 0 and (scale := min(PAGE[0] / w, PAGE[1] / h)) < 1:
                        added.scale_by(scale)
                used.append(f)
            except Exception:  # 깨진 PDF·그림 — 그 파일만 빼고 이어 간다
                skipped.append({"name": f.name, "reason": "열 수 없어 PDF에는 못 넣었어요(폴더에만)"})
        count = len(writer.pages)
        if count:
            with open(out, "wb") as fh:
                writer.write(fh)
    return used, skipped, count


async def _sizes(app: FastAPI, items: list[dict]) -> tuple[list[dict], list[dict]]:
    """가져올 줄 [{target, path, device, size}]과 못 가져올 줄 [{device, path, error}]."""
    ok, failed = [], []
    for it in items:
        target, path = it["target"], it["path"]
        device = "이 휴대폰/이 PC" if target == LOCAL else _name(app, target)
        if target == LOCAL:
            failed.append({"device": device, "path": path, "error": LOCAL_SKIP})
            continue
        real = os.path.realpath(path) if target == SERVER else path
        ps = files_scope.parts(real)
        if files_scope.never_read(real) or not ps or ps[-1].startswith("."):  # 숨김 파일(.env 등)도
            failed.append({"device": device, "path": path, "error": "숨김·보호 폴더(설정·비밀)라 묶지 않아요"})
            continue
        try:
            if target == SERVER:
                _, size = await app.state.files_local.readable(path)
                if Path(real).is_relative_to(app.state.files_local.protected):
                    raise FilesError("protected")
            else:
                from .routers.files import device_of
                e = await app.state.files_remote.stat(device_of(app, target), path)
                if e.get("kind") == "dir":
                    raise FilesError("is_dir", "폴더는 묶을 수 없어요 — 폴더 속 파일을 골라라")
                size = int(e.get("size") or 0)
        except FilesError as e:
            failed.append({"device": device, "path": path, "error": _message(e, device)})
            continue
        ok.append({"target": target, "path": path, "device": device, "size": size})
    return ok, failed


async def _copy_remote(app: FastAPI, user_id: int, it: dict, folder: Path, deadline: float) -> Path:
    from .routers.files import start_copy
    xfer = await start_copy(app, user_id, it["target"], it["path"], SERVER, str(folder), "rename", quiet=True)
    while xfer.state not in ENDED:
        if time.monotonic() > deadline:
            app.state.files.end(xfer, "canceled")
            raise FilesError("timeout", "시간이 오래 걸려 못 가져왔어요 — 그 파일만 따로 다시 해 보세요")
        await asyncio.sleep(POLL)
    if xfer.state != "done":
        raise FilesError(xfer.error or "failed", xfer.detail)
    return Path(xfer.final or xfer.dest)


def _items(args: dict) -> list[dict]:
    items = args.get("items")
    if not isinstance(items, list) or not items:
        raise FilesError("bad_args", "items는 묶을 파일 [{target, path}] 목록이다")
    if len(items) > ITEMS_MAX:
        raise FilesError("bad_args", f"한 번에 {ITEMS_MAX}개까지 묶는다 — 계획을 줄여 다시 보이고 확인받아라")
    out = []
    for it in items:
        if not isinstance(it, dict) or not it.get("target") or not it.get("path"):
            raise FilesError("bad_args", "items 줄은 {target, path}다")
        out.append({"target": str(it["target"]), "path": check_path(it["path"])})
    return out


async def run(app: FastAPI, user_id: int, args: dict[str, Any]) -> dict[str, Any]:
    """도구 bundle 본체. 결과 {ok, place, folder, files, pdf?, pdf_skipped, failed} — 실패는 {ok: False, error}."""
    started = time.monotonic()
    name = " ".join(str(args.get("name") or "").split())
    mode = str(args.get("as") or "both")
    try:
        if mode not in AS:
            raise FilesError("bad_args", "as는 folder·pdf·both다(말이 없었으면 both)")
        if not name:
            raise FilesError("bad_args", "name(묶음 이름, 예 \"2025 연말정산\")을 줘라")
        base = check_name(f"{name} {today().isoformat()}")
        items = _items(args)
    except FilesError as e:
        return {"ok": False, "error": e.detail}
    todo, failed = await _sizes(app, items)
    total = sum(it["size"] for it in todo)
    if total > BYTES_MAX:
        return {"ok": False, "error": f"합계 {total / 1024**3:.1f}GB라 1GB를 넘는다 — 큰 파일을 빼서 계획을 다시 보이고 확인받아라"}
    if not todo:
        return {"ok": False, "error": "가져올 수 있는 파일이 없어 묶지 않았다", "failed": failed}
    local = app.state.files_local
    folder = await asyncio.to_thread(_folder, local.home.joinpath(*ROOT), base)
    deadline = started + DEADLINE
    copied: list[Path] = []
    for it in todo:
        try:
            if it["target"] == SERVER:
                try:
                    copied.append(await asyncio.to_thread(_copy_server, Path(it["path"]), folder))
                except OSError:
                    raise FilesError("failed", "복사하다 실패했어요") from None
            else:
                copied.append(await _copy_remote(app, user_id, it, folder, deadline))
        except FilesError as e:
            failed.append({"device": it["device"], "path": it["path"], "error": _message(e, it["device"])})
    out: dict[str, Any] = {"ok": True, "place": f"맥미니 · {SHOWN_ROOT}/{folder.name}/", "folder": str(folder)}
    pdf_skipped: list[dict] = []
    if mode != "folder" and copied:
        pdf_name, n = f"{name}.pdf", 1
        while (folder / pdf_name).exists():
            n += 1
            pdf_name = numbered(f"{name}.pdf", n)
        used, pdf_skipped, pages = await asyncio.to_thread(build_pdf, copied, folder / pdf_name, image_pdf)
        if pages:
            out["pdf"] = {"name": pdf_name, "pages": pages}
            if mode == "pdf":  # PDF로만: PDF에 들어간 복사본은 폴더에서 뺀다(원본은 처음부터 그대로)
                for f in used:
                    f.unlink(missing_ok=True)
                copied = [f for f in copied if f not in used]
    out.update(files=len(copied), pdf_skipped=pdf_skipped, failed=failed)
    app.state.files.record({"op": "bundle", "target": SERVER, "host": "맥미니", "path": str(folder), "count": len(copied),
                            "pdf_pages": (out.get("pdf") or {}).get("pages"), "failed": len(failed) or None, "by": "nova",
                            "ok": True, "error": None, "ms": int((time.monotonic() - started) * 1000)}, user_id=user_id)
    return out
