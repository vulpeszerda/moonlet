"""브리핑 피드 화면(LEADER-987 PR-2, UX-272 안 A) — 노드와 동작을 본다. 데이터는 news_fixtures.py."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from moonlet_server.models import User
from moonlet_server.news import feed as news_feed
from moonlet_server.news.models import NewsIssue, NewsRun, NewsRunItem, NewsSaved, NewsUserIssue, NewsUserPrefs

from news_fixtures import ISSUES, SEEN, fill_history, fill_news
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


def _heads(page):
    return [n for n in page["body"] if str(n.get("key", "")).startswith("group-")]


def _title(card):
    return next(n for n in walk(card) if n.get("type") == "text" and n.get("style", "").startswith("title_"))


def _why(card):
    return [n for n in walk(card) if n.get("type") == "text" and n["text"].startswith("왜 중요: ")]


def _texts(node):
    return [n["text"] for n in walk(node) if n.get("type") == "text"]


def _types(node):
    return [n.get("type") for n in walk(node)]


def test_menu_is_in_media_group_pinned_to_bar(env):
    # 하단 막대 미디어 스튜디오 자리(집주인 지시 LEADER-1033 "이 메뉴를 미디어 스튜디오 대신 탭에서 보이게해", UX-298)
    client, owner, *_ = _setup(env)
    me = client.get("/api/me", headers=owner).json()
    news = next(f for f in me["menus"] if f["key"] == "news")
    assert news["title"] == "브리핑" and news["group"] == "media" and news.get("pin") == 3


def test_feed_layout(env):
    client, owner, db, uid, data = _setup(env)
    page = _screen(client, owner)
    assert page["title"] == "브리핑" and page["bg"] == "bg_grouped"
    assert not _violations(page), _violations(page)
    head, notice, chips_node = page["body"][:3]
    # 머리 줄: 회차 시각 · 새 소식 N · 업데이트 N, 누르면 회차 고르기 시트
    assert head["type"] == "row" and head["height"] == 40 and head["click"]["type"] == "sheet"
    assert _texts(head)[1] == "· 새 소식 6 · 업데이트 2" and _texts(head)[0].endswith(":00 기준")
    # 실패 줄: 마지막 회차가 한도로 실패하면. 길면 두 줄로 내려가게 남은 폭을 다 쓴다(한 줄로 자르지 않음)
    assert _texts(notice) == [f"{_texts(notice)[0].split(' 회차')[0]} 회차를 Claude 한도로 못 만들었어요 · 지난 회차를 보여 드려요"]
    assert notice["children"][1]["weight"] == 1 and "max_lines" not in notice["children"][1]
    # 관점 칩 여섯(짧은 글) + 안 읽은 새 소식 수(LEADER-1000), 키는 구성 파일 키. 국내 셋 중 하나는 이미 읽음
    # 부동산은 LEADER-999 — 이 회차엔 소식이 없어 수가 붙지 않는다
    # 칩 숫자 = 맨 위 새 기사(new) 수(LEADER-1033 — update·same은 세지 않는다)
    assert [(o["value"], o["label"]) for o in chips_node["options"]] == [
        ("all", "전체 6"), ("kr_econ", "국내 1"), ("world_econ", "해외 2"), ("ai", "AI 1"), ("android", "안드로이드 2"),
        ("real_estate", "부동산")]
    assert chips_node["action"] == {"type": "call", "name": "filter", "args": {}}
    # 관점이 늘어도 한 줄, 넘친 칩은 옆으로 밀기(UP-289 안 B)
    assert chips_node["id"] == "p" and chips_node["style"] == "scroll"
    cards = _cards(page)
    assert len(cards) == len(ISSUES)
    # 맨 위 묶음 1~5번째 큰 카드(제목 title_large), 그 뒤와 지난 묶음은 작은 카드(title_medium)
    styles = [_title(c)["style"] for c in cards]
    assert styles == ["title_large"] * 5 + ["title_medium"] * 4
    # 맨 위 묶음: 새 소식(점수순) → 업데이트(점수순), 그 아래 지난 묶음 — LEADER-1101
    order = [int(c["key"].removeprefix("news-")) for c in cards]
    ids = data["issues"]
    assert order == [ids[i] for i in (0, 2, 3, 4, 5, 7)] + [ids[1], ids[6]] + [ids[SEEN]]
    # 하일라이트: 맨 위 묶음 새 소식만 옅은 파랑 카드(tinted) + 메타 줄 맨 앞 "새 소식"(흰 알약)
    assert [c.get("variant") for c in cards] == ["tinted"] * 6 + [None] * 3
    fresh_badges = [[n for n in walk(c) if n.get("type") == "badge" and n["text"] == "새 소식"] for c in cards]
    assert [len(b) for b in fresh_badges] == [1] * 6 + [0] * 3
    assert fresh_badges[0][0] == {"type": "badge", "text": "새 소식", "color": "surface"}
    # 읽은 카드는 제자리 — 제목만 흐리고 메타 줄 끝 "읽음"(바탕은 그대로)
    read = [i for i, c in enumerate(cards) if _title(c).get("color") == "text_muted"]
    assert read == [3, 8] and [i for i, c in enumerate(cards) if any(t.endswith(" · 읽음") for t in _texts(c))] == read
    # 지난 묶음 머리: 새 소식 수는 그 회차에 처음 실린 셋(둘은 업데이트로 위로 올라갔다). 맨 위 묶음은 머리가 없다
    [group] = _heads(page)
    at = page["body"].index(group)
    assert page["body"][at + 1] is cards[8] and group["key"] == f"group-{data['older']}" and group["padding"][0] == "md"
    assert _texts(group)[0].split()[-1].endswith(":00") and _texts(group)[1] == "새 소식 3"
    assert "load_more" not in [n["type"] for n in page["body"]]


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
    # 왜 중요 한 줄: 제목 아래, 요약 위, 옛 두 문장 글은 첫 문장만(UP-328 A). [더보기]는 없다
    assert texts[2] == "왜 중요: 변동금리 대출 이자가 당분간 내려가지 않고 달러로 사는 물건 값도 올라요." and texts[3] == ISSUES[0][3]
    assert _why(first)[0] == {"type": "text", "text": texts[2], "style": "body_medium", "font_weight": "semibold", "max_lines": 3}
    assert "disclosure" not in _types(first)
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
    assert not _why(one)  # why 없음 → 줄 없음

    upd = by_title[ISSUES[1][1]]  # 한은 — 판이 올라 '업데이트'
    assert _texts(upd)[2] == f"바뀐 점: {ISSUES[1][7]}"  # 제목 바로 아래
    # 새 기사 묶음 아래로 내려가 작은 카드 — 메타 줄 = 배지 + 관점 줄
    meta = next(n for n in walk(upd) if n.get("type") == "row" and (n.get("children") or [{}])[0].get("type") == "badge")
    assert meta["children"][0] == {"type": "badge", "text": "업데이트", "color": "accent_soft"}
    assert not any(n.get("type") == "badge" and n["text"] == "업데이트" for n in walk(by_title[ISSUES[0][1]]))

    small_no_photo = by_title[ISSUES[7][1]]  # 6위 넘어 작은 카드, 사진 없음
    top = small_no_photo["children"][0]
    assert [c["type"] for c in top["children"]] == ["column"]
    small_photo = next(c for c in cards.values() if c["children"][0]["type"] == "row" and len(c["children"][0]["children"]) == 2)
    pic = small_photo["children"][0]["children"][1]
    assert (pic["width"], pic["height"], pic["radius"]) == (88, 88, "md")
    # 작은 카드의 왜 중요 줄은 제목·사진 줄 아래 전체 폭(사진 옆 칸이 아니다)
    small = by_title[ISSUES[6][1]]
    assert small["children"][0]["type"] == "row" and not _why(small["children"][0])
    assert small["children"][1]["text"].startswith("왜 중요: 회사에서") and small["children"][1]["max_lines"] == 3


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
    # 고른 관점에 카드가 하나도 없을 때만 빈 화면
    page = _screen(client, owner, p="real_estate")
    assert any(n.get("type") == "empty_state" and n["text"] == "아직 부동산 소식이 없어요" for n in page["body"])
    # 칩을 바꾸면 첫 쪽부터
    page = _act(client, owner, "filter", params={"p": "ai", "pages": "3"}, form={"p": "all"})[0]["screen"]
    assert page["params"] == {"p": "all"}


def test_pick_run_sheet(env):
    client, owner, db, uid, data = _setup(env)
    page = _screen(client, owner)
    rows = page["body"][0]["click"]["body"][0]["children"]
    assert [r["supporting"] for r in rows] == ["Claude 한도로 못 만들었어요", "새 소식 6 · 업데이트 2", "새 소식 3"]
    assert rows[0]["enabled"] is False and "action" not in rows[0]
    assert rows[1]["trailing"]["type"] == "icon" and "trailing" not in rows[2]
    # 고르면 그 회차부터 아래로 이어 본다 — 첫 쪽부터
    effects = _act(client, owner, "pick_run", params={"pages": "2"}, run=data["older"])
    page = effects[0]["screen"]
    assert page["params"] == {"run": str(data["older"])}
    assert {c["key"] for c in _cards(page)} == {f"news-{data['issues'][i]}" for i in (1, 6, SEEN)} and not _heads(page)
    assert not any("못 만들었어요" in t for t in _texts(page))  # 지난 회차를 고르면 실패 줄은 없다
    # 찾은 새 이슈 수는 기록이 있는 회차만
    with db.open() as s:
        s.get(NewsRun, data["run"]).stats = {"perspectives": {"ai": {"new_issues": 80}, "kr_econ": {"new_issues": 7}}}
        s.get(NewsRun, data["failed"]).error_kind = "bug"
        s.commit()
    rows = _screen(client, owner)["body"][0]["click"]["body"][0]["children"]
    assert [r["supporting"] for r in rows] == ["못 만들었어요", "새 소식 6 · 업데이트 2 · 찾은 새 이슈 87", "새 소식 3"]


def test_read_card_stays_in_place(env):
    client, owner, db, uid, data = _setup(env)
    first, upd = data["issues"][0], data["issues"][1]
    before = [c["key"] for c in _cards(_screen(client, owner))]
    # 새 소식은 읽어도 맨 위·하일라이트 그대로, 칩 숫자도 그대로(LEADER-1033). 업데이트도 제자리(LEADER-1101)
    assert _act(client, owner, "read", issue=first) == []
    _act(client, owner, "read", issue=upd)
    page = _screen(client, owner)
    cards = {c["key"]: c for c in _cards(page)}
    assert list(cards) == before
    assert cards[f"news-{first}"]["variant"] == "tinted" and _title(cards[f"news-{first}"])["color"] == "text_muted"
    assert next(n for n in page["body"] if n and n.get("type") == "chips")["options"][0]["label"] == "전체 6"
    assert any(t.endswith(" · 읽음") for t in _texts(cards[f"news-{upd}"]))


def test_past_groups_and_load_more(env):
    """지난 회차 묶음이 머리 줄과 함께 이어지고, 30장씩 같은 화면 안에서 더 잇는다(빠지거나 겹치는 카드 없음)."""
    client, owner, db, uid, data = _setup(env)
    runs = fill_history(db, uid)
    total = len(ISSUES) + 6 * len(runs)
    page = _screen(client, owner)
    assert not _violations(page), _violations(page)
    first = [c["key"] for c in _cards(page)]
    assert len(first) == 30 and [h["key"] for h in _heads(page)] == [f"group-{r}" for r in [data["older"], *runs[:4]]]
    more = page["body"][-1]
    assert (more["type"], more["key"], more["params"], more["label"]) == ("load_more", "more", {"pages": "2"}, "지난 소식 더 보기")
    assert more["fallback"]["type"] == "button" and more["fallback"]["action"]["params"] == {"pages": "2"}
    second = [c["key"] for c in _cards(_screen(client, owner, pages="2"))]
    assert len(second) == total and len(set(second)) == total and second[:30] == first
    assert _screen(client, owner, pages="2")["body"][-1]["type"] != "load_more"
    # 큰 카드·옅은 파랑은 맨 위 묶음만
    page = _screen(client, owner, pages="2")
    past = _cards(page)[8:]
    assert all(_title(c)["style"] == "title_medium" and "variant" not in c for c in past)
    # 칩을 고르면 지난 묶음까지 거르고, 머리 수도 그 관점. 보일 카드가 없는 회차는 머리도 없다
    page = _screen(client, owner, p="real_estate")
    assert len(_cards(page)) == len(runs) and [h["key"] for h in _heads(page)] == [f"group-{r}" for r in runs]
    assert {_texts(h)[1] for h in _heads(page)} == {"새 소식 1"}
    # 관심 없음은 빠지고 머리 수도 준다
    _act(client, owner, "hide", issue=int(past[1]["key"].removeprefix("news-")))
    assert _texts(_heads(_screen(client, owner))[1])[1] == "새 소식 5"
    # 저장한 기사: 왜 중요 줄은 달고 읽음 표시는 달지 않는다
    read = int(past[1]["key"].removeprefix("news-"))
    _act(client, owner, "like", issue=read, liked=True)
    [card] = _cards(_screen(client, owner, "news/saved"))
    assert _why(card) and "color" not in _title(card) and not any("읽음" in t for t in _texts(card))


def test_grid_sections_for_new_app(env):
    """렌더러 43 앱: 카드를 구역마다 grid로 싼다(넓은 창 여러 열, UX-351 — 결정 UP-357). 42 이하는 지금처럼 평평하게."""
    client, owner, db, uid, data = _setup(env)
    runs = fill_history(db, uid)
    flat = _screen(client, owner)
    new = client.post("/api/ui/screen", json={"route": "news", "params": {"pages": "2"}}, headers=owner | {"X-Moonlet-UI": "43"}).json()
    assert not _violations(new), _violations(new)
    body = new["body"]
    grids = [n for n in body if n["type"] == "grid"]
    assert not [n for n in body if n["type"] == "card"]  # 카드는 모두 grid 안
    assert all((g["min_column"], g["max_columns"]) == (340, 3) for g in grids)
    # 구역: 맨 위 회차 큰 카드 5 · 작은 카드 3 · 지난 회차마다 작은 카드(머리 줄 바로 뒤)
    top, older = data["run"], data["older"]
    assert [g["key"] for g in grids] == [f"grid-{top}-big", f"grid-{top}-small", f"grid-{older}-small",
                                         *[f"grid-{r}-small" for r in runs]]
    assert [len(g["children"]) for g in grids[:3]] == [5, 3, 1]
    assert {_title(c)["style"] for c in grids[0]["children"]} == {"title_large"}
    assert {_title(c)["style"] for g in grids[1:] for c in g["children"]} == {"title_medium"}
    # 머리 줄·칩·더 보기는 grid 밖(전폭), 지난 회차 머리 줄 바로 뒤에 그 회차 grid
    types = [n["type"] for n in body]
    assert types[:3] == ["row", "row", "chips"] and types[3:5] == ["grid", "grid"]
    for i, n in enumerate(body):
        if str(n.get("key", "")).startswith("group-"):
            assert body[i + 1]["key"] == f"grid-{n['key'].removeprefix('group-')}-small"
    # 카드 순서·key는 평평한 화면과 같다(load_more로 더 받은 쪽까지)
    old = client.post("/api/ui/screen", json={"route": "news", "params": {"pages": "2"}}, headers=owner | {"X-Moonlet-UI": "42"}).json()
    assert [c["key"] for g in grids for c in g["children"]] == [c["key"] for c in _cards(old)]
    assert not [n for n in old["body"] if n["type"] == "grid"] and _cards(flat)


def test_group_label():
    from moonlet_server.ui.screens.news import group_label
    now = datetime(2026, 11, 25, 3, 0)  # 25일 12:00 KST
    assert [group_label(t, now) for t in (datetime(2026, 11, 24, 22), datetime(2026, 11, 24, 14), datetime(2026, 11, 20, 14))] == [
        "오늘 07:00", "어제 23:00", "11/20 23:00"]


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
    """새 성공 회차 하나: items = [(관점, state, 판, 읽은 판 또는 None, 관심 없음)]. 이슈 id 목록을 돌려준다.
    update·same 이슈는 앞선 회차(20시간 전)에도 실어 둔다 — 새 소식은 처음 실린 회차로 정한다(LEADER-1101)."""
    now = datetime.now(UTC).replace(tzinfo=None).replace(minute=0, second=0, microsecond=0) + timedelta(hours=slot_hours)
    ids = []
    with db.open() as s:
        run = NewsRun(slot_at=now, started_at=now, status="ok")
        past = NewsRun(slot_at=now - timedelta(hours=20), started_at=now - timedelta(hours=20), status="ok")
        s.add_all([run, past])
        s.flush()
        for rank, (persp, state, version, read, hidden) in enumerate(items, 1):
            issue = NewsIssue(perspective=persp, anchor_title=f"t{rank}", version=version, text_version=version,
                              first_seen_at=now - timedelta(hours=20), last_progress_at=now, last_article_at=now)
            s.add(issue)
            s.flush()
            s.add(NewsRunItem(run_id=run.id, issue_id=issue.id, rank=rank, score=10, perspective=persp, state=state))
            if state != "new":
                s.add(NewsRunItem(run_id=past.id, issue_id=issue.id, rank=rank, score=10, perspective=persp, state="new"))
            if read is not None or hidden:
                s.add(NewsUserIssue(user_id=uid, issue_id=issue.id, read_at=now if read is not None else None,
                                    read_version=read or 0, hidden=hidden))
            ids.append(issue.id)
        s.commit()
    return ids


def test_new_counts_rule(env):
    """'새 기사' 정의(LEADER-1033·1101): 보이는 회차에 처음 실렸고 관심 없음이 아닌 것. 읽어도 줄지 않고, 앞서 실린 것은 세지 않는다."""
    client, owner, db, uid, data = _setup(env)
    ids = _add_run(db, uid, [
        ("ai", "new", 1, None, False), ("ai", "new", 1, None, False), ("ai", "new", 1, 1, False),  # new 3, 하나 읽음 → 셋 다 셈
        ("ai", "update", 3, None, False),  # 업데이트는 새 기사가 아니다
        ("ai", "same", 1, None, False), ("ai", "same", 1, None, False),  # 이어 온 소식 → 안 셈
    ])
    assert news_feed.new_counts(db, uid) == {"ai": 3}
    news_feed.mark_read(db, uid, ids[0])
    assert news_feed.new_counts(db, uid) == {"ai": 3}  # 읽어도 그대로
    news_feed.set_hidden(db, uid, ids[1], True)
    assert news_feed.new_counts(db, uid) == {"ai": 2}
    assert news_feed.new_counts(db, uid + 1) == {"ai": 3}  # 관심 없음은 사람마다
    # 피드: 맨 위 3개가 new(점수순), 하나를 읽어도 맨 위·접히지 않음
    from moonlet_server.news.config import DEFAULT_CONFIG
    feed = news_feed.build_feed(db, uid + 1, DEFAULT_CONFIG)
    assert [c["state"] for c in feed["items"]][:4] == ["new"] * 3 + ["update"] and feed["fresh"] == {"ai": 3}
    # 지난 회차(fixture 회차)를 고르면 그 회차 기준, 실패 회차 번호면 마지막 성공 회차
    assert sum(news_feed.new_counts(db, uid, data["run"]).values()) == 6
    assert news_feed.new_counts(db, uid, data["failed"]) == {"ai": 2}
    assert news_feed.new_counts(db, uid, data["older"]) == {"kr_econ": 2, "ai": 1}


def test_new_mark_on_until_opened(env):
    """메뉴 "N"(결정 UP-299 A): 마지막 성공 회차에 새 기사가 있고 그 회차 뒤로 브리핑을 안 열었으면 켜짐 — 열면 꺼지고, 다음 회차에 new가
    있으면 다시 켜진다. 카드 읽기와는 상관없고, 회차를 골라 지난 회차를 볼 때는 끄지 않는다. new 0인 회차면 없다."""
    client, owner, db, uid, data = _setup(env)
    badges = lambda: client.get("/api/ui/badges", headers=owner).json()  # noqa: E731
    body = badges()
    assert body["new"] == ["news"] and "quiet" not in body and "news" not in body["badges"]  # 옛 숫자(quiet)는 뺐다
    for issue in data["issues"]:
        news_feed.mark_read(db, uid, issue)
    assert badges()["new"] == ["news"]  # 읽기로는 안 꺼진다
    _screen(client, owner, run=str(data["older"]))
    assert badges()["new"] == ["news"]  # 지난 회차 보기로도 안 꺼진다
    _screen(client, owner)
    assert "new" not in badges()
    _add_run(db, uid, [("ai", "same", 1, None, False)])  # new 0인 회차 → 없음
    assert "new" not in badges()
    _add_run(db, uid, [("ai", "new", 1, None, False)], slot_hours=2)  # 다음 회차에 new → 다시 켜짐
    assert badges()["new"] == ["news"]
    # 사람마다: 집주인이 열어도 다른 사람 표시는 그대로
    _screen(client, owner)
    assert news_feed.has_unopened(db, uid) is False and news_feed.has_unopened(db, uid + 1) is True


def test_chip_counts_follow_run_and_reads(env):
    client, owner, db, uid, data = _setup(env)
    labels = lambda page: [o["label"] for o in next(n for n in page["body"] if n and n.get("type") == "chips")["options"]]  # noqa: E731
    first = _cards(_screen(client, owner))[0]["key"].removeprefix("news-")
    _act(client, owner, "read", issue=int(first))  # 해외 1위(새 기사)를 읽어도 숫자는 그대로(LEADER-1033)
    assert labels(_screen(client, owner)) == ["전체 6", "국내 1", "해외 2", "AI 1", "안드로이드 2", "부동산"]
    # 회차 고르기로 지난 회차를 보면 그 회차의 수(0이면 안 붙는다)
    assert labels(_screen(client, owner, run=str(data["older"]))) == ["전체 3", "국내 2", "해외", "AI 1", "안드로이드", "부동산"]
    # 99+ — 부동산(LEADER-999) 칩에도 숫자
    _add_run(db, uid, [("real_estate", "new", 1, None, False)] * 120)
    assert labels(_screen(client, owner))[0] == "전체 99+" and labels(_screen(client, owner))[-1] == "부동산 99+"


def test_menu_row_new_mark(env):
    """'전체' 화면 브리핑 줄에 "N" 알약(count label, 렌더러 36) — 옛 렌더러에는 보내지 않는다(옛 앱은 label을 몰라 0을 그린다)."""
    client, owner, db, uid, data = _setup(env)

    def row(ui):
        page = client.post("/api/ui/screen", json={"route": "home/all", "params": {}}, headers=owner | {"X-Moonlet-UI": ui}).json()
        return next(n for n in walk(page) if n.get("type") == "list_item" and (n.get("action") or {}).get("key") == "news")

    assert [(n["value"], n["tone"], n.get("label")) for n in walk(row("36")["trailing"]) if n.get("type") == "count"] == [
        (0, "accent", "N")]
    assert not any(n.get("type") == "count" for n in walk(row("35")["trailing"]))
    assert row("36").get("supporting") is None
    _screen(client, owner)  # 브리핑을 열면 꺼진다
    assert not any(n.get("type") == "count" for n in walk(row("36")["trailing"]))
