"""브리핑 회차 파이프라인(LEADER-987 PR-1) — 가짜 뉴스 사이트·가짜 AI로 1~8단계를 본다. 진짜 확인은 test_news_live.py(-m live)."""

import asyncio
import json
import os
import sqlite3
import stat
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, select

from moonlet_server.bootstrap import seed
from moonlet_server.config import Settings
from moonlet_server.db import Database
from moonlet_server.models import User
from moonlet_server.news import config as news_config
from moonlet_server.news.ai import AiError, ClaudeCli, Tally, parse_json_answer
from moonlet_server.news.feed import build_feed, mark_read, mark_skipped, set_hidden, set_liked, set_muted
from moonlet_server.news.fetch import Response, clean_url, extract_page, parse_anthropic, parse_feed
from moonlet_server.news.models import NewsArticle, NewsIssue, NewsRun, NewsRunItem, NewsUserIssue, NewsUserPrefs
from moonlet_server.news.pipeline import Pipeline
from moonlet_server.news.scheduler import KST, NewsScheduler, due_slot, next_start

T0 = datetime(2026, 11, 22, 21, 50)  # UTC = 23-06:50 KST(07:00 회차 시작)


def rss(items) -> bytes:
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link><description>{d}</description>"
        f"<pubDate>Sun, 22 Nov 2026 21:00:00 GMT</pubDate></item>" for t, u, d in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


def page(text: str, image: str = "https://img.example/a.jpg") -> bytes:
    paras = "".join(f"<p>{text} 문단 {n}이 이어지며 충분히 긴 본문을 만든다.</p>" for n in range(12))
    return (f'<html><head><meta property="og:image" content="{image}"></head><body><nav><p>메뉴 메뉴 메뉴 메뉴 메뉴 메뉴 메뉴</p>'
            f"</nav><article>{paras}</article><script>var a = '<p>no</p>';</script></body></html>").encode()


class FakeFetcher:
    def __init__(self, pages: dict):
        self.pages = pages
        self.calls: list[str] = []
        self.saved = 0

    def get(self, url, conditional=False):
        self.calls.append(url)
        if url not in self.pages:
            return Response(404, b"", {}, url)
        v = self.pages[url]
        if isinstance(v, Exception):
            raise v
        return Response(200, v, {}, url)

    def save(self):
        self.saved += 1


class FakeAI:
    """제목 첫 낱말이 사건 열쇠, SCORES로 점수. 제목에 '진전'이 있으면 기존 이슈의 새 진전."""

    SCORES = {"금리": 9, "반도체": 7, "광고": 2, "Claude": 8, "Gemini": 6}

    def __init__(self, fail: dict | None = None, wrap: bool = False):
        self.tally = Tally()
        self.fail = fail or {}
        self.wrap = wrap
        self.prompts: dict[str, list] = {"cluster": [], "rank": [], "write": [], "translate": []}

    def ask(self, stage, model, system, prompt):
        answer = self._ask(stage, model, system, prompt)
        return {"answer": answer} if self.wrap else answer  # 실측: 모델이 지시 칸 이름으로 한 겹 감싸 보냈다

    def _ask(self, stage, model, system, prompt):
        data = json.loads(prompt)
        self.prompts[stage].append(data)
        self.tally.add(stage, {"input_tokens": 100, "output_tokens": 10, "cache_read_input_tokens": 5}, 3)
        if stage in self.fail:
            raise self.fail[stage]
        if stage == "cluster":
            groups: dict[str, dict] = {}
            for a in data["articles"]:
                key = a["title"].split()[0]
                g = groups.setdefault(key, {"issue": None, "articles": [], "score": self.SCORES.get(key, 6),
                                            "progress": False, "change": None})
                g["articles"].append(a["id"])
                for o in data["open_issues"]:
                    if o["title"].startswith(key) or o["title"].startswith(f"카드 {key}"):
                        g["issue"] = o["id"]
                if "진전" in a["title"]:
                    g["progress"], g["change"] = True, f"{key} 새 진전"
            return {"groups": list(groups.values())}
        if stage == "translate":  # 해외 기사 번역(LEADER-1033): 조각마다 "번역:" + 원문
            return {"title": f"번역 {data['title']}", "segments": {k: f"번역:{v}" for k, v in data["segments"].items()}}
        if stage == "rank":
            return {"ranking": [{"id": i["id"], "impact": int(i["score"] * 10), "same_as": None} for i in data["items"]]}
        return {"cards": [{"id": i["id"], "title": f"카드 {i['articles'][0]['title']}", "summary": "요약", "why": "이유",
                           "changed": "바뀜" if i["kind"] == "update" else None, "questions": ["질문1", "질문2"]}
                          for i in data["issues"]]}


def cfg_with(sources):
    cfg = json.loads(json.dumps(news_config.DEFAULT_CONFIG))
    cfg["sources"] = sources
    return cfg


SOURCES = [
    {"id": "yna", "name": "연합", "perspective": "kr_econ", "url": "https://yna.test/rss", "trust": 0.5},
    {"id": "mk", "name": "매경", "perspective": "kr_econ", "url": "https://mk.test/rss", "trust": 0.3},
    {"id": "gn", "name": "한경(구글)", "perspective": "kr_econ", "url": "https://gn.test/rss", "trust": 0.3, "signal_only": True},
    {"id": "hn", "name": "HN", "perspective": "ai", "url": "https://hn.test/rss", "filter": "ai"},
    {"id": "dead", "name": "죽은 곳", "perspective": "android", "url": "https://dead.test/rss"},
]


def site(extra_yna=()):
    return {
        "https://yna.test/rss": rss([("금리 인상 결정", "https://yna.test/1?utm_source=rss", "한은 금리"),
                                     ("반도체 수출 늘어", "https://yna.test/2", "수출"), *extra_yna]),
        "https://mk.test/rss": rss([("금리 인상에 시장 출렁", "https://mk.test/9", "시장"),
                                    ("광고 협찬 기사", "https://mk.test/ad", "광고")]),
        "https://gn.test/rss": rss([("금리 올린 한은 - 한국경제", "https://news.google.com/x1", ""),
                                    ("단독 소식 - 한국경제", "https://news.google.com/x2", "")]),
        "https://hn.test/rss": rss([("Claude 5 released", "https://hn.test/c", "Anthropic model"),
                                    ("Rust compiler tricks", "https://hn.test/r", "no")]),
        "https://yna.test/1": page("금리 기사 본문"),
        "https://yna.test/2": page("반도체 기사 본문"),
        "https://hn.test/c": page("Claude body", "https://img.example/c.png"),
    }


@pytest.fixture
def db(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'm.db'}", owner_email="owner@example.com",
                        releases_dir=str(tmp_path / "data" / "releases"))
    d = Database(settings.database_url)
    d.create_all()
    with d.open() as s:
        seed(s, settings.owner_email)
    d.settings = settings
    return d


def owner_id(db) -> int:
    with db.open() as s:
        return s.scalar(select(User.id))


def test_new_tables_only(db):
    names = set(inspect(db.engine).get_table_names())
    assert {"news_articles", "news_issues", "news_runs", "news_run_items", "news_user_issue", "news_user_prefs",
            "news_saved"} <= names


