"""브리핑 8단계 — 사람별 반영(설계 2절 8단계). 화면을 열 때 성공 스냅샷 위에서 계산한다. 화면은 ui/screens/news.py.

이어지는 피드(집주인 지시 LEADER-1101, UX-320 · 결정 UP-328~331) — 이슈마다 카드 한 장, 자리는 하나다.
- 자리(회차 묶음): 마지막으로 업데이트된 회차, 없으면 처음 실린 성공 회차. 회차를 골랐으면(run_id) 그 회차까지만 보고 정한다.
- "처음 실린 성공 회차"는 저장된 state를 믿지 않고 읽을 때 계산한다(옛 회차는 처음 실린 소식을 same으로 적기도 했다). 새 소식 수도 모두
  이 기준 하나다(_run_rows — 칩·머리 줄·묶음 머리·회차 고르기·메뉴 "N"·노바 맥락).
- 묶음은 회차 최근 순. 맨 위 회차 묶음은 새 소식 → 업데이트, 그 안과 지난 묶음은 점수순.
- 점수 = 그 회차 스냅샷 점수 × 관점 가중치(구성 기본 × 사람별 news_user_prefs.weights 0.5~1.5, ♡가 조금씩 올린다) ×
  덜 볼 출처만 다룬 이슈 0.5. 지나침(skipped)은 기록만 하고 순서에 쓰지 않는다.
- 읽은 카드도 제자리에 남는다(읽음 = 읽은 판이 지금 글의 판 이상). 관심 없음은 뺀다. 한 쪽 LIMIT장씩 이어 본다.
- 마지막 회차가 실패했으면 안내 줄 "HH:00 회차를 못 만들었어요"(설계 3절, UP-284) — AI 탓이면 에이전트와 까닭까지(fail_text), 한도면 다시 만들 시각까지(scheduler.retry_at).
"""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select

from .ai_choice import AGENTS
from .models import NewsArticle, NewsIssue, NewsRun, NewsRunItem, NewsSaved, NewsUserIssue, NewsUserOpen, NewsUserPrefs
from .pipeline import BODY_OK, representative
from .scheduler import last_run, limit_resets_at, retry_at

KST = timezone(timedelta(hours=9))
MUTED = 0.5
LIMIT = 30  # 한 쪽의 카드 수
CHUNK, CHUNK_MAX = 12, 96  # 피드를 만들 때 한 번에 읽는 회차 수(모자라면 두 배씩)
LONG_LIVED = timedelta(days=5)  # 이보다 오래된 이슈는 처음 실린 회차를 따로 찾는다(몇 안 된다)
LIKE_STEP = 0.05  # ♡ 하나가 그 관점 사람별 가중치를 올리는 양(④ PR-7) — 10번이면 1.5
W_MIN, W_MAX = 0.5, 1.5


def slot_label(slot_at: datetime) -> str:
    return slot_at.replace(tzinfo=UTC).astimezone(KST).strftime("%H:00")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _is_read(st: NewsUserIssue | None, issue: NewsIssue) -> bool:
    """읽음 — 지금 보이는 글의 판(text_version)까지 읽었다. 진전은 했지만 글이 아직 그대로면(version만 오름) 읽음 그대로."""
    return bool(st and st.read_at and st.read_version >= issue.text_version)


