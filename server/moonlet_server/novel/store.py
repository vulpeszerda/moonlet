"""소설 폴더를 작품·화로 묶고(파일 이름만 읽는다), 읽던 자리를 읽고 쓴다(집주인 지시 LEADER-1507).

폴더 하나 = 작품 하나, 그 바로 아래 `NNN화 <제목>.txt` 하나 = 화 하나. 다른 파일·하위 폴더(전체 묶음·사본·설정 메모)는 보지 않는다.
화면을 열 때마다 다시 읽으므로 새 화·고친 화가 앱 업데이트 없이 보인다.

비공개: 제목·본문은 로그와 오류 글에 넣지 않는다. 앱에는 폴더 이름의 해시(work_id)만 주고 파일 경로를 받지 않는다.
"""

import hashlib
import os
import re
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from ..models import utcnow
from .models import NovelReading

EPISODE = re.compile(r"^(\d{1,6})화(?:\s+(.*?))?\s*\.txt$", re.IGNORECASE)
_WRITE = threading.Lock()  # 읽고 고쳐 쓰는 동안(다 읽은 화 합치기) 다른 기기의 저장이 끼지 않게


class NovelBlocked(Exception):
    """소설 폴더나 글을 읽지 못함(macOS 폴더 권한 등)."""


@dataclass(frozen=True)
class Episode:
    n: int
    title: str
    path: Path
    mtime: float

    @property
    def label(self) -> str:
        return f"{self.n}화 {self.title}".strip()


@dataclass(frozen=True)
class Work:
    id: str
    title: str
    episodes: tuple[Episode, ...]  # 번호 순, 하나 이상

    def episode(self, n: int) -> Episode | None:
        return next((e for e in self.episodes if e.n == n), None)


@dataclass(frozen=True)
class Progress:
    """kind: unread(안 읽음) | reading(n화 읽는 중) | fresh(끝까지 읽은 뒤 새 화가 나옴, n = 그 첫 화) | done(끝까지 읽음)."""

    kind: str
    n: int
    percent: int = 0
    fresh: int = 0


def work_id(name: str) -> str:
    return hashlib.sha256(unicodedata.normalize("NFC", name).encode()).hexdigest()[:16]


def _folders(root: str) -> list[os.DirEntry]:
    try:
        with os.scandir(root) as entries:
            return [e for e in entries if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)]
    except FileNotFoundError:
        return []
    except OSError:
        raise NovelBlocked from None


def _work(folder: os.DirEntry) -> Work | None:
    found: dict[int, Episode] = {}
    try:
        with os.scandir(folder.path) as entries:
            for e in entries:
                match = EPISODE.match(unicodedata.normalize("NFC", e.name))
                if not match or not e.is_file(follow_symlinks=False):
                    continue
                n, mtime = int(match[1]), e.stat(follow_symlinks=False).st_mtime
                if n not in found or found[n].mtime < mtime:  # 같은 번호가 둘이면 나중에 고친 것
                    found[n] = Episode(n, match[2] or "", Path(e.path), mtime)
    except OSError:
        return None  # 읽는 사이 지워진 작품 등 — 다른 작품은 그대로 보인다
    if not found:
        return None
    title = unicodedata.normalize("NFC", folder.name)
    return Work(work_id(title), title, tuple(found[n] for n in sorted(found)))


def works(root: str) -> list[Work]:
    return [w for f in _folders(root) if (w := _work(f))]


def find(root: str, wid: str) -> Work | None:
    return next((w for f in _folders(root) if work_id(f.name) == wid and (w := _work(f))), None)


def read_text(episode: Episode) -> str:
    try:
        raw = episode.path.read_bytes()
    except OSError:
        raise NovelBlocked from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def readings(session: Session, user_id: int) -> dict[str, NovelReading]:
    return {r.work: r for r in session.query(NovelReading).filter_by(user_id=user_id)}


def progress(work: Work, row: NovelReading | None) -> Progress:
    first, last = work.episodes[0].n, work.episodes[-1].n
    if row is None or row.n is None:
        return Progress("unread", first)
    if row.length > 0 and row.pos >= row.length:  # 그 화를 끝까지 읽음
        after = [e.n for e in work.episodes if e.n > row.n]
        return Progress("fresh", after[0], fresh=len(after)) if after else Progress("done", last, 100)
    if work.episode(row.n) is None:  # 읽던 화가 없어짐 → 그다음 화 처음
        return Progress("reading", next((e.n for e in work.episodes if e.n > row.n), last))
    return Progress("reading", row.n, row.pos * 100 // row.length if row.length > 0 else 0)


def by_recent(found: list[Work], rows: dict[str, NovelReading]) -> list[Work]:
    """최근에 읽은 작품 먼저, 그 뒤 안 읽은 작품을 새 화가 최근에 나온 순으로."""

    def key(w: Work):
        row = rows.get(w.id)
        read = row.at.timestamp() if row and row.n is not None and row.at else None
        return (0, -read, w.title) if read is not None else (1, -w.episodes[-1].mtime, w.title)

    return sorted(found, key=key)


def detail(work: Work, row: NovelReading | None) -> dict:
    """앱의 읽기 화면이 받는 작품 한 벌(본문 없음). place는 이어 읽을 자리 — pos == len이면 끝까지 읽은 것."""
    now = progress(work, row)
    place = {"n": now.n, "pos": 0, "snip": "", "len": 0}
    if row is not None and row.n == now.n and now.kind in ("reading", "done"):
        place |= {"pos": row.pos, "snip": row.snip, "len": row.length}
    return {
        "id": work.id, "title": work.title, "episodes": [{"n": e.n, "title": e.title} for e in work.episodes],
        "place": place, "started": now.kind != "unread", "done": list(row.done) if row else [], "marks": list(row.marks) if row else [],
    }


def _row(session: Session, user_id: int, wid: str) -> NovelReading:
    row = session.get(NovelReading, (user_id, wid))
    if row is None:
        row = NovelReading(user_id=user_id, work=wid, pos=0, snip="", length=0, done=[], marks=[])
        session.add(row)
    return row


def save_place(session: Session, user_id: int, wid: str, n: int, pos: int, snip: str, length: int, done: list[int]) -> None:
    with _WRITE:
        row = _row(session, user_id, wid)
        row.n, row.pos, row.snip, row.length, row.at = n, min(pos, length), snip, length, utcnow()
        row.done = sorted({*row.done, *done})
        session.commit()


def save_mark(session: Session, user_id: int, wid: str, mark: dict, on: bool) -> list[dict]:
    """책갈피 하나 찍기·지우기. 같은 책갈피 = 같은 화, 같은 위치."""
    with _WRITE:
        row = _row(session, user_id, wid)
        rest = [m for m in row.marks if (m["n"], m["pos"]) != (mark["n"], mark["pos"])]
        row.marks = sorted([*rest, mark] if on else rest, key=lambda m: (m["n"], m["pos"]))
        session.commit()
        return list(row.marks)
