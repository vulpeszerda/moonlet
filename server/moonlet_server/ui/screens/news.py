"""브리핑 피드 홈(집주인 지시 LEADER-987 PR-2, 설계 AR-52, 화면 UX-272 안 A — 집주인 결정 UP-285). 서버 정의 화면만, 앱 배포 없음.

카드 데이터는 news/feed.py(8단계 사람별 반영)가 만든다. 이 파일은 그 값을 디스커버 꼴 카드로 그린다.
이어지는 피드(LEADER-1101, UX-320 · 결정 UP-328~331): 맨 위 회차 묶음(새 소식 → 업데이트) 아래로 지난 회차 묶음이 머리 줄과 함께 이어진다.
- 맨 위 묶음의 1~5번째만 큰 카드(사진 위 · 제목 · 왜 중요 · 요약), 나머지와 지난 묶음은 작은 카드(글 왼쪽 · 88dp 사진 오른쪽 · 아래 왜 중요).
  관점 칩을 고르면 지난 묶음까지 그 관점만, 그 안에서 다시 1~5번째.
- 칩·회차 고름·쪽은 화면 params(p · run · pages)로 들고 다니고, 고르면 제자리에서 다시 그린다(화면을 쌓지 않는다). 칩·회차를 바꾸면 첫 쪽부터.
  끝까지 내리면 load_more가 news_feed.LIMIT장씩 더 잇는다.
- 맨 위 묶음의 새 소식은 옅은 파랑 카드 + "새 소식"으로 — 읽어도 다음 회차까지 그대로(LEADER-1033, UX-298).
  브리핑을 열면(회차 고름 없이) 메뉴 "N" 표시가 꺼진다(news_user_open).
- 카드를 누르면 읽음으로 남기고 브라우저로 연다 — 읽은 카드는 제자리에서 제목이 흐려지고 "읽음"이 붙는다.
  렌더러 33 앱(② PR-3·4, UX-273)은 앱 안 기사 상세(news/article — 웹뷰 + 노바 바텀시트, 앱 네이티브 화면)로 간다.
  "같은 소식 N곳" 줄도 33부터 그 기사(a)를 기사 상세로 연다(LEADER-1101).
  카드 공유 자리도 33부터 기기 공유 시트(share), 카드가 1초 넘게 보이고 안 눌리면 지나침(seen → news_user_issue.skipped).
- ♡·관심 없음·출처 덜 보기는 기록만 한다(점수 반영은 ④ PR-7).
"""

import re
import zlib
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import urlparse

from ... import nova_packs
from ...news import feed as news_feed
from ...news import translate as news_translate
from ...news.config import config_path, load_config
from ..nodes import (
    avatar, badge, box, button, call, card, chips, column, copy, empty_state, grid, icon, icon_button, icon_item, image, keyed,
    list_item, load_more, navigate, open_url, reload, row, screen, share, sheet, text, toast,
)
from ..compat import GLYPH_RENDERER, GRID_RENDERER, NEW_MARK_RENDERER, SEGMENTS_RENDERER
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
BIG = 5  # 큰 카드 수(맨 위 회차 묶음의 1~5번째)
# 칩 글은 짧게 — 다섯 칩이 360dp 한 줄에 들어가게(UX-272). 카드의 관점 줄은 구성 파일의 이름(국내경제 등) 그대로.
CHIP_LABELS = {"kr_econ": "국내", "world_econ": "해외", "ai": "AI", "android": "안드로이드", "real_estate": "부동산"}
MIN_RENDERER = 21  # sheet(12) · copy(5) · key·load_more(21)
ARTICLE_RENDERER = 33  # 기사 상세 앱 화면(news/article) · 명령 share · 속성 seen(② PR-3·4)
ARTICLE_ROUTE = "news/article"
URL_MAX = 2048  # 노바 대화 속 링크(u) 주소 길이 — news_articles.url과 같다
SEEN_MAX = 300  # 한 번에 받는 지나침 수


def _cfg(ctx: UiContext) -> dict:
    return load_config(config_path(ctx.app.state.settings))


