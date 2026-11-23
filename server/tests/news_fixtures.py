"""브리핑 화면 시험 데이터(LEADER-987 PR-2): 첫 운영 회차(2026-11-22 07:00)와 비슷한 카드들을 DB에 바로 넣는다.

test_news_ui.py(노드 검사)와 test_ui_snapshot.py(화면 그림)가 같이 쓴다. 시험이 봐야 할 경계:
- 출처 여럿(+N) · 출처 1곳(+N 없음) · 사진 없는 큰 카드 · 사진 없는 작은 카드 · 업데이트(바뀐 점) · 이미 본 소식 · 마지막 회차 실패 줄.
"""

from datetime import UTC, datetime, timedelta

from moonlet_server.news.models import NewsArticle, NewsIssue, NewsRun, NewsRunItem, NewsUserIssue

IMG = "https://img.example/news/{}.jpg"

# (관점, 한국어 제목, 원제, 요약, 왜 중요한가, 기사들[(출처, 원제, 사진?, 신호만?)], 상태, 바뀐 점, 점수)
ISSUES = [
    ("world_econ", "미 연준, 12월 금리 동결 시사 — 파월 \"물가 둔화 더 확인해야\"",
     "Fed signals December pause as Powell says more evidence needed on inflation",
     "파월 의장이 의회 증언에서 12월 금리 인하를 서두르지 않겠다고 말했다. 시장은 동결 가능성을 70%로 올렸고 달러가 강세로 돌았다.",
     "미국 금리가 그대로면 원·달러 환율과 국내 대출 금리 인하도 늦어질 수 있다.",
     [("cnbc", True, False), ("bbc_biz", True, False), ("guardian_biz", False, False), ("gn_reuters", False, True)],
     "new", None, 92),
    ("kr_econ", "한은, 기준금리 연 3.0% 동결… 내년 성장률 1.9%로 낮춰",
     "한은, 기준금리 연 3.0% 동결… 내년 성장률 1.9%로 낮춰",
     "한국은행이 기준금리를 석 달째 동결했다. 수출 둔화로 내년 성장률 전망은 2.1%에서 1.9%로 내렸다.",
     "대출 이자와 예금 금리가 당분간 지금 수준에 머문다는 뜻이다.",
     [("yna_econ", True, False), ("mk", True, False), ("gn_hankyung", False, True)],
     "update", "성장률 전망을 1.9%로 낮춘 발표가 더해졌어요", 88),
    ("ai", "Anthropic, 새 Claude 모델 공개 — 코딩·긴 작업에서 앞서",
     "Anthropic releases new Claude model with stronger coding and long-horizon tasks",
     "Anthropic이 새 Claude 모델을 내놓았다. 여러 시간 걸리는 작업을 스스로 이어 가는 능력이 크게 나아졌다고 밝혔다.",
     None,
     [("anthropic", False, False)],
     "new", None, 85),
    ("android", "안드로이드 17 베타 2 배포 — 앱 사이드로딩 확인 절차 바뀐다",
     "Android 17 Beta 2 rolls out with new sideloading verification",
     "구글이 안드로이드 17 두 번째 베타를 픽셀에 배포했다. 스토어 밖 앱을 깔 때 개발자 확인 단계가 새로 생긴다.",
     "Moonlet처럼 스토어 밖으로 배포하는 앱의 설치 과정에 영향을 줄 수 있다.",
     [("9to5google", True, False), ("android_authority", True, False), ("android_police", True, False),
      ("android_dev", False, False)],
     "new", None, 80),
    ("kr_econ", "삼성전자, 평택 반도체 라인에 20조 원 추가 투자",
     "삼성전자, 평택 반도체 라인에 20조 원 추가 투자",
     "삼성전자가 평택 4공장에 HBM 생산 설비를 늘리는 투자를 발표했다.",
     "AI 서버용 메모리 경쟁에서 SK하이닉스를 따라잡으려는 움직임이다.",
     [("chosunbiz", True, False), ("mt", True, False)],
     "new", None, 76),
    ("world_econ", "유가 3% 급락… OPEC+ 증산 논의 소식",
     "Oil drops 3% on reports OPEC+ weighs output increase",
     None, None,
     [("bloomberg", False, False)],
     "new", None, 70),
    ("ai", "OpenAI, 기업용 에이전트 요금제 발표",
     "OpenAI announces enterprise agent pricing",
     None, None,
     [("openai", True, False), ("verge_ai", True, False)],
     "update", "가격표가 공개됐어요", 66),
    ("android", "픽셀 워치 4, 배터리 이틀 가는 새 절전 모드",
     "Pixel Watch 4 gets new two-day battery saver mode",
     None, None,
     [("9to5google", False, False)],
     "new", None, 60),
    ("kr_econ", "코스피 2,600선 회복… 외국인 사흘 만에 순매수",
     "코스피 2,600선 회복… 외국인 사흘 만에 순매수",
     "외국인이 반도체주를 중심으로 사흘 만에 순매수로 돌아섰다.", None,
     [("yna_econ", True, False)],
     "same", None, 55),
]
# 이 순번(0부터) 이슈는 집주인이 이미 읽었다 → '이미 본 소식'. 새 기사(new)는 읽어도 접지 않으므로(LEADER-1033) 지난 회차에서
# 이어 온 소식(same)으로 둔다.
SEEN = 8


def fill_news(db, user_id: int, now: datetime | None = None) -> dict:
    """성공 회차 하나(2시간 전) + 그 뒤 실패 회차 하나. 돌려주는 값: {"run": 성공 id, "failed": 실패 id, "issues": [id…]}."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    slot = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    ids = []
    with db.open() as s:
        run = NewsRun(slot_at=slot, started_at=slot - timedelta(minutes=10), finished_at=slot - timedelta(minutes=2), status="ok")
        older = NewsRun(slot_at=slot - timedelta(hours=8), started_at=slot - timedelta(hours=8), status="ok")
        failed = NewsRun(slot_at=slot + timedelta(hours=1), started_at=slot + timedelta(minutes=50), status="failed",
                         error="You've hit your limit", error_kind="limit")
        s.add_all([run, older, failed])
        s.flush()
        for rank, (persp, title, original, summary, why, arts, state, changed, score) in enumerate(ISSUES, 1):
            issue = NewsIssue(perspective=persp, anchor_title=original, title_ko=title, summary_ko=summary, why_ko=why,
                              changed_ko=changed, version=2 if state == "update" else 1, text_version=1, score=score / 10,
                              first_seen_at=slot - timedelta(hours=6), last_progress_at=slot, last_article_at=slot,
                              outlet_count=len(arts))
            s.add(issue)
            s.flush()
            for n, (source, img, signal) in enumerate(arts):
                s.add(NewsArticle(url=f"https://news.example/{source}/{issue.id}-{n}", source=source, perspective=persp,
                                  title=original, published_at=slot - timedelta(minutes=40 + 50 * rank + 7 * n),
                                  fetched_at=slot - timedelta(minutes=20), image_url=IMG.format(f"{issue.id}-{n}") if img else None,
                                  body="본문 " * (200 if not signal else 0), signal_only=signal, issue_id=issue.id))
            s.add(NewsRunItem(run_id=run.id, issue_id=issue.id, rank=rank, score=score, perspective=persp, state=state))
            if rank - 1 == SEEN:
                s.add(NewsUserIssue(user_id=user_id, issue_id=issue.id, read_at=slot, read_version=issue.version))
            ids.append(issue.id)
        s.commit()
        return {"run": run.id, "older": older.id, "failed": failed.id, "issues": ids}