def test_round_end_to_end(db):
    cfg = cfg_with(SOURCES)
    fetcher, ai = FakeFetcher(site()), FakeAI()
    run = Pipeline(db, cfg, fetcher, ai, now=T0).run(T0 + timedelta(minutes=10))
    assert run.status == "ok", run.error
    with db.open() as s:
        urls = set(s.scalars(select(NewsArticle.url)))
        issues = {i.anchor_title: i for i in s.scalars(select(NewsIssue))}
        items = list(s.scalars(select(NewsRunItem).order_by(NewsRunItem.rank)))
        rate = issues["금리 인상 결정"]
        arts = list(s.scalars(select(NewsArticle).where(NewsArticle.issue_id == rate.id)))
    # 1단계: 추적 꼬리를 떼고, HN은 AI 관련만, 죽은 출처는 실패로 남는다
    assert "https://yna.test/1" in urls and "https://hn.test/r" not in urls
    assert run.sources["dead"]["ok"] is False and run.sources["dead"]["fail_streak"] == 1
    assert run.sources["yna"] == {**run.sources["yna"], "ok": True, "new": 2}
    # 2단계: 같은 사건은 한 이슈(연합·매경·구글 신호), 신호용만 있는 사건은 이슈를 만들지 않는다
    assert {a.source for a in arts} == {"yna", "mk", "gn"} and rate.outlet_count == 3
    assert "단독 소식" not in " ".join(issues)
    # 3단계: 광고(2점 + 보정)는 탈락선 5 밑 → 스냅샷에 없음
    assert "광고 협찬 기사" in issues and all(i.issue_id != issues["광고 협찬 기사"].id for i in items)
    # 4단계: 본문·og:image
    rep = next(a for a in arts if a.source == "yna")
    assert rep.image_url == "https://img.example/a.jpg" and len(rep.body) > 200 and "메뉴" not in rep.body
    assert "news.google.com/x1" not in " ".join(fetcher.calls)  # 구글 뉴스 경유는 원문을 받지 않는다
    # 5·6·7단계: 순위·카드 글·스냅샷
    assert [i.state for i in items] == ["new"] * len(items) and items[0].issue_id == rate.id
    assert rate.title_ko == "카드 금리 인상 결정" and rate.text_version == 1 and items[0].questions == ["질문1", "질문2"]
    assert run.stats["by_perspective"] == {"kr_econ": 2, "ai": 1}
    # 회차 기록에 호출 수·토큰(캐시 포함) — 해외 기사(Claude 5) 번역 1번 포함(LEADER-1033)
    assert run.ai_calls == 5 and run.input_tokens == 5 * 105 and run.output_tokens == 50
    assert set(run.usage) == {"cluster", "rank", "write", "translate"}
    assert run.stats["translate"] == {**run.stats["translate"], "tried": 1, "ok": 1, "failed": 0, "no_page": 0}
    assert fetcher.saved == 1


def test_foreign_articles_translated_once(db):
    """해외 기사(원제에 한글 없음)만 Claude 구독으로 한 번 번역해 news_translation에 남긴다(LEADER-1033, 결정 UP-300 가)."""
    from moonlet_server.news.models import NewsTranslation
    from moonlet_server.news.translate import translation

    cfg = cfg_with(SOURCES)
    ai = FakeAI()
    Pipeline(db, cfg, FakeFetcher(site()), ai, now=T0).run(T0 + timedelta(minutes=10))
    with db.open() as s:
        rows = list(s.scalars(select(NewsTranslation)))
        claude = s.scalar(select(NewsArticle).where(NewsArticle.url == "https://hn.test/c"))
    assert [r.article_id for r in rows] == [claude.id] and rows[0].ok  # 국내 기사(금리·반도체)는 번역하지 않는다
    html = translation(db, claude.id)
    assert html.startswith("<h1>번역 Claude 5 released</h1>")
    assert "번역:Claude body 문단 0" in html and "메뉴" not in html and "no</p>" not in html  # nav·script는 뺀다
    assert '<img src="https://img.example/c.png"' in html  # og:image를 맨 위 사진으로
    sent = ai.prompts["translate"][0]
    assert sent["title"] == "Claude 5 released" and len(sent["segments"]) == 12
    # 다음 회차: 이미 번역한 기사는 다시 번역하지 않는다
    later = T0 + timedelta(hours=4)
    ai2 = FakeAI()
    run = Pipeline(db, cfg, FakeFetcher(site()), ai2, now=later).run(later + timedelta(minutes=10))
    assert ai2.prompts["translate"] == [] and "translate" not in (run.usage or {})


def test_translation_limit_is_retried_and_failure_is_not(db):
    """구독 한도면 기록하지 않아 다음 회차가 다시 하고, 다른 실패는 ok=False로 남겨 다시 하지 않는다. 회차는 성공 그대로."""
    from moonlet_server.news.models import NewsTranslation

    cfg = cfg_with(SOURCES)
    run = Pipeline(db, cfg, FakeFetcher(site()), FakeAI(fail={"translate": AiError("한도", "limit")}), now=T0).run(T0 + timedelta(minutes=10))
    assert run.status == "ok" and run.stats["translate"]["limit"] == 1 and run.stats["translate"]["deferred"] is True
    with db.open() as s:
        assert not list(s.scalars(select(NewsTranslation)))
    later = T0 + timedelta(hours=4)
    run = Pipeline(db, cfg, FakeFetcher(site()), FakeAI(fail={"translate": AiError("깨짐")}), now=later).run(later + timedelta(minutes=10))
    assert run.status == "ok" and run.stats["translate"]["failed"] == 1
    with db.open() as s:
        assert [r.ok for r in s.scalars(select(NewsTranslation))] == [False]
    again = T0 + timedelta(hours=8)
    ai = FakeAI()
    Pipeline(db, cfg, FakeFetcher(site()), ai, now=again).run(again + timedelta(minutes=10))
    assert ai.prompts["translate"] == []


def test_translate_page_blocks_and_escape():
    """원문 덩어리: 소제목·문단·목록·인용·사진·사진 설명·표. 글은 모두 이스케이프(AI가 HTML을 넣어도 글자로)."""
    from moonlet_server.news.translate import _segments, page_blocks, render

    long = "This paragraph is long enough to keep as a real article paragraph."
    doc = (f"<html><body><nav><p>{long} nav</p></nav><article><h2>Markets fall</h2><p>{long} one</p>"
           f"<ul><li>first point</li><li>second point</li></ul><blockquote><p>{long} quote</p></blockquote>"
           f'<figure><img src="/i/a.jpg" width="800"><figcaption>Photo caption</figcaption></figure>'
           f'<img src="/i/pixel.gif" width="1"><img src="javascript:alert(1)">'
           f"<table><tr><th>Year</th><th>Sales</th></tr><tr><td>2025</td><td>$3bn</td></tr></table>"
           f"<p>{long} two</p><p>{long} three</p><p>{long} four</p></article><script>x()</script></body></html>").encode()
    blocks = page_blocks(doc, "https://site.test/a/b")
    kinds = [k for k, _ in blocks]
    assert kinds == ["h2", "p", "li", "li", "q", "img", "cap", "table", "p", "p", "p"]
    assert blocks[5] == ("img", "https://site.test/i/a.jpg") and blocks[7] == ("table", [["Year", "Sales"], ["2025", "$3bn"]])
    segs, shaped, cut = _segments(blocks)
    ko = {n: f"<b>{v}</b>" for n, v in segs.items()}
    out = render("제목 <script>", shaped, ko, segs, "https://site.test/i/a.jpg", cut)
    assert "<script>" not in out and "&lt;b&gt;" in out and "<h1>제목 &lt;script&gt;</h1>" in out
    assert out.count("<img") == 1 and "<ul>" in out and "<blockquote>" in out and "<table>" in out and not cut


def test_wrapped_answers_are_read(db):
    run = Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), FakeAI(wrap=True), now=T0).run(T0 + timedelta(minutes=10))
    assert run.status == "ok" and run.stats["items"] == 3 and run.stats["written"] == 3 and run.stats["ranked_by_ai"] == 3


class LeadAI(FakeAI):
    """묶음마다 lead를 고른다 — 제목에 `lead_word`가 든 기사(없으면 lead 칸 없음)."""

    def __init__(self, lead_word):
        super().__init__()
        self.lead_word = lead_word

    def _ask(self, stage, model, system, prompt):
        answer = super()._ask(stage, model, system, prompt)
        if stage == "cluster":
            titles = {a["id"]: a["title"] for a in json.loads(prompt)["articles"]}
            for g in answer["groups"]:
                g["lead"] = next((i for i in g["articles"] if self.lead_word in titles[i]), None)
        return answer


def test_cluster_prompt_defines_same_event(db):
    ai = FakeAI()
    Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), ai, now=T0).run(T0 + timedelta(minutes=10))
    p = ai.prompts["cluster"][0]
    assert any("확실하지 않으면 나눈다" in r for r in p["same_event"]) and "lead" in p["reply_shape"]["groups"][0]


@pytest.mark.parametrize("word, anchor", [
    ("시장", "금리 인상에 시장 출렁"),  # 모델이 고른 대표 기사(신뢰도가 낮아도)
    ("올린 한은", "금리 인상 결정"),  # 신호용(구글 뉴스) 기사를 고르면 신뢰도 순으로
    ("없는 말", "금리 인상 결정"),  # lead가 없으면 신뢰도 순으로
])
def test_issue_anchor_follows_lead(db, word, anchor):
    run = Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), LeadAI(word), now=T0).run(T0 + timedelta(minutes=10))
    assert run.status == "ok", run.error
    with db.open() as s:
        titles = set(s.scalars(select(NewsIssue.anchor_title).where(NewsIssue.perspective == "kr_econ")))
    assert anchor in titles


