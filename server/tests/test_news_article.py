"""브리핑 ② PR-3·4(집주인 지시 LEADER-987, 설계 AR-52, 화면 UX-273 안 A): 렌더러 33 앱의 카드 → 기사 상세 · 공유 · 지나침 ·
기사 상세 값(액션 article) · 기사 토론 노바 대상(news.article:<기사>:u<사람>)."""

from sqlalchemy import select

from moonlet_server import nova_packs
from moonlet_server.models import User
from moonlet_server.news import feed
from moonlet_server.news.models import NewsUserIssue
from moonlet_server.ui.screens import news as news_ui
from moonlet_server.ui.screens.news import domain

from news_fixtures import ISSUES, SEEN, fill_news
from test_api import OWNER, login
from test_cc import FAMILY
from test_nova import _nova, engine
from test_ui import walk
from test_ui_design_tokens import _violations
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

NEW = {"X-Moonlet-UI": "33"}
OLD = {"X-Moonlet-UI": "32"}


def _setup(env):
    client, _ = env
    owner = login(client, OWNER)
    db = client.app.state.db
    with db.open() as s:
        uid = s.scalar(select(User.id).where(User.email == OWNER))
    return client, owner, db, uid, fill_news(db, uid)


def _screen(client, headers, ui=NEW, route="news", **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": params}, headers=headers | ui)
    assert r.status_code == 200, r.text
    return r.json()


def _act(client, headers, name, route="news", params=None, ui=NEW, status=200, **args):
    body = {"route": route, "params": params or {}, "action": name, "args": args, "form": {}}
    r = client.post("/api/ui/action", json=body, headers=headers | ui)
    assert r.status_code == status, r.text
    return r.json().get("effects")


def _cards(page):
    return [n for n in page["body"] if n.get("type") == "card" and str(n.get("key", "")).startswith("news-")]


def _bottom_buttons(card):
    return [n for n in card["children"][-1]["children"] if n.get("type") == "icon_button"]


def test_new_app_card_opens_article_and_shares(env):
    client, owner, db, uid, data = _setup(env)
    page = _screen(client, owner)
    assert not _violations(page), _violations(page)
    cards = _cards(page)
    first = cards[0]
    issue = int(first["key"].removeprefix("news-"))
    # 누르면 읽음 + 앱 안 기사 상세(설계 5절 '② 뒤 앱은 기사 상세')
    assert first["click"] == [{"type": "call", "name": "read", "args": {"issue": issue}},
                              {"type": "navigate", "route": "news/article", "params": {"id": str(issue)}}]
    # 1초 넘게 보이면 지나침 후보(seen) — 카드마다 이슈 번호
    assert [c["seen"] for c in cards] == [c["key"].removeprefix("news-") for c in cards]
    # 공유 자리: 링크 복사 → 기기 공유 시트(UP-283 3)
    share = _bottom_buttons(first)[1]
    assert share["description"] == "공유" and share["action"]["type"] == "share"
    assert share["action"]["url"].startswith("https://news.example/") and share["action"]["title"] == ISSUES[0][1]
    # 지난 묶음의 읽은 카드도 상세로
    assert cards[-1]["key"] == f"news-{data['issues'][SEEN]}" and cards[-1]["click"][1]["route"] == "news/article"
    # 저장한 기사 화면은 상세로 가지만 지나침은 세지 않는다
    _act(client, owner, "like", issue=issue, liked=True)
    saved = _cards(_screen(client, owner, route="news/saved"))
    assert saved[0]["click"][1]["route"] == "news/article" and "seen" not in saved[0]


def test_old_app_keeps_browser_and_copy(env):
    client, owner, *_ = _setup(env)
    first = _cards(_screen(client, owner, ui=OLD))[0]
    assert [c["type"] for c in first["click"]] == ["call", "open_url"] and "seen" not in first
    assert _bottom_buttons(first)[1]["action"]["type"] == "copy"
    assert not any(n.get("type") == "share" or "seen" in n for n in walk(first) if isinstance(n, dict) and n.get("type") != "card")


def test_seen_counts_skips_but_not_read_cards(env):
    client, owner, db, uid, data = _setup(env)
    ids = data["issues"]
    unread, read = ids[0], ids[SEEN]
    assert _act(client, owner, "seen", ids=[unread, read, str(unread), "x", 999999]) == []
    with db.open() as s:
        assert s.get(NewsUserIssue, (uid, unread)).skipped == 1  # 같은 번호가 두 번 와도 한 번
        assert s.get(NewsUserIssue, (uid, read)).skipped == 0  # 읽은 카드는 세지 않는다
    # 지나침은 순서를 바꾸지 않는다(LEADER-1101)
    assert _cards(_screen(client, owner))[0]["key"] == f"news-{unread}"
    # 한 번에 300개까지 받는다(피드가 길어진다)
    assert news_ui.SEEN_MAX == 300
    # 눌러 읽으면 지나침은 지운다
    feed.mark_read(db, uid, unread)
    with db.open() as s:
        assert s.get(NewsUserIssue, (uid, unread)).skipped == 0


def test_article_values(env):
    client, owner, db, uid, data = _setup(env)
    engine(client)
    world, kr = data["issues"][0], data["issues"][1]
    [a] = _act(client, owner, "article", route="news/article", params={"id": str(world)})
    assert a["type"] == "article" and a["id"] == world
    assert a["domain"] == "news.example" and a["url"].startswith("https://news.example/bbc_biz/")  # 대표 기사(BBC) 주소
    assert (a["title"], a["original_title"]) == (ISSUES[0][1], ISSUES[0][2])  # 해외 기사는 원제
    assert a["summary"] == ISSUES[0][3] and a["source"] == "BBC 비즈니스"
    assert a["nova"] is True and a["target"] == f"news.article:{world}:u{uid}" and a["session"] is None
    [k] = _act(client, owner, "article", route="news/article", params={"id": str(kr)})
    assert k["original_title"] is None  # 국내 기사는 원제를 안 보인다
    # 추천 질문: 회차 줄에 있으면 그것(2~3개)
    with db.open() as s:
        from moonlet_server.news.models import NewsRunItem
        item = s.scalars(select(NewsRunItem).where(NewsRunItem.issue_id == world)).first()
        item.questions = ["한국 금리엔 어떤 영향?", "왜 지금 동결했나", "환율은?", "넷째"]
        s.commit()
    [a] = _act(client, owner, "article", route="news/article", params={"id": str(world)})
    assert a["questions"] == ["한국 금리엔 어떤 영향?", "왜 지금 동결했나", "환율은?"]
    # 이 기사 노바 대화가 있으면 그 번호(다시 열면 이어 간다)
    engine(client, _nova(77, "한국 금리엔 어떤 영향?", "idle", 60, target=a["target"]), _nova(78, "다른 기사", "idle", 5, target=f"news.article:{world + 1000}:u{uid}"))
    [a] = _act(client, owner, "article", route="news/article", params={"id": str(world)})
    assert a["session"] == 77
    # 없는 기사 · 옛 앱이 그리는 SDUI 화면
    _act(client, owner, "article", route="news/article", params={"id": "999999"}, status=400)
    page = _screen(client, owner, ui=OLD, route="news/article", id=str(world))
    assert page["title"] == "news.example" and not _violations(page)
    assert any(n.get("type") == "button" and n["action"]["type"] == "open_url" for n in walk(page["body"][0]))


def test_article_translated_reader(env):
    """해외 기사 번역본(LEADER-1033, 결정 UP-300 가): 번역본이 있으면 url = 번역 읽기 화면, original_url = 원문. 렌더러 36부터."""
    from datetime import datetime

    from moonlet_server.news.models import NewsArticle, NewsTranslation

    client, owner, db, uid, data = _setup(env)
    engine(client)
    world, kr, oil = data["issues"][0], data["issues"][1], data["issues"][5]
    with db.open() as s:
        rep = s.scalar(select(NewsArticle).where(NewsArticle.issue_id == world, NewsArticle.source == "bbc_biz"))
        s.add(NewsTranslation(article_id=rep.id, html="<h1>번역 제목</h1>\n<p>번역 문단</p>", ok=True, created_at=datetime(2026, 11, 24)))
        rep_id, rep_url = rep.id, rep.url
        s.commit()
    ui36 = {"X-Moonlet-UI": "36"}
    [a] = _act(client, owner, "article", route="news/article", params={"id": str(world)}, ui=ui36)
    assert a["url"].startswith(f"/api/news/article/{rep_id}/ko?t=") and a["original_url"] == rep_url
    assert a["domain"] == "news.example"  # 앱 바 제목은 원문 도메인 그대로
    # 옛 앱(상대 주소를 못 푼다) · 국내 기사 · 번역본이 없는 해외 기사(유료벽 등)는 원문 그대로, original_url 없음
    [old] = _act(client, owner, "article", route="news/article", params={"id": str(world)})
    assert old["url"] == rep_url and old["original_url"] is None
    for issue in (kr, oil):
        [b] = _act(client, owner, "article", route="news/article", params={"id": str(issue)}, ui=ui36)
        assert b["url"].startswith("https://news.example/") and b["original_url"] is None
    # 읽기 화면: 주소의 서명으로 로그인 확인(웹뷰·브라우저는 앱 로그인 머리글을 못 보낸다)
    r = client.get(a["url"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "AI가 번역했어요 · 원문은 ⋮에서" in r.text and "<p>번역 문단</p>" in r.text
    assert "font:16px/1.6" in r.text and "prefers-color-scheme: dark" in r.text
    assert "color-scheme:dark" in client.get(a["url"] + "&theme=dark").text
    token = a["url"].split("?t=")[1]
    assert client.get(f"/api/news/article/{rep_id}/ko").status_code == 401  # 서명 없음
    assert client.get(f"/api/news/article/{rep_id + 1}/ko?t={token}").status_code == 401  # 다른 기사
    assert client.get(f"/api/news/article/{rep_id}/ko?t=x{token}").status_code == 401  # 깨진 서명
    # 서명은 API 로그인에 못 쓴다(세션 토큰과 다른 열쇠)
    assert client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_reader_is_the_only_framable_path(env):
    """번역 읽기 화면만 Moonlet 웹(CORS 허용 주소)이 끼울 수 있다 — 거절 응답·다른 경로는 DENY 그대로(LEADER-1101)."""
    from datetime import datetime

    from moonlet_server.news.models import NewsArticle, NewsTranslation

    client, owner, db, uid, data = _setup(env)
    engine(client)
    with db.open() as s:
        rep = s.scalar(select(NewsArticle).where(NewsArticle.issue_id == data["issues"][0], NewsArticle.source == "bbc_biz"))
        s.add(NewsTranslation(article_id=rep.id, html="<p>번역</p>", ok=True, created_at=datetime(2026, 11, 26)))
        s.commit()
    [a] = _act(client, owner, "article", route="news/article", params={"id": str(data["issues"][0])}, ui={"X-Moonlet-UI": "36"})
    h = client.get(a["url"]).headers
    origins = " ".join(client.app.state.settings.cors_origin_list)
    assert "x-frame-options" not in h and h["content-security-policy"] == f"frame-ancestors {origins}"
    for path in (a["url"].split("?")[0], "/health", "/api/me", "/api/news/article/1"):
        assert client.get(path).headers["x-frame-options"] == "DENY", path


def test_article_segments_from_renderer_40(env):
    """원문 자리에 끼울 짝(segments)은 렌더러 40부터. 다른 값은 옛 앱과 똑같다. 짝 표가 생기기 전 번역은 빈 목록(읽기 화면)."""
    from datetime import datetime

    from moonlet_server.news.models import NewsArticle, NewsTranslation, NewsTranslationPairs

    client, owner, db, uid, data = _setup(env)
    engine(client)
    world, kr = data["issues"][0], data["issues"][1]
    at = datetime(2026, 11, 26)
    with db.open() as s:
        rep = s.scalar(select(NewsArticle).where(NewsArticle.issue_id == world, NewsArticle.source == "bbc_biz"))
        s.add(NewsTranslation(article_id=rep.id, html="<p>번역</p>", ok=True, created_at=at))
        rep_id = rep.id
        s.commit()

    def get(ui, issue=world):
        [a] = _act(client, owner, "article", route="news/article", params={"id": str(issue)}, ui={"X-Moonlet-UI": ui})
        return {**a, "url": a["url"].split("?t=")[0]}  # 서명은 부를 때마다 시각이 다르다

    assert get("40")["segments"] == []
    with db.open() as s:
        s.add(NewsTranslationPairs(article_id=rep_id, pairs=[{"h": "1a", "ko": "번역"}], created_at=at))
        s.commit()
    old, new = get("39"), get("40")
    assert "segments" not in old and new.pop("segments") == [{"h": "1a", "ko": "번역"}] and new == old
    assert "segments" not in get("40", kr)  # 국내 기사


def test_article_picks_one_of_the_same_story(env):
    """a = 같은 소식의 그 기사: 주소·출처가 바뀌고 이슈 제목·노바 대상은 그대로. 다른 이슈의 기사·꼴이 틀린 값은 거절."""
    from moonlet_server.news.models import NewsArticle

    client, owner, db, uid, data = _setup(env)
    engine(client)
    world, kr = data["issues"][0], data["issues"][1]
    with db.open() as s:
        group = list(s.scalars(select(NewsArticle).where(NewsArticle.issue_id == world)))
        other = next(a for a in group if a.source != "bbc_biz")
        foreign_issue = s.scalar(select(NewsArticle.id).where(NewsArticle.issue_id == kr))
        oid, ourl = other.id, other.url
    [rep] = _act(client, owner, "article", route="news/article", params={"id": str(world)})
    [a] = _act(client, owner, "article", route="news/article", params={"id": str(world), "a": str(oid)})
    assert a["url"] == ourl and a["source"] != rep["source"]
    assert (a["id"], a["title"], a["target"], a["questions"]) == (rep["id"], rep["title"], rep["target"], rep["questions"])
    for bad in (str(foreign_issue), "999999", "x"):
        _act(client, owner, "article", route="news/article", params={"id": str(world), "a": bad}, status=400)
    # 같은 소식 시트의 줄: 렌더러 33은 앱 안, 옛 앱은 브라우저
    def rows(ui):
        card = next(c for c in _cards(_screen(client, owner, ui=ui)) if c["key"] == f"news-{world}")
        sheet = next(n["click"] for n in card["children"][-1]["children"] if n.get("click"))
        return [n["action"] for n in walk(sheet) if isinstance(n, dict) and n.get("type") == "list_item"]
    assert {"type": "navigate", "route": "news/article", "params": {"id": str(world), "a": str(oid)}} in [r[1] for r in rows(NEW)]
    assert all(r[1]["type"] == "open_url" for r in rows(OLD))


def test_article_link_from_nova(env):
    """u = 노바 대화 속 웹 링크(UP-339): http·https만, 이슈·노바 칸 없음. 브리핑이 아는 해외 기사면 번역도 함께."""
    from datetime import datetime

    from moonlet_server.news.models import NewsArticle, NewsTranslation

    client, owner, db, uid, data = _setup(env)
    engine(client)
    ui40 = {"X-Moonlet-UI": "40"}

    def get(u, status=200):
        return _act(client, owner, "article", route="news/article", params={"u": u}, ui=ui40, status=status)

    [a] = get("https://www.example.org/x?y=1")
    assert "id" not in a and (a["url"], a["domain"], a["original_url"]) == ("https://www.example.org/x?y=1", "example.org", None)
    assert a["nova"] is False and a["target"] is None and a["session"] is None and "segments" not in a
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "moonlet://news", "https://", "http://[", "https://e.org/" + "x" * 2100):
        get(bad, status=400)
    with db.open() as s:
        rep = s.scalar(select(NewsArticle).where(NewsArticle.issue_id == data["issues"][0], NewsArticle.source == "bbc_biz"))
        s.add(NewsTranslation(article_id=rep.id, html="<p>번역</p>", ok=True, created_at=datetime(2026, 11, 26)))
        rep_id, rep_url = rep.id, rep.url
        s.commit()
    [k] = get(rep_url)
    assert k["url"].startswith(f"/api/news/article/{rep_id}/ko?t=") and k["original_url"] == rep_url and k["segments"] == []
    assert _screen(client, owner, ui=OLD, route="news/article", u="https://e.org/x")["title"] == "e.org"


def test_domain():
    assert [domain(u) for u in ("https://www.cnbc.com/2026/x", "https://n.news.naver.com/a", None, "notaurl")] == [
        "cnbc.com", "n.news.naver.com", "", ""]


def test_article_nova_pack_carries_the_article_and_is_owner_and_person_only(env):
    client, owner, db, uid, data = _setup(env)
    e = engine(client)
    world = data["issues"][0]
    target = nova_packs.article_target(world, uid)
    p = {"scope": "nova", "target": target}
    d = client.get("/api/cc/new", params=p, headers=owner).json()
    assert (d["title"], d["subtitle"], d["start"]) == ("노바", "브리핑", p)
    r = client.post("/api/cc/sessions", json={"text": "한국 금리엔 어떤 영향?", "cid": "a1", "backend": "claude", **p}, headers=owner)
    assert r.status_code == 200, r.text
    [(_, _, text, files, extra)] = [c for c in e.calls if c[0] == "create_session"]
    assert (extra["scope"], extra["target"], text) == ("nova", target, "한국 금리엔 어떤 영향?")
    h = extra["harness"]
    assert list(h["tools"]) == list(nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)  # tf 창구·파일 보내기만(LEADER-1176·1304) — 기사는 프롬프트로
    assert "브리핑 메뉴" in h["prompt"] and ISSUES[0][1] in h["prompt"] and f"원제: {ISSUES[0][2]}" in h["prompt"]
    assert "본문 본문" in h["prompt"] and ISSUES[0][4] in h["prompt"]
    # 다른 사람 대상 · 꼴이 틀린 대상 · 없는 기사는 거절
    for bad in (nova_packs.article_target(world, uid + 1), "news.article:x:u1", f"news.article:{world}", nova_packs.article_target(999999, uid)):
        assert client.get("/api/cc/new", params={"scope": "nova", "target": bad}, headers=owner).status_code == 400, bad
    # 가족(집주인 아님)은 남의(집주인) 기사 대화를 못 연다 — 자기 대상만(LEADER-1177, test_nova_guest)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    family = login(client, FAMILY)
    assert client.get("/api/cc/new", params=p, headers=family).status_code == 403


def test_parse_article():
    assert nova_packs.parse_article("news.article:12:u3") == (12, 3)
    assert nova_packs.pack("news.article:12:u3").label == "브리핑"
    assert nova_packs.pack("admin.cc").label == "그리핀"
    for bad in ("news.article:12", "news.article:a:u3", "news.article:12:3", "admin.cc", None):
        assert nova_packs.parse_article(bad) is None
