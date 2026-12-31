"""우리 집 부동산 3단계 — 정책 영향 알림(LEADER-1434·1435, UX-462 → DV-16925).

시험 기사(세법 개정)를 넣으면 판정 → 다시 계산 → '바뀐 정책' 한 줄 → 집주인 푸시. 금액이 같으면 '계산 반영 전' 표시만.
전망 기사는 판정에서 빠진다. 하루 100회 상한을 넘으면 다음 날로. 집주인이 아닌 사람에게는 푸시가 가지 않는다.
계산 API는 1단계 시험(test_home_re.fake_api)의 가짜 전송 — 보유세 합계를 바꿔 '개정 반영'을 흉내 낸다.
"""

import copy
from datetime import datetime, timedelta
from unittest import mock

import pytest

from moonlet_server.home_re import policy
from moonlet_server.home_re.models import HomePolicy, HomePolicyCheck
from moonlet_server.models import utcnow
from moonlet_server.news.models import NewsArticle, NewsIssue
from moonlet_server.people.dates import KST

from test_api import OWNER, client, login  # noqa: F401  (fixture 재사용)
from test_home_re import BODIES, fake_api, items, save, screen, texts

# 고정한 날 낮 12시 — 실제 시각을 쓰면 밤 11시 50분 뒤에는 'NOW + 10분'이 다음 날이 되고(issue #1170),
# 12월 31일에는 다음 날이 새해라 보유세 기준연도가 바뀐다(issue #1227)
NOW = datetime(2026, 6, 15, 12, tzinfo=KST)


@pytest.fixture(autouse=True)
def _fresh_results():
    from moonlet_server.ui.screens import calc as calc_ui
    calc_ui._RESULTS.clear()


def save_on(monkeypatch, now: datetime) -> None:
    """대장 저장(save)이 세금을 계산하는 '오늘'을 now의 날로."""
    from moonlet_server.ui.screens import home_re as home_ui
    monkeypatch.setattr(home_ui, "today_kst", lambda: now.date())


@pytest.fixture(autouse=True)
def _saved_on_now(monkeypatch):
    save_on(monkeypatch, NOW)


def reformed(minus_won: int):
    """보유세 '총 납부액'이 minus_won만큼 준 응답(종부세 공제가 바뀐 것처럼)."""
    body = copy.deepcopy(BODIES["holding"])
    for r in body["data"]:
        if r["적요"] == "종부세 합산금액":
            r["값"] = f"{4_795_200 - minus_won:,}"
        if r["적요"] == "총 납부액":
            r["값"] = f"{11_014_200 - minus_won:,}"
    return mock.patch.dict(BODIES, {"holding": body})


def add_issue(db, title: str, url: str, summary: str = "") -> int:
    with db.open() as s:
        now = utcnow()
        i = NewsIssue(perspective="real_estate", anchor_title=title, score=7, version=1, text_version=0, outlet_count=1,
                      first_seen_at=now, last_progress_at=now, last_article_at=now)
        s.add(i)
        s.flush()
        s.add(NewsArticle(url=url, source="mk", perspective="real_estate", title=title, summary=summary, fetched_at=now, issue_id=i.id))
        s.commit()
        return i.id


class Ask:
    """가짜 AI: 제목에 '개정'·'완화'가 있으면 변경. 부른 프롬프트를 남긴다."""

    def __init__(self, fail: bool = False):
        self.prompts: list[str] = []
        self.fail = fail

    def __call__(self, system, prompt):
        import json
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("한도")
        got = json.loads(prompt)
        return {"verdicts": [{"id": i["id"], "change": any(w in i["title"] for w in ("개정", "완화")),
                              "summary": "1주택 종부세 공제 상향"} for i in got["issues"]]}


def page_of(client, owner):
    return screen(client, owner, "home_re")


