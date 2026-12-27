"""소설(집주인 지시 LEADER-1507, 첫 화면 안 A): 작품 목록 → 화 목록 → 이어 읽기.

목록 두 화면만 여기서 그린다. 읽기(novel/read)는 앱 화면이고 데이터는 routers/novel.py가 준다 — 여기 있는 novel/read는 그 화면을
모르는 앱이 열었을 때의 안내뿐이다. 작품·화 제목은 오류 글(서버 로그에 남는다)에 넣지 않는다.
"""

from typing import Any

from ...novel import store
from ...novel.models import NovelReading
from ..compat import GRID_RENDERER
from ..nodes import Node, button, card, disclosure, empty_state, grid, keyed, list_item, navigate, row, screen, text
from ..registry import UiContext, UiError, ui_screen

GROUP = 10  # 화 목록 한 묶음


@ui_screen("novel")
def novel(ctx: UiContext) -> dict[str, Any]:
    try:
        found = store.works(ctx.app.state.settings.novel_dir)
    except store.NovelBlocked:
        raise UiError("소설 폴더를 열지 못했어요") from None
    if not found:
        return screen("소설", empty_state("auto_stories", "아직 쓴 소설이 없어요"), bg="bg_grouped")
    rows = store.readings(ctx.session, ctx.user.id)
    cards = [keyed(_card(w, store.progress(w, rows.get(w.id))), w.id) for w in store.by_recent(found, rows)]
    return screen("소설", *([grid(*cards)] if ctx.client_version >= GRID_RENDERER else cards), bg="bg_grouped")


def _card(work: store.Work, now: store.Progress) -> Node:
    last = work.episodes[-1].n
    read, episodes = navigate("novel/read", work=work.id), navigate("novel/work", work=work.id)
    status, label, action = {
        "unread": (f"{last}화까지 · 아직 안 읽음", "처음부터 읽기", read),
        "reading": (f"{last}화까지 · {now.n}화 {now.percent}% 읽는 중", f"이어 읽기 · {now.n}화", read),
        "fresh": (f"{last}화까지 · 새 화 {now.fresh}개", f"이어 읽기 · {now.n}화", read),
        "done": (f"{last}화까지 다 읽음", "화 목록", episodes),
    }[now.kind]
    return card(
        text(work.title, style="title_medium", font_weight="semibold", max_lines=2),
        text(status, style="body_small", color="text_muted"),
        button(label, action, variant="tonal", width="fill"),
        spacing="sm", click=episodes,
    )


def _find(ctx: UiContext) -> store.Work:
    try:
        work = store.find(ctx.app.state.settings.novel_dir, ctx.params.get("work", ""))
    except store.NovelBlocked:
        raise UiError("소설 폴더를 열지 못했어요") from None
    if work is None:
        raise UiError("이 소설을 찾지 못했어요")
    return work


@ui_screen("novel/work")
def novel_work(ctx: UiContext) -> dict[str, Any]:
    work = _find(ctx)
    row_ = ctx.session.get(NovelReading, (ctx.user.id, work.id))
    now, done = store.progress(work, row_), set(row_.done if row_ else ())
    label = {"unread": "처음부터 읽기", "reading": f"이어 읽기 · {now.n}화 {now.percent}%", "fresh": f"이어 읽기 · {now.n}화"}.get(now.kind)
    groups: dict[int, list[store.Episode]] = {}
    for e in work.episodes:
        groups.setdefault(max(e.n - 1, 0) // GROUP, []).append(e)
    return screen(
        work.title,
        label and button(label, navigate("novel/read", work=work.id), width="fill"),
        card(*(_group(work, g, episodes, now, done) for g, episodes in groups.items()), spacing="none"),
        bg="bg_grouped",
    )


def _group(work: store.Work, g: int, episodes: list[store.Episode], now: store.Progress, done: set[int]) -> Node:
    first, last = g * GROUP + 1, min(g * GROUP + GROUP, work.episodes[-1].n)
    title = f"{first}~{last}화" if first < last else f"{last}화"
    here = any(e.n == now.n for e in episodes)
    reading = here and now.kind == "reading"
    side = "읽는 중" if reading else "다 읽음" if all(e.n in done for e in episodes) else None
    head = row(text(title, style="title_small", weight=1), side and text(side, style="body_small", color="text_muted"),
               spacing="sm", align="center", width="fill", padding=["md", "none"])
    # 앱은 open을 처음 그릴 때만 본다. 읽고 돌아와 읽던 묶음이 바뀌었으면 새 줄로 그려 펼쳐지게 key에 펼침을 넣는다.
    return keyed(disclosure(title, *(_line(work, e, now, done) for e in episodes), head=head, open=here or None), f"g{g}{'o' if here else ''}")


def _line(work: store.Work, e: store.Episode, now: store.Progress, done: set[int]) -> Node:
    reading = now.kind == "reading" and e.n == now.n
    trailing = (text(f"{now.percent}%", style="body_small", color="accent") if reading
                else text("✓ 읽음", style="body_small", color="text_muted") if e.n in done else None)
    return list_item(e.label, trailing=trailing, action=navigate("novel/read", work=work.id, n=e.n), color="accent" if reading else None)


@ui_screen("novel/read")
def novel_read(ctx: UiContext) -> dict[str, Any]:
    """앱 화면이 대신 그린다. 그 화면을 모르는 앱에만 이 안내가 보인다."""
    _find(ctx)
    return screen("소설", empty_state("auto_stories", "앱을 업데이트하면 여기서 이어 읽을 수 있어요"), bg="bg_grouped")