def test_second_round_updates_issue_and_reuses_text(db):
    cfg = cfg_with(SOURCES)
    Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0).run(T0 + timedelta(minutes=10))
    later = T0 + timedelta(hours=4)
    pages = site(extra_yna=[("금리 진전 추가 인상 시사", "https://yna.test/3", "진전")])
    ai = FakeAI()
    run = Pipeline(db, cfg, FakeFetcher(pages), ai, now=later).run(later + timedelta(minutes=10))
    assert run.status == "ok", run.error
    # 새 기사만 2단계로(이미 본 URL은 다시 넣지 않는다)
    assert [a["title"] for p in ai.prompts["cluster"] for a in p["articles"]] == ["금리 진전 추가 인상 시사"]
    with db.open() as s:
        rate = s.scalar(select(NewsIssue).where(NewsIssue.anchor_title == "금리 인상 결정"))
        items = {i.issue_id: i for i in s.scalars(select(NewsRunItem).where(NewsRunItem.run_id == run.id))}
        assert s.scalar(select(NewsArticle.id).where(NewsArticle.url == "https://yna.test/1")) is not None
        assert len(list(s.scalars(select(NewsArticle)))) == 8
    assert rate.version == 2 and rate.changed_ko == "바뀜" and items[rate.id].state == "update"
    # 카드 글은 진전된 이슈만 다시 쓴다
    assert [i["id"] for p in ai.prompts["write"] for i in p["issues"]] == [rate.id]
    assert {i.state for k, i in items.items() if k != rate.id} == {"same"}


def test_limit_failure_keeps_last_snapshot_and_retries(db):
    cfg = cfg_with(SOURCES)
    uid = owner_id(db)
    Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0).run(T0 + timedelta(minutes=10))
    later = T0 + timedelta(hours=4)
    pages = site(extra_yna=[("Gemini 기사는 아니지만 새 소식", "https://yna.test/4", "새")])
    failed = Pipeline(db, cfg, FakeFetcher(pages), FakeAI(fail={"cluster": AiError("You've hit your limit", "limit")}),
                      now=later).run(later + timedelta(minutes=10))
    assert failed.status == "failed" and failed.error_kind == "limit" and "limit" in failed.error
    assert failed.ai_calls == 1  # 실패도 호출 수를 남긴다
    with db.open() as s:
        assert s.scalar(select(NewsRunItem.id).where(NewsRunItem.run_id == failed.id)) is None
        kept = s.scalar(select(NewsArticle).where(NewsArticle.url == "https://yna.test/4"))
        assert kept is not None and kept.scored_at is None  # 받은 기사는 남고 다음 회차가 다시 본다
    feed = build_feed(db, uid, cfg)
    assert feed["notice"] == "11:00 회차를 Claude 한도로 못 만들었어요 · 지난 회차를 보여 드려요" and feed["run"]["label"] == "07:00 기준" and feed["items"]
    # 다음 회차: 같은 피드(ETag면 304)여도 남은 기사를 다시 묶는다
    nxt = later + timedelta(hours=4)
    ai = FakeAI()
    ok = Pipeline(db, cfg, FakeFetcher(pages), ai, now=nxt).run(nxt + timedelta(minutes=10))
    assert ok.status == "ok" and "Gemini 기사는 아니지만 새 소식" in [a["title"] for a in ai.prompts["cluster"][0]["articles"]]
    assert build_feed(db, uid, cfg)["notice"] is None


class ScoreAI(FakeAI):
    """제목 첫 낱말마다 점수를 준다(자리 순서 시험)."""

    def __init__(self, scores):
        super().__init__()
        self.SCORES = scores


def _rounds(db, cfg, steps):
    """steps = [(T0 뒤 시간, 연합 기사 제목들, 점수)] — 회차를 차례로 돌고 회차마다 {카드 원제: state}."""
    out = []
    for hours, titles, scores in steps:
        now = T0 + timedelta(hours=hours)
        pages = {"https://yna.test/rss": rss([(t, f"https://yna.test/{hours}-{n}", "x") for n, t in enumerate(titles)])}
        run = Pipeline(db, cfg, FakeFetcher(pages), ScoreAI(scores), now=now).run(now + timedelta(minutes=10))
        assert run.status == "ok", run.error
        with db.open() as s:
            out.append({i.anchor_title.split()[0]: item.state for item, i in s.execute(
                select(NewsRunItem, NewsIssue).join(NewsIssue, NewsIssue.id == NewsRunItem.issue_id)
                .where(NewsRunItem.run_id == run.id).order_by(NewsRunItem.rank))})
    return out


def test_new_issues_take_seats_first(db):
    """UP-330 A: 자리는 새 소식 → 업데이트 → 나머지, 그 안에서 점수순. 기준점은 그대로."""
    cfg = cfg_with(SOURCES[:1])
    cfg["per_perspective"] = 3
    first, second, third = _rounds(db, cfg, [
        (0, ["가 하나", "나 하나", "다 하나", "라 하나"], {"가": 9, "나": 8, "다": 7, "라": 6}),
        (2, ["마 새것", "바 새것"], {"마": 6, "바": 5}),
        (4, ["다 진전 있음", "사 새것", "아 낮음"], {"다": 7, "사": 6, "아": 2}),
    ])
    assert first == {"가": "new", "나": "new", "다": "new"}  # 라는 자리에서 밀렸다
    # 밀렸던 라(6점)도 어느 회차에도 실린 적이 없으니 새 소식 — 점수 높은 옛 가·나·다보다 먼저 앉는다
    assert second == {"라": "new", "마": "new", "바": "new"}
    assert third == {"사": "new", "다": "update", "가": "same"}  # 아는 기준점 5 밑


def test_total_cut_uses_same_order(db):
    cfg = cfg_with(SOURCES[:1] + [{"id": "bbc", "name": "BBC", "perspective": "world_econ", "url": "https://bbc.test/rss"}])
    cfg["total"] = 2
    Pipeline(db, cfg, FakeFetcher({"https://yna.test/rss": rss([("가 하나", "https://yna.test/1", "x"), ("나 하나", "https://yna.test/2", "x")])}),
             ScoreAI({"가": 9, "나": 9}), now=T0).run(T0 + timedelta(minutes=10))
    later = T0 + timedelta(hours=2)
    run = Pipeline(db, cfg, FakeFetcher({"https://bbc.test/rss": rss([("다 새것", "https://bbc.test/1", "x")])}),
                   ScoreAI({"다": 6}), now=later).run(later + timedelta(minutes=10))
    with db.open() as s:
        got = {i.anchor_title: item.state for item, i in s.execute(select(NewsRunItem, NewsIssue).join(
            NewsIssue, NewsIssue.id == NewsRunItem.issue_id).where(NewsRunItem.run_id == run.id))}
    assert len(got) == 2 and got["다 새것"] == "new" and run.stats["states"] == {"new": 1, "same": 1}


def test_kind_follows_last_shown_round(db):
    """진전했지만 밀렸던 소식은 다음에 실릴 때 업데이트, 그 뒤 진전이 없으면 same."""
    cfg = cfg_with(SOURCES[:1])
    cfg["per_perspective"] = 1
    got = _rounds(db, cfg, [
        (0, ["가 하나"], {"가": 6}),
        (2, ["가 진전", "나 새것"], {"가": 6, "나": 9}),  # 나가 자리를 차지 — 가의 진전은 밀렸다
        (4, [], {}),
        (6, [], {}),
    ])
    assert got == [{"가": "new"}, {"나": "new"}, {"가": "update"}, {"나": "same"}]


def test_cleanup_keeps_cards_and_drops_old_bodies(db):
    """UP-331 B: 31일 된 스냅샷은 남기고, 15일 된 본문은 지운다(♡ 본문은 남긴다)."""
    cfg = cfg_with(SOURCES)
    uid = owner_id(db)
    old = Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0).run(T0 + timedelta(minutes=10))
    with db.open() as s:
        items = len(list(s.scalars(select(NewsRunItem.id))))
        liked, other = (s.scalar(select(NewsArticle).where(NewsArticle.url == u)) for u in ("https://yna.test/1", "https://yna.test/2"))
        assert liked.body and other.body
        ids = liked.id, other.id
        liked_issue = liked.issue_id
    set_liked(db, uid, liked_issue, True)
    for days, bodies in ((13, [True, True]), (15, [True, False]), (31, [True, False])):
        now = T0 + timedelta(days=days)
        assert Pipeline(db, cfg, FakeFetcher({}), FakeAI(), now=now).run(now).status == "ok"
        with db.open() as s:
            assert [bool(s.get(NewsArticle, i).body) for i in ids] == bodies
    with db.open() as s:
        assert s.get(NewsRun, old.id) is not None and len(list(s.scalars(select(NewsRunItem.id).where(NewsRunItem.run_id == old.id)))) == items


