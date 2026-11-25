"""번역 조각의 짝(news/segments.py, LEADER-1101·UX-321) — 앱(ArticleInject.js)과 같은 해시를 내야 한다."""

from datetime import timedelta

from sqlalchemy import select

from moonlet_server.news.models import NewsArticle, NewsTranslationPairs
from moonlet_server.news.pipeline import Pipeline
from moonlet_server.news.segments import digest, key, page_title, pairs
from moonlet_server.news.translate import _segments, page_blocks

from test_news import SOURCES, T0, FakeAI, FakeFetcher, cfg_with, db, site  # noqa: F401  (fixture 재사용)

LONG = "This paragraph is long enough to keep as a real article paragraph"


def test_key_ignores_spacing_quotes_and_case():
    assert key("It’s  “Big”\n News — 2026!") == key('it\'s "big" news - 2026') == "itsbignews2026"
    assert key("é") == key("é")
    assert digest("It’s Big") == digest("its big") != digest("its bag")


def test_digest_is_a_short_hex_of_53_bits():
    values = {digest(f"paragraph {i}") for i in range(5000)}
    assert len(values) == 5000 and all(int(v, 16) < 2 ** 53 for v in values)
    assert digest("😀 emoji 한글") == digest("emoji 한글")  # 글자·숫자가 아닌 것은 뺀다


def test_page_title_needs_a_single_real_heading():
    doc = "<header><h1>Guardian</h1></header><article><h1>Markets <em>fall</em> after rate call</h1></article>".encode()
    assert page_title(doc) == "Markets fall after rate call"
    assert page_title(doc + b"<h1>Another long headline here</h1>") is None and page_title(None) is None


def test_pairs_keep_long_text_and_headings_only():
    """40자보다 짧은 조각은 제목·소제목만(메뉴의 "News"가 "뉴스"로 바뀌지 않게). 원문 글은 남기지 않는다. 번역이 안 온 조각은 뺀다."""
    doc = (f"<article><h2>Outlook</h2><p>{LONG} one.</p><p>{LONG} two.</p><p>{LONG} three.</p><p>{LONG} four.</p><p>{LONG} five.</p>"
           f"<ul><li>News</li></ul><table><tr><td>2025</td></tr></table></article>").encode()
    segs, shaped, _ = _segments(page_blocks(doc, "https://site.test/a"))
    ko = {n: f"번역 {n}" for n in segs}
    missing = next(n for n, v in segs.items() if v.endswith("five."))
    del ko[missing]
    out = pairs("Feed title of the story is here, long enough", "Page headline", "번역 제목", shaped, segs, ko)
    by = {p["h"]: p for p in out}
    assert by[digest("Outlook")]["head"] is True and by[digest("Page headline")] == {"h": digest("Page headline"), "ko": "번역 제목", "head": True}
    assert "head" not in by[digest(f"{LONG} one.")] and digest(f"{LONG} five.") not in by
    assert digest("News") not in by and digest("2025") not in by
    assert len(out) == 2 + 1 + 4 and LONG not in repr(out)


def test_run_stores_pairs_with_the_translation(db):  # noqa: F811
    """회차의 번역이 HTML과 짝을 함께 남긴다 — AI 호출 수는 그대로."""
    ai = FakeAI()
    Pipeline(db, cfg_with(SOURCES), FakeFetcher(site()), ai, now=T0).run(T0 + timedelta(minutes=10))
    with db.open() as s:
        [row] = list(s.scalars(select(NewsTranslationPairs)))
        claude = s.scalar(select(NewsArticle).where(NewsArticle.url == "https://hn.test/c"))
    assert row.article_id == claude.id and len(ai.prompts["translate"]) == 1
    sent = ai.prompts["translate"][0]["segments"].values()
    # 이 페이지 문단은 모두 40자보다 짧다 — 제목만 짝이 된다
    assert all(len(v) < 40 for v in sent)
    assert row.pairs == [{"h": digest("Claude 5 released"), "ko": "번역 Claude 5 released", "head": True}]
