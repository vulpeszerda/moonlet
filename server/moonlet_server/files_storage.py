"""저장 공간 분석(파일 메뉴 개선 10번, 집주인 지시 LEADER-1361 · 결정 UP-421 = A · 명세 UX-434).

기기 시트의 사용량 막대(`usage`)와 [큰 파일·중복 찾기] 분석 화면(`scan`)이 쓴다. 맥미니는 서버가 이 함수로 직접 훑고,
연결된 PC·이 휴대폰·이 PC는 앱이 같은 규칙(RemoteFiles.kt `scanStorage`)으로 훑는다. 노바 `storage_scan`도 같은 함수다.
- 누를 때만 훑는다. 결과를 저장하지 않는다(표 없음).
- 한 번에 [SCAN_SECONDS]까지 — 넘으면 거기까지 결과 + `partial: true`.
- 숨은 폴더(`.`으로 시작)·시스템 폴더(macOS `Library`, Android `Android/data`)와 [skip](운영 폴더 `~/srv/moonlet`)은 들어가지 않는다. 링크는 따라가지 않는다.
- large: 큰 순서 [LARGE_MAX]개. dup: 크기가 같은 것끼리 묶고 내용 해시(SHA-256)로 확인, [DUP_MIN] 미만은 건너뛴다,
  아낄 수 있는 크기(size × (개수-1)) 순서로 [DUP_MAX]묶음. 묶음 안은 오래된(바꾼 때가 이른) 것부터 — 맨 앞이 "원본으로 보임".
"""

from __future__ import annotations

import hashlib
import heapq
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCAN_SECONDS = 60.0
LARGE_MAX = 50
DUP_MAX = 30
DUP_MIN = 1024 * 1024
KINDS = ("large", "dup")
SYSTEM_DIRS = frozenset({"Library"})  # macOS 홈의 앱 데이터(Keychains 등)
READ_BLOCK = 1024 * 1024
HEAD_BYTES = 64 * 1024  # 먼저 앞부분만 견줘 다른 파일을 빨리 거른다


def usage(path: Path) -> dict[str, int]:
    """[path]가 있는 디스크의 {total, used, free}(바이트). used = total - free(남은 공간과 막대가 맞게)."""
    d = shutil.disk_usage(path)
    return {"total": d.total, "used": d.total - d.free, "free": d.free}


def _skip_dir(name: str, path: str) -> bool:
    if name.startswith(".") or name in SYSTEM_DIRS:
        return True
    parts = path.replace("\\", "/").rstrip("/").split("/")
    return len(parts) >= 2 and parts[-2] == "Android" and parts[-1] == "data"


def _row(path: str, st: os.stat_result) -> dict[str, Any]:
    return {"name": os.path.basename(path) or path, "path": path, "kind": "file", "size": st.st_size,
            "mtime": int(st.st_mtime * 1000), "atime": int(st.st_atime * 1000)}


def _files(root: Path, skip: Path | None, over: Callable[[], bool]):
    """[root] 아래 보통 파일을 (경로, stat) 로 낸다. 시간이 다 되면 멈춘다(부른 쪽이 over()로 안다)."""
    stack = [str(root)]
    skip_s = str(skip) if skip is not None else None
    while stack:
        if over():
            return
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if not _skip_dir(e.name, e.path) and e.path != skip_s:
                            stack.append(e.path)
                    elif e.is_file(follow_symlinks=False) and not e.name.startswith("."):
                        yield e.path, e.stat(follow_symlinks=False)
                except OSError:
                    continue


def _digest(item: tuple[str, os.stat_result], limit: int | None, over: Callable[[], bool]) -> str | None:
    """앞 [limit]바이트(None이면 전체)의 SHA-256. 못 읽거나 시간이 다 되면 None.
    읽고 나면 연 때(atime)를 되돌린다 — 훑기가 "3달 전 엶"을 "오늘"로 바꾸지 않게(못 되돌려도 그대로 둔다)."""
    path, st = item
    h = hashlib.sha256()
    left = limit
    try:
        with open(path, "rb") as f:
            while left is None or left > 0:
                if over():
                    return None
                block = f.read(READ_BLOCK if left is None else min(READ_BLOCK, left))
                if not block:
                    break
                h.update(block)
                if left is not None:
                    left -= len(block)
    except OSError:
        return None
    finally:
        try:
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass
    return h.hexdigest()


def _split(paths: list, key: Callable[[tuple[str, os.stat_result]], str | None]) -> list[list]:
    """[paths]((경로, stat) 줄)를 [key]가 같은 것끼리 — 둘 이상인 무리만. key가 None(못 읽음·시간 끝)이면 뺀다."""
    by: dict[str, list] = {}
    for item in paths:
        k = key(item)
        if k is not None:
            by.setdefault(k, []).append(item)
    return [g for g in by.values() if len(g) >= 2]


def scan(root: Path, kind: str, seconds: float = SCAN_SECONDS, skip: Path | None = None,
         clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """[root] 아래를 훑는다. 결과 {kind, path, entries|groups, partial, files(본 파일 수)}."""
    deadline = clock() + seconds
    timed = [False]

    def over() -> bool:
        if not timed[0] and clock() >= deadline:
            timed[0] = True
        return timed[0]

    count = 0
    if kind == "large":
        heap: list[tuple[int, str, os.stat_result]] = []
        for path, st in _files(root, skip, over):
            count += 1
            item = (st.st_size, path, st)
            if len(heap) < LARGE_MAX:
                heapq.heappush(heap, item)
            elif item[:2] > heap[0][:2]:
                heapq.heapreplace(heap, item)
        rows = [_row(p, st) for _, p, st in sorted(heap, key=lambda x: (-x[0], x[1]))]
        return {"kind": kind, "path": str(root), "entries": rows, "partial": timed[0], "files": count}

    by_size: dict[int, list] = {}
    seen: set[tuple[int, int]] = set()
    for path, st in _files(root, skip, over):
        count += 1
        if st.st_size < DUP_MIN:
            continue
        ino = (st.st_dev, st.st_ino)
        if ino in seen:  # 하드 링크는 같은 파일 — 휴지통으로 보내도 공간이 안 생긴다
            continue
        seen.add(ino)
        by_size.setdefault(st.st_size, []).append((path, st))
    # 아낄 수 있는 크기가 큰 무리부터 해시한다 — 시간이 모자라도 큰 것이 먼저 나온다
    candidates = sorted((g for g in by_size.values() if len(g) >= 2), key=lambda g: -g[0][1].st_size * (len(g) - 1))
    groups = []
    for same_size in candidates:
        if over():
            break
        size = same_size[0][1].st_size
        heads = _split(same_size, lambda it: _digest(it, HEAD_BYTES, over)) if size > HEAD_BYTES else [same_size]
        for head in heads:
            for same in _split(head, lambda it: _digest(it, None, over)):
                same.sort(key=lambda x: (x[1].st_mtime, x[0]))
                groups.append({"size": size, "save": size * (len(same) - 1), "files": [_row(p, st) for p, st in same]})
    groups.sort(key=lambda g: (-g["save"], g["files"][0]["path"]))
    return {"kind": kind, "path": str(root), "groups": groups[:DUP_MAX], "partial": timed[0], "files": count}