def test_db_is_not_locked_while_waiting(db, tmp_path):
    """바깥 접속·AI를 기다리는 동안 다른 연결이 곧바로 쓸 수 있다(issue #908 — 회차마다 몇 분씩 앱의 쓰기가 막혔다)."""
    waits: list[str] = []
    one = threading.Lock()  # 나란히 도는 AI·접속 스레드끼리 서로의 확인에 걸리지 않게

    def write_now(where):
        with one:
            other = sqlite3.connect(tmp_path / "m.db", timeout=0)
            try:
                other.execute("BEGIN IMMEDIATE")  # 다른 쓰기가 열려 있으면 바로 database is locked
                other.rollback()
            finally:
                other.close()
            waits.append(where)

    class Ai(FakeAI):
        def _ask(self, stage, *args):
            write_now(stage)
            return super()._ask(stage, *args)

    class Fetcher(FakeFetcher):
        def get(self, url, conditional=False):
            write_now("feed" if conditional else "page")
            return super().get(url, conditional)

    cfg = cfg_with(SOURCES)
    run = Pipeline(db, cfg, Fetcher(site()), Ai(), now=T0).run(T0 + timedelta(minutes=10))
    assert run.status == "ok", run.error
    assert set(waits) == {"feed", "cluster", "page", "rank", "write", "translate"}
    # 새 이슈·진전된 이슈·새 본문이 섞인 다음 회차도
    later = T0 + timedelta(hours=4)
    pages = site(extra_yna=[("금리 진전 추가 인상 시사", "https://yna.test/3", "진전"), ("Gemini 새 소식", "https://yna.test/4", "새")])
    pages["https://yna.test/4"] = page("새 소식 본문")
    waits.clear()
    run = Pipeline(db, cfg, Fetcher(pages), Ai(), now=later).run(later + timedelta(minutes=10))
    assert run.status == "ok", run.error
    assert {"cluster", "page", "rank", "write"} <= set(waits)
    with db.open() as s:
        issues = {i.anchor_title: i for i in s.scalars(select(NewsIssue))}
        items = {i.issue_id: i.state for i in s.scalars(select(NewsRunItem).where(NewsRunItem.run_id == run.id))}
        new = issues["Gemini 새 소식"]
        art = s.scalar(select(NewsArticle).where(NewsArticle.url == "https://yna.test/4"))
    assert items[new.id] == "new" and items[issues["금리 인상 결정"].id] == "update"
    assert art.issue_id == new.id and len(art.body) > 200 and new.title_ko == "카드 Gemini 새 소식" and new.text_version == 1


def test_bug_in_stage_fails_round_without_crash(db):
    cfg = cfg_with(SOURCES)
    run = Pipeline(db, cfg, FakeFetcher(site()), FakeAI(fail={"rank": ValueError("boom")}), now=T0).run(T0)
    assert run.status == "failed" and run.error_kind == "bug"
    assert Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0).run(T0) is None  # 같은 회차는 한 번만


def test_feed_per_person(db):
    cfg = cfg_with(SOURCES)
    uid = owner_id(db)
    Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0).run(T0 + timedelta(minutes=10))
    feed = build_feed(db, uid, cfg)
    titles = [c["title"] for c in feed["items"]]
    assert titles[0] == "카드 금리 인상 결정" and feed["run"]["new"] == 3
    first = feed["items"][0]
    assert first["url"] == "https://yna.test/1" and first["image"] == "https://img.example/a.jpg" and first["outlets"] == 3
    # 읽은 카드는 제자리(LEADER-1101)
    mark_read(db, uid, first["issue_id"])
    feed = build_feed(db, uid, cfg)
    assert feed["items"][0]["issue_id"] == first["issue_id"] and feed["items"][0]["read"] and not feed["items"][1]["read"]
    # 새 진전이면 '업데이트'로 맨 위 묶음에 — 옛 자리에서는 빠진다(같은 소식은 한 번만)
    later = T0 + timedelta(hours=4)
    pages = site(extra_yna=[("금리 진전 추가", "https://yna.test/3", "진전")])
    run2 = Pipeline(db, cfg, FakeFetcher(pages), FakeAI(), now=later).run(later + timedelta(minutes=10))
    feed = build_feed(db, uid, cfg)
    ids = [c["issue_id"] for c in feed["items"]]
    assert len(ids) == len(set(ids)) == 3
    again = feed["items"][0]
    assert again["issue_id"] == first["issue_id"] and again["updated"] and not again["read"] and again["state"] == "update"
    assert again["run_id"] == run2.id and (feed["run"]["new"], feed["run"]["update"]) == (0, 1)
    # 진전 없는 이슈는 처음 실린 회차 묶음에, 그 회차 점수 그대로(회차 감쇠 없음)
    semi = next(c for c in feed["items"] if c["title"] == "카드 반도체 수출 늘어")
    with db.open() as s:
        base = s.scalar(select(NewsRunItem.score).where(NewsRunItem.issue_id == semi["issue_id"], NewsRunItem.run_id == semi["run_id"]))
    assert semi["state"] == "new" and semi["run_id"] != run2.id and semi["score"] == pytest.approx(base, abs=0.01)
    assert feed["groups"][semi["run_id"]]["new"] == 3  # 그 회차에 처음 실린 수(업데이트로 올라간 것도 센다)
    # 지난 회차를 고르면 그 회차까지만 보고 정한다
    old = build_feed(db, uid, cfg, semi["run_id"])
    assert [c["issue_id"] for c in old["items"]][0] == first["issue_id"] and {c["state"] for c in old["items"]} == {"new"}
    # 관심 없음은 빠지고, 관점 가중치는 곱한다
    set_hidden(db, uid, semi["issue_id"], True)
    with db.open() as s:
        s.add(NewsUserPrefs(user_id=uid, weights={"ai": 0.5}))
        s.commit()
    feed = build_feed(db, uid, cfg)
    assert semi["issue_id"] not in [c["issue_id"] for c in feed["items"]] and feed["groups"][semi["run_id"]]["new"] == 2
    claude = next(c for c in feed["items"] if c["perspective"] == "ai")
    with db.open() as s:
        base = s.scalar(select(NewsRunItem.score).where(NewsRunItem.issue_id == claude["issue_id"], NewsRunItem.run_id == claude["run_id"]))
    assert claude["score"] == pytest.approx(base * 0.5, abs=0.01)
    # 관점 기본 가중치(구성 perspectives.ai.weight — 노바 구성 쓰기, ③ PR-6)도 곱한다: 기본 × 사람별
    tuned = json.loads(json.dumps(cfg))
    tuned["perspectives"]["ai"]["weight"] = 0.8
    again = next(c for c in build_feed(db, uid, tuned)["items"] if c["issue_id"] == claude["issue_id"])
    assert again["score"] == pytest.approx(base * 0.8 * 0.5, abs=0.01)


def _feed_run(s, slot, items, status="ok"):
    """성공 회차 하나: items = [(이슈 또는 None(새로 만듦), state, 점수[, 관점])]. (회차, 이슈들)"""
    run = NewsRun(slot_at=slot, started_at=slot, status=status)
    s.add(run)
    s.flush()
    out = []
    for n, (issue, state, score, *p) in enumerate(items, 1):
        if issue is None:
            issue = NewsIssue(perspective=p[0] if p else "ai", anchor_title=f"{slot:%d%H}-{n}", version=1, text_version=1, first_seen_at=slot,
                              last_progress_at=slot, last_article_at=slot)
            s.add(issue)
            s.flush()
        s.add(NewsRunItem(run_id=run.id, issue_id=issue.id, rank=n, score=score, perspective=issue.perspective, state=state))
        out.append(issue)
    s.flush()
    return run, out


