"""파일 탐색기 — 데스크톱 기기 대상(`target=<기기 id>`): 원격 조종 `rc`의 파일 명령(`fs_*`, rc_version 4)으로 다룬다(설계 AR-51 3·4절).

명령은 웹소켓으로, 파일 내용은 HTTP로:
- 받기: `fs_send` → 기기가 조각을 `PUT /api/files/xfer/{id}?offset=`로 올림 → 다 오면 ready + 서명 링크.
- 올리기: 앱이 조각을 올림 → 다 오면 `fs_recv` → 기기가 `GET /api/files/xfer/{id}/data`(Range)로 받아 쓰고 `POST …/finish`.
기기용 길은 기기의 로그인 토큰(집주인) + xfer 토큰(rc 프레임으로만 보낸 값) 둘 다 본다(routers/files.py).
"""

from __future__ import annotations  # 메서드 이름 list가 클래스 안에서 내장 list를 가린다

import asyncio
import base64
import re
from typing import Any

from .files import PAGE_SIDE, SEARCH_MAX, ERRORS, FilesError, Transfers, Xfer, check_name, check_path, check_query
from .files_storage import DUP_MAX, LARGE_MAX
from .rc import RcError, RemoteControl

NEEDS_UPDATE = "그 PC의 Moonlet을 업데이트해야 해요"  # 저장 공간 명령을 모르는 옛 데스크톱 앱(명세 문구)


def _error(e: RcError) -> FilesError:
    """rc 실패 → 화면이 그대로 쓸 한국어 한 줄. 기기가 보낸 코드(not_found·permission·exists·no_trash …)도 같은 표로."""
    if e.code in ERRORS and e.code not in ("bad_args", "failed"):
        return FilesError(e.code)
    return FilesError(e.code if e.code in ERRORS else "failed", e.detail or None)


# 기기 전체가 안 되는 실패 — 한 번 나면 같은 기기의 나머지 줄도 같은 까닭이다
DEVICE_WIDE = ("offline", "disabled", "needs_update", "unsupported", "timeout", "disconnected")


def join(dir: str, name: str) -> str:
    sep = "\\" if "\\" in dir or re.match(r"^[A-Za-z]:", dir) else "/"
    return dir.rstrip(sep) + sep + name