def _card(issue: NewsIssue, group: list, st: NewsUserIssue | None, trust: dict, names: dict,
          state: str | None = None, score: float = 0.0, questions=None, run_id: int | None = None) -> dict:
    """카드 한 장의 값. articles = 같은 소식 시트 줄(대표 기사 먼저, 그다음 최신 순 — 제목만 있는 신호 기사도 싣는다)."""
    rep = representative(group, trust)
    others = sorted((a for a in group if a is not rep), key=lambda a: a.published_at or a.fetched_at, reverse=True)
    articles = [{"id": a.id, "source": a.source, "name": names.get(a.source, a.source), "title": a.title, "url": a.url,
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
        "liked": bool(st and st.liked), "updated": bool(st and st.read_at and issue.text_version > st.read_version),
        "read": _is_read(st, issue), "run_id": run_id,
    }


def _articles(s, ids) -> dict[int, list]:
    """카드에 쓰는 기사 줄(이슈마다) — 본문은 대표 기사를 고를 만큼(BODY_OK 글자)만 읽는다."""
    arts = defaultdict(list)
    if ids:
        for a in s.execute(select(
                NewsArticle.id, NewsArticle.issue_id, NewsArticle.source, NewsArticle.title, NewsArticle.url, NewsArticle.published_at,
                NewsArticle.fetched_at, NewsArticle.image_url, NewsArticle.signal_only,
                func.substr(NewsArticle.body, 1, BODY_OK).label("body")).where(NewsArticle.issue_id.in_(ids)).order_by(NewsArticle.id)):
            arts[a.issue_id].append(a)
    return arts


def _first_runs(s, seen: dict[int, datetime]) -> dict[int, int]:
    """이슈 → 처음 실린 성공 회차. seen = 이슈 → 생긴 시각(그보다 앞선 회차에는 실릴 수 없으니 그 뒤 회차만 본다 — 카드가 쌓여도 느려지지 않게)."""
    out: dict[int, int] = {}
    if not seen:
        return out
    edge = max(seen.values()) - LONG_LIVED
    for ids in ([i for i, t in seen.items() if t >= edge], [i for i, t in seen.items() if t < edge]):
        if not ids:
            continue
        since = min(seen[i] for i in ids) - timedelta(hours=1)
        for issue_id, run_id in s.execute(
                select(NewsRunItem.issue_id, NewsRunItem.run_id).join(NewsRun, NewsRun.id == NewsRunItem.run_id)
                .where(NewsRun.status == "ok", NewsRun.started_at >= since, NewsRunItem.issue_id.in_(ids)).order_by(NewsRun.slot_at)):
            out.setdefault(issue_id, run_id)
    return out


def _run_rows(s, run_ids: list[int], perspective: str | None = None) -> dict[int, list[tuple]]:
    """회차 → [(실린 줄, 종류)] — new 이 회차에 처음 실림 · update 앞서 실렸고 이 회차에 진전 · same 나머지. 새 소식을 세는 곳은 모두 이것을 쓴다."""
    q = (select(NewsRunItem.run_id, NewsRunItem.issue_id, NewsRunItem.score, NewsRunItem.state, NewsRunItem.perspective, NewsIssue.first_seen_at)
         .join(NewsIssue, NewsIssue.id == NewsRunItem.issue_id).where(NewsRunItem.run_id.in_(run_ids)))
    # 관점은 실린 줄의 것으로 거른다 — 이슈 쪽으로 거르면 SQLite가 그 관점 이슈 전부부터 훑는다
    rows = s.execute(q.where(NewsRunItem.perspective == perspective) if perspective else q).all()
    first = _first_runs(s, {r.issue_id: r.first_seen_at for r in rows})
    out = defaultdict(list)
    for r in rows:
        kind = "new" if first.get(r.issue_id, r.run_id) == r.run_id else "update" if r.state == "update" else "same"
        out[r.run_id].append((r, kind))
    return out


def _hidden(s, user_id: int) -> set[int]:
    return set(s.scalars(select(NewsUserIssue.issue_id).where(NewsUserIssue.user_id == user_id, NewsUserIssue.hidden.is_(True))))


def _kind_counts(s, user_id: int | None, run_ids: list[int]) -> dict[int, dict[str, Counter]]:
    """회차 → {"new": 관점별 수, "update": 관점별 수}. 사람을 주면 관심 없음은 뺀다."""
    hidden = _hidden(s, user_id) if user_id is not None else set()
    rows = _run_rows(s, run_ids)
    return {run_id: {k: Counter(r.perspective for r, kind in rows[run_id] if kind == k and r.issue_id not in hidden)
                     for k in ("new", "update")} for run_id in run_ids}


FAIL_WORDS = {"limit": "{} 한도로 ", "timeout": "{} 시간 초과로 ", "model": "{}에서 못 쓰는 모델이라 ", "credit": "{} 잔액이 모자라 ",
              "login": "{} 로그인이 안 돼 ", "error": "{} 오류로 "}


def fail_text(run: NewsRun) -> str:
    """실패한 회차의 까닭 한마디(안내 줄·회차 시트·기사 모음 AI 화면이 같이 쓴다). 에이전트·까닭만 — 오류 원문은 보이지 않는다.
    까닭을 안 적은 옛 회차의 한도는 Claude, 코드 오류·재시작은 "못 만들었어요"."""
    fail = (run.stats or {}).get("fail") or ({"agent": "claude", "why": "limit"} if run.error_kind == "limit" else {})
    name = {**AGENTS, "claude": "Claude"}.get(fail.get("agent"))
    return (FAIL_WORDS.get(fail.get("why"), "").format(name) if name else "") + "못 만들었어요"


def _notice(s, cfg: dict, last: NewsRun | None, latest: NewsRun | None, now: datetime) -> str | None:
    """실패 안내 줄: 마지막으로 끝난 회차가 실패했을 때만."""
    if last is None or last.status != "failed" or (latest is not None and last.slot_at < latest.slot_at):
        return None
    # 더 늦은 회차가 도는 중이면 다시 만들지 않는다(마지막 회차만 다시 만든다)
    again = retry_at(last_run(s), now.replace(tzinfo=UTC), cfg)
    tail = f"{limit_resets_at(last).astimezone(KST):%H:%M}쯤 다시 만들어요" if again else "지난 회차를 보여 드려요"
    return f"{slot_label(last.slot_at)} 회차를 {fail_text(last)} · {tail}"


def build_feed(db, user_id: int, cfg: dict, run_id: int | None = None, perspective: str | None = None, pages: int = 1,
               now: datetime | None = None) -> dict:
    """이어지는 피드. items = 카드(위에서부터 pages × LIMIT장, 카드마다 run_id = 묶음 회차), groups = 보이는 회차 → {slot_at, new 새 소식 수},
    more = 더 있나, run = 맨 위 회차(고른 회차 또는 마지막 성공 회차), fresh = 맨 위 회차의 관점별 새 소식 수(칩)."""
    trust = {s["id"]: float(s.get("trust", 0)) for s in cfg["sources"]}
    names = {s["id"]: s["name"] for s in cfg["sources"]}
    want = max(1, pages) * LIMIT
    with db.open() as s:
        last = s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(1)).first()
        latest = _latest_ok(s)
        notice = _notice(s, cfg, last, latest, now or _now())
        picked = s.get(NewsRun, run_id) if run_id else None
        top = picked if picked is not None and picked.status == "ok" else latest
        if top is None:
            return {"run": None, "notice": notice, "items": [], "groups": {}, "more": False, "fresh": {}}
        counts = _kind_counts(s, user_id, [top.id])[top.id]
        rows, groups = _place(s, user_id, top, perspective, want, _scorer(s, cfg, s.get(NewsUserPrefs, user_id)))
        shown = rows[:want]
        ids = [r.issue_id for r, _, _ in shown]
        issues = {i.id: i for i in s.scalars(select(NewsIssue).where(NewsIssue.id.in_(ids)))} if ids else {}
        states = {u.issue_id: u for u in s.scalars(select(NewsUserIssue).where(
            NewsUserIssue.user_id == user_id, NewsUserIssue.issue_id.in_(ids)))} if ids else {}
        arts = _articles(s, ids)
    items = [_card(issues[r.issue_id], arts.get(r.issue_id, []), states.get(r.issue_id), trust, names, kind, value, run_id=r.run_id)
             for r, kind, value in shown]
    on = {c["run_id"] for c in items}
    return {"run": {"id": top.id, "slot_at": top.slot_at, "label": f"{slot_label(top.slot_at)} 기준", "new": counts["new"].total(),
                    "update": counts["update"].total(), "latest": latest is not None and top.id == latest.id},
            "notice": notice, "items": items, "groups": {k: v for k, v in groups.items() if k in on}, "more": len(rows) > want,
            "fresh": dict(counts["new"])}


