"""브리핑 피드 홈(집주인 지시 LEADER-987 PR-2, 설계 AR-52, 화면 UX-272 안 A — 집주인 결정 UP-285). 서버 정의 화면만, 앱 배포 없음.

카드 데이터는 news/feed.py(8단계 사람별 반영)가 만든다. 이 파일은 그 값을 디스커버 꼴 카드로 그린다.
- 1~5위 큰 카드(사진 위 · 제목 · 요약 · 더보기), 6위부터 작은 카드(글 왼쪽 · 88dp 사진 오른쪽). 관점 칩을 고르면 그 관점 안에서 다시 1~5위.
- 칩·회차 고름은 화면 params(p · run)로 들고 다니고, 고르면 제자리에서 다시 그린다(화면을 쌓지 않는다).
- 카드를 누르면 읽음으로 남기고 브라우저로 연다 — 다음에 열면 '이미 본 소식'에 접힌다(상세 화면은 ② PR-3·4).
- ♡·관심 없음·출처 덜 보기는 기록만 한다(점수 반영은 ④ PR-7).
"""

import zlib
from datetime import UTC, datetime, timedelta, timezone

from ...news import feed as news_feed
from ...news.config import config_path, load_config
from ..nodes import (
    avatar, badge, box, call, card, chips, column, copy, disclosure, empty_state, icon, icon_button, icon_item, image, keyed,
    list_item, navigate, open_url, reload, row, screen, sheet, text, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
BIG = 5  # 큰 카드 수(관점 안 1~5위)
# 칩 글은 짧게 — 다섯 칩이 360dp 한 줄에 들어가게(UX-272). 카드의 관점 줄은 구성 파일의 이름(국내경제 등) 그대로.
CHIP_LABELS = {"kr_econ": "국내", "world_econ": "해외", "ai": "AI", "android": "안드로이드"}
MIN_RENDERER = 21  # sheet·disclosure(12) · copy(5) · key(21)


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


def run_label(slot_at: datetime, now: datetime) -> str:
    """회차 이름 — 오늘이면 "07:00 기준", 어제면 "어제 23:00 기준", 그 전이면 "11/20 23:00 기준"."""
    at = slot_at.replace(tzinfo=UTC).astimezone(KST)
    days = (now.replace(tzinfo=UTC).astimezone(KST).date() - at.date()).days
    prefix = "" if days <= 0 else "어제 " if days == 1 else f"{at.month}/{at.day} "
    return f"{prefix}{at:%H}:00 기준"


def _counts(new: int, update: int) -> str:
    return f"새로 {new}" + (f" · 업데이트 {update}" if update else "")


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
             _ago(c["published_at"], now)]
    return " · ".join(p for p in parts if p)


def _read(c: dict) -> list:
    return [call("read", issue=c["issue_id"])] + ([open_url(c["url"])] if c["url"] else [])


def _same_story_sheet(c: dict, now: datetime) -> dict:
    rows = [list_item(a["title"], supporting=" · ".join(p for p in (a["name"], _ago(a["published_at"], now)) if p),
                      leading=avatar(a["name"], _seed(a["source"]), size="s"),
                      action=[call("read", issue=c["issue_id"]), open_url(a["url"])])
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


def _bottom(c: dict, now: datetime) -> dict:
    """카드 아랫줄: 출처 묶음 · ♡ · 링크 복사 · ⋮(UX-272 5절)."""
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
                      spacing="xs", align="center", weight=1, click=_same_story_sheet(c, now))
    liked = c["liked"]
    return row(
        outlets,
        icon_button("favorite" if liked else "favorite_border", call("like", issue=c["issue_id"], liked=not liked),
                    description="저장", color="text" if liked else "text_muted"),
        c["url"] and icon_button("link", copy(c["url"], "링크를 복사했어요"), description="링크 복사", color="text_muted"),
        icon_button("more_vert", _more_sheet(c), description="더 보기", color="text_muted"),
        height=48, padding=["none", "xs", "none", "lg"], align="center",
    )


def _update_badge(c: dict):
    return (c["state"] == "update" or c["updated"]) and badge("업데이트", color="accent_soft")


def _changed(c: dict):
    return (c["state"] == "update" or c["updated"]) and c["changed"] and text(
        f"바뀐 점: {c['changed']}", style="body_small", color="text_muted", max_lines=2)


def _meta_line(c: dict, meta: str):
    up = _update_badge(c)
    line = text(meta, style="label_medium", color="text_muted", max_lines=1)
    return row(up, line, spacing="xs", align="center") if up else line