def test_feed_groups_and_order(db):
    """묶음은 회차 최근 순, 맨 위는 새 소식 → 업데이트, 지난 묶음은 점수순. 옛 state(처음 실렸는데 same)도 그 회차의 새 소식이다."""
    cfg, uid = cfg_with(SOURCES), owner_id(db)
    with db.open() as s:
        r1, (a, b, c) = _feed_run(s, T0, [(None, "new", 50), (None, "same", 90), (None, "update", 70)])  # 옛 기록: 처음인데 same·update
        _feed_run(s, T0 + timedelta(hours=1), [(None, "new", 99)], status="failed")  # 실패 회차는 묶음이 아니다
        r2, (_, _, d) = _feed_run(s, T0 + timedelta(hours=4), [(a, "update", 95), (b, "same", 90), (None, "new", 60)])
        r3, (_, _, e, f) = _feed_run(s, T0 + timedelta(hours=8), [(a, "same", 99), (b, "update", 80), (None, "new", 40), (None, "new", 45)])
        ids = {n: i.id for n, i in zip("abcdef", (a, b, c, d, e, f))}
        runs = r1.id, r2.id, r3.id
        s.commit()
    feed = build_feed(db, uid, cfg)
    got = [(c["issue_id"], c["run_id"], c["state"]) for c in feed["items"]]
    assert got == [(ids["f"], runs[2], "new"), (ids["e"], runs[2], "new"), (ids["b"], runs[2], "update"),
                   (ids["a"], runs[1], "update"), (ids["d"], runs[1], "new"), (ids["c"], runs[0], "new")]
    assert (feed["run"]["new"], feed["run"]["update"]) == (2, 1) and not feed["more"]
    assert {k: v["new"] for k, v in feed["groups"].items()} == {runs[2]: 2, runs[1]: 1, runs[0]: 3}
    # 지난 회차를 고르면 그 회차까지만: a는 업데이트된 두 번째 회차, b는 처음 실린 첫 회차
    feed = build_feed(db, uid, cfg, runs[1])
    assert [(c["issue_id"], c["state"]) for c in feed["items"]] == [(ids["d"], "new"), (ids["a"], "update"), (ids["b"], "new"), (ids["c"], "new")]
    # 지나침은 순서에 쓰지 않는다
    mark_skipped(db, uid, [ids["f"]])
    assert build_feed(db, uid, cfg)["items"][0]["issue_id"] == ids["f"]


def test_read_follows_text_version(db):
    """진전했지만 글이 아직 그대로(version만 오름)면 읽음 그대로, 글이 새로 쓰이면 업데이트. 옛 글을 읽은 것은 새 글의 읽음이 아니다."""
    cfg, uid = cfg_with(SOURCES), owner_id(db)
    with db.open() as s:
        _, (i,) = _feed_run(s, T0, [(None, "new", 50)])
        issue = i.id
        s.get(NewsIssue, issue).version = 2
        s.commit()
    mark_read(db, uid, issue)
    [c] = build_feed(db, uid, cfg)["items"]
    assert c["read"] and not c["updated"] and mark_skipped(db, uid, [issue]) == 0
    with db.open() as s:
        s.get(NewsIssue, issue).text_version = 2
        s.commit()
    [c] = build_feed(db, uid, cfg)["items"]
    assert not c["read"] and c["updated"]


def test_feed_pages_have_no_gaps_or_repeats(db):
    """쪽 경계: 1쪽·2쪽…은 늘 같은 순서의 앞부분이고 빠지거나 겹치는 카드가 없다. 관점을 고르면 지난 묶음까지 거른다."""
    cfg, uid = cfg_with(SOURCES), owner_id(db)
    with db.open() as s:
        before = []
        for r in range(25):
            old = [(i, "same", 10) for i in before[:2]] + [(i, "update", 10) for i in before[2:3]]
            _, issues = _feed_run(s, T0 + timedelta(hours=4 * r), old + [(None, "new", n, "ai" if n % 3 else "kr_econ") for n in range(7)])
            before = issues[len(old):]
        long_lived = NewsIssue(perspective="ai", anchor_title="오래", version=1, text_version=1, first_seen_at=T0 - timedelta(days=30),
                               last_progress_at=T0, last_article_at=T0)  # 아주 오래전에 생겨 이제 처음 실린 이슈
        s.add(long_lived)
        s.flush()
        top, _ = _feed_run(s, T0 + timedelta(hours=100), [(long_lived, "same", 5)])
        s.commit()
        total, first = 25 * 7 + 1, long_lived.id
    whole = [c["issue_id"] for c in build_feed(db, uid, cfg, pages=99)["items"]]
    assert len(whole) == len(set(whole)) == total and whole[0] == first
    for pages in range(1, 8):
        feed = build_feed(db, uid, cfg, pages=pages)
        assert [c["issue_id"] for c in feed["items"]] == whole[:pages * 30] and feed["more"] is (pages * 30 < total)
    econ = build_feed(db, uid, cfg, perspective="kr_econ", pages=99)["items"]
    assert len(econ) == 25 * 3 and [c["issue_id"] for c in econ] == [
        c["issue_id"] for c in build_feed(db, uid, cfg, pages=99)["items"] if c["perspective"] == "kr_econ"]
    assert build_feed(db, uid, cfg, perspective="android")["items"] == []
    # 딱 30장이면 더 없다
    with db.open() as s:
        s.query(NewsRunItem).delete()
        s.query(NewsRun).delete()
        _feed_run(s, T0, [(None, "new", n) for n in range(30)])
        s.commit()
    feed = build_feed(db, uid, cfg)
    assert len(feed["items"]) == 30 and not feed["more"]


def test_notice_says_when_it_will_be_made(db):
    cfg, uid = cfg_with(SOURCES), owner_id(db)
    with db.open() as s:
        _feed_run(s, utc(kst(7)), [(None, "new", 50)])
        s.commit()
    rid = _limited(db, kst(11), kst(13, 30))
    note = lambda h, m: build_feed(db, uid, cfg, now=utc(kst(h, m)))["notice"]  # noqa: E731
    assert note(11, 5) == "11:00 회차를 Claude 한도로 못 만들었어요 · 13:30쯤 다시 만들어요"
    assert note(14, 40) == "11:00 회차를 Claude 한도로 못 만들었어요 · 지난 회차를 보여 드려요"  # 이제 다음 회차에 맡긴다
    with db.open() as s:
        s.get(NewsRun, rid).error_kind = "bug"
        s.commit()
    assert note(11, 5) == "11:00 회차를 못 만들었어요 · 지난 회차를 보여 드려요"


def test_feedback_reorders_feed(db):
    """④ PR-7: ♡·관심 없음·출처 덜 보기가 이 사람 피드 순서를 바꾼다(지나침은 아님, LEADER-1101). 다른 사람 피드는 그대로."""
    cfg = cfg_with(SOURCES)
    uid = owner_id(db)
    Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0).run(T0 + timedelta(minutes=10))
    before = build_feed(db, uid, cfg)["items"]
    score = {c["issue_id"]: c["score"] for c in before}
    order = [c["title"] for c in before]
    ai = next(c for c in before if c["perspective"] == "ai")
    kr = [c for c in before if c["perspective"] == "kr_econ"]
    # ♡: 그 관점 사람별 가중치 +0.05, 다시 눌러도 두 번 안 올림, 빼면 되돌림
    assert set_liked(db, uid, ai["issue_id"], True) and set_liked(db, uid, ai["issue_id"], True)
    with db.open() as s:
        assert s.get(NewsUserPrefs, uid).weights == {"ai": 1.05}
    liked = next(c for c in build_feed(db, uid, cfg)["items"] if c["issue_id"] == ai["issue_id"])
    assert liked["score"] == pytest.approx(score[ai["issue_id"]] * 1.05, abs=0.01)
    set_liked(db, uid, ai["issue_id"], False)
    with db.open() as s:
        assert s.get(NewsUserPrefs, uid).weights == {"ai": 1.0}
    # 위아래 끝: 1.5를 넘지 않는다, 저장된 값이 범위 밖이어도 0.5~1.5로 읽는다
    for _ in range(30):  # ♡ 30번(매번 ♡ 표시만 지워 새로 누른 것으로) → +1.5여도 1.5에서 멈춘다
        set_liked(db, uid, ai["issue_id"], True)
        with db.open() as s:
            st = s.get(NewsUserIssue, (uid, ai["issue_id"]))
            st.liked = False
            s.commit()
    with db.open() as s:
        assert s.get(NewsUserPrefs, uid).weights == {"ai": 1.5}
        s.get(NewsUserPrefs, uid).weights = {"ai": 9.0, "kr_econ": 0.01}
        s.commit()
    feed = {c["issue_id"]: c["score"] for c in build_feed(db, uid, cfg)["items"]}
    assert feed[ai["issue_id"]] == pytest.approx(score[ai["issue_id"]] * 1.5, abs=0.01)
    assert feed[kr[0]["issue_id"]] == pytest.approx(score[kr[0]["issue_id"]] * 0.5, abs=0.01)
    with db.open() as s:
        s.get(NewsUserPrefs, uid).weights = {}
        s.commit()
    # 출처 덜 보기 ×0.5(그 출처만 다룬 이슈) · 관심 없음 제외. 지나침은 점수를 바꾸지 않는다
    top = before[0]
    mark_skipped(db, uid, [top["issue_id"]])
    set_muted(db, uid, "hn", True)
    set_hidden(db, uid, kr[-1]["issue_id"], True)
    set_liked(db, uid, ai["issue_id"], True)
    after = build_feed(db, uid, cfg)["items"]
    got = {c["issue_id"]: c["score"] for c in after}
    assert kr[-1]["issue_id"] not in got
    assert got[top["issue_id"]] == pytest.approx(score[top["issue_id"]], abs=0.01)
    assert got[ai["issue_id"]] == pytest.approx(score[ai["issue_id"]] * 0.5 * 1.05, abs=0.01)
    assert [c["title"] for c in after] != order and after[0]["issue_id"] == top["issue_id"]
    # 다른 사람 피드는 그대로
    assert [c["title"] for c in build_feed(db, uid + 1, cfg)["items"]] == order