def _scorer(s, cfg: dict, prefs: NewsUserPrefs | None):
    """(실린 줄들) → {이슈: 순서 점수}. 관점 기본 가중치(구성 perspectives.<관점>.weight — 노바 구성 쓰기, ③ PR-6) × 사람별 × 출처 덜 보기."""
    weights = (prefs.weights if prefs and prefs.weights else {})
    base = {k: float(v.get("weight", 1.0)) for k, v in cfg.get("perspectives", {}).items()}
    muted = set(prefs.muted_sources or []) if prefs else set()

    def score(rows) -> dict[int, float]:
        sources = defaultdict(set)
        if muted:
            for issue_id, source in s.execute(select(NewsArticle.issue_id, NewsArticle.source).where(
                    NewsArticle.issue_id.in_([r.issue_id for r in rows]), NewsArticle.signal_only.is_(False))):
                sources[issue_id].add(source)
        return {r.issue_id: r.score * base.get(r.perspective, 1.0) * _weight(weights.get(r.perspective, 1.0))
                * (MUTED if sources[r.issue_id] and sources[r.issue_id] <= muted else 1.0) for r in rows}
    return score


def _place(s, user_id: int, top: NewsRun, perspective: str | None, want: int, score) -> tuple[list[tuple], dict[int, dict]]:
    """이슈마다 자리 하나를 정해 위에서부터 [(실린 줄, 종류, 점수)] — want장을 넘길 때까지 최근 회차부터 내려간다(묶음은 자르지 않는다).
    최근 회차부터 보니 이슈를 처음 만난 업데이트 또는 처음 실린 회차가 그 이슈의 자리다."""
    if perspective and s.scalar(select(NewsIssue.id).where(NewsIssue.perspective == perspective).limit(1)) is None:
        return [], {}  # 새로 넣어 아직 이슈가 없는 관점 — 회차를 끝까지 훑지 않는다
    hidden = _hidden(s, user_id)
    placed: set[int] = set()
    out: list[tuple] = []
    groups: dict[int, dict] = {}
    upto, chunk = NewsRun.slot_at <= top.slot_at, CHUNK
    while len(out) <= want:
        runs = s.execute(select(NewsRun.id, NewsRun.slot_at).where(NewsRun.status == "ok", upto)
                         .order_by(NewsRun.slot_at.desc()).limit(chunk)).all()
        if not runs:
            break
        upto, chunk = NewsRun.slot_at < runs[-1].slot_at, min(chunk * 2, CHUNK_MAX)
        rows = _run_rows(s, [r.id for r in runs], perspective)
        for run in runs:
            mine = [(r, kind) for r, kind in rows[run.id] if kind != "same" and r.issue_id not in hidden]
            group = [(r, kind) for r, kind in mine if r.issue_id not in placed]
            placed.update(r.issue_id for r, _ in group)
            value = score([r for r, _ in group])
            group.sort(key=lambda t: (run.id == top.id and t[1] != "new", -value[t[0].issue_id], t[0].issue_id))
            out += [(r, kind, value[r.issue_id]) for r, kind in group]
            groups[run.id] = {"slot_at": run.slot_at, "new": sum(1 for _, kind in mine if kind == "new")}
            if len(out) > want:
                break
    return out, groups