def big_card(c: dict, labels: dict, now: datetime, all_view: bool) -> dict:
    photo = c["image"] and box(
        image(c["image"], scale="crop", aspect=1.78, width="fill", description=c["title"]),
        c["source"] and box(badge(c["source"], color="surface"), padding="md"),
        align="top_start", width="fill",
    )
    meta = _meta(c, labels, now, all_view, with_source=not c["image"])
    more = c["why"] and disclosure(
        "더보기", text(c["why"], style="body_medium"),
        _foreign(c["original_title"]) and c["original_title"] != c["title"]
        and text(f"원제: {c['original_title']}", style="label_medium", color="text_muted"),
    )
    body = column(
        _meta_line(c, meta),
        text(c["title"], style="title_large", font_weight="bold", max_lines=3),
        _changed(c),
        c["summary"] and text(c["summary"], style="body_medium", color="text_muted", max_lines=3),
        more,
        padding=["md", "lg", "none", "lg"], spacing="xs",
    )
    return keyed(card(photo, body, _bottom(c, now), padding="none", spacing="none", click=_read(c)), f"news-{c['issue_id']}")


def small_card(c: dict, labels: dict, now: datetime, all_view: bool) -> dict:
    meta = _meta(c, labels, now, all_view, with_source=not c["image"])
    words = column(
        _meta_line(c, meta),
        text(c["title"], style="title_medium", font_weight="semibold", max_lines=3),
        _changed(c),
        weight=1, spacing="xs",
    )
    top = row(words, c["image"] and image(c["image"], scale="crop", width=88, height=88, radius="md", description=c["title"]),
              spacing="md", padding=["md", "lg", "none", "lg"], align="top")
    return keyed(card(top, _bottom(c, now), padding="none", spacing="none", click=_read(c)), f"news-{c['issue_id']}")


# ---- 화면 ----


def _next_slot(cfg: dict, now: datetime) -> str:
    hour = now.replace(tzinfo=UTC).astimezone(KST).hour
    slots = sorted(cfg.get("slots") or [7])
    return f"{next((h for h in slots if h > hour), slots[0]):02d}:00"


def _run_sheet(ctx: UiContext, current: int | None, now: datetime) -> dict:
    rows = []
    for r in news_feed.recent_runs(_db(ctx)):
        ok = r["status"] == "ok"
        rows.append(list_item(
            run_label(r["slot_at"], now), supporting=_counts(r["new"], r["update"]) if ok else "못 만들었어요",
            trailing=r["id"] == current and icon("check", color="accent") or None,
            action=ok and call("pick_run", run=r["id"]) or None, enabled=None if ok else False,
            color=None if ok else "text_muted",
        ))
    return sheet("회차 고르기", card(*rows, padding="none"))


def _menu_sheet(ctx: UiContext) -> dict:
    n = news_feed.saved_count(_db(ctx), ctx.user.id)
    return sheet("브리핑", card(icon_item("저장한 기사", "favorite", f"{n}개", navigate("news/saved"), more=True), padding="none"))


def _perspective(ctx: UiContext, cfg: dict) -> str:
    p = ctx.params.get("p", "all")
    return p if p in cfg["perspectives"] else "all"


def _run_param(ctx: UiContext) -> int | None:
    try:
        return int(ctx.params["run"]) if ctx.params.get("run") else None
    except ValueError:
        return None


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
    data = news_feed.build_feed(_db(ctx), ctx.user.id, cfg, _run_param(ctx))
    actions = [icon_button("more_vert", _menu_sheet(ctx), description="메뉴")]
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
        text(f"{data['notice']} · 지난 회차를 보여 드려요", style="body_small", color="text_muted"),
        spacing="xs", align="center",
    )
    options = [("all", "전체")] + [(k, CHIP_LABELS.get(k, labels[k])) for k in cfg["perspectives"]]
    filt = chips("p", options, p, action=call("filter"))
    all_view = p == "all"
    items = [c for c in data["items"] if all_view or c["perspective"] == p]
    cards = [(big_card if i < BIG else small_card)(c, labels, now, all_view) for i, c in enumerate(items)]
    seen = [c for c in data["seen"] if all_view or c["perspective"] == p]
    seen_card = seen and card(disclosure(f"이미 본 소식 {len(seen)}개", *[
        list_item(c["title"], supporting=" · ".join(x for x in (c["source"], labels.get(c["perspective"])) if x), action=_read(c))
        for c in seen]), padding="none")
    empty = not items and not seen and empty_state(
        "newspaper", f"이 회차엔 {labels[p]} 소식이 없어요" if p in labels else "이 회차엔 소식이 없어요")
    return screen("브리핑", head, notice, filt, *cards, seen_card, empty, actions=actions, bg="bg_grouped")


@ui_screen("news/saved")
def saved(ctx: UiContext) -> dict:
    if ctx.client_version < MIN_RENDERER:
        return _old_app()
    cfg = _cfg(ctx)
    labels = _labels(cfg)
    now = _now()
    cards = [small_card(c, labels, now, True) for c in news_feed.saved_cards(_db(ctx), ctx.user.id, cfg)]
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


@ui_action("news", "pick_run")
def pick_run(ctx: UiContext) -> None:
    ctx.params["run"] = str(ctx.int_arg("run"))


@_both("read")
def read(ctx: UiContext) -> list:
    """카드 누름 — 읽음만 남긴다. 화면은 그대로 두고(브라우저가 열린다) 다음에 열 때 '이미 본 소식'으로."""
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
