"""우리 집 부동산 4단계 — 관심 단지 주간 브리핑(LEADER-1434, 화면 UX-462 2절, DV-16926).

관심 단지 저장·사람마다 분리 · 첫 화면 '관심 단지' 칸(단지가 없어도) · 주간 예약(월요일 7:30부터, 주마다 한 번, 집주인에게만 알림) ·
뉴스 고르기·3줄 요약(링크만, 원문 저장 없음) · 매수 총비용(취득세·중개보수, 하루 100회 자동 상한) · 브리핑 화면 · 지난 브리핑 순서 · 지우기.
계산 API는 가짜 — 응답은 tests/realcalc_resp(실제 API로 받은 취득세·중개보수 응답). AI는 가짜.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from moonlet_server import realcalc
from moonlet_server.home_re import watch as wl
from moonlet_server.home_re.watch_models import HomeAutoCalls, HomeBrief
from moonlet_server.home_re.weekly import HomeWeekly
from moonlet_server.models import User
from moonlet_server.news.models import NewsArticle
from moonlet_server.people.dates import KST

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_home_re import action, items, save, screen, texts

RESP = Path(__file__).parent / "realcalc_resp"
MON = datetime(2026, 12, 14, 7, 31, tzinfo=KST)  # 월요일 7:31
WATCH = {"name": "잠실 ○○", "region": "서울 송파구", "area": "84", "price": "205000", "con_area": False}


def real_result(slug: str) -> realcalc.Result:
    body = json.loads((RESP / f"{slug}.json").read_text())
    return realcalc.Result(ok=True, tables=realcalc.normalize(body), basis=body.get("basis"))


class Calls:
    def __init__(self, fail: set[str] = frozenset()):
        self.sent: list[tuple[str, dict]] = []
        self.fail = fail

    def __call__(self, slug, values):
        self.sent.append((slug, values))
        if slug in self.fail:
            return realcalc.Result(ok=False, message=realcalc.MSG_UNAVAILABLE)
        return real_result(slug)


class Asked:
    def __init__(self, answer=None, boom=False):
        self.prompts: list[str] = []
        self.answer, self.boom = answer, boom

    def __call__(self, system, prompt):
        self.prompts.append(prompt)
        if self.boom:
            raise TimeoutError("느림")
        return self.answer if self.answer is not None else {"lines": ["송파 재건축 허가 구역 1년 연장", "잠실 ○○ 84㎡ 20.3억 거래",
                                                                     "송파 전셋값 4주째 오름"], "used": [1]}


class Messenger:
    def __init__(self):
        self.sent = []

    def send(self, uid, title, body, **kw):
        self.sent.append((uid, title, body, kw))


def _uid(client, email=OWNER):
    with client.app.state.db.open() as s:
        return s.scalar(select(User.id).where(User.email == email))


def _article(client, title, at, summary="", url=None, perspective="real_estate"):
    with client.app.state.db.open() as s:
        s.add(NewsArticle(url=url or f"https://news.example/{abs(hash(title))}", source="mk_realestate", perspective=perspective,
                          title=title, summary=summary, fetched_at=at.astimezone(UTC).replace(tzinfo=None)))
        s.commit()


def _weekly(client, ask=None, calc=None, messenger=None):
    return HomeWeekly(client.app.state.db, None, messenger, ask or Asked(), calc or Calls())


def add_watch(client, owner, **form):
    return action(client, owner, "home_re/watch", "save", args={"id": form.pop("id", "")}, form={**WATCH, **form})


# ---- 첫 화면 칸·저장 ----


def test_section_and_add_line_even_without_watches(client):  # noqa: F811
    owner = login(client, OWNER)
    page = screen(client, owner, "home_re")
    sec = [n["title"] for n in page["body"] if n["type"] == "section"]
    assert "관심 단지" in sec
    add = next(i for i in items(page) if i["headline"] == "＋ 관심 단지 더하기")
    assert add["action"] == {"type": "navigate", "route": "home_re/watch", "params": {}}
    save(client, owner)  # 부동산이 있어도 '내 부동산' 아래에
    page = screen(client, owner, "home_re")
    sec = [n["title"] for n in page["body"] if n["type"] == "section"]
    assert sec.index("관심 단지") == sec.index("내 부동산") + 1
    card = page["body"][[n.get("title") for n in page["body"]].index("관심 단지") + 1]
    assert card["type"] == "card" and card["padding"] == "none"


def test_save_watch_validates_and_is_per_person(client):  # noqa: F811
    owner = login(client, OWNER)
    r = client.post("/api/ui/action", json={"route": "home_re/watch", "params": {}, "action": "save", "args": {"id": ""},
                                            "form": {**WATCH, "price": ""}}, headers=owner | {"X-Moonlet-UI": "34"})
    assert r.status_code == 400 and "매수가" in r.text
    out = add_watch(client, owner)
    assert any(c.get("type") == "toast" and "월요일" in c["message"] for c in out["effects"])  # 예약을 끈 시험 서버
    with client.app.state.db.open() as s:
        [w] = wl.watches(s, _uid(client))
        assert (w.name, w.region, w.area, w.price) == ("잠실 ○○", "서울 송파구", 84.0, 205000)
        assert wl.watches(s, 999) == [] and wl.watch(s, 999, w.id) is None
    line = next(i for i in items(screen(client, owner, "home_re")) if i["headline"] == "잠실 ○○")
    assert line["supporting"] == "브리핑을 기다리고 있어요"
    assert line["action"]["route"] == "home_re/brief"


# ---- 매주 만들기 ----


def test_weekly_makes_once_per_week_after_monday_0730_and_pushes_owner(client):  # noqa: F811
    owner = login(client, OWNER)
    save(client, owner)  # 1세대 1주택 → 이 단지를 사면 2주택
    add_watch(client, owner)
    _article(client, "송파구 재건축 허가 구역 1년 연장", MON - timedelta(days=1))
    _article(client, "잠실○○ 84㎡ 20.3억에 거래", MON - timedelta(days=2))
    _article(client, "강남구 아파트값 보합", MON - timedelta(days=1))  # 관련 없음
    _article(client, "송파구 옛 기사", MON - timedelta(days=9))  # 7일 지남
    msg, ask, calc = Messenger(), Asked(), Calls()
    w = _weekly(client, ask, calc, msg)
    assert w.tick(MON - timedelta(minutes=2)).tells == []  # 월요일 7:30 전
    done = w.tick(MON)
    [tell] = done.tells
    assert tell.user_id == _uid(client)
    assert tell.title == "잠실 ○○ 주간 브리핑 — 총비용 20.8억"  # 실거래 API 전이라 '실거래 N건'은 없다
    assert json.loads(tell.link["params"]) == {"id": 1, "week": "2026-12-14"} and tell.link["route"] == "home_re/brief"
    assert w.tick(MON + timedelta(hours=3)).tells == []  # 같은 주는 한 번
    # 뉴스: 단지 이름이 나온 기사 먼저, 지역 기사 다음, 관련 없는·7일 지난 기사는 빠짐
    p = json.loads(ask.prompts[0])
    assert [a["제목"] for a in p["기사"]] == ["잠실○○ 84㎡ 20.3억에 거래", "송파구 재건축 허가 구역 1년 연장"]
    # 계산: 취득세(2주택·84㎡·수도권)와 중개보수(매매) 둘
    assert [x[0] for x in calc.sent] == ["acquisition", "commission"]
    acq = calc.sent[0][1]
    assert (acq["amount"], acq["own"], acq["areaType"], acq["metro"], acq["how"]) == (205000, "two", "85", True, "buy")
    with client.app.state.db.open() as s:
        [b] = s.scalars(select(HomeBrief)).all()
        assert b.deals is None and b.week == "2026-12-14"
        assert b.news["lines"][0] == "송파 재건축 허가 구역 1년 연장" and len(b.news["links"]) == 1
        assert b.news["links"][0]["title"] == "잠실○○ 84㎡ 20.3억에 거래"
        assert b.cost["acquisition"] == 24_964_500 and b.cost["commission"] == 3_740_000 and b.cost["complete"]
        assert s.get(HomeAutoCalls, "2026-12-14").calls == 2
    # 다음 주 월요일 → 새 브리핑
    assert len(w.tick(MON + timedelta(days=7)).tells) == 1


def test_saving_watch_makes_this_weeks_brief_and_pushes(client):  # noqa: F811
    """손으로 돌리기: 단지를 넣으면(고치면) 이번 주 브리핑을 뒤에서 바로 만들고 집주인에게 알린다."""
    import time
    owner = login(client, OWNER)
    msg = Messenger()
    client.app.state.home_weekly = _weekly(client, messenger=msg)
    try:
        out = add_watch(client, owner)
        assert any(c.get("type") == "toast" and "만들고 있어요" in c["message"] for c in out["effects"])
        for _ in range(100):
            if msg.sent:
                break
            time.sleep(0.05)
        [(uid, title, body, kw)] = msg.sent
        assert uid == _uid(client) and title.startswith("잠실 ○○ 주간 브리핑 — 총비용") and body.endswith("주간 브리핑")
        assert kw["platforms"] == {"android"} and kw["link"]["route"] == "home_re/brief"
        line = next(i for i in items(screen(client, owner, "home_re")) if i["headline"] == "잠실 ○○")
        assert line["supporting"].endswith("브리핑 · 총비용 20.8억")
    finally:
        client.app.state.home_weekly = None


def test_family_briefs_made_without_push(client):  # noqa: F811
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "fam@example.com", "role_key": "crew"}, headers=owner)
    login(client, "fam@example.com")  # 초대받은 사람은 처음 로그인해야 활성
    fam = _uid(client, "fam@example.com")
    with client.app.state.db.open() as s:
        from moonlet_server.models import Role, RolePermission
        crew = s.get(Role, "crew")
        crew.permissions.append(RolePermission(permission_key="home_re"))
        wl.save_watch(s, fam, WATCH)
        s.commit()
    done = _weekly(client).tick(MON)
    assert done.tells == [] and done.users == {fam}


def test_no_news_and_failures_still_make_brief(client):  # noqa: F811
    owner = login(client, OWNER)
    add_watch(client, owner)
    done = _weekly(client, Asked(), Calls(fail={"commission"})).tick(MON)
    assert done.tells[0].title == "잠실 ○○ 주간 브리핑 — 총비용 20.7억+"  # 중개보수를 못 내면 아는 것만 더하고 '+'
    with client.app.state.db.open() as s:
        b = s.scalars(select(HomeBrief)).one()
        assert b.news == {"lines": [], "links": [], "none": True}
        assert b.cost["commission"] is None and not b.cost["complete"] and b.cost["error"]
    page = screen(client, owner, "home_re/brief", id="1")
    assert wl.NO_NEWS in texts(page)
    # AI가 실패해도 링크는 남는다
    _article(client, "송파구 전셋값 오름", MON - timedelta(days=1))
    w = _weekly(client, Asked(boom=True))
    w.make_now(_uid(client), 1, MON)
    with client.app.state.db.open() as s:
        n = s.scalars(select(HomeBrief)).one().news
        assert n["error"] and n["links"][0]["title"] == "송파구 전셋값 오름"


def test_daily_auto_limit(client):  # noqa: F811
    owner = login(client, OWNER)
    add_watch(client, owner)
    with client.app.state.db.open() as s:
        s.add(HomeAutoCalls(day="2026-12-14", calls=wl.AUTO_DAILY - 1))
        s.commit()
    calc = Calls()
    _weekly(client, calc=calc).tick(MON)
    assert calc.sent == []
    with client.app.state.db.open() as s:
        c = s.scalars(select(HomeBrief)).one().cost
        assert "100회" in c["error"] and c["total"] == 205000 * 10_000


# ---- 브리핑 화면 ----


def test_brief_screen_order_and_past_briefs_newest_first(client):  # noqa: F811
    owner = login(client, OWNER)
    add_watch(client, owner)
    w = _weekly(client)
    for weeks in (0, 1, 2):
        w.tick(MON + timedelta(days=7 * weeks))
    page = screen(client, owner, "home_re/brief", id="1")
    assert page["title"] == "잠실 ○○" and page["bg"] == "bg_grouped"
    kinds = [n["type"] if n["type"] != "section" else n["title"] for n in page["body"]]
    assert kinds[0] == "card"
    assert "실거래" not in kinds  # 실거래 API 전에는 칸이 없다
    assert kinds.index("뉴스") < kinds.index("지난 브리핑")
    t = texts(page)
    assert t[0] == "12월 28일 주간 브리핑" and t[1] == "20.8억"
    assert t[2] == "매매 20.5억 + 취득세 2,496만원 + 중개보수 374만원"
    past = [i for i in items(page) if i["headline"].endswith("주간 브리핑")]
    assert [i["headline"] for i in past] == ["12월 21일 주간 브리핑", "12월 14일 주간 브리핑"]
    assert past[1]["action"]["params"] == {"id": "1", "week": "2026-12-14"}
    old = screen(client, owner, "home_re/brief", id="1", week="2026-12-14")
    assert texts(old)[0] == "12월 14일 주간 브리핑"
    # 목록 줄
    line = next(i for i in items(screen(client, owner, "home_re")) if i["headline"] == "잠실 ○○")
    assert line["supporting"] == "12/28 브리핑 · 총비용 20.8억"


def test_menu_edit_and_delete_in_app_bar_only(client):  # noqa: F811
    owner = login(client, OWNER)
    add_watch(client, owner)
    _weekly(client).tick(MON)
    page = screen(client, owner, "home_re/brief", id="1")
    body = json.dumps(page["body"], ensure_ascii=False)
    assert "지우기" not in body  # 위험 동작은 본문에 없다
    sheet = page["actions"][0]["action"]
    labels = json.dumps(sheet, ensure_ascii=False)
    assert "단지 고치기" in labels and "이 단지 지우기" in labels
    out = action(client, owner, "home_re/brief", "delete", params={"id": "1"}, args={"id": 1})
    assert any(c.get("type") == "toast" for c in out["effects"])
    with client.app.state.db.open() as s:
        assert wl.watches(s, _uid(client)) == [] and s.scalars(select(HomeBrief)).all() == []


def test_area_type_and_houses():
    assert [wl.area_type(x) for x in (None, 39, 59.9, 84.9, 114)] == ["85", "40", "60", "85", "big"]
    from types import SimpleNamespace as N
    assert wl.houses_after([], N(one_house=True)) == "one"
    assert wl.houses_after([1], N(one_house=True)) == "two"
    assert wl.houses_after([1, 2, 3], N(one_house=False)) == "more"