def test_reform_article_recomputes_lists_policy_and_pushes_owner(client):  # noqa: F811
    db = client.app.state.db
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)  # 합계 11,014,200원
    reform = add_issue(db, "종부세 1주택 공제 12억→13억 개정안 국회 통과", "https://mk.example/reform")
    add_issue(db, "내년 서울 집값 3% 오른다…전문가 전망", "https://mk.example/outlook")
    ask = Ask()
    with reformed(860_000), fake_api() as sent:
        done = policy.tick(db, ask, NOW)
    assert done.judged == 1 and done.recomputed == 1 and [s for s, _ in sent] == ["holding"]
    [tell] = done.tells
    assert tell.user_id == 1 and tell.title == "세법 개정 반영 — 우리 집 세금 −86만원"
    assert tell.body.startswith("종부세 1주택 공제")
    with db.open() as s:
        verdict = {p.issue_id: p.change for p in s.query(HomePolicy)}
    assert verdict[reform] is True and list(verdict.values()).count(False) == 1  # 전망 기사는 변경이 아니다
    # 화면: '우리 집 세금' 카드(+출처)와 '내 부동산' 사이에 '바뀐 정책'
    page = page_of(client, owner)
    order = [n.get("title") or n.get("text") for n in page["body"] if n["type"] in ("section", "text")]
    assert order[:4] == ["우리 집 세금", "출처: 부동산계산기.com", "바뀐 정책", "내 부동산"]
    row = next(r for r in items(page) if r["headline"].startswith("종부세 1주택"))
    assert row["supporting"].endswith(" · 우리 집 −86만원") and row["max_lines"] == 1
    assert row["action"] == {"type": "open_url", "url": "https://mk.example/reform"}
    assert texts(page)[0] == "1,016만원"  # 다시 계산한 합계 = 보이는 줄 합 622+394(issue #1124)
    assert not any("계산 반영 전" in (t or "") for t in texts(page))
    # 같은 이슈는 다시 판정하지 않고, 새 이슈가 없으면 AI를 부르지 않는다
    with fake_api() as sent:
        again = policy.tick(db, ask, NOW + timedelta(minutes=10))
    assert len(ask.prompts) == 1 and again.recomputed == 0 and sent == []


def test_same_amount_marks_unreflected_then_next_day_change_notifies(client):  # noqa: F811
    db = client.app.state.db
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
    add_issue(db, "양도세 중과 유예 개정 시행령 공포", "https://mk.example/transfer")
    with fake_api():
        done = policy.tick(db, Ask(), NOW)
    assert done.recomputed == 1 and done.tells == []  # 금액 그대로 → 푸시 없음
    page = page_of(client, owner)
    assert any((t or "").endswith(" 계산 · 세법 개정 감지 · 계산 반영 전") for t in texts(page))
    assert "바뀐 정책" not in [n.get("title") for n in page["body"] if n["type"] == "section"]  # 한 건도 없으면 칸을 그리지 않는다
    with fake_api() as sent:  # 같은 날에는 same을 다시 계산하지 않는다
        assert policy.tick(db, Ask(), NOW + timedelta(minutes=10)).recomputed == 0 and sent == []
    with reformed(120_000), fake_api():  # 다음 날 계산 API가 개정을 반영
        done = policy.tick(db, Ask(), NOW + timedelta(days=1))
    assert [t.title for t in done.tells] == ["세법 개정 반영 — 우리 집 세금 −12만원"]
    page = page_of(client, owner)
    assert not any("계산 반영 전" in (t or "") for t in texts(page))
    assert "바뀐 정책" in [n.get("title") for n in page["body"] if n["type"] == "section"]


def test_new_year_base_change_is_not_a_reform(client, monkeypatch):  # noqa: F811
    """해가 바뀌면 기준연도가 달라 견주지 않는다 — 연도 차이를 '세법 개정'으로 알리지 않는다(issue #1227)."""
    last_day = datetime(2026, 12, 31, 12, tzinfo=KST)
    save_on(monkeypatch, last_day)
    db = client.app.state.db
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
    add_issue(db, "종부세 공제 개정안 통과", "https://mk.example/newyear")
    with fake_api():
        assert policy.tick(db, Ask(), last_day).recomputed == 1
    with reformed(120_000), fake_api():  # 1월 1일: 금액이 달라도 알리지 않는다
        done = policy.tick(db, Ask(), last_day + timedelta(days=1))
    assert done.recomputed == 1 and done.tells == []
    with db.open() as s:
        assert [c.state for c in s.query(HomePolicyCheck)] == ["same"]
    with reformed(240_000), fake_api():  # 1월 2일: 같은 기준연도끼리는 다시 견준다
        done = policy.tick(db, Ask(), last_day + timedelta(days=2))
    assert [t.title for t in done.tells] == ["세법 개정 반영 — 우리 집 세금 −12만원"]