def test_feed_empty_before_first_round(db):
    assert build_feed(db, owner_id(db), cfg_with(SOURCES)) == {"run": None, "notice": None, "items": [], "groups": {}, "more": False, "fresh": {}}


# ---- 주기 작업 ----

def kst(h, m=0, day=23):
    return datetime(2026, 11, day, h, m, tzinfo=KST)


def test_due_slot_and_next_start():
    cfg = news_config.DEFAULT_CONFIG
    assert due_slot(kst(6, 49), cfg) is None
    assert due_slot(kst(6, 50), cfg) == kst(7)
    assert due_slot(kst(8, 0), cfg) == kst(7)  # 놓친 회차 60분 안 따라잡기
    assert due_slot(kst(8, 1), cfg) is None
    assert due_slot(kst(0, 0), cfg) == kst(23, day=22)  # 자정 넘김
    assert due_slot(kst(0, 1), cfg) is None
    assert next_start(kst(7, 30), cfg) == kst(10, 50)
    assert next_start(kst(23, 30), cfg) == kst(6, 50, day=24)


def test_scheduler_runs_due_slot_once(db, tmp_path):
    calls = []

    class P:
        fetcher = FakeFetcher({})

        def run(self, slot_at):
            calls.append(slot_at)
            with db.open() as s:
                r = NewsRun(slot_at=slot_at, started_at=slot_at, status="ok")
                s.add(r)
                s.commit()
                s.refresh(r)
                s.expunge(r)
            return r

    sched = NewsScheduler(db.settings, db, pipeline_factory=lambda cfg: P())
    assert sched.run_due(kst(6, 40)) is None and not calls
    assert sched.run_due(kst(6, 55)).status == "ok"
    assert sched.run_due(kst(7, 20)) is None  # 같은 회차는 다시 안 돈다
    assert calls == [datetime(2026, 11, 22, 22, 0)]
    # 기본 구성 파일을 data/news/config.json에 써 둔다
    path = tmp_path / "data" / "news" / "config.json"
    assert json.loads(path.read_text())["slots"] == [7, 11, 15, 19, 23]


