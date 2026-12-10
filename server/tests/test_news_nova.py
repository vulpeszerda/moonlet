"""브리핑 ③ PR-5(집주인 지시 LEADER-987, 설계 AR-52 4·5절, 화면 UX-274): 노바 두 팩(`news` 구성 상의 · `news.article` 기사 토론)과
브리핑 홈 앱 바 [노바](렌더러 34 icon_button glyph="nova", 집주인만)."""

from datetime import timedelta

from sqlalchemy import select

from moonlet_server import nova_packs
from moonlet_server.news import feed
from moonlet_server.news.models import NewsArticle, NewsRun, NewsUserIssue, NewsUserPrefs

from news_fixtures import ISSUES
from test_api import login
from test_cc import FAMILY
from test_news_article import _screen, _setup
from test_nova import engine
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

R34 = {"X-Moonlet-UI": "34"}
R33 = {"X-Moonlet-UI": "33"}
NOVA_BUTTON = {"type": "navigate", "route": "chat/new", "params": {"scope": "nova", "target": "news"}}


def test_two_packs_found_by_target_head():
    news = nova_packs.pack("news")
    # ③ PR-6: 브리핑 홈 노바는 구성 쓰기 + tf 창구(엔진이 대상 정확히 news에만 허락)
    assert (news.menu, news.label, news.tools, news.greeting) == (
        "news", "브리핑", nova_packs.NEWS_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS, "브리핑을 어떻게 꾸릴지 함께 정해요")
    assert "update_config" in news.prompt and "초안" in news.prompt and "owner_said" in news.prompt
    art = nova_packs.pack("news.article:1:u1")  # 기사 토론은 tf 창구만(LEADER-1176) — 기사 찾기·구성 쓰기는 없다
    assert art.own_tools == () and art.tools == nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
    assert "- 도구는 없다" not in art.prompt and "moonlet_tf" in art.prompt and "owner_said" in art.prompt
    assert nova_packs.pack("news.article:12:u3").menu == nova_packs.ARTICLE  # `:` 앞부분으로 — news 팩과 섞이지 않는다
    assert nova_packs.pack("news.articles") is None and nova_packs.pack("newsx") is None
    griffin = nova_packs.pack("admin.cc")  # 그리핀 팩 그대로
    assert griffin.label == "그리핀" and griffin.tools == nova_packs.NOVA_READ_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS


def _actions(page):
    return page["actions"]


def test_home_nova_button_owner_and_renderer_34_only(env):
    client, owner, db, uid, data = _setup(env)
    acts = _actions(_screen(client, owner, ui=R34))
    assert [a["type"] for a in acts] == ["icon_button", "icon_button"]
    nova, more = acts
    assert (nova["glyph"], nova["description"], nova["action"]) == ("nova", "노바에게 묻기", NOVA_BUTTON)
    assert "color" not in nova and nova["path"]  # 물들이지 않음 · 모르는 앱용 path만 실린다
    assert more["description"] == "메뉴"  # 노바가 [⋮] 바로 왼쪽
    # 렌더러 33 앱은 [⋮]만(한 색 대체 그림을 보내지 않는다)
    assert [a["description"] for a in _actions(_screen(client, owner, ui=R33))] == ["메뉴"]
    # 빈 회차 화면도 같은 actions
    with db.open() as s:
        for r in s.scalars(select(NewsRun)):
            s.delete(r)
        s.commit()
    empty = _screen(client, owner, ui=R34)
    assert [a.get("glyph") for a in empty["actions"]] == ["nova", None]


def test_home_nova_button_hidden_for_family(env):
    client, owner, *_ = _setup(env)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    r = client.post("/api/ui/screen", json={"route": "news", "params": {}}, headers=family | R34)
    if r.status_code == 200:  # 가족이 브리핑을 볼 수 있으면 [⋮]만
        assert [a["description"] for a in r.json()["actions"]] == ["메뉴"]
    else:
        assert r.status_code == 403


def _harness(client, owner, e, target, cid):
    r = client.post("/api/cc/sessions", json={"text": "안녕", "cid": cid, "backend": "claude", "scope": "nova", "target": target},
                    headers=owner)
    assert r.status_code == 200, r.text
    return [c for c in e.calls if c[0] == "create_session"][-1][4]["harness"]