def test_daily_cap_defers_to_next_day(client, monkeypatch):  # noqa: F811
    assert policy.DAILY_CAP == 100
    monkeypatch.setattr(policy, "DAILY_CAP", 1)
    db = client.app.state.db
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "cap@example.com", "role_key": "captain"}, headers=owner)
    other = login(client, "cap@example.com")
    with fake_api():
        save(client, owner)
        save(client, other)
    add_issue(db, "취득세 중과 완화 개정 발표", "https://mk.example/acq")
    with reformed(500_000), fake_api() as sent:
        first = policy.tick(db, Ask(), NOW)
    assert first.recomputed == 1 and first.deferred == 1 and len(sent) == 1
    with db.open() as s:
        assert sorted(c.state for c in s.query(HomePolicyCheck)) == ["changed", "pending"]
    with reformed(500_000), fake_api() as sent:  # 같은 날에는 더 하지 않는다
        assert policy.tick(db, Ask(), NOW + timedelta(minutes=10)).recomputed == 0 and sent == []
    with reformed(500_000), fake_api() as sent:  # 다음 날 남은 사람
        nxt = policy.tick(db, Ask(), NOW + timedelta(days=1))
    assert nxt.recomputed == 1 and nxt.deferred == 0 and len(sent) == 1


def test_only_owner_gets_push(client):  # noqa: F811
    db = client.app.state.db
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "cap@example.com", "role_key": "captain"}, headers=owner)
    client.post("/api/admin/members", json={"email": "crew@example.com", "role_key": "crew"}, headers=owner)
    other = login(client, "cap@example.com")
    login(client, "crew@example.com")
    with fake_api():
        save(client, other)  # 집주인이 아닌 사람만 대장이 있다
    add_issue(db, "LTV 규제 완화 개정 시행", "https://mk.example/ltv")
    with reformed(300_000), fake_api():
        done = policy.tick(db, Ask(), NOW)
    assert done.recomputed == 1 and done.tells == []  # 화면에는 보이지만 푸시는 집주인에게만
    assert "바뀐 정책" in [n.get("title") for n in page_of(client, other)["body"] if n["type"] == "section"]
    with db.open() as s:  # Crew·집주인은 대장이 없어 확인 줄도 없다
        assert {c.owner_user_id for c in s.query(HomePolicyCheck)} == {2}


def test_deliver_sends_android_push_that_opens_menu(client):  # noqa: F811
    import asyncio
    sent = []
    msg = mock.Mock(send=lambda *a, **k: sent.append((a, k)))
    w = policy.PolicyWatch(client.app.state.db, None, msg)
    asyncio.run(w.deliver(policy.Tick(tells=[policy.Tell(1, "세법 개정 반영 — 우리 집 세금 −86만원", "기사")])))
    [(args, kw)] = sent
    assert args == (1, "세법 개정 반영 — 우리 집 세금 −86만원", "기사")
    assert kw == {"kind": "home_re", "platforms": {"android"}, "link": {"menu": "home_re", "route": "home_re", "params": "{}"}}


def test_ai_failure_keeps_issue_for_next_tick(client):  # noqa: F811
    db = client.app.state.db
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
    add_issue(db, "재산세 공정시장가액비율 개정", "https://mk.example/fmv")
    assert policy.tick(db, Ask(fail=True), NOW).judged == 0
    with db.open() as s:
        assert s.query(HomePolicy).count() == 0
    with reformed(100_000), fake_api():
        assert policy.tick(db, Ask(), NOW).judged == 1


def test_more_than_three_shows_see_all(client):  # noqa: F811
    db = client.app.state.db
    owner = login(client, OWNER)
    with fake_api():
        save(client, owner)
    for n in range(4):
        add_issue(db, f"개정 {n}", f"https://mk.example/{n}")
        with reformed(100_000 * (n + 1)), fake_api():
            policy.tick(db, Ask(), NOW + timedelta(minutes=n))  # pending은 같은 날에도 바로 다시 계산한다
    page = page_of(client, owner)
    rows = [r for r in items(page) if r["headline"].startswith("개정") or r["headline"] == "모두 보기"]
    assert [r["headline"] for r in rows] == ["개정 3", "개정 2", "개정 1", "모두 보기"]
    assert rows[-1]["action"] == {"type": "navigate", "route": "home_re/policies", "params": {}}
    full = screen(client, owner, "home_re/policies")
    assert [r["headline"] for r in items(full)] == ["개정 3", "개정 2", "개정 1", "개정 0"]
    assert all(r["supporting"].endswith("우리 집 −10만원") for r in items(full))