def utc(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _limited(db, slot, resets, stats=None, kind="limit"):
    """한도로 못 만든 회차 하나(slot·resets는 KST)."""
    with db.open() as s:
        run = NewsRun(slot_at=utc(slot), started_at=utc(slot), status="failed", error="cluster: 한도", error_kind=kind,
                      stats={**({"resets_at": utc(resets).isoformat()} if resets else {}), **(stats or {})})
        s.add(run)
        s.commit()
        return run.id


def _retrier(db, ai=None):
    cfg = cfg_with(SOURCES)
    made = []

    def factory(c):
        made.append(Pipeline(db, cfg, FakeFetcher(site()), ai or FakeAI(), now=utc(kst(11, 32))))
        return made[-1]
    return NewsScheduler(db.settings, db, pipeline_factory=factory), made


def test_limited_round_is_made_again_once(db):
    """한도가 풀리고 2분 뒤 같은 줄로 한 번만. 재시작(새 스케줄러) 뒤에도 다시 하지 않는다."""
    rid = _limited(db, kst(11), kst(11, 30))
    sched, made = _retrier(db)
    assert sched.next_wake(kst(11, 10)) == kst(11, 32)
    assert sched.run_retry(kst(11, 31)) is None and not made
    run = sched.run_retry(kst(11, 32))
    assert run.id == rid and run.status == "ok" and run.error is None and run.error_kind is None and run.ai_calls > 0
    assert run.stats["retry"]["first_error"] == "cluster: 한도" and run.stats["items"] == 3 and "resets_at" not in run.stats
    assert sched.run_retry(kst(11, 33)) is None and _retrier(db)[0].run_retry(kst(11, 34)) is None
    with db.open() as s:
        assert len(list(s.scalars(select(NewsRun.id)))) == 1


def test_limited_again_waits_for_next_round(db):
    _limited(db, kst(11), kst(11, 30))
    sched, made = _retrier(db, FakeAI(fail={"cluster": AiError("또 한도", "limit", utc(kst(12, 30)))}))
    run = sched.run_retry(kst(11, 40))
    assert run.status == "failed" and run.error_kind == "limit" and run.stats["retry"] and run.stats["resets_at"] == utc(kst(12, 30)).isoformat()
    assert sched.run_retry(kst(12, 40)) is None and len(made) == 1


def test_retry_mark_survives_a_crash(db):
    """다시 만들기 도중 서버가 꺼져도 표시가 남아 두 번 다시 돌지 않는다."""
    rid = _limited(db, kst(11), kst(11, 30))
    sched, made = _retrier(db)

    class Dead(Pipeline):
        def collect(self, s):
            raise SystemExit
    sched.pipeline_factory = lambda c: Dead(db, cfg_with(SOURCES), FakeFetcher(site()), FakeAI())
    with pytest.raises(SystemExit):
        sched.run_retry(kst(11, 40))
    with db.open() as s:
        assert s.get(NewsRun, rid).stats["retry"]
    assert _retrier(db)[0].run_retry(kst(11, 41)) is None


@pytest.mark.parametrize("resets, now, again", [
    (kst(14, 18), kst(14, 20), True),  # 15시 회차는 14:50 시작 — 딱 30분 남음
    (kst(14, 19), kst(14, 21), False),  # 29분 남음 → 다음 회차에
    (kst(11, 30), kst(14, 21), False),  # 서버가 늦게 깸
    (kst(16, 0), kst(16, 2), False),  # 다음 회차(15시)가 이미 지났다
    (None, kst(12, 0), False),  # 풀리는 시각을 모름
])
def test_retry_needs_room_before_next_round(db, resets, now, again):
    _limited(db, kst(11), resets)
    sched, made = _retrier(db)
    assert (sched.run_retry(now) is not None) is again and len(made) == int(again)


def test_retry_only_last_failed_round(db):
    first, last = _limited(db, kst(7), kst(11, 30)), _limited(db, kst(11), kst(11, 30))
    sched, made = _retrier(db)
    assert sched.run_retry(kst(11, 32)).id == last and sched.run_retry(kst(11, 33)) is None
    with db.open() as s:
        assert s.get(NewsRun, first).status == "failed"


@pytest.mark.parametrize("later", ["ok", "bug", "running"])
def test_no_retry_when_a_later_round_exists(db, later):
    _limited(db, kst(7), kst(11, 30))
    with db.open() as s:
        s.add(NewsRun(slot_at=utc(kst(11)), started_at=utc(kst(11)), status="failed" if later == "bug" else later,
                      error_kind="bug" if later == "bug" else None))
        s.commit()
    sched, made = _retrier(db)
    assert sched.run_retry(kst(11, 32)) is None and not made


@pytest.mark.parametrize("text, now, want", [
    # 운영 기록(DV-1854, news_runs 15·21)
    ("cluster: You've hit your 5-hour limit · resets 5:30pm (Asia/Seoul)", kst(14, 50, 24), kst(17, 30, 24)),
    ("cluster: You've hit your 5-hour limit · resets 1:30pm (Asia/Seoul) · out of usage credits", kst(10, 55, 25), kst(13, 30, 25)),
    ("You've hit your weekly limit · resets Nov 29 at 7pm (Asia/Seoul)", kst(10, 0, 25), kst(19, 0, 29)),
    ("You've hit your weekly limit · resets Jan 2 at 7pm (Asia/Seoul)", datetime(2026, 12, 30, 10, tzinfo=KST), datetime(2027, 1, 2, 19, tzinfo=KST)),
    ("You've hit your 5-hour limit · resets 12:30am (Asia/Seoul)", kst(22, 50, 24), kst(0, 30, 25)),  # 자정 넘김
    ("You've hit your 5-hour limit · resets 12:10pm (Asia/Seoul)", kst(10, 50, 24), kst(12, 10, 24)),
    ("You've hit your 5-hour limit · resets 1:30pm (Asia/Seoul)", kst(13, 31, 24), kst(13, 30, 24)),  # 막 풀렸다
    ("You've hit your limit", kst(10), None),
    ("Claude AI usage limit reached|1795300000", kst(10), None),
    ("resets 1:30pm (Mars/Base)", kst(10), None),
])
def test_claude_limit_reset_time(text, now, want):
    assert ClaudeCli.resets_at(text, now) == (want and utc(want))


def test_claude_cli_limit_error_carries_reset(tmp_path):
    script, _ = fake_claude(tmp_path, {"type": "result", "is_error": True,
                                       "result": "You've hit your session limit · resets 1:30pm (Asia/Seoul) · out of usage credits"}, 1)
    with pytest.raises(AiError) as e:
        ClaudeCli(str(script)).ask("cluster", "haiku", "s", "p")
    assert e.value.kind == "limit" and e.value.resets_at.strftime("%H:%M") == "04:30"


@pytest.mark.parametrize("minute, again", [(0, True), (59, True), (61, False)])
def test_interrupted_round_after_restart(db, minute, again):
    """#901: 회차 도중 서버가 재시작됐다 — 스케줄러 시작 때 따라잡기(60분) 안이면 같은 줄로 다시 돌고, 지났으면 실패로 남는다."""
    cfg = cfg_with(SOURCES)
    slot = datetime(2026, 11, 22, 22, 0)  # UTC = 23일 07:00 KST
    Pipeline(db, cfg, FakeFetcher(site()), FakeAI(), now=T0 - timedelta(hours=8)).run(slot - timedelta(hours=8))
    with db.open() as s:
        run = NewsRun(slot_at=slot, started_at=T0, status="running")
        s.add(run)
        s.flush()
        issue = s.scalar(select(NewsIssue.id))
        s.add(NewsRunItem(run_id=run.id, issue_id=issue, rank=1, score=1, perspective="ai", state="new"))  # 성공 적기 직전에 끊김
        s.commit()
        run_id = run.id
    sched = NewsScheduler(db.settings, db, pipeline_factory=lambda c: Pipeline(
        db, cfg, FakeFetcher(site([("Gemini 새 소식", "https://yna.test/4", "새")])), FakeAI(), now=slot))
    assert sched.run_due(kst(7, 0) + timedelta(minutes=minute)) is None  # 이 프로세스가 도는 중인 회차는 건드리지 않는다
    sched.close_interrupted()
    ran = sched.run_due(kst(7, 0) + timedelta(minutes=minute))
    with db.open() as s:
        run = s.get(NewsRun, run_id)
        assert run.finished_at is not None
        if again:
            assert ran.id == run_id and run.status == "ok" and run.error is None and run.error_kind is None
            assert s.scalar(select(NewsArticle).where(NewsArticle.url == "https://yna.test/4")).issue_id
        else:
            assert ran is None and run.status == "failed" and run.error_kind == "restart"
    assert sched.run_due(kst(7, 0) + timedelta(minutes=minute)) is None  # 두 번 돌지 않는다
    feed = build_feed(db, owner_id(db), cfg)
    assert feed["notice"] == (None if again else "07:00 회차를 못 만들었어요 · 지난 회차를 보여 드려요")


def test_start_closes_interrupted_round(db, monkeypatch):
    """#901: start()가 끊긴 회차 정리를 먼저 하고 나서 회차를 돈다."""
    monkeypatch.setattr("moonlet_server.news.scheduler.START_DELAY_SECONDS", 0)
    with db.open() as s:
        s.add(NewsRun(slot_at=datetime(2026, 1, 1), started_at=datetime(2026, 1, 1), status="running"))
        s.commit()
    seen = []

    async def go():
        sched = NewsScheduler(db.settings, db)
        done = asyncio.Event()
        loop = asyncio.get_running_loop()

        def run_due(now):
            with db.open() as s:
                seen.append(s.scalar(select(NewsRun.status)))
            loop.call_soon_threadsafe(done.set)

        sched.run_due = run_due
        sched.start()
        await asyncio.wait_for(done.wait(), 5)
        await sched.close()

    asyncio.run(go())
    assert seen == ["failed"]


@pytest.mark.parametrize("limited, at", [(False, kst(10, 50)), (True, kst(11, 32))])
def test_loop_woken_just_before_start_is_not_late(db, monkeypatch, limited, at):
    """#926: 예정 시각 바로 앞에서 깨어도(시각을 볼 때마다 20ms가 흐름) 회차·다시 만들기가 5분을 건너뛰지 않는다."""
    if limited:
        _limited(db, kst(11), kst(11, 30))
    clock, started = [at - timedelta(milliseconds=30)], []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            clock[0] += timedelta(milliseconds=20)
            return clock[0] - timedelta(milliseconds=20)

    class Stop(Exception):
        pass

    async def sleep(seconds):
        if started:
            raise Stop
        clock[0] += timedelta(seconds=seconds)

    def factory(cfg):
        started.append(clock[0])
        raise RuntimeError("시작한 시각만 본다")

    clock[0] -= timedelta(seconds=60)  # 기동 직후 쉬는 1분
    monkeypatch.setattr("moonlet_server.news.scheduler.datetime", Clock)
    monkeypatch.setattr("moonlet_server.news.scheduler.asyncio", SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread))
    sched = NewsScheduler(db.settings, db, pipeline_factory=factory)
    sched.close_interrupted = lambda: None  # 시계를 건드리지 않게
    with pytest.raises(Stop):
        asyncio.run(sched._loop())
    assert at <= started[0] <= at + timedelta(seconds=2)


def _killed(db, sched, run):
    """run()을 부르다 서버가 꺼진 것처럼 멈춘다 → running 줄이 남는다."""
    class Dead(Pipeline):
        def collect(self, s):
            raise SystemExit
    factory = sched.pipeline_factory
    sched.pipeline_factory = lambda c: Dead(db, cfg_with(SOURCES), FakeFetcher(site()), FakeAI(), now=utc(kst(11, 32)))
    with pytest.raises(SystemExit):
        run()
    sched.pipeline_factory = factory


@pytest.mark.parametrize("now, again", [(kst(11, 50), True), (kst(12, 1), False)])
def test_limit_retry_cut_by_restart(db, now, again):
    """#901 × LEADER-1101: 한도로 다시 만들던 중 재시작 — 따라잡기 안이면 재시작 다시 만들기만 한 번 돌고, stats.retry는 남는다."""
    rid = _limited(db, kst(11), kst(11, 30))
    sched, made = _retrier(db)
    _killed(db, sched, lambda: sched.run_retry(kst(11, 40)))
    assert sched.run_due(kst(11, 41)) is None and sched.run_retry(kst(11, 41)) is None and not made  # 도는 중인 회차는 그대로
    sched, made = _retrier(db)  # 재시작
    sched.close_interrupted()
    with db.open() as s:
        run = s.get(NewsRun, rid)
        assert (run.status, run.error_kind) == ("failed", "restart") and run.stats["retry"]["first_error"] == "cluster: 한도"
    ran = sched.run_due(now)
    assert sched.run_retry(now) is None and sched.run_due(now) is None and len(made) == int(again)  # 겹쳐 돌지 않는다
    with db.open() as s:
        run = s.get(NewsRun, rid)
        assert run.status == ("ok" if again else "failed") and run.stats["retry"]["first_error"] == "cluster: 한도"
        assert bool(ran) is again and len(list(s.scalars(select(NewsRun.id)))) == 1