def test_article_context_has_other_articles_capped(env):
    client, owner, db, uid, data = _setup(env)
    e = engine(client)
    world = data["issues"][0]  # 출처 4곳(CNBC·BBC·Guardian·Reuters 신호만) — 대표는 BBC
    with db.open() as s:
        arts = list(s.scalars(select(NewsArticle).where(NewsArticle.issue_id == world)))
        for a in arts:
            if not a.signal_only:
                a.body = f"[{a.source} 본문]" + "가" * 6990 + "끝까지" + "나" * 100
        base = arts[0]
        for n in range(5):  # 다른 기사를 7개 넘게 — 최대 6개만
            s.add(NewsArticle(url=f"https://news.example/more/{n}", source="cnbc", perspective="world_econ", title=f"추가 기사 {n}",
                              published_at=base.published_at - timedelta(hours=n + 1), fetched_at=base.fetched_at,
                              body=f"[추가 {n} 본문]", issue_id=world))
        s.commit()
    h = _harness(client, owner, e, nova_packs.article_target(world, uid), "a1")
    prompt = h["prompt"]
    assert h["tools"] == list(nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS) and "브리핑 메뉴" in prompt and ISSUES[0][1] in prompt
    head, others = prompt.split("## 같은 소식의 다른 기사")
    assert "[bbc_biz 본문]" in head and "[bbc_biz 본문]" not in others  # 대표 기사는 위에, 다른 기사에서 빠진다
    assert others.count("\n### ") == feed.OTHER_MAX
    assert "[cnbc 본문]" in others and "[guardian_biz 본문]" in others  # 본문 있는 것 먼저
    assert "끝까지" not in others and "가" * (feed.OTHER_CHARS - len("[cnbc 본문]")) in others  # 각 6천 자
    assert "[추가 0 본문]" in others and "[추가 4 본문]" not in others  # 그다음 최신 순 · 신호 기사(글 없음)는 빠진다
    assert "Reuters" not in others


def test_news_pack_context_and_owner_only(env):
    client, owner, db, uid, data = _setup(env)
    e = engine(client)
    with db.open() as s:
        run = s.get(NewsRun, data["run"])
        run.stats = {"perspectives": {"ai": {"articles": 31, "dropped_articles": 4, "new_issues": 5, "passed": 9, "kept": 9, "groups": 12}},
                     "by_perspective": {"ai": 7}}
        run.sources = {"hn": {"ok": True, "items": 30}, "anthropic": {"ok": False, "error": "HTTP 503", "fail_streak": 4,
                                                                      "warn": "4회차 이어 실패"}}
        s.add(NewsUserIssue(user_id=uid, issue_id=data["issues"][2], liked=True, skipped=2))
        s.add(NewsUserPrefs(user_id=uid, muted_sources=["mt"]))
        s.commit()
    d = client.get("/api/cc/new", params={"scope": "nova", "target": "news"}, headers=owner).json()
    assert (d["title"], d["subtitle"]) == ("노바", "브리핑")
    assert d["greeting"]["note"].startswith("브리핑을 어떻게 꾸릴지 함께 정해요")
    h = _harness(client, owner, e, "news", "n1")
    p = h["prompt"]
    assert h["tools"] == list(nova_packs.NEWS_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS) and p.startswith(nova_packs.NEWS_PROMPT)
    assert "## 지금 구성(config.json)" in p and "연합뉴스 경제" in p and '"min_score": 5.0' in p
    recent = p.split("## 최근 회차")[1].split("## 피드백 집계")[0]
    assert recent.count('"status"') == 3  # 최근 3회차(실패 회차 포함)
    assert '"status": "failed"' in recent and "limit: You've hit your limit" in recent
    # 찾은 새 이슈 수와 실제 실린 새 소식 수(LEADER-1101 "현재 집계에서 확인할 수 없다")
    assert ('"ai": {"articles": 31, "dropped_articles": 4, "new_issues": 5, "passed": 9, "kept": 9, "shown": 7, "new_shown": 1}' in recent
            and "groups" not in recent)
    assert '"id": "anthropic", "error": "HTTP 503", "warn": "4회차 이어 실패"' in recent and '"hn"' not in recent
    fb = p.split("## 피드백 집계")[1]
    assert '"ai": {"liked": 1, "hidden": 0, "skipped": 2, "read": 0}' in fb and '"muted_sources": {"mt": 1}' in fb
    # 대상은 정확히 news만 · 가족은 못 연다
    assert client.get("/api/cc/new", params={"scope": "nova", "target": "news:x"}, headers=owner).status_code == 400
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    assert client.get("/api/cc/new", params={"scope": "nova", "target": "news"}, headers=family).status_code == 403
    # 가족은 쓰기 도구·tf 창구를 실은 하네스로 대화를 열지도 못한다(서버는 집주인일 때만 싣는다)
    before = len(e.calls)
    r = client.post("/api/cc/sessions", json={"text": "안녕", "cid": "f1", "backend": "claude", "scope": "nova", "target": "news"},
                    headers=family)
    assert r.status_code == 403 and len(e.calls) == before
