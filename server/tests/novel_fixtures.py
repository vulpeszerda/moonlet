"""소설 시험 자료 — 제목·본문 모두 지어낸 글이다. 진짜 소설 폴더는 읽지 않는다(conftest._no_real_novels)."""

import os
from pathlib import Path

from moonlet_server.novel import store

LIGHTHOUSE, POST, BAKERY, CLOCK = "등대지기의 겨울", "여름밤 우체국", "골목 끝 빵집", "시계탑의 고양이"
TITLES = ("첫눈", "편지 한 통", "꺼진 등불", "바다 안개", "손님")


def body(n: int, lines: int = 40) -> str:
    return "\n\n".join(f"{n}화 {i}번째 문단. 등대의 불이 꺼지자 바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다." for i in range(1, lines + 1))


def write_work(root: Path, name: str, last: int, *, first: int = 1, at: float = 1_790_000_000) -> str:
    """작품 폴더 하나. 화 n의 고친 때 = at + n초. 작품 해시를 돌려준다."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(first, last + 1):
        path = folder / f"{n:03}화 {TITLES[(n - 1) % len(TITLES)]}.txt"
        path.write_text(body(n), encoding="utf-8")
        os.utime(path, (at + n, at + n))
    return store.work_id(name)


def fill_novels(db, uid: int, root: Path) -> dict[str, str]:
    """목록 네 가지 상태: 읽는 중(70화 중 23화 41%) · 새 화 1개 · 끝까지 읽음 · 안 읽음."""
    ids = {
        "{novel-reading}": write_work(root, LIGHTHOUSE, 70),
        "{novel-fresh}": write_work(root, CLOCK, 71),
        "{novel-done}": write_work(root, BAKERY, 30),
        "{novel-unread}": write_work(root, POST, 12),
    }
    with db.open() as s:
        store.save_place(s, uid, ids["{novel-done}"], 30, 1000, "", 1000, list(range(1, 31)))
        store.save_place(s, uid, ids["{novel-fresh}"], 70, 1000, "", 1000, list(range(1, 71)))
        store.save_place(s, uid, ids["{novel-reading}"], 23, 410, "", 1000, list(range(1, 23)))
    return ids