def test_limit_retry_stays_once_after_restart_round_hits_limit(db):
    """다시 만들던 중 끊긴 회차를 다시 돌다 또 한도 — 한도 다시 만들기는 이미 한 번 썼으니 더 하지 않는다."""
    rid = _limited(db, kst(11), kst(11, 30))
    sched, _ = _retrier(db)
    _killed(db, sched, lambda: sched.run_retry(kst(11, 40)))
    sched, made = _retrier(db, FakeAI(fail={"cluster": AiError("또 한도", "limit", utc(kst(12, 30)))}))
    sched.close_interrupted()
    run = sched.run_due(kst(11, 50))
    assert run.id == rid and run.error_kind == "limit" and run.stats["retry"]
    assert sched.run_retry(kst(12, 40)) is None and len(made) == 1


def test_restart_round_hits_limit_then_retries_once(db):
    """처음 회차가 끊겨 다시 돌다 한도 — 풀린 뒤 한도 다시 만들기를 한 번 한다(같은 줄)."""
    sched, _ = _retrier(db)
    _killed(db, sched, lambda: sched.run_due(kst(10, 52)))
    sched, made = _retrier(db, FakeAI(fail={"cluster": AiError("한도", "limit", utc(kst(12, 30)))}))
    sched.close_interrupted()
    run = sched.run_due(kst(11, 0))
    assert run.error_kind == "limit" and not run.stats.get("retry") and sched.run_due(kst(11, 5)) is None
    sched, made = _retrier(db)
    sched.close_interrupted()  # 한도 실패 줄은 건드리지 않는다
    assert sched.run_retry(kst(12, 31)) is None
    again = sched.run_retry(kst(12, 32))
    assert again.id == run.id and again.status == "ok" and again.stats["retry"] and len(made) == 1
    assert sched.run_retry(kst(12, 33)) is None


def test_config_fills_missing_keys(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"min_score": 6, "unknown": 1}))
    cfg = news_config.load_config(path)
    assert cfg["min_score"] == 6 and "unknown" not in cfg and cfg["slots"] == [7, 11, 15, 19, 23]
    path.write_text("{broken")
    assert news_config.load_config(path)["min_score"] == 5.0
    ids = [s["id"] for s in news_config.DEFAULT_CONFIG["sources"]]
    assert "mt" in ids and "hankyung" not in ids and len(ids) == len(set(ids))  # UP-283: 한경 → 머니투데이


def test_old_config_gets_new_perspective_and_keeps_saved_values(tmp_path):
    """LEADER-999: 4개 관점만 든 옛 운영 config.json에도 부동산 관점·출처가 생기고, 저장본의 값은 그대로다."""
    d = news_config.DEFAULT_CONFIG
    old_p = {k: dict(v) for k, v in d["perspectives"].items() if k != "real_estate"}
    old_p["ai"].update(weight=1.3, anchor="노바가 바꾼 기준")
    old_s = [dict(s) for s in d["sources"] if s["perspective"] != "real_estate" and s["id"] != "android_police"]
    old_s[0]["enabled"] = False
    old_s.append({"id": "theinfo", "name": "The Information", "perspective": "ai", "url": "https://x.example/rss",
                  "kind": "rss", "trust": 0.3, "enabled": True})
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"perspectives": old_p, "sources": old_s, "min_score": 6}))
    cfg = news_config.load_config(path)
    assert list(cfg["perspectives"]) == list(news_config.PERSPECTIVES)
    assert cfg["perspectives"]["real_estate"]["label"] == "부동산"
    assert cfg["perspectives"]["ai"] == {"label": "AI", "weight": 1.3, "anchor": "노바가 바꾼 기준"}
    assert cfg["sources"][: len(old_s)] == old_s and cfg["sources"][0]["enabled"] is False
    added = [s["id"] for s in cfg["sources"][len(old_s):]]
    assert "android_police" in added  # 저장본에 없던 기본 출처도 채운다
    assert {s["id"] for s in d["sources"] if s["perspective"] == "real_estate"} <= set(added)
    assert cfg["min_score"] == 6
    # 채운 것은 파일에도 덧붙여 써 둔다(노바 구성 도구가 파일을 그대로 읽는다). 다시 읽어도 같고 더 붙지 않는다.
    on_disk = json.loads(path.read_text())
    assert "real_estate" in on_disk["perspectives"] and on_disk["perspectives"]["ai"]["weight"] == 1.3
    before = path.read_text()
    assert news_config.load_config(path) == cfg and path.read_text() == before


# ---- 바깥 접속 ----

def test_parse_rss_atom_and_anthropic():
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Android 17 beta</title>
      <link rel="alternate" href="https://dev.test/a17"/><published>2026-11-22T10:00:00Z</published>
      <summary type="html">&lt;p&gt;Big &lt;b&gt;news&lt;/b&gt;&lt;/p&gt;</summary></entry></feed>"""
    [a] = parse_feed(atom)
    assert (a.url, a.title, a.summary, a.published) == ("https://dev.test/a17", "Android 17 beta", "Big news",
                                                         datetime(2026, 11, 22, 10, 0))
    media = (b'<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item><title>T</title><link>https://x.test/1</link>'
             b'<media:content url="https://img.test/1.jpg" medium="image"/></item></channel></rss>')
    assert parse_feed(media)[0].image == "https://img.test/1.jpg"
    html = (b'<a href="/news/claude-5" class="card"><h3>Introducing Claude 5</h3><p>x</p></a>'
            b'<a href="/news/claude-5">Introducing Claude 5</a><a href="/news">News</a>')
    assert [(i.url, i.title) for i in parse_anthropic(html)] == [("https://www.anthropic.com/news/claude-5", "Introducing Claude 5")]
    assert clean_url("https://A.test/x?id=1&utm_source=r#top") == "https://a.test/x?id=1"


def test_extract_page_without_article_tag():
    doc = '<meta name="twitter:image" content="/i.png"><p>짧음</p><p>' + "본문 " * 50 + "</p>"
    image, body = extract_page(doc.encode(), "https://site.test/a/b")
    assert image == "https://site.test/i.png" and body.startswith("본문")


# ---- Claude 구독 호출 ----

def fake_claude(tmp_path, payload: dict, code: int = 0):
    script = tmp_path / "claude"
    log = tmp_path / "argv.json"
    script.write_text(
        "#!/usr/bin/env python3\nimport json, os, sys\n"
        f"json.dump({{'argv': sys.argv[1:], 'stdin': sys.stdin.read(), 'key': os.environ.get('ANTHROPIC_API_KEY'),"
        f" 'cwd': os.getcwd()}}, open({str(log)!r}, 'w'))\n"
        f"print(json.dumps({payload!r}))\nsys.exit({code})\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script, log


def test_claude_cli_uses_subscription_without_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    script, log = fake_claude(tmp_path, {"type": "result", "is_error": False, "result": '```json\n{"ok": 1}\n```',
                                         "usage": {"input_tokens": 7, "output_tokens": 3, "cache_read_input_tokens": 90}})
    cli = ClaudeCli(str(script))
    assert cli.ask("rank", "sonnet", "시스템", "글") == {"ok": 1}
    seen = json.loads(log.read_text())
    argv = seen["argv"]
    assert argv[:5] == ["-p", "--output-format", "json", "--model", "sonnet"]
    assert argv[argv.index("--tools") + 1] == "" and "--no-session-persistence" in argv and "--strict-mcp-config" in argv
    assert seen["stdin"] == "글" and seen["key"] is None and seen["cwd"] != os.getcwd()
    assert (cli.tally.calls, cli.tally.input_tokens, cli.tally.output_tokens) == (1, 97, 3)


def test_claude_cli_limit_error(tmp_path):
    script, _ = fake_claude(tmp_path, {"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1795300000"}, 1)
    with pytest.raises(AiError) as e:
        ClaudeCli(str(script)).ask("cluster", "haiku", "s", "p")
    assert e.value.kind == "limit"


def test_parse_json_answer():
    assert parse_json_answer('앞말 {"a": [1]} 뒷말') == {"a": [1]}
    with pytest.raises(AiError):
        parse_json_answer("JSON 없음")
