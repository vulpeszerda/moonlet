"""브리핑 피드 화면(LEADER-987 PR-2, UX-272 안 A) — 노드와 동작을 본다. 데이터는 news_fixtures.py."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from moonlet_server.models import User
from moonlet_server.news import config as news_config
from moonlet_server.news import feed as news_feed
from moonlet_server.news.models import NewsIssue, NewsRun, NewsRunItem, NewsSaved, NewsUserIssue, NewsUserPrefs

from news_fixtures import ISSUES, SEEN, fill_news
from test_api import OWNER, login
from test_ui import walk
from test_ui_design_tokens import _violations
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

UI = {"X-Moonlet-UI": "32"}


def _setup(env):
    client, _ = env
    owner = login(client, OWNER)
    db = client.app.state.db
    with db.open() as s:
        uid = s.scalar(select(User.id).where(User.email == OWNER))
    return client, owner, db, uid, fill_news(db, uid)


def _screen(client, headers, route="news", **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | UI)
    assert r.status_code == 200, r.text
    return r.json()


def _act(client, headers, name, route="news", params=None, **args):
    body = {"route": route, "params": params or {}, "action": name, "args": args, "form": args.pop("form", {})}
    r = client.post("/api/ui/action", json=body, headers=headers | UI)
    assert r.status_code == 200, r.text
    return r.json()["effects"]


def _cards(page):
    return [n for n in page["body"] if n.get("type") == "card" and str(n.get("key", "")).startswith("news-")]


def _texts(node):
    return [n["text"] for n in walk(node) if n.get("type") == "text"]


def _types(node):
    return [n.get("type") for n in walk(node)]


def test_menu_is_in_media_group_without_pin(env):
    client, owner, *_ = _setup(env)
    me = client.get("/api/me", headers=owner).json()
    news = next(f for f in me["menus"] if f["key"] == "news")
    assert news["title"] == "브리핑" and news.get("pin") is None


def test_feed_layout(env):
    client, owner, db, uid, data = _setup(env)
    page = _screen(client, owner)
    assert page["title"] == "브리핑" and page["bg"] == "bg_grouped"
    assert not _violations(page), _violations(page)
    head, notice, chips_node = page["body"][:3]
    # 머리 줄: 회차 시각 · 새로 N · 업데이트 N, 누르면 회차 고르기 시트
    assert head["type"] == "row" and head["height"] == 40 and head["click"]["type"] == "sheet"
    assert _texts(head)[1] == "· 새로 7 · 업데이트 2" and _texts(head)[0].endswith(":00 기준")
    # 실패 줄: 마지막 회차가 실패하면
    assert _texts(notice) == [f"{_texts(notice)[0].split(' 회차')[0]} 회차를 못 만들었어요 · 지난 회차를 보여 드려요"]
    # 관점 칩 여섯(짧은 글) + 안 읽은 새 소식 수(LEADER-1000), 키는 구성 파일 키. 국내 셋 중 하나는 이미 읽음
    # 부동산은 LEADER-999 — 이 회차엔 소식이 없어 수가 붙지 않는다
    assert [(o["value"], o["label"]) for o in chips_node["options"]] == [
        ("all", "전체 8"), ("kr_econ", "국내 2"), ("world_econ", "해외 2"), ("ai", "AI 2"), ("android", "안드로이드 2"),
        ("real_estate", "부동산")]
    assert chips_node["action"] == {"type": "call", "name": "filter", "args": {}}
    cards = _cards(page)
    assert len(cards) == len(ISSUES) - 1  # 하나는 이미 본 소식
    # 1~5위 큰 카드(제목 title_large), 6위부터 작은 카드(title_medium)
    styles = [next(n["style"] for n in walk(c) if n.get("type") == "text" and n.get("style", "").startswith("title_")) for c in cards]
    assert styles == ["title_large"] * 5 + ["title_medium"] * 3
    # 이미 본 소식은 접힌 줄 하나
    seen = page["body"][-1]
    assert seen["type"] == "card" and seen["children"][0]["title"] == "이미 본 소식 1개"
    assert seen["children"][0]["children"][0]["headline"] == ISSUES[SEEN][1]


def test_big_card_parts(env):
    client, owner, *_ = _setup(env)
    first = _cards(_screen(client, owner))[0]
    photo, words, bottom = first["children"]
    assert first["padding"] == "none" and first["spacing"] == "none"
    assert [c["type"] for c in first["click"]] == ["call", "open_url"] and first["click"][0]["name"] == "read"
    # 사진 + 왼쪽 위 출처 알약
    assert photo["type"] == "box" and photo["align"] == "top_start"
    assert photo["children"][0]["aspect"] == 1.78 and photo["children"][0]["scale"] == "crop"
    # 대표 기사 = 본문 있고 신뢰도가 가장 높은 BBC(구성 trust 0.5 > CNBC 0.3)
    assert photo["children"][1] == {"type": "box", "children": [{"type": "badge", "text": "BBC 비즈니스", "color": "surface"}],
                                    "padding": "md"}
    texts = _texts(words)
    assert texts[0].startswith("해외경제 · ") and texts[0].endswith("전")  # '전체'에서는 관점 + 시간
    assert texts[1] == ISSUES[0][1]
    # 더보기 = 왜 중요한가 + 해외 기사 원제
    more = next(n for n in walk(words) if n.get("type") == "disclosure")
    assert more["title"] == "더보기" and [n["text"] for n in more["children"]] == [ISSUES[0][4], f"원제: {ISSUES[0][2]}"]
    # 아랫줄: 출처 셋 + "+1"(4곳) · ♡ · 링크 복사 · ⋮
    outlets, heart, link, more_btn = bottom["children"]
    assert bottom["height"] == 48
    assert [n["type"] for n in outlets["children"]] == ["avatar"] * 3 + ["text"] and outlets["children"][3]["text"] == "+1"
    assert all(0 <= n["seed"] < 2 ** 31 for n in outlets["children"][:3])
    assert outlets["click"]["type"] == "sheet" and outlets["click"]["title"] == "같은 소식 4곳"
    sheet_rows = outlets["click"]["body"][0]["children"]
    assert len(sheet_rows) == 4 and sheet_rows[0]["supporting"].startswith("BBC 비즈니스 · ")  # 대표 기사 먼저, 신호 기사도 싣는다
    assert any(r["supporting"].startswith("Reuters(구글 뉴스)") for r in sheet_rows)
    assert heart["action"]["name"] == "like" and heart["action"]["args"]["liked"] is True and heart["color"] == "text_muted"
    assert link["action"] == {"type": "copy", "text": first["click"][1]["url"], "message": "링크를 복사했어요"}
    items = more_btn["action"]["body"][0]["children"]
    assert [i["headline"] for i in items] == ["관심 없음", "BBC 비즈니스 덜 보기"]


def test_edge_cards(env):
    """출처 1곳(+N 없음) · 사진 없는 큰·작은 카드 · 업데이트 배지와 바뀐 점."""
    client, owner, *_ = _setup(env)
    cards = {c["key"]: c for c in _cards(_screen(client, owner))}
    by_title = {_texts(c)[1]: c for c in cards.values()}  # [관점 줄, 제목, …] — 업데이트 배지는 text가 아니라 badge

    one = by_title[ISSUES[2][1]]  # Anthropic — 출처 1곳, 사진 없음, 큰 카드
    assert "image" not in _types(one) and "box" not in _types(one["children"][0])
    assert _texts(one)[0].startswith("Anthropic · AI · ")  # 사진이 없으면 출처를 관점 줄 앞에
    bottom = one["children"][-1]
    assert _types(bottom["children"][0]).count("avatar") == 1 and "click" not in bottom["children"][0]
    assert not any(t.startswith("+") for t in _texts(bottom))
    assert not any(n.get("type") == "disclosure" for n in walk(one))  # why 없음 → 더보기 없음

    upd = by_title[ISSUES[1][1]]  # 한은 — 판이 올라 '업데이트'
    assert _texts(upd)[2] == f"바뀐 점: {ISSUES[1][7]}"  # 제목 바로 아래
    meta = upd["children"][1]["children"][0]  # [사진, 글 묶음, 아랫줄] — 글 묶음 첫 줄 = 배지 + 관점 줄
    assert meta["type"] == "row" and meta["children"][0] == {"type": "badge", "text": "업데이트", "color": "accent_soft"}
    assert not any(n.get("type") == "badge" and n["text"] == "업데이트" for n in walk(by_title[ISSUES[0][1]]))

    small_no_photo = by_title[ISSUES[7][1]]  # 6위 넘어 작은 카드, 사진 없음
    top = small_no_photo["children"][0]
    assert [c["type"] for c in top["children"]] == ["column"]
    small_photo = next(c for c in cards.values() if c["children"][0]["type"] == "row" and len(c["children"][0]["children"]) == 2)
    pic = small_photo["children"][0]["children"][1]
    assert (pic["width"], pic["height"], pic["radius"]) == (88, 88, "md")


def test_filter_redraws_in_place_and_reranks(env):
    client, owner, db, uid, data = _setup(env)
    effects = _act(client, owner, "filter", form={"p": "ai"})
    assert [e["type"] for e in effects] == ["render"]
    page = effects[0]["screen"]
    assert page["params"] == {"p": "ai"} and page["route"] == "news"
    cards = _cards(page)
    assert len(cards) == 2
    # 관점 안에서 다시 1위가 큰 카드, 관점 줄은 시간만
    assert _texts(cards[0])[0].startswith("Anthropic · ") and "AI ·" not in _texts(cards[0])[0]
    assert next(n for n in walk(cards[0]) if n.get("style", "").startswith("title_"))["style"] == "title_large"
    # 고른 관점에 소식이 없으면 빈 화면(카드가 없는 앞 회차)
    page = _screen(client, owner, p="ai", run=str(data["older"]))
    assert any(n.get("type") == "empty_state" and n["text"] == "이 회차엔 AI 소식이 없어요" for n in page["body"])


def test_pick_run_sheet(env):
    client, owner, db, uid, data = _setup(env)
    page = _screen(client, owner)
    rows = page["body"][0]["click"]["body"][0]["children"]
    assert [r["supporting"] for r in rows] == ["못 만들었어요", "새로 7 · 업데이트 2", "새로 0"]
    assert rows[0]["enabled"] is False and "action" not in rows[0]
    assert rows[1]["trailing"]["type"] == "icon" and "trailing" not in rows[2]
    effects = _act(client, owner, "pick_run", run=data["older"])
    page = effects[0]["screen"]
    assert page["params"] == {"run": str(data["older"])}
    assert not _cards(page) and any(n.get("type") == "empty_state" for n in page["body"])
    assert not any("못 만들었어요" in t for t in _texts(page))  # 지난 회차를 고르면 실패 줄은 없다


def test_read_moves_card_to_seen(env):
    client, owner, db, uid, data = _setup(env)
    first = data["issues"][0]
    assert _act(client, owner, "read", issue=first) == []
    page = _screen(client, owner)
    assert f"news-{first}" not in [c["key"] for c in _cards(page)]
    assert page["body"][-1]["children"][0]["title"] == "이미 본 소식 2개"


def test_like_hide_mute_and_saved(env):
    client, owner, db, uid, data = _setup(env)
    first, second = data["issues"][:2]
    effects = _act(client, owner, "like", issue=first, liked=True)
    assert [e["type"] for e in effects] == ["toast", "reload"] and effects[0]["message"] == "저장했어요"
    _act(client, owner, "like", issue=second, liked=True)
    card = next(c for c in _cards(_screen(client, owner)) if c["key"] == f"news-{first}")
    heart = card["children"][-1]["children"][1]
    assert heart["color"] == "text" and heart["action"]["args"]["liked"] is False
    # 저장한 기사: 저장한 시각 최근 순, 작은 카드
    saved = _screen(client, owner, "news/saved")
    assert saved["title"] == "저장한 기사" and [c["key"] for c in _cards(saved)] == [f"news-{second}", f"news-{first}"]
    assert "⋮" not in str(saved) and not _violations(saved)
    # 메뉴 시트의 개수
    menu = _screen(client, owner)["actions"][0]["action"]["body"][0]["children"][0]
    assert menu["headline"] == "저장한 기사" and menu["supporting"] == "2개" and menu["action"]["route"] == "news/saved"
    effects = _act(client, owner, "like", route="news/saved", issue=second, liked=False)
    assert effects[0]["message"] == "저장을 뺐어요"
    assert [c["key"] for c in _cards(_screen(client, owner, "news/saved"))] == [f"news-{first}"]
    # 관심 없음 → 빠지고, 실행 취소로 돌아온다
    effects = _act(client, owner, "hide", issue=first)
    assert effects[0]["message"] == "피드에서 뺐어요" and effects[0]["action"]["command"]["name"] == "unhide"
    assert f"news-{first}" not in [c["key"] for c in _cards(_screen(client, owner))]
    _act(client, owner, "unhide", issue=first)
    assert f"news-{first}" in [c["key"] for c in _cards(_screen(client, owner))]
    # 출처 덜 보기 → 기록, 실행 취소
    effects = _act(client, owner, "mute_source", source="cnbc", label="CNBC")
    assert effects[0]["message"] == "CNBC를 덜 보여요" and effects[0]["action"]["command"]["name"] == "unmute_source"
    effects = _act(client, owner, "mute_source", source="anthropic", label="연합뉴스 경제")
    with db.open() as s:
        assert s.get(NewsUserPrefs, uid).muted_sources == ["cnbc", "anthropic"]
        assert {x.issue_id for x in s.scalars(select(NewsSaved))} == {first}
        assert s.get(NewsUserIssue, (uid, first)).liked is True
    _act(client, owner, "unmute_source", source="cnbc")
    with db.open() as s:
        assert s.get(NewsUserPrefs, uid).muted_sources == ["anthropic"]


def test_particle():
    from moonlet_server.ui.screens.news import _object_particle
    assert [_object_particle(n) for n in ("CNBC", "연합뉴스 경제", "Guardian 비즈니스", "한국경제(구글 뉴스)", "9to5Google 앱")] == [
        "를", "를", "를", "를", "을"]


def test_empty_before_first_run_and_old_app(env):
    client, _ = env
    owner = login(client, OWNER)
    page = _screen(client, owner)
    assert [n["type"] for n in page["body"]] == ["empty_state"] and page["body"][0]["text"].startswith("첫 브리핑은 ")
    old = client.post("/api/ui/screen", json={"route": "news", "params": {}}, headers=owner | {"X-Moonlet-UI": "12"}).json()
    assert old["body"][0]["text"] == "앱을 업데이트하면 브리핑을 볼 수 있어요"


def _add_run(db, uid, items, slot_hours=1):
    """새 성공 회차 하나: items = [(관점, state, 판, 읽은 판 또는 None, 관심 없음)]. 이슈 id 목록을 돌려준다."""
    now = datetime.now(UTC).replace(tzinfo=None).replace(minute=0, second=0, microsecond=0) + timedelta(hours=slot_hours)
    ids = []
    with db.open() as s:
        run = NewsRun(slot_at=now, started_at=now, status="ok")
        s.add(run)
        s.flush()
        for rank, (persp, state, version, read, hidden) in enumerate(items, 1):
            issue = NewsIssue(perspective=persp, anchor_title=f"t{rank}", version=version, first_seen_at=now,
                              last_progress_at=now, last_article_at=now)
            s.add(issue)
            s.flush()
            s.add(NewsRunItem(run_id=run.id, issue_id=issue.id, rank=rank, score=10, perspective=persp, state=state))
            if read is not None or hidden:
                s.add(NewsUserIssue(user_id=uid, issue_id=issue.id, read_at=now if read is not None else None,
                                    read_version=read or 0, hidden=hidden))
            ids.append(issue.id)
        s.commit()
    return ids


def test_new_counts_rule(env):
    """LEADER-1000·UX-278 '신규' 정의: new·update 중 지금 판을 안 읽었고 관심 없음이 아닌 것. same은 세지 않는다."""
    client, owner, db, uid, data = _setup(env)
    ids = _add_run(db, uid, [
        ("ai", "new", 1, None, False), ("ai", "new", 1, None, False), ("ai", "new", 1, 1, False),  # new 3, 하나 읽음
        ("ai", "update", 3, 2, False),  # 읽었지만 판이 올라감 → 셈
        ("ai", "same", 1, None, False), ("ai", "same", 1, None, False),  # 이어 온 소식 → 안 셈
    ])
    assert news_feed.new_counts(db, uid) == {"ai": 3}
    assert news_feed.new_counts(db, uid + 1) == {"ai": 4}  # 사람마다(다른 사람은 읽은 것이 없다 — new 3 + update 1)
    news_feed.set_hidden(db, uid, ids[0], True)
    assert news_feed.new_counts(db, uid) == {"ai": 2}
    news_feed.mark_read(db, uid, ids[3])
    assert news_feed.new_counts(db, uid) == {"ai": 1}
    # 지난 회차(fixture 회차)를 고르면 그 회차 기준, 실패 회차 번호면 마지막 성공 회차
    assert sum(news_feed.new_counts(db, uid, data["run"]).values()) == 8
    assert news_feed.new_counts(db, uid, data["failed"]) == {"ai": 1}
    assert news_feed.new_counts(db, uid, data["older"]) == {}


def test_chip_counts_follow_run_and_reads(env):
    client, owner, db, uid, data = _setup(env)
    labels = lambda page: [o["label"] for o in next(n for n in page["body"] if n and n.get("type") == "chips")["options"]]  # noqa: E731
    first = _cards(_screen(client, owner))[0]["key"].removeprefix("news-")
    _act(client, owner, "read", issue=int(first))  # 해외 1위를 읽으면 해외·전체가 1 준다
    assert labels(_screen(client, owner)) == ["전체 7", "국내 2", "해외 1", "AI 2", "안드로이드 2"]
    # 회차 고르기로 빈 지난 회차를 보면 숫자가 없다(0이면 안 붙는다)
    assert labels(_screen(client, owner, run=str(data["older"]))) == ["전체", "국내", "해외", "AI", "안드로이드"]
    # 99+ · 구성에 새 관점을 넣으면 코드 수정 없이 그 칩에도 숫자
    settings = client.app.state.settings
    cfg = news_config.load_config(news_config.config_path(settings))
    cfg["perspectives"]["real_estate"] = {"label": "부동산", "weight": 1.0}
    news_config.save_config(news_config.config_path(settings), cfg)
    _add_run(db, uid, [("real_estate", "new", 1, None, False)] * 120)
    assert labels(_screen(client, owner))[0] == "전체 99+" and labels(_screen(client, owner))[-1] == "부동산 99+"


def test_menu_row_and_quiet_badge(env):
    """'전체' 화면 브리핑 줄에 파랑 알약, /badges는 quiet에만 — 폰 하단 막대 '전체' 합에 안 더한다(UX-278)."""
    client, owner, db, uid, data = _setup(env)
    body = client.get("/api/ui/badges", headers=owner).json()
    assert body["quiet"] == {"news": 8} and "news" not in body["badges"]
    page = _screen(client, owner, "home/all")
    row = next(n for n in walk(page) if n.get("type") == "list_item" and (n.get("action") or {}).get("key") == "news")
    assert [(n["value"], n["tone"]) for n in walk(row["trailing"]) if n.get("type") == "count"] == [(8, "accent")]
    assert row.get("supporting") is None
    for issue in data["issues"]:
        news_feed.mark_read(db, uid, issue)
    assert "quiet" not in client.get("/api/ui/badges", headers=owner).json()  # 0이면 칸이 없다
    row = next(n for n in walk(_screen(client, owner, "home/all")) if n.get("type") == "list_item"
               and (n.get("action") or {}).get("key") == "news")
    assert not any(n.get("type") == "count" for n in walk(row["trailing"]))
