"""브리핑 회차 진짜 한 번(`pytest -m live tests/test_news_live.py -s`) — 진짜 출처 24곳과 진짜 claude(구독)로, 임시 DB에.

운영 DB·구성 파일은 건드리지 않는다. 결과 요약(관점별 개수·상위 10개·출처별 성공·실패·시간·토큰)을 찍는다.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from moonlet_server.config import get_settings
from moonlet_server.db import Database
from moonlet_server.news.ai import ClaudeCli
from moonlet_server.news.config import DEFAULT_CONFIG
from moonlet_server.news.fetch import HttpFetcher
from moonlet_server.news.models import NewsIssue, NewsRunItem
from moonlet_server.news.pipeline import Pipeline


@pytest.mark.live
def test_live_round(tmp_path):
    db = Database(f"sqlite:///{tmp_path / 'news.db'}")
    db.create_all()
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    settings = get_settings()
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    fetcher = HttpFetcher(tmp_path / "etags.json")
    ai = ClaudeCli(settings.claude_bin, settings.claude_config_dir)
    real_ask = ai.ask

    def ask(stage, model, system, prompt):  # 답 모양만 찍는다(묶음 수·첫 묶음)
        answer = real_ask(stage, model, system, prompt)
        groups = answer.get("groups") if isinstance(answer, dict) else None
        print("NEWS-LIVE-ANSWER", stage, json.loads(prompt).get("task", "")[:12], type(answer).__name__,
              list(answer)[:5] if isinstance(answer, dict) else None, len(groups or []),
              json.dumps((groups or [None])[0], ensure_ascii=False)[:300])
        return answer

    ai.ask = ask
    run = Pipeline(db, cfg, fetcher, ai, now=now).run(now + timedelta(minutes=10))
    fetcher.close()
    with db.open() as s:
        top = list(s.execute(select(NewsRunItem, NewsIssue).join(NewsIssue, NewsIssue.id == NewsRunItem.issue_id)
                             .where(NewsRunItem.run_id == run.id).order_by(NewsRunItem.rank).limit(10)))
    report = {
        "status": run.status, "error": run.error, "stats": run.stats, "ai_calls": run.ai_calls,
        "input_tokens": run.input_tokens, "output_tokens": run.output_tokens, "usage": run.usage,
        "translate": (run.stats or {}).get("translate"),  # 해외 기사 번역(LEADER-1033): 수·시간·본문 못 가져온 출처
        "sources": {k: {x: v.get(x) for x in ("ok", "items", "new", "ms", "error")} for k, v in run.sources.items()},
        "top10": [{"rank": i.rank, "score": i.score, "perspective": i.perspective, "state": i.state,
                   "title": iss.title_ko, "original": iss.anchor_title, "outlets": iss.outlet_count} for i, iss in top],
    }
    print("NEWS-LIVE-REPORT " + json.dumps(report, ensure_ascii=False))
    from moonlet_server.news.models import NewsArticle, NewsTranslation
    from moonlet_server.news.translate import page
    with db.open() as s:  # 번역본을 파일로 남겨 눈으로 본다(브라우저로 연다)
        for t, a in s.execute(select(NewsTranslation, NewsArticle).join(NewsArticle, NewsArticle.id == NewsTranslation.article_id)):
            if t.ok:
                path = tmp_path / f"ko-{a.id}.html"
                path.write_text(page(t.html, None))
                print("NEWS-LIVE-KO", a.source, a.url, path, len(t.html))
    assert run.status == "ok", run.error