def _latest_ok(s) -> NewsRun | None:
    return s.scalars(select(NewsRun).where(NewsRun.status == "ok").order_by(NewsRun.slot_at.desc()).limit(1)).first()


def new_counts(db, user_id: int, run_id: int | None = None) -> dict[str, int]:
    """관점 키 → 피드 맨 위에 하일라이트되는 새 기사 수(LEADER-1033, UX-298) — build_feed의 fresh와 같다.

    회차(run_id, 없거나 성공 회차가 아니면 마지막 성공 회차)에 처음 실렸고 관심 없음이 아닌 것.
    읽어도 줄지 않고 다음 회차에 바뀐다. update(업데이트)는 새 기사가 아니다.
    관점은 소식에 붙은 키 그대로 세므로 구성에 새 관점을 넣으면 코드 수정 없이 들어간다. 0인 관점은 없다."""
    with db.open() as s:
        picked = s.get(NewsRun, run_id) if run_id else None
        if picked is None or picked.status != "ok":
            picked = _latest_ok(s)
        return dict(_kind_counts(s, user_id, [picked.id])[picked.id]["new"]) if picked is not None else {}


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
        return bool(_kind_counts(s, user_id, [latest.id])[latest.id]["new"])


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


def found_issues(run: NewsRun) -> int | None:
    """그 회차가 찾은 새 이슈 수(실렸든 아니든). 옛 기록처럼 수가 없으면 None."""
    got = [v["new_issues"] for v in ((run.stats or {}).get("perspectives") or {}).values() if "new_issues" in (v or {})]
    return sum(got) if got else None