class RemoteFiles:
    kind = "desktop"

    def __init__(self, rc: RemoteControl, transfers: Transfers):
        self.rc = rc
        self.transfers = transfers

    async def _call(self, device_id: str, op: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self.rc.call(device_id, op, args)
        except RcError as e:
            raise _error(e) from None

    async def roots(self, device_id: str) -> dict[str, Any]:
        return await self._call(device_id, "fs_roots", {})

    async def list(self, device_id: str, path: str) -> dict[str, Any]:
        return await self._call(device_id, "fs_list", {"path": check_path(path)})

    async def stat(self, device_id: str, path: str) -> dict[str, Any]:
        return await self._call(device_id, "fs_stat", {"path": check_path(path)})

    async def read(self, device_id: str, path: str, offset: int, length: int) -> bytes:
        """바이트 범위 읽기(`fs_read` — 파일 노바가 파일·zip 속을 읽는다, LEADER-1360). 끝이면 짧거나 빈 바이트."""
        data = await self._call(device_id, "fs_read", {"path": check_path(path), "offset": offset, "length": length})
        try:
            return base64.b64decode(data.get("data_b64") or "")
        except ValueError:
            raise FilesError("failed", "기기가 보낸 내용이 올바르지 않아요") from None

    async def preview(self, device_id: str, path: str, kind: str, side: int | None = None, *,
                      n: int = 1) -> dict[str, Any] | bytes:
        """kind는 맥미니와 같다(text·thumb·page·pages). page·pages를 모르는 옛 앱은 글 답을 보내 온다 → needs_update.
        side는 thumb 긴 변(파일 노바 그림 읽기 1024, LEADER-1360), n은 page 쪽 번호."""
        args: dict[str, Any] = {"path": check_path(path), "kind": kind} | ({"max_side": side} if side else {})
        if kind == "page":
            args.update(n=n, max_side=PAGE_SIDE)
        data = await self._call(device_id, "fs_preview", args)
        if kind == "pages":
            pages = data.get("pages")
            if isinstance(pages, bool) or not isinstance(pages, int):
                raise FilesError("needs_update")
            return {"pages": pages}
        if kind in ("thumb", "page"):
            if not data.get("jpeg_b64"):
                raise FilesError("needs_update" if "text_b64" in data else "not_image")
            try:
                return base64.b64decode(data["jpeg_b64"])
            except ValueError:
                raise FilesError("failed", "기기가 보낸 그림이 올바르지 않아요") from None
        try:
            raw = base64.b64decode(data.get("text_b64") or "")
        except ValueError:
            raw = b""
        return {"text": raw.decode("utf-8", errors="replace"), "bytes": data.get("bytes", len(raw)),
                "truncated": bool(data.get("truncated")), "encoding": "utf-8"}

    async def search(self, device_id: str, q: str) -> dict[str, Any]:
        """기기에서 이름으로 찾기(`fs_search`, 기기가 50개·10초까지). 기기 줄은 이름으로만 맞는다."""
        data = await self._call(device_id, "fs_search", {"q": check_query(q)})
        entries = [{**e, "match": e.get("match") or "name"} for e in (data.get("entries") or []) if isinstance(e, dict)]
        return {"entries": entries[:SEARCH_MAX], "truncated": bool(data.get("truncated")) or len(entries) > SEARCH_MAX,
                "timed_out": bool(data.get("timed_out"))}

    async def _storage_call(self, device_id: str, op: str, args: dict[str, Any]) -> dict[str, Any]:
        """저장 공간 명령(파일 메뉴 개선 10번) — 이 명령을 모르는 옛 앱이면 명세 문구로."""
        try:
            return await self._call(device_id, op, args)
        except FilesError as e:
            if e.code in ("needs_update", "unsupported"):
                raise FilesError(e.code, NEEDS_UPDATE) from None
            raise

    async def usage(self, device_id: str) -> dict[str, int]:
        """기기 홈 디스크의 {total, used, free}(`fs_usage`)."""
        data = await self._storage_call(device_id, "fs_usage", {})
        out = {k: data.get(k) for k in ("total", "used", "free")}
        if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in out.values()):
            raise FilesError("failed", "기기가 보낸 사용량이 올바르지 않아요")
        return out

    async def scan(self, device_id: str, path: str | None, kind: str) -> dict[str, Any]:
        """기기에서 큰 파일·중복 파일 훑기(`fs_scan`, 기기가 60초까지). 줄 수는 맥미니와 같은 한도로 자른다."""
        args: dict[str, Any] = {"kind": kind}
        if path:
            args["path"] = check_path(path)
        data = await self._storage_call(device_id, "fs_scan", args)
        out: dict[str, Any] = {"kind": kind, "path": data.get("path") or path, "partial": bool(data.get("partial")),
                               "files": data.get("files")}
        if kind == "large":
            out["entries"] = [e for e in (data.get("entries") or []) if isinstance(e, dict)][:LARGE_MAX]
        else:
            out["groups"] = [g for g in (data.get("groups") or []) if isinstance(g, dict)][:DUP_MAX]
        return out

    async def mkdir(self, device_id: str, path: str) -> dict[str, Any]:
        return await self._call(device_id, "fs_mkdir", {"path": check_path(path)})

    async def rename(self, device_id: str, path: str, name: str) -> dict[str, Any]:
        return await self._call(device_id, "fs_rename", {"path": check_path(path), "name": check_name(name)})

    async def move(self, device_id: str, paths: list[str], to_dir: str) -> dict[str, Any]:
        """같은 기기 안 다른 폴더로(`fs_move` — 파일 노바, LEADER-1361 3번). 한 줄씩 보내고, 기기 전체가 안 되는 실패(꺼짐·업데이트 필요 등)면
        남은 줄도 같은 까닭으로 실패 처리한다(같은 실패를 줄마다 기다리지 않게)."""
        check_path(to_dir)
        done, failed = [], []
        stop: FilesError | None = None
        for raw in paths:
            if stop is None:
                try:
                    out = await self._call(device_id, "fs_move", {"path": check_path(raw), "to_dir": to_dir})
                    done.append({"path": raw, "to": out.get("path") or join(to_dir, re.split(r"[\\/]", raw.rstrip("\\/"))[-1])})
                    continue
                except FilesError as e:
                    if e.code in DEVICE_WIDE:
                        stop = e
                    failed.append({"path": raw, "code": e.code, "message": e.detail})
                    continue
            failed.append({"path": raw, "code": stop.code, "message": stop.detail})
        return {"done": done, "failed": failed}

    async def trash(self, device_id: str, paths: list[str]) -> dict[str, Any]:
        data = await self._call(device_id, "fs_trash", {"paths": paths})
        failed = []
        for f in data.get("failed") or []:
            code = str(f.get("code") or "failed")
            failed.append({"path": f.get("path"), "code": code,
                           "message": ERRORS[code][1] if code in ERRORS and code != "failed" else str(f.get("message") or ERRORS["failed"][1])})
        done = list(data.get("done") or [])
        # 새 앱은 items(휴지통 안 경로)도 보낸다. 옛 앱은 done만 — 그 줄은 trash_path 없이(되살리기는 "업데이트 필요")
        got = {str(i.get("path")): i.get("trash_path") for i in data.get("items") or [] if isinstance(i, dict)}
        items = [{"path": p, "trash_path": got.get(p) if isinstance(got.get(p), str) else None} for p in done]
        return {"done": done, "items": items, "failed": failed}

    async def restore(self, device_id: str, trash_path: str, path: str) -> dict[str, Any]:
        """휴지통 안 [trash_path]를 원래 자리 [path]로(`fs_restore`, LEADER-1361 9번). 모르는 옛 앱은 needs_update."""
        return await self._call(device_id, "fs_restore", {"trash_path": check_path(trash_path), "path": check_path(path)})

    # ---- 전송 ----

    async def download(self, user_id: int, device_id: str, path: str) -> Xfer:
        check_path(path)
        self.transfers.reserve(0, user_id, device_id)
        name = re.split(r"[\\/]", path.rstrip("\\/"))[-1] or path
        xfer = self.transfers.create(user_id=user_id, target=device_id, dir="down", path=path, name=name, size=0,
                                     host=self.rc.host(device_id), sized=asyncio.Event())
        await self.send(xfer)
        if xfer.size == 0:
            self.transfers.mark_ready(xfer)
        return xfer

    async def send(self, xfer: Xfer) -> None:
        """기기에 fs_send — 기기가 [xfer.path] 조각을 맥미니로 올리기 시작한다(받기·보내기). 크기를 받아 xfer에 적는다. 실패면 xfer를 끝내고 FilesError."""
        try:
            data = await self._call(xfer.target, "fs_send", {"path": xfer.path, "xfer": xfer.id, "token": xfer.token,
                                                             "url": f"/api/files/xfer/{xfer.id}"})
        except FilesError as e:
            self.transfers.end(xfer, "failed", e.code, e.detail)
            raise
        size = data.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            self.transfers.end(xfer, "failed", "failed", "기기가 크기를 알려 주지 않았어요")
            raise FilesError("failed", "기기가 크기를 알려 주지 않았어요")
        try:
            self.transfers.reserve(size, xfer.user_id, "server")  # 기기 수는 이미 셌다 — 크기·공간만 다시
        except FilesError as e:
            if e.code != "busy":
                self.transfers.end(xfer, "failed", e.code, e.detail)
                raise
        xfer.size = size
        if xfer.dir == "down":
            xfer.name = str(data.get("name") or xfer.name)
        if xfer.sized is not None:
            xfer.sized.set()

    async def writable(self, device_id: str, dir: str, name: str, on_conflict: str) -> str:
        """폴더가 있는지·같은 이름이 있는지 먼저 기기에 묻는다(조각을 다 올린 뒤에야 알면 헛걸음). 최종 경로(충돌 처리 전)."""
        check_path(dir)
        check_name(name)
        final = join(dir, name)
        folder = await self.stat(device_id, dir)
        if folder.get("kind") not in ("dir", "link"):
            raise FilesError("not_dir")
        if on_conflict == "fail":
            try:
                await self.stat(device_id, final)
                raise FilesError("exists")
            except FilesError as e:
                if e.code != "not_found":
                    raise
        return final

    async def upload(self, user_id: int, device_id: str, dir: str, name: str, size: int, on_conflict: str) -> Xfer:
        final = await self.writable(device_id, dir, name, on_conflict)
        self.transfers.reserve(size, user_id, device_id)
        xfer = self.transfers.create(user_id=user_id, target=device_id, dir="up", path=final, name=name, size=size,
                                     on_conflict=on_conflict, host=self.rc.host(device_id))
        if size == 0:
            await self.deliver(xfer)
        return xfer

    async def deliver(self, xfer: Xfer) -> None:
        """올리기(또는 보내기) 조각을 다 받았다 → 받는 기기에 fs_recv. 기기는 data를 받아 쓰고 finish로 끝을 알린다."""
        xfer.state = "delivering"
        device = xfer.to_target if xfer.dir == "copy" else xfer.target
        try:
            await self._call(device, "fs_recv", {"path": xfer.dest or xfer.path, "xfer": xfer.id, "token": xfer.token,
                                                 "url": f"/api/files/xfer/{xfer.id}/data", "size": xfer.size,
                                                 "on_conflict": xfer.on_conflict})
        except FilesError as e:
            self.transfers.end(xfer, "failed", e.code, e.detail)

    def finish(self, xfer: Xfer, ok: bool, error: dict[str, Any] | None, final: str | None) -> None:
        if xfer.state != "delivering":
            raise FilesError("bad_state")
        if ok:
            xfer.final = final or xfer.dest or xfer.path
            xfer.delivered = xfer.size
            self.transfers.end(xfer, "done")
        else:
            code = str((error or {}).get("code") or "failed")
            detail = ERRORS[code][1] if code in ERRORS and code != "failed" else str((error or {}).get("message") or ERRORS["failed"][1])
            self.transfers.end(xfer, "failed", code, detail)