def _db(ctx: UiContext):
    return ctx.app.state.db


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _ago(at: datetime | None, now: datetime) -> str | None:
    if at is None:
        return None
    minutes = max(1, int((now - at).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}분 전"
    if minutes < 24 * 60:
        return f"{minutes // 60}시간 전"
    return f"{minutes // (24 * 60)}일 전"


def _day(at: datetime, now: datetime) -> str:
    days = (now.replace(tzinfo=UTC).astimezone(KST).date() - at.date()).days
    return "오늘" if days <= 0 else "어제" if days == 1 else f"{at.month}/{at.day}"


def run_label(slot_at: datetime, now: datetime) -> str:
    """회차 이름 — 오늘이면 "07:00 기준", 어제면 "어제 23:00 기준", 그 전이면 "11/20 23:00 기준"."""
    at = slot_at.replace(tzinfo=UTC).astimezone(KST)
    day = _day(at, now)
    return f"{'' if day == '오늘' else day + ' '}{at:%H}:00 기준"


def group_label(slot_at: datetime, now: datetime) -> str:
    """지난 묶음 머리 — "오늘 07:00" · "어제 23:00" · "11/20 23:00"."""
    at = slot_at.replace(tzinfo=UTC).astimezone(KST)
    return f"{_day(at, now)} {at:%H}:00"


def _counts(new: int, update: int, found: int | None = None) -> str:
    return (f"새 소식 {new}" + (f" · 업데이트 {update}" if update else "")
            + (f" · 찾은 새 이슈 {found}" if found is not None else ""))


def _seed(source: str | None) -> int:
    return zlib.crc32((source or "").encode()) % 1000  # 앱은 seed를 Int로 읽는다(crc32는 2^31을 넘을 수 있다)


def _object_particle(name: str) -> str:
    """'를/을' — 끝 글자가 받침 있는 한글이면 '을'."""
    last = name.strip()[-1:] or "a"
    return "을" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "를"


def _foreign(title: str | None) -> bool:
    return bool(title) and not any("가" <= ch <= "힣" for ch in title)


def _labels(cfg: dict) -> dict[str, str]:
    return {k: v.get("label", k) for k, v in cfg["perspectives"].items()}


# ---- 카드 ----


def _meta(c: dict, labels: dict, now: datetime, with_perspective: bool, with_source: bool) -> str:
    parts = [c["source"] if with_source else None, labels.get(c["perspective"]) if with_perspective else None,
             _ago(c["published_at"], now), "읽음" if c["read"] else None]
    return " · ".join(p for p in parts if p)


def _read(c: dict, detail: bool = False) -> list:
    """카드 누름: 읽음 + (렌더러 33) 앱 안 기사 상세 / (옛 앱) 브라우저."""
    if detail and c["url"]:
        return [call("read", issue=c["issue_id"]), navigate(ARTICLE_ROUTE, id=c["issue_id"])]
    return [call("read", issue=c["issue_id"])] + ([open_url(c["url"])] if c["url"] else [])


def _same_story_sheet(c: dict, now: datetime, detail: bool = False) -> dict:
    """같은 소식 줄: 읽음 + (렌더러 33) 앱 안 기사 상세 — 그 줄의 기사를 a로 싣는다(LEADER-1101) / (옛 앱) 브라우저."""
    def opened(a: dict) -> dict:
        return navigate(ARTICLE_ROUTE, id=c["issue_id"], a=a["id"]) if detail else open_url(a["url"])

    rows = [list_item(a["title"], supporting=" · ".join(p for p in (a["name"], _ago(a["published_at"], now)) if p),
                      leading=avatar(a["name"], _seed(a["source"]), size="s"),
                      action=[call("read", issue=c["issue_id"]), opened(a)])
            for a in c["articles"]]
    return sheet(f"같은 소식 {max(c['outlets'], len({a['source'] for a in c['articles']}))}곳", card(*rows, padding="none"))


def _more_sheet(c: dict) -> dict:
    name = c["source"] or "이 출처"
    return sheet("이 소식", card(
        icon_item("관심 없음", "block", "이 소식을 내 피드에서 빼요", call("hide", issue=c["issue_id"])),
        c["source_key"] and icon_item(f"{name} 덜 보기", "visibility_off", "다음 회차부터 이 출처 소식을 덜 보여요",
                                      call("mute_source", source=c["source_key"], label=name)),
        padding="none",
    ))


def _share_button(c: dict, detail: bool):
    if not c["url"]:
        return None
    if detail:  # 렌더러 33: 기기 공유 시트(UP-283 3 — ② 앱 업데이트 뒤부터)
        return icon_button("share", share(c["url"], c["title"]), description="공유", color="text_muted")
    return icon_button("link", copy(c["url"], "링크를 복사했어요"), description="링크 복사", color="text_muted")


def _bottom(c: dict, now: datetime, detail: bool = False) -> dict:
    """카드 아랫줄: 출처 묶음 · ♡ · 공유(옛 앱은 링크 복사) · ⋮(UX-272 5절)."""
    sources: list[tuple[str, str]] = []
    for a in c["articles"]:
        if a["source"] not in [s for s, _ in sources]:
            sources.append((a["source"], a["name"]))
    if len(sources) <= 1 and c["outlets"] <= 1:
        key, name = (sources[0] if sources else (c["source_key"], c["source"] or ""))
        outlets = row(avatar(name, _seed(key), size="s"), text(name, style="label_medium", color="text_muted", max_lines=1),
                      spacing="xs", align="center", weight=1)
    else:
        shown = sources[:3]
        rest = max(0, c["outlets"] - len(shown))
        outlets = row(*[avatar(n, _seed(k), size="s") for k, n in shown],
                      rest and text(f"+{rest}", style="label_medium", color="text_muted"),
                      spacing="xs", align="center", weight=1, click=_same_story_sheet(c, now, detail))
    liked = c["liked"]
    return row(
        outlets,
        icon_button("favorite" if liked else "favorite_border", call("like", issue=c["issue_id"], liked=not liked),
                    description="저장", color="text" if liked else "text_muted"),
        _share_button(c, detail),
        icon_button("more_vert", _more_sheet(c), description="더 보기", color="text_muted"),
        height=48, padding=["none", "xs", "none", "lg"], align="center",
    )


def _update_badge(c: dict):
    return (c["state"] == "update" or c["updated"]) and badge("업데이트", color="accent_soft")


def _changed(c: dict):
    return (c["state"] == "update" or c["updated"]) and c["changed"] and text(
        f"바뀐 점: {c['changed']}", style="body_small", color="text_muted", max_lines=2)


def _why(c: dict, **mod):
    """왜 중요한가 한 줄(UP-328 A) — 첫 문장만(옛 글은 두 문장일 수 있다). 없으면 줄을 그리지 않는다."""
    first = re.split(r"(?<=[.!?])\s+", (c["why"] or "").strip(), maxsplit=1)[0]
    return first and text(f"왜 중요: {first}", style="body_medium", font_weight="semibold", max_lines=3, **mod)


def _title_color(c: dict) -> str | None:
    return "text_muted" if c["read"] else None


def _fresh(c: dict) -> bool:
    """피드 맨 위 회차 묶음의 새 소식(LEADER-1033). 지난 묶음과 저장한 기사 화면 카드는 아니다."""
    return bool(c.get("fresh"))


def _meta_line(c: dict, meta: str):
    # 새 소식은 메타 줄 맨 앞 "새 소식"(업데이트 표시와 같은 자리, UX-298) — 옅은 파랑 카드 위라 흰 알약
    up = (_fresh(c) and badge("새 소식", color="surface")) or _update_badge(c)
    line = text(meta, style="label_medium", color="text_muted", max_lines=1)
    return row(up, line, spacing="xs", align="center") if up else line


def _card_node(c: dict, children: tuple, detail: bool, track: bool = True) -> dict:
    """카드 틀: 누르면 읽음 + 상세(또는 브라우저). 렌더러 33 피드는 seen(1초 넘게 보이면 지나침 후보)을 단다 — 저장한 기사 화면은 안 단다.
    새 기사는 옅은 파랑 카드(variant tinted = accent_soft, 띄움은 다른 카드와 같다 — UX-298)."""
    node = card(*children, variant="tinted" if _fresh(c) else None, padding="none", spacing="none", click=_read(c, detail),
                seen=str(c["issue_id"]) if detail and track else None)
    return keyed(node, f"news-{c['issue_id']}")


def big_card(c: dict, labels: dict, now: datetime, all_view: bool, detail: bool = False) -> dict:
    photo = c["image"] and box(
        image(c["image"], scale="crop", aspect=1.78, width="fill", description=c["title"]),
        c["source"] and box(badge(c["source"], color="surface"), padding="md"),
        align="top_start", width="fill",
    )
    meta = _meta(c, labels, now, all_view, with_source=not c["image"])
    body = column(
        _meta_line(c, meta),
        text(c["title"], style="title_large", font_weight="bold", color=_title_color(c), max_lines=3),
        _changed(c),
        _why(c),
        c["summary"] and text(c["summary"], style="body_medium", color="text_muted", max_lines=3),
        padding=["md", "lg", "none", "lg"], spacing="xs",
    )
    return _card_node(c, (photo, body, _bottom(c, now, detail)), detail)


def small_card(c: dict, labels: dict, now: datetime, all_view: bool, detail: bool = False, track: bool = True) -> dict:
    meta = _meta(c, labels, now, all_view, with_source=not c["image"])
    words = column(
        _meta_line(c, meta),
        text(c["title"], style="title_medium", font_weight="semibold", color=_title_color(c), max_lines=3),
        _changed(c),
        weight=1, spacing="xs",
    )
    # 왜 중요 줄은 사진 옆 좁은 칸이 아니라 아래 전체 폭(UX-320)
    why = _why(c, padding=["xs", "lg", "none", "lg"])
    top = row(words, c["image"] and image(c["image"], scale="crop", width=88, height=88, radius="md", description=c["title"]),
              spacing="md", padding=["md", "lg", "none", "lg"], align="top")
    return _card_node(c, (top, why, _bottom(c, now, detail)), detail, track)


# ---- 화면 ----


def _group_head(run_id: int, group: dict, now: datetime) -> dict:
    """지난 회차 묶음 머리(UP-329 A). 새 소식 수가 0이면 시각만(칩 숫자와 같은 규칙)."""
    return keyed(row(
        text(group_label(group["slot_at"], now), style="title_small", font_weight="bold"),
        group["new"] and text(f"새 소식 {group['new']}", style="body_small", color="text_muted"),
        spacing="xs", align="center", padding=["md", "none", "none", "none"],
    ), f"group-{run_id}")


def _feed_nodes(data: dict, labels: dict, now: datetime, all_view: bool, detail: bool, columns: bool = False) -> list[dict]:
    """카드들 — 맨 위 회차 묶음은 머리 없이(화면 머리 줄이 그 회차다), 지난 묶음은 머리 줄과 함께.
    columns(렌더러 43)면 구역마다 grid 하나로 싼다 — 넓은 창에서 여러 열(UX-351, 결정 UP-357): 맨 위 회차 큰 카드 · 맨 위 회차 작은 카드 ·
    지난 회차마다 작은 카드. 큰 카드와 작은 카드가 한 줄에 섞이지 않게 나눈다. 머리 줄은 grid 밖(전폭)."""
    top, at, out = data["run"]["id"], data["run"]["id"], []
    part: list[dict] = []  # 지금 구역의 카드
    part_key = ""

    def close() -> None:
        if part:
            out.extend([keyed(grid(*part), part_key)] if columns else part)
            part.clear()

    for i, c in enumerate(data["items"]):
        big = c["run_id"] == top and i < BIG
        key = f"grid-{c['run_id']}-{'big' if big else 'small'}"
        if key != part_key:
            close()
            part_key = key
        if c["run_id"] != at:
            at = c["run_id"]
            out.append(_group_head(at, data["groups"][at], now))
        c = {**c, "fresh": at == top and c["state"] == "new"}
        part.append((big_card if big else small_card)(c, labels, now, all_view, detail))
    close()
    return out


def _next_slot(cfg: dict, now: datetime) -> str:
    hour = now.replace(tzinfo=UTC).astimezone(KST).hour
    slots = sorted(cfg.get("slots") or [7])
    return f"{next((h for h in slots if h > hour), slots[0]):02d}:00"


def _run_sheet(ctx: UiContext, current: int | None, now: datetime) -> dict:
    rows = []
    for r in news_feed.recent_runs(_db(ctx), ctx.user.id):
        ok = r["status"] == "ok"
        rows.append(list_item(
            run_label(r["slot_at"], now), supporting=_counts(r["new"], r["update"], r["found"]) if ok else r["failed"],
            trailing=r["id"] == current and icon("check", color="accent") or None,
            action=ok and call("pick_run", run=r["id"]) or None, enabled=None if ok else False,
            color=None if ok else "text_muted",
        ))
    return sheet("회차 고르기", card(*rows, padding="none"))


def _menu_sheet(ctx: UiContext) -> dict:
    n = news_feed.saved_count(_db(ctx), ctx.user.id)
    pick_ai = None
    if ctx.user.is_owner:  # 기사 모음 AI 고르기(LEADER-1101 6) — 집주인만
        from . import news_ai
        pick_ai = icon_item("기사 모음 AI", "tune", news_ai.menu_line(ctx), navigate(news_ai.ROUTE), more=True)
    return sheet("브리핑", card(icon_item("저장한 기사", "favorite", f"{n}개", navigate("news/saved"), more=True), pick_ai, padding="none"))


def _with_count(label: str, n: int) -> str:
    return f"{label} {news_feed.count_label(n)}" if n else label


def _perspective(ctx: UiContext, cfg: dict) -> str:
    p = ctx.params.get("p", "all")
    return p if p in cfg["perspectives"] else "all"


def _run_param(ctx: UiContext) -> int | None:
    try:
        return int(ctx.params["run"]) if ctx.params.get("run") else None
    except ValueError:
        return None


def _pages(ctx: UiContext) -> int:
    try:
        return max(1, int(ctx.params.get("pages") or 1))
    except ValueError:
        return 1


def _nova_button(ctx: UiContext) -> list[dict]:
    """앱 바 [노바] — [⋮] 바로 왼쪽(DS 노바 버튼, UP-255). 늘 새 대화 `chat/new?scope=nova&target=news`(③ PR-5, UX-274).
    집주인만(노바 대화 길이 그리핀 권한 — 설계 1절)이고, 노바 문양을 그대로 그리는 렌더러 34 이상 앱에만(옛 앱엔 한 색 대체 그림을 보내지 않는다)."""
    if not ctx.user.is_owner or ctx.client_version < GLYPH_RENDERER:
        return []
    return [icon_button("chat", navigate("chat/new", scope=nova_packs.NOVA, target=nova_packs.NEWS), description="노바에게 묻기", glyph="nova")]


def _old_app() -> dict:
    return screen("브리핑", empty_state("newspaper", "앱을 업데이트하면 브리핑을 볼 수 있어요"), bg="bg_grouped")


@ui_screen("news")
def news(ctx: UiContext) -> dict:
    if ctx.client_version < MIN_RENDERER:
        return _old_app()
    cfg = _cfg(ctx)
    labels = _labels(cfg)
    now = _now()
    p = _perspective(ctx, cfg)
    picked_run, pages = _run_param(ctx), _pages(ctx)
    data = news_feed.build_feed(_db(ctx), ctx.user.id, cfg, picked_run, None if p == "all" else p, pages, now)
    if picked_run is None:  # 브리핑을 열었다 → 메뉴 "N"을 끈다(회차를 골라 지난 회차를 볼 때는 아니다, LEADER-1033)
        news_feed.mark_opened(_db(ctx), ctx.user.id)
    actions = [*_nova_button(ctx), icon_button("more_vert", _menu_sheet(ctx), description="메뉴")]
    run = data["run"]
    if run is None:
        return screen("브리핑", empty_state("newspaper", f"첫 브리핑은 {_next_slot(cfg, now)}에 나와요"), actions=actions, bg="bg_grouped")

    head = row(
        icon("schedule", size="s", color="text_muted"),
        text(run_label(run["slot_at"], now), style="body_medium", font_weight="semibold"),
        text(f"· {_counts(run['new'], run['update'])}", style="body_medium", color="text_muted"),
        icon("expand_more", size="s"),
        spacing="xs", align="center", height=40, click=_run_sheet(ctx, run["id"], now),
    )
    notice = run["latest"] and data["notice"] and row(
        icon("info", size="s", color="text_muted"),
        text(data["notice"], style="body_small", color="text_muted", weight=1),  # 길면 두 줄로
        spacing="xs", align="center",
    )
    # 칩 글자 끝에 맨 위 회차의 새 소식 수 — 읽어도 줄지 않는다(0이면 없음, LEADER-1033·UX-298)
    fresh = data["fresh"]
    options = [("all", _with_count("전체", sum(fresh.values())))] + [
        (k, _with_count(CHIP_LABELS.get(k, labels[k]), fresh.get(k, 0))) for k in cfg["perspectives"]]
    # 관점이 늘어도 한 줄, 넘친 칩은 옆으로 밀어 본다(집주인 결정 UP-289 안 B)
    filt = chips("p", options, p, action=call("filter"), style="scroll")
    all_view = p == "all"
    detail = ctx.client_version >= ARTICLE_RENDERER
    nodes = _feed_nodes(data, labels, now, all_view, detail, columns=ctx.client_version >= GRID_RENDERER)
    label = "지난 소식 더 보기"
    more = data["more"] and load_more("more", {"pages": pages + 1}, label, fallback=button(
        label, navigate("news", **{**ctx.params, "pages": pages + 1}), variant="text"))
    empty = not nodes and empty_state("newspaper", f"아직 {labels[p]} 소식이 없어요" if p in labels else "아직 소식이 없어요")
    return screen("브리핑", head, notice, filt, *nodes, more, empty, actions=actions, bg="bg_grouped")


@ui_screen("news/saved")
def saved(ctx: UiContext) -> dict:
    if ctx.client_version < MIN_RENDERER:
        return _old_app()
    cfg = _cfg(ctx)
    labels = _labels(cfg)
    now = _now()
    detail = ctx.client_version >= ARTICLE_RENDERER
    cards = [small_card(c, labels, now, True, detail, track=False) for c in news_feed.saved_cards(_db(ctx), ctx.user.id, cfg)]
    return screen("저장한 기사", *cards, not cards and empty_state("favorite", "♡를 누른 기사가 여기 모여요"), bg="bg_grouped",
                  topics=["news"])


# ---- 액션(피드·저장한 기사 두 화면이 같이 쓴다) ----


def _issue(ctx: UiContext) -> int:
    return ctx.int_arg("issue")


def _both(name: str):
    def register(fn):
        ui_action("news", name)(fn)
        ui_action("news/saved", name)(fn)
        return fn
    return register


@ui_action("news", "filter")
def set_filter(ctx: UiContext) -> None:
    value = ctx.text("p", "all")
    ctx.params["p"] = value if value in _cfg(ctx)["perspectives"] else "all"
    ctx.params.pop("pages", None)  # 첫 쪽부터


@ui_action("news", "pick_run")
def pick_run(ctx: UiContext) -> None:
    ctx.params.pop("pages", None)
    ctx.params["run"] = str(ctx.int_arg("run"))


@_both("read")
def read(ctx: UiContext) -> list:
    """카드 누름 — 읽음만 남긴다. 화면은 그대로 두고(기사가 열린다) 돌아올 때 앱이 다시 받아 "읽음"이 보인다."""
    news_feed.mark_read(_db(ctx), ctx.user.id, _issue(ctx))
    return []


@_both("like")
def like(ctx: UiContext) -> list:
    liked = bool(ctx.arg("liked", True))
    if not news_feed.set_liked(_db(ctx), ctx.user.id, _issue(ctx), liked):
        raise UiError("없는 소식이에요")
    return [toast("저장했어요" if liked else "저장을 뺐어요"), reload()]


@_both("hide")
def hide(ctx: UiContext) -> list:
    issue = _issue(ctx)
    if not news_feed.set_hidden(_db(ctx), ctx.user.id, issue, True):
        raise UiError("없는 소식이에요")
    return [toast("피드에서 뺐어요", action={"label": "실행 취소", "command": call("unhide", issue=issue)}), reload()]


@_both("unhide")
def unhide(ctx: UiContext) -> list:
    news_feed.set_hidden(_db(ctx), ctx.user.id, _issue(ctx), False)
    return [reload()]


@_both("mute_source")
def mute_source(ctx: UiContext) -> list:
    source = str(ctx.arg("source") or "")
    if not source:
        raise UiError("잘못된 요청입니다")
    name = str(ctx.arg("label") or source)
    news_feed.set_muted(_db(ctx), ctx.user.id, source, True)
    return [toast(f"{name}{_object_particle(name)} 덜 보여요",
                  action={"label": "실행 취소", "command": call("unmute_source", source=source)})]


@_both("unmute_source")
def unmute_source(ctx: UiContext) -> list:
    news_feed.set_muted(_db(ctx), ctx.user.id, str(ctx.arg("source") or ""), False)
    return []


@ui_action("news", "seen")
def seen(ctx: UiContext) -> list:
    """지나침(렌더러 33 seen): 피드를 떠날 때 앱이 1초 넘게 보인 카드 번호를 모아 보낸다. 읽은 카드는 세지 않는다.
    화면은 다시 그리지 않는다(떠난 화면이다). 순서에는 쓰지 않고 노바 맥락(피드백 집계)에만 쓴다(LEADER-1101)."""
    raw = ctx.arg("ids") or []
    ids = [int(x) for x in (raw if isinstance(raw, list) else [])[:SEEN_MAX] if str(x).isdigit()]
    news_feed.mark_skipped(_db(ctx), ctx.user.id, ids)
    return []


# ---- 기사 상세(② PR-3·4, UX-273 안 A — 앱 네이티브 화면) ----


def domain(url: str | None) -> str:
    """앱 바 도메인(예 `cnbc.com`) — 앞의 www.는 뗀다."""
    host = (urlparse(url or "").hostname or "").lower()
    return host.removeprefix("www.")


def _link(ctx: UiContext) -> dict | None:
    """u=<주소>: 노바 대화 속 웹 링크를 앱 안에서 연다(집주인 결정 UP-339). http·https만. 브리핑이 아는 기사면 그 기사 값(번역)도."""
    url = (ctx.params.get("u") or "").strip()
    if not url:
        return None
    try:
        parts = urlparse(url)
        ok = parts.scheme in ("http", "https") and bool(parts.hostname) and len(url) <= URL_MAX
    except ValueError:
        ok = False
    if not ok:
        raise UiError("열 수 없는 주소예요")
    found = news_feed.one_article(_db(ctx), url=url)
    return {"article_id": found and found["id"], "title": found["title"] if found else domain(url), "url": url}


def _article(ctx: UiContext) -> dict:
    """이슈의 대표 기사 값. a=<기사>면 같은 이슈의 그 기사 주소·원제·출처로 바꾼다(이슈의 제목·요약·추천 질문·노바 대상은 그대로)."""
    try:
        issue = int(ctx.params.get("id") or "")
        picked = int(ctx.params["a"]) if ctx.params.get("a") else None
    except ValueError:
        raise UiError("없는 기사예요") from None
    a = news_feed.article(_db(ctx), _cfg(ctx), issue)
    if a is None or not a["url"]:
        raise UiError("없는 기사예요")
    if picked is not None and picked != a["article_id"]:
        one = news_feed.one_article(_db(ctx), article_id=picked, issue_id=issue)
        if one is None:
            raise UiError("없는 기사예요")
        name = next((x["name"] for x in a["articles"] if x["id"] == picked), None)
        a = {**a, "article_id": one["id"], "url": one["url"], "original_title": one["title"], "source": name}
    return a


def _session(ctx: UiContext, target: str) -> int | None:
    """이 기사 노바 대화(대상 news.article:<기사>:u<사람>)의 가장 최근 열린 대화 — 같은 기사를 다시 열면 이어 간다(설계 4절). 엔진이 꺼졌으면 None."""
    from ...cc import EngineError, EngineOff
    from . import cc as cc_ui
    try:
        rows = cc_ui._engine(ctx).sessions("open", 5, scope=nova_packs.NOVA, target=target)
    except (EngineOff, EngineError):
        return None
    rows = sorted(rows, key=lambda s: s.get("updated_at") or 0, reverse=True)
    return rows[0]["id"] if rows else None


def article_data(ctx: UiContext) -> dict:
    """기사 상세 화면 값(앱이 액션 article로 받는다): 도메인 · 한국어 제목 · 원제(해외만) · 원문 주소 · 출처 · 요약 · 추천 질문 2~3개 ·
    노바(대화를 열 수 있나 — 노바 대화 길이 그리핀 권한이라 지금은 집주인만, 설계 1절) · 대상 · 이어 갈 대화 번호 ·
    원문 자리에 끼울 번역 짝(segments, 렌더러 40). 노바 대화 속 링크(u)는 이슈가 없어 id·노바가 없다."""
    link = _link(ctx)
    a = link or _article(ctx)
    foreign = _foreign(a["title"] if link else a["original_title"])
    original = a["original_title"] if not link and foreign and a["original_title"] != a["title"] else None
    nova = bool(ctx.user.is_owner) and not link
    target = None if link else nova_packs.article_target(a["issue_id"], ctx.user.id)
    ko = _translated_path(ctx, a) if foreign else None
    out = {
        "type": "article", "domain": domain(a["url"]), "title": a["title"], "original_title": original,
        # 해외 기사 번역본(LEADER-1033): url = 번역 읽기 화면, original_url = 원문(⋮ "원문 보기")
        "url": ko or a["url"], "original_url": a["url"] if ko else None, "source": a.get("source"), "summary": a.get("summary"),
        "questions": [str(q) for q in (a.get("questions") or [])][:3],
        "nova": nova, "target": target, "session": _session(ctx, target) if nova else None,
    }
    if not link:
        out["id"] = a["issue_id"]
    if ko and ctx.client_version >= SEGMENTS_RENDERER:
        out["segments"] = news_translate.translated_pairs(_db(ctx), a["article_id"])
    return out


def _translated_path(ctx: UiContext, a: dict) -> str | None:
    """번역본 읽기 화면 주소(서버 기준 상대 주소 — 앱이 지금 붙은 서버 주소로 푼다). 번역본이 없으면(유료벽·실패·아직 전) None.
    상대 주소를 푸는 앱(렌더러 36)에만 — 옛 앱은 이 값을 웹뷰에 그대로 넣어 못 여니 원문 그대로 둔다."""
    if ctx.client_version < NEW_MARK_RENDERER or not a.get("article_id"):
        return None
    if news_translate.translation(_db(ctx), a["article_id"]) is None:
        return None
    token = news_translate.link_token(ctx.app.state.settings.jwt_secret, ctx.user.id, a["article_id"])
    return news_translate.reader_path(a["article_id"], token)


@ui_screen(ARTICLE_ROUTE)
def article_screen(ctx: UiContext) -> dict:
    """기사 상세를 모르는 앱(렌더러 32 이하 — 서버가 보내지 않지만 링크·되살리기로 올 수 있다)이 그리는 SDUI 화면: 제목·요약·[원문 열기].
    렌더러 33 앱은 이 route를 앱 화면으로 그리고 값은 액션 article로 받는다(되살릴 때 열리는지만 이 화면으로 본다)."""
    a = _link(ctx) or _article(ctx)
    return screen(domain(a["url"]) or "기사", card(
        text(a["title"], style="title_large", font_weight="bold"),
        a.get("summary") and text(a["summary"], style="body_medium", color="text_muted"),
        button("원문 열기", open_url(a["url"]), icon="open_in_new"),
        spacing="md",
    ), bg="bg_grouped", topics=["news"])


@ui_action(ARTICLE_ROUTE, "article")
def article_action(ctx: UiContext) -> list:
    return [article_data(ctx)]