def recent_runs(db, user_id: int, limit: int = 10) -> list[dict]:
    """회차 고르기 시트 줄 — 끝난 회차(성공·실패) 최근 순. new·update는 이 사람의 새 소식·업데이트 수, found는 찾은 새 이슈 수."""
    with db.open() as s:
        runs = list(s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(limit)))
        counts = _kind_counts(s, user_id, [r.id for r in runs])
    return [{"id": r.id, "slot_at": r.slot_at, "status": r.status, "failed": fail_text(r) if r.status != "ok" else None, "found": found_issues(r),
             **{k: v.total() for k, v in counts[r.id].items()}} for r in runs]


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
    return [{**_card(issue, arts.get(issue.id, []), states.get(issue.id), trust, names), "read": False} for _, issue in rows]  # 읽음 표시는 피드만


def saved_count(db, user_id: int) -> int:
    with db.open() as s:
        return len(list(s.scalars(select(NewsSaved.issue_id).where(NewsSaved.user_id == user_id))))


def mark_read(db, user_id: int, issue_id: int, now: datetime | None = None) -> None:
    """카드를 눌러 읽음 — 지금 보이는 글의 판을 읽은 것으로 남긴다(글이 새로 쓰이면 '업데이트'로 다시)."""
    with db.open() as s:
        issue = s.get(NewsIssue, issue_id)
        if issue is None:
            return
        st = s.get(NewsUserIssue, (user_id, issue_id)) or NewsUserIssue(user_id=user_id, issue_id=issue_id)
        st.read_at = now or _now()
        st.read_version = max(st.read_version or 0, issue.text_version)
        st.skipped = 0  # 눌러 읽었으면 지나친 것이 아니다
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
            if _is_read(st, issue):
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
        group = list(s.scalars(select(NewsArticle).where(NewsArticle.issue_id == issue_id)))  # 본문 전체
        q = s.scalars(select(NewsRunItem.questions).where(NewsRunItem.issue_id == issue_id, NewsRunItem.questions.is_not(None))
                      .order_by(NewsRunItem.run_id.desc()).limit(1)).first()
        card = _card(issue, group, None, trust, names, questions=q or issue.questions)
        rep = representative(group, trust)
        card["body"] = (rep.body or rep.summary or "")[:BODY_CHARS] if rep else ""
        card["article_id"] = rep.id if rep else None  # 번역본(news_translation)을 찾는 대표 기사
        card["others"] = _others(group, rep, names)
    return card


def one_article(db, *, article_id: int | None = None, issue_id: int | None = None, url: str | None = None) -> dict | None:
    """기사 하나의 {id, title, url}: 그 이슈([issue_id])에 든 기사 번호, 또는 주소가 똑같은 기사. 없으면 None."""
    with db.open() as s:
        if article_id is not None:
            a = s.get(NewsArticle, article_id)
            if a is None or issue_id is None or a.issue_id != issue_id:
                return None
        else:
            a = s.scalar(select(NewsArticle).where(NewsArticle.url == url))
        return {"id": a.id, "title": a.title, "url": a.url} if a is not None else None


def run_summaries(db, limit: int = 3) -> list[dict]:
    """브리핑 노바(구성 상의) 맥락: 끝난 회차 최근 순 — 시각·결과·오류·관점별 개수(받은 기사·탈락 기사·찾은 새 이슈·통과·남김·실림·실린 새 소식)·출처 실패·
    단계마다 쓴 AI(에이전트·모델·노력, 안 적은 옛 회차는 None)와 OpenRouter 요금."""
    with db.open() as s:
        runs = list(s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(limit)))
        counts = _kind_counts(s, None, [r.id for r in runs])
    out = []
    for r in runs:
        st = r.stats or {}
        shown = st.get("by_perspective") or {}
        out.append({
            "slot": r.slot_at.replace(tzinfo=UTC).astimezone(KST).strftime("%m/%d %H:00"), "status": r.status,
            "error": r.error_kind and f"{r.error_kind}: {(r.error or '')[:200]}",
            "ai": st.get("ai"), "ai_cost_usd": st.get("ai_cost_usd"),
            "perspectives": {p: {**{k: v for k, v in (v or {}).items() if k in (
                "articles", "dropped_articles", "new_issues", "passed", "kept")}, "shown": shown.get(p, 0),
                "new_shown": counts[r.id]["new"][p]}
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
