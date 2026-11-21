"""브리핑 8단계 — 사람별 반영(설계 2절 8단계). 화면을 열 때 마지막 성공 스냅샷 위에서 계산한다. 화면은 PR-2가 붙인다.

- 읽음 제외: 읽은 판 이상이면 '이미 본 소식'으로 접는다. 새 진전(판이 오름)이면 '업데이트'로 다시 보인다.
- 회차마다 감쇠 ×0.85(진전되면 다시 처음부터) · 지나침 ×0.4(②부터 기록) · 관점 가중치 곱 · 관심 없음 제외 ·
  덜 볼 출처만 다룬 이슈 ×0.5. 상위 최대 30개.
- 마지막 회차가 실패했으면 머리 줄 "HH:00 회차를 못 만들었어요"(설계 3절, UP-284).
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from .models import NewsArticle, NewsIssue, NewsRun, NewsRunItem, NewsUserIssue, NewsUserPrefs
from .pipeline import representative

KST = timezone(timedelta(hours=9))
DECAY = 0.85
SKIP = 0.4
MUTED = 0.5
LIMIT = 30


def slot_label(slot_at: datetime) -> str:
    return slot_at.replace(tzinfo=UTC).astimezone(KST).strftime("%H:00")


def build_feed(db, user_id: int, cfg: dict) -> dict:
    trust = {s["id"]: float(s.get("trust", 0)) for s in cfg["sources"]}
    names = {s["id"]: s["name"] for s in cfg["sources"]}
    with db.open() as s:
        last = s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(1)).first()
        ok = s.scalars(select(NewsRun).where(NewsRun.status == "ok").order_by(NewsRun.slot_at.desc()).limit(1)).first()
        notice = f"{slot_label(last.slot_at)} 회차를 못 만들었어요" if last and last.status == "failed" and (
            ok is None or last.slot_at > ok.slot_at) else None
        if ok is None:
            return {"run": None, "notice": notice, "items": [], "seen": []}
        ok_slots = list(s.scalars(select(NewsRun.slot_at).where(NewsRun.status == "ok", NewsRun.slot_at <= ok.slot_at)
                                  .order_by(NewsRun.slot_at)))
        rows = list(s.execute(select(NewsRunItem, NewsIssue).join(NewsIssue, NewsIssue.id == NewsRunItem.issue_id)
                              .where(NewsRunItem.run_id == ok.id).order_by(NewsRunItem.rank)))
        ids = [i.id for _, i in rows]
        states = {u.issue_id: u for u in s.scalars(select(NewsUserIssue).where(
            NewsUserIssue.user_id == user_id, NewsUserIssue.issue_id.in_(ids)))} if ids else {}
        prefs = s.get(NewsUserPrefs, user_id)
        arts = defaultdict(list)
        if ids:
            for a in s.scalars(select(NewsArticle).where(NewsArticle.issue_id.in_(ids))):
                arts[a.issue_id].append(a)
    weights = (prefs.weights if prefs and prefs.weights else {})
    muted = set(prefs.muted_sources or []) if prefs else set()
    items, seen = [], []
    for item, issue in rows:
        st = states.get(issue.id)
        if st and st.hidden:
            continue
        group = arts.get(issue.id, [])
        rep = representative(group, trust)
        # 마지막 진전 뒤 지난 성공 회차 수(이번 회차 포함) - 1 → 진전한 회차는 감쇠 없음
        runs_since = len(ok_slots) - bisect_right(ok_slots, issue.last_progress_at - timedelta(minutes=30))
        score = item.score * DECAY ** max(0, runs_since - 1) * float(weights.get(issue.perspective, 1.0))
        if st and st.skipped:
            score *= SKIP
        sources = {a.source for a in group if not a.signal_only}
        if sources and sources <= muted:
            score *= MUTED
        card = {
            "issue_id": issue.id, "perspective": issue.perspective, "state": item.state, "score": round(score, 2),
            "title": issue.title_ko or issue.anchor_title, "original_title": issue.anchor_title,
            "summary": issue.summary_ko, "why": issue.why_ko, "changed": issue.changed_ko, "questions": item.questions,
            "version": issue.version, "url": rep.url if rep else None, "image": next(
                (a.image_url for a in ([rep] if rep else []) + group if a.image_url), None),
            "source": names.get(rep.source, rep.source) if rep else None, "outlets": issue.outlet_count,
            "liked": bool(st and st.liked), "updated": bool(st and st.read_at and issue.version > st.read_version),
        }
        if st and st.read_at and st.read_version >= issue.version:
            seen.append(card)
        else:
            items.append(card)
    items.sort(key=lambda c: -c["score"])
    counts = defaultdict(int)
    for item, _ in rows:
        counts[item.state] += 1
    return {"run": {"id": ok.id, "label": f"{slot_label(ok.slot_at)} 기준", "new": counts["new"], "update": counts["update"]},
            "notice": notice, "items": items[:LIMIT], "seen": seen}


def mark_read(db, user_id: int, issue_id: int, now: datetime | None = None) -> None:
    """카드를 눌러 읽음 — 그 판을 읽은 것으로 남긴다(다음 진전 때 '업데이트'로 다시)."""
    with db.open() as s:
        issue = s.get(NewsIssue, issue_id)
        if issue is None:
            return
        st = s.get(NewsUserIssue, (user_id, issue_id)) or NewsUserIssue(user_id=user_id, issue_id=issue_id)
        st.read_at = now or datetime.now(UTC).replace(tzinfo=None)
        st.read_version = issue.version
        s.add(st)
        s.commit()
