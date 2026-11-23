"""브리핑 8단계 — 사람별 반영(설계 2절 8단계). 화면을 열 때 성공 스냅샷 위에서 계산한다. 화면은 ui/screens/news.py(PR-2).

- 새 기사(보이는 회차의 state new) 묶음을 맨 위에 점수순으로 — 읽어도 접지 않고 다음 회차까지 그대로(LEADER-1033, UX-298).
- 읽음 제외(새 기사 밖): 읽은 판 이상이면 '이미 본 소식'으로 접는다. 새 진전(판이 오름)이면 '업데이트'로 다시 보인다.
- 회차마다 감쇠 ×0.85(진전되면 다시 처음부터) · 지나침 ×0.4(②부터 기록) · 관점 가중치 곱 · 관심 없음 제외 ·
  덜 볼 출처만 다룬 이슈 ×0.5. 상위 최대 30개.
- 관점 가중치 = 구성 기본 가중치 × 사람별 가중치(news_user_prefs.weights, 0.5~1.5). 사람별 가중치는 ♡가 조금씩 올린다(④ PR-7).
- 마지막 회차가 실패했으면 머리 줄 "HH:00 회차를 못 만들었어요"(설계 3절, UP-284).
- 회차 고르기(PR-2 8절): run_id를 주면 그 성공 회차의 스냅샷으로 계산한다(없으면 마지막 성공 회차).
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from .models import NewsArticle, NewsIssue, NewsRun, NewsRunItem, NewsSaved, NewsUserIssue, NewsUserOpen, NewsUserPrefs
from .pipeline import representative

KST = timezone(timedelta(hours=9))
DECAY = 0.85
SKIP = 0.4
MUTED = 0.5
LIMIT = 30
LIKE_STEP = 0.05  # ♡ 하나가 그 관점 사람별 가중치를 올리는 양(④ PR-7) — 10번이면 1.5
W_MIN, W_MAX = 0.5, 1.5


def slot_label(slot_at: datetime) -> str:
    return slot_at.replace(tzinfo=UTC).astimezone(KST).strftime("%H:00")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _card(issue: NewsIssue, group: list[NewsArticle], st: NewsUserIssue | None, trust: dict, names: dict,
          state: str | None = None, score: float = 0.0, questions=None) -> dict:
    """카드 한 장의 값. articles = 같은 소식 시트 줄(대표 기사 먼저, 그다음 최신 순 — 제목만 있는 신호 기사도 싣는다)."""
    rep = representative(group, trust)
    others = sorted((a for a in group if a is not rep), key=lambda a: a.published_at or a.fetched_at, reverse=True)
    articles = [{"source": a.source, "name": names.get(a.source, a.source), "title": a.title, "url": a.url,
                 "published_at": a.published_at} for a in ([rep] if rep else []) + others]
    return {
        "issue_id": issue.id, "perspective": issue.perspective, "state": state, "score": round(score, 2),
        "title": issue.title_ko or issue.anchor_title, "original_title": issue.anchor_title,
        "summary": issue.summary_ko, "why": issue.why_ko, "changed": issue.changed_ko, "questions": questions,
        "version": issue.version, "url": rep.url if rep else None, "image": next(
            (a.image_url for a in ([rep] if rep else []) + group if a.image_url), None),
        "source": names.get(rep.source, rep.source) if rep else None, "source_key": rep.source if rep else None,
        "published_at": (rep.published_at or rep.fetched_at) if rep else None,
        "outlets": issue.outlet_count, "articles": articles,
        "liked": bool(st and st.liked), "updated": bool(st and st.read_at and issue.version > st.read_version),
    }


def _articles(s, ids) -> dict[int, list[NewsArticle]]:
    arts = defaultdict(list)
    if ids:
        for a in s.scalars(select(NewsArticle).where(NewsArticle.issue_id.in_(ids))):
            arts[a.issue_id].append(a)
    return arts


def build_feed(db, user_id: int, cfg: dict, run_id: int | None = None) -> dict:
    trust = {s["id"]: float(s.get("trust", 0)) for s in cfg["sources"]}
    names = {s["id"]: s["name"] for s in cfg["sources"]}
    with db.open() as s:
        last = s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(1)).first()
        latest = s.scalars(select(NewsRun).where(NewsRun.status == "ok").order_by(NewsRun.slot_at.desc()).limit(1)).first()
        notice = f"{slot_label(last.slot_at)} 회차를 못 만들었어요" if last and last.status == "failed" and (
            latest is None or last.slot_at > latest.slot_at) else None
        picked = s.get(NewsRun, run_id) if run_id else None
        ok = picked if picked is not None and picked.status == "ok" else latest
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
        arts = _articles(s, ids)
    weights = (prefs.weights if prefs and prefs.weights else {})
    # 관점 기본 가중치(구성 perspectives.<관점>.weight — 노바 구성 쓰기로 바꾼다, ③ PR-6) × 사람별 가중치
    base = {k: float(v.get("weight", 1.0)) for k, v in cfg.get("perspectives", {}).items()}
    muted = set(prefs.muted_sources or []) if prefs else set()
    fresh, items, seen = [], [], []
    for item, issue in rows:
        st = states.get(issue.id)
        if st and st.hidden:
            continue
        group = arts.get(issue.id, [])
        # 마지막 진전 뒤 지난 성공 회차 수(이번 회차 포함) - 1 → 진전한 회차는 감쇠 없음
        runs_since = len(ok_slots) - bisect_right(ok_slots, issue.last_progress_at - timedelta(minutes=30))
        score = (item.score * DECAY ** max(0, runs_since - 1) * base.get(issue.perspective, 1.0)
                 * _weight(weights.get(issue.perspective, 1.0)))
        if st and st.skipped:
            score *= SKIP
        sources = {a.source for a in group if not a.signal_only}
        if sources and sources <= muted:
            score *= MUTED
        card = _card(issue, group, st, trust, names, item.state, score, item.questions)
        if item.state == "new":  # 새 기사는 읽어도 접지 않고 다음 회차까지 맨 위에(LEADER-1033)
            fresh.append(card)
        elif st and st.read_at and st.read_version >= issue.version:
            seen.append(card)
        else:
            items.append(card)
    fresh.sort(key=lambda c: -c["score"])
    items.sort(key=lambda c: -c["score"])
    items = fresh + items  # LIMIT은 새 기사 묶음부터 채운다
    counts = defaultdict(int)
    for item, _ in rows:
        counts[item.state] += 1
    return {"run": {"id": ok.id, "slot_at": ok.slot_at, "label": f"{slot_label(ok.slot_at)} 기준", "new": counts["new"],
                    "update": counts["update"], "latest": latest is not None and ok.id == latest.id},
            "notice": notice, "items": items[:LIMIT], "seen": seen}


def _latest_ok(s) -> NewsRun | None:
    return s.scalars(select(NewsRun).where(NewsRun.status == "ok").order_by(NewsRun.slot_at.desc()).limit(1)).first()


def _fresh_counts(s, user_id: int, run: NewsRun) -> dict[str, int]:
    rows = s.execute(
        select(NewsIssue.perspective, NewsUserIssue.hidden)
        .join(NewsRunItem, NewsRunItem.issue_id == NewsIssue.id)
        .outerjoin(NewsUserIssue, (NewsUserIssue.issue_id == NewsIssue.id) & (NewsUserIssue.user_id == user_id))
        .where(NewsRunItem.run_id == run.id, NewsRunItem.state == "new"))
    out = defaultdict(int)
    for perspective, hidden in rows:
        if not hidden:
            out[perspective] += 1
    return dict(out)


def new_counts(db, user_id: int, run_id: int | None = None) -> dict[str, int]:
    """관점 키 → 피드 맨 위에 하일라이트되는 새 기사 수(LEADER-1033, UX-298). 칩 글자가 쓴다.

    회차(run_id, 없거나 성공 회차가 아니면 마지막 성공 회차)에서 state가 new이고 관심 없음이 아닌 것 — build_feed가 맨 위
    묶음으로 올리는 기준과 같다. 읽어도 줄지 않고 다음 회차에 바뀐다. update(업데이트)는 새 기사가 아니다.
    관점은 소식에 붙은 키 그대로 세므로 구성에 새 관점을 넣으면 코드 수정 없이 들어간다. 0인 관점은 없다."""
    with db.open() as s:
        picked = s.get(NewsRun, run_id) if run_id else None
        if picked is None or picked.status != "ok":
            picked = _latest_ok(s)
        return _fresh_counts(s, user_id, picked) if picked is not None else {}


def has_unopened(db, user_id: int) -> bool:
    """메뉴 "N" 표시(LEADER-1033, 결정 UP-299 A): 마지막 성공 회차에 새 기사가 하나 이상 있고, 이 사람이 그 회차가 나온 뒤
    브리핑(news, 회차 고름 없이)을 아직 안 열었으면 True. 카드 읽기·지나침과는 상관없다."""
    with db.open() as s:
        latest = _latest_ok(s)
        if latest is None:
            return False
        opened = s.get(NewsUserOpen, user_id)
        if opened is not None and opened.run_id == latest.id:
            return False
        return bool(_fresh_counts(s, user_id, latest))


def mark_opened(db, user_id: int, now: datetime | None = None) -> None:
    """브리핑을 열었다 — 이 사람의 '마지막으로 본 회차'를 마지막 성공 회차로 적는다(메뉴 "N"이 꺼진다)."""
    with db.open() as s:
        latest = _latest_ok(s)
        if latest is None:
            return
        row = s.get(NewsUserOpen, user_id)
        if row is not None and row.run_id == latest.id:
            return
        row = row or NewsUserOpen(user_id=user_id)
        row.run_id, row.opened_at = latest.id, now or _now()
        s.add(row)
        s.commit()


def count_label(n: int) -> str:
    """숫자 표기 — 100 이상은 99+(앱 CountBadge와 같은 규칙)."""
    return "99+" if n > 99 else str(n)


def recent_runs(db, limit: int = 10) -> list[dict]:
    """회차 고르기 시트 줄 — 끝난 회차(성공·실패) 최근 순."""
    with db.open() as s:
        runs = list(s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(limit)))
        counts = defaultdict(lambda: defaultdict(int))
        for run_id, state in s.execute(select(NewsRunItem.run_id, NewsRunItem.state).where(
                NewsRunItem.run_id.in_([r.id for r in runs]))):
            counts[run_id][state] += 1
    return [{"id": r.id, "slot_at": r.slot_at, "status": r.status, "new": counts[r.id]["new"], "update": counts[r.id]["update"]}
            for r in runs]


def saved_cards(db, user_id: int, cfg: dict) -> list[dict]:
    """저장한 기사(♡) — 저장한 시각 최근 순."""
    trust = {s["id"]: float(s.get("trust", 0)) for s in cfg["sources"]}
    names = {s["id"]: s["name"] for s in cfg["sources"]}
    with db.open() as s:
        rows = list(s.execute(select(NewsSaved, NewsIssue).join(NewsIssue, NewsIssue.id == NewsSaved.issue_id)
                              .where(NewsSaved.user_id == user_id).order_by(NewsSaved.saved_at.desc())))
        ids = [i.id for _, i in rows]
        states = {u.issue_id: u for u in s.scalars(select(NewsUserIssue).where(
            NewsUserIssue.user_id == user_id, NewsUserIssue.issue_id.in_(ids)))} if ids else {}
        arts = _articles(s, ids)
    return [_card(issue, arts.get(issue.id, []), states.get(issue.id), trust, names) for _, issue in rows]


def saved_count(db, user_id: int) -> int:
    with db.open() as s:
        return len(list(s.scalars(select(NewsSaved.issue_id).where(NewsSaved.user_id == user_id))))


def mark_read(db, user_id: int, issue_id: int, now: datetime | None = None) -> None:
    """카드를 눌러 읽음 — 그 판을 읽은 것으로 남긴다(다음 진전 때 '업데이트'로 다시)."""
    with db.open() as s:
        issue = s.get(NewsIssue, issue_id)
        if issue is None:
            return
        st = s.get(NewsUserIssue, (user_id, issue_id)) or NewsUserIssue(user_id=user_id, issue_id=issue_id)
        st.read_at = now or _now()
        st.read_version = issue.version
        st.skipped = 0  # 눌러 읽었으면 지나친 것이 아니다 — 다음 진전 때 ×0.4 없이 다시 보인다
        s.add(st)
        s.commit()


def mark_skipped(db, user_id: int, issue_ids: list[int]) -> int:
    """지나침(② PR-4, 렌더러 33 노드 seen): 카드가 1초 넘게 보였는데 누르지 않은 채 화면을 떠났다. 지나친 횟수를 1 올린다.
    이미 읽은 판(읽음)은 세지 않는다. 없는 이슈는 건너뛴다. 센 수를 돌려준다."""
    n = 0
    with db.open() as s:
        for issue_id in dict.fromkeys(issue_ids):
            issue = s.get(NewsIssue, issue_id)
            if issue is None:
                continue
            st = s.get(NewsUserIssue, (user_id, issue_id)) or NewsUserIssue(user_id=user_id, issue_id=issue_id, skipped=0)
            if st.read_at and st.read_version >= issue.version:
                continue
            st.skipped = (st.skipped or 0) + 1
            s.add(st)
            n += 1
        s.commit()
    return n


BODY_CHARS = 12000  # 노바 맥락에 넣는 대표 기사 본문 앞부분(설계 4절)
OTHER_MAX = 6  # 같은 이슈 다른 기사 — 최대 6개(설계 4절, ③ PR-5)
OTHER_CHARS = 6000  # 그 기사마다 본문 앞 6천 자


def _others(group: list[NewsArticle], rep: NewsArticle | None, names: dict) -> list[dict]:
    """같은 이슈의 다른 기사(대표 기사 뺌) — 본문이 있는 것 먼저, 그 안에서 최신 순으로 최대 OTHER_MAX개. 글(본문·요약)이 없는 신호 기사는 뺀다."""
    rows = sorted((a for a in group if a is not rep and (a.body or a.summary)),
                  key=lambda a: a.published_at or a.fetched_at, reverse=True)
    rows.sort(key=lambda a: not a.body)
    return [{"source": names.get(a.source, a.source), "title": a.title, "url": a.url, "published_at": a.published_at,
             "body": (a.body or a.summary or "")[:OTHER_CHARS]} for a in rows[:OTHER_MAX]]


def article(db, cfg: dict, issue_id: int) -> dict | None:
    """기사 상세(② PR-3·4) 한 장의 값: 피드 카드 값 + 원문 본문(대표 기사) + 같은 이슈 다른 기사(others, ③ PR-5). 없는 이슈면 None."""
    trust = {s["id"]: float(s.get("trust", 0)) for s in cfg["sources"]}
    names = {s["id"]: s["name"] for s in cfg["sources"]}
    with db.open() as s:
        issue = s.get(NewsIssue, issue_id)
        if issue is None:
            return None
        group = _articles(s, [issue_id]).get(issue_id, [])
        q = s.scalars(select(NewsRunItem.questions).where(NewsRunItem.issue_id == issue_id, NewsRunItem.questions.is_not(None))
                      .order_by(NewsRunItem.run_id.desc()).limit(1)).first()
        card = _card(issue, group, None, trust, names, questions=q or issue.questions)
        rep = representative(group, trust)
        card["body"] = (rep.body or rep.summary or "")[:BODY_CHARS] if rep else ""
        card["article_id"] = rep.id if rep else None  # 번역본(news_translation)을 찾는 대표 기사
        card["others"] = _others(group, rep, names)
    return card


def run_summaries(db, limit: int = 3) -> list[dict]:
    """브리핑 노바(구성 상의) 맥락: 끝난 회차 최근 순 — 시각·결과·오류·관점별 개수(받은 기사·탈락 기사·통과·남김·피드에 실림)·출처 실패."""
    with db.open() as s:
        runs = list(s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(limit)))
    out = []
    for r in runs:
        st = r.stats or {}
        shown = st.get("by_perspective") or {}
        out.append({
            "slot": r.slot_at.replace(tzinfo=UTC).astimezone(KST).strftime("%m/%d %H:00"), "status": r.status,
            "error": r.error_kind and f"{r.error_kind}: {(r.error or '')[:200]}",
            "perspectives": {p: {**{k: v for k, v in (v or {}).items() if k in (
                "articles", "dropped_articles", "passed", "kept")}, "shown": shown.get(p, 0)}
                for p, v in (st.get("perspectives") or {}).items()},
            "sources_failed": [{"id": k, "error": str((v or {}).get("error") or "")[:120], "warn": (v or {}).get("warn")}
                               for k, v in (r.sources or {}).items() if not (v or {}).get("ok", True)],
        })
    return out


def feedback_summary(db) -> dict:
    """브리핑 노바(구성 상의) 맥락: 모든 사람의 피드백을 관점별로 센 것(♡·관심 없음·지나침·읽음) + 출처 덜 보기(출처 → 사람 수)."""
    by = defaultdict(lambda: {"liked": 0, "hidden": 0, "skipped": 0, "read": 0})
    muted = defaultdict(int)
    with db.open() as s:
        for st, perspective in s.execute(select(NewsUserIssue, NewsIssue.perspective)
                                         .join(NewsIssue, NewsIssue.id == NewsUserIssue.issue_id)):
            row = by[perspective]
            row["liked"] += bool(st.liked)
            row["hidden"] += bool(st.hidden)
            row["skipped"] += st.skipped or 0
            row["read"] += st.read_at is not None
        for prefs in s.scalars(select(NewsUserPrefs)):
            for src in prefs.muted_sources or []:
                muted[src] += 1
    return {"perspectives": dict(by), "muted_sources": dict(muted)}


def _weight(v) -> float:
    """사람별 관점 가중치는 늘 0.5~1.5 안(설계 7절 PR-7)."""
    return min(W_MAX, max(W_MIN, float(v)))


def set_liked(db, user_id: int, issue_id: int, liked: bool, now: datetime | None = None) -> bool:
    """♡ 저장·빼기. 이슈가 없으면 False.
    ♡를 새로 누르면 그 관점의 사람별 가중치를 LIKE_STEP 올리고, 빼면 그만큼 내린다(0.5~1.5 안, ④ PR-7).
    이미 ♡인 것을 또 ♡해도 두 번 올리지 않는다."""
    with db.open() as s:
        issue = s.get(NewsIssue, issue_id)
        if issue is None:
            return False
        st = s.get(NewsUserIssue, (user_id, issue_id)) or NewsUserIssue(user_id=user_id, issue_id=issue_id)
        if bool(st.liked) != liked:
            prefs = s.get(NewsUserPrefs, user_id) or NewsUserPrefs(user_id=user_id)
            weights = dict(prefs.weights or {})  # 새 dict로 바꿔 넣어야 JSON 칸 변경이 저장된다
            now_w = float(weights.get(issue.perspective, 1.0))
            weights[issue.perspective] = round(_weight(now_w + (LIKE_STEP if liked else -LIKE_STEP)), 2)
            prefs.weights = weights
            s.add(prefs)
        st.liked = liked
        s.add(st)
        saved = s.get(NewsSaved, (user_id, issue_id))
        if liked and saved is None:
            s.add(NewsSaved(user_id=user_id, issue_id=issue_id, saved_at=now or _now()))
        elif not liked and saved is not None:
            s.delete(saved)
        s.commit()
        return True


def set_hidden(db, user_id: int, issue_id: int, hidden: bool) -> bool:
    """관심 없음 — 이 사람 피드에서 뺀다(되돌리기는 hidden=False)."""
    with db.open() as s:
        if s.get(NewsIssue, issue_id) is None:
            return False
        st = s.get(NewsUserIssue, (user_id, issue_id)) or NewsUserIssue(user_id=user_id, issue_id=issue_id)
        st.hidden = hidden
        s.add(st)
        s.commit()
        return True


def set_muted(db, user_id: int, source: str, muted: bool) -> None:
    """출처 덜 보기 기록(점수 반영은 build_feed — 그 출처만 다룬 이슈 ×0.5)."""
    with db.open() as s:
        prefs = s.get(NewsUserPrefs, user_id) or NewsUserPrefs(user_id=user_id)
        now = [x for x in (prefs.muted_sources or []) if x != source]
        prefs.muted_sources = now + [source] if muted else now
        s.add(prefs)
        s.commit()
