"""브리핑 회차 하나(설계 LEADER-987 2절 1~7단계).

1 수집(규칙) → 2 같은 사건 묶기·관점 점수(AI, 관점마다 1번 병렬) → 3 객관 신호 보정(규칙) → 4 본문·og:image(규칙)
→ 5 최종 순위(AI 1번) → 6 카드 글(AI, 새·업데이트 이슈만) → 7 스냅샷 저장
→ (회차를 성공으로 적은 뒤) 8 해외 기사 한국어 번역(AI, 기사마다 한 번 — news/translate.py, LEADER-1033).

- AI가 한 번이라도 실패하면(구독 한도 포함) 회차는 `failed`로 남고 스냅샷을 쓰지 않는다 — 화면은 지난 스냅샷을 보인다.
  2단계를 못 거친 기사는 `scored_at`이 비어 다음 회차가 다시 본다.
- 단계마다 무엇으로 부를지는 AI 쪽이 안다(news/ai.NewsAi — 집주인이 고른 에이전트·모델·노력). 쓴 것은 `stats.ai`·`stats.ai_cost_usd`,
  AI 탓 실패는 `stats.fail`({agent, why})에 남긴다.
- 구독 한도로 실패했고 풀리는 시각을 알면 `stats.resets_at`(UTC)에 남긴다 — 스케줄러가 그 뒤 같은 줄로 한 번 다시 돈다(`stats.retry`).
- 이슈의 종류(자리를 주는 순서이자 스냅샷 state): new 어느 성공 회차에도 실린 적 없음 · update 마지막으로 실린 회차 뒤에 진전 · same 나머지.
  새 소식에 자리를 먼저 준다(집주인 결정 UP-330 A).
- DB 쓰기는 이 스레드에서만 한다. 바깥 접속·AI 호출만 스레드 여럿으로 나란히 돈다.
- 2~6단계는 DB에 쓰지 않고 메모리에서만 바꾼다(no_autoflush). SQLite는 쓰기를 한 번에 하나만 받아, 쓰기를 시작해 두고
  AI를 기다리면 그 몇 분 동안 앱의 다른 쓰기가 모두 `database is locked`로 실패한다(issue #908). 7단계에서 한 번에 쓴다.
"""

import json
import logging
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from .ai import AiError
from .fetch import FeedItem, clean_url, extract_page, google_news_title, is_ai_related, parse_anthropic, parse_feed
from .models import NewsArticle, NewsIssue, NewsRun, NewsRunItem, NewsUserIssue
from .translate import foreign, run_translations

log = logging.getLogger(__name__)

BODY_OK = 200  # 이 글자 수 넘게 뽑혔으면 본문을 얻은 것
CLUSTER_MAX_ARTICLES = 150
CLUSTER_MAX_OPEN = 80
WRITE_BATCH = 8
BODY_KEEP_DAYS = 14
KINDS = ("new", "update", "same")  # 자리를 주는 순서
INTERRUPTED = "restart"  # error_kind: 회차 도중 서버가 재시작돼 끊김 — 이 실패만 따라잡기 안에서 다시 돈다(#901)

# 같은 사건의 뜻 — 첫 운영 회차(2026-11-22 07:00)에서 24묶음 중 6개가 '같은 주제'로 느슨하게 묶였다
# (예: '[표] 외국환율고시표'+원화 강세 기사, 구리·엔비디아·앤트로픽 상장을 'AI 거품' 하나로). DV-1488
CLUSTER_SAME_EVENT = [
    "같은 사건 = 같은 하나의 일(누가·무엇을 했나/무엇이 일어났나가 같다). 같은 일을 다룬 해설·반응·후속 보도는 같은 사건이다.",
    "주제·업종·회사·나라·흐름이 같을 뿐 일어난 일이 다르면 다른 사건이다. 예: 금리 전망과 성장률 전망, 기업 기부금과 배당, "
    "구리값 하락과 엔비디아 조사는 각각 다른 묶음.",
    "'AI 거품', '반도체 호황', '환율'처럼 여러 일을 꿰는 큰 흐름으로 묶지 않는다.",
    "같은 사건인지 확실하지 않으면 나눈다. 기사 하나짜리 묶음도 괜찮다.",
    "시세표·환율고시표·[표]·[포토]·일정·뉴스레터 모음처럼 사건을 다루지 않는 글은 다른 기사와 묶지 않는다.",
]

SYSTEM = ("너는 한국 가족이 보는 뉴스 브리핑의 편집자다. 받은 JSON의 task대로 판단하고, 설명 없이 reply_shape와 같은 모양의 "
          "JSON 하나만 답한다(reply_shape로 감싸지 않는다). 모든 사람용 글은 자연스러운 한국어로 쓴다.")


def _unwrap(answer, key: str) -> list:
    """답에서 key 목록을 꺼낸다. 모델이 지시 칸 이름으로 한 겹 감싸 보내도(실측: {"answer": {"groups": …}}), 감싸지 않고 목록만 보내도
    (실측: OpenRouter deepseek [{"articles": …}, …], DV-2021) 받는다."""
    for _ in range(3):
        if isinstance(answer, list):
            return answer[0][key] if len(answer) == 1 and isinstance(answer[0], dict) and isinstance(answer[0].get(key), list) else answer
        if not isinstance(answer, dict):
            return []
        if isinstance(answer.get(key), list):
            return answer[key]
        inner = [v for v in answer.values() if isinstance(v, (dict, list))]
        answer = inner[0] if len(answer) == 1 and inner else None
    return []


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def _clamp(v, lo, hi, default=0.0) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def representative(articles: list[NewsArticle], trust: dict[str, float]) -> NewsArticle | None:
    """대표 기사 — 본문을 얻은 기사 먼저(구글 뉴스 경유는 본문을 못 뽑는다, 설계 6절), 그다음 신뢰도·이미지·최신."""
    usable = [a for a in articles if not a.signal_only] or articles
    if not usable:
        return None
    return max(usable, key=lambda a: (len(a.body or "") >= BODY_OK, trust.get(a.source, 0.0), bool(a.image_url),
                                      a.published_at or a.fetched_at))


class Pipeline:
    def __init__(self, db, cfg: dict, fetcher, ai, now: datetime | None = None):
        self.db = db
        self.cfg = cfg
        self.fetcher = fetcher
        self.ai = ai
        self.now = now or utcnow()
        self.sources = {s["id"]: s for s in cfg["sources"]}
        self.trust = {s["id"]: _clamp(s.get("trust", 0), -0.5, 0.5) for s in cfg["sources"]}
        self.stats: dict = {}
        self.source_info: dict = {}
        self.touched: dict[int, str] = {}  # 이 회차에 생기거나 진전된 이슈 → new · update
        self.kinds: dict[int, str] = {}  # 이 회차 후보 이슈 → 종류(KINDS)
        self.new_issues: list[NewsIssue] = []  # 이 회차에 생긴 이슈(아직 DB에 없다 — 7단계에서 넣는다)
        self.scored: list[NewsArticle] = []  # 이 회차에 묶은 기사(issue_id가 아직 메모리에만 있다)
        self.next_issue_id = 1

    # ---- 회차 ----

    def run(self, slot_at: datetime, retry: bool = False) -> NewsRun | None:
        """slot_at 회차를 한 번 돈다. 이미 그 회차 기록이 있으면(다른 실행이 했음) None.
        retry: 실패로 남은 그 회차를 같은 줄로 다시 돈다 — 돌기 전에 stats.retry를 적어, 도중에 서버가 꺼져도 한도 다시 만들기는 한 번뿐이다.
        서버 재시작으로 끊긴 기록(INTERRUPTED)도 같은 줄로 다시 돈다(#901) — stats는 두어 retry 표시가 남는다.
        started_at은 이 회차의 now다 — 이슈 진전 시각(last_progress_at)과 같은 시계여야 종류 판정이 맞는다."""
        with self.db.open() as s:
            if retry:
                run = s.scalar(select(NewsRun).where(NewsRun.slot_at == slot_at, NewsRun.status == "failed"))
                if run is None:
                    return None
                run.stats = {**(run.stats or {}), "retry": {"at": self.now.isoformat(), "first_error": run.error}}
            else:
                run = s.scalar(select(NewsRun).where(NewsRun.slot_at == slot_at, NewsRun.error_kind == INTERRUPTED))
                if run is None:
                    run = NewsRun(slot_at=slot_at)
                    s.add(run)
                else:  # 스냅샷을 쓰고 성공을 적기 직전에 끊겼으면 남은 스냅샷이 있다
                    s.execute(delete(NewsRunItem).where(NewsRunItem.run_id == run.id))
            run.finished_at = run.error = run.error_kind = None
            run.started_at, run.status = self.now, "running"
            try:
                s.commit()
            except IntegrityError:
                return None
            run_id = run.id
        t0 = time.monotonic()
        status, error, kind, resets_at, fail = "ok", None, None, None, None
        reps: list[int] = []
        try:
            with self.db.open() as s:
                self.collect(s)
                s.commit()  # 받은 기사는 남긴다 — 뒤 단계가 실패해도 다음 회차가 scored_at 빈 기사를 다시 본다(ETag 304여도)
                with s.no_autoflush:  # 여기서는 쓰기(flush)를 하지 않는다 — AI·접속을 기다리는 동안 DB를 잠그지 않게(#908)
                    self.cluster(s)
                    chosen = self.adjust(s, slot_at)
                    self.pages(s, chosen)
                    ranked = self.rank(s, chosen)
                    self.write(s, ranked)
                s.bulk_save_objects(self.new_issues)  # 기사·스냅샷이 가리키는(외래 키) 이슈를 먼저 넣는다
                self.snapshot(s, run_id, ranked)
                self.cleanup(s)
                reps = self._reps(s, ranked)
                s.commit()
        except AiError as e:
            status, error, kind, resets_at = "failed", str(e), e.kind, e.resets_at
            fail = e.agent and {"agent": e.agent, "why": e.why}
            log.warning("브리핑 회차 %s 실패(%s): %s", slot_at, kind, e)
        except Exception as e:  # 회차 하나가 서버를 멈추지 않게
            status, error, kind = "failed", f"{type(e).__name__}: {e}", "bug"
            log.exception("브리핑 회차 %s 실패", slot_at)
        tally = getattr(self.ai, "tally", None)
        with self.db.open() as s:
            run = s.get(NewsRun, run_id)
            run.status, run.error, run.error_kind = status, error, kind
            run.finished_at = utcnow()
            run.sources = self.source_info
            run.stats = {**self.stats, "seconds": round(time.monotonic() - t0, 1),
                         **({"retry": run.stats["retry"]} if (run.stats or {}).get("retry") else {}),
                         **({"resets_at": resets_at.isoformat()} if resets_at else {}), **({"fail": fail} if fail else {}),
                         **(tally.stats() if tally is not None else {})}
            if tally is not None:
                run.ai_calls, run.input_tokens, run.output_tokens = tally.calls, tally.input_tokens, tally.output_tokens
                run.usage = tally.as_dict()
            s.commit()
            s.refresh(run)
            s.expunge(run)
        if status == "ok" and reps:
            run = self._translate(run_id, reps, tally) or run
        save = getattr(self.fetcher, "save", None)
        if save:
            save()
        return run

    # ---- 8 해외 기사 번역(LEADER-1033, 결정 UP-300 가) — 회차를 성공으로 적은 뒤에 돈다(피드는 먼저 보인다) ----

    def _reps(self, s, ranked) -> list[int]:
        """스냅샷 순서대로 이슈마다 대표 기사 id(피드 위쪽 기사가 먼저 번역되게)."""
        arts = self._issue_articles(s, [i.id for i, _ in ranked])
        out = []
        for issue, _ in ranked:
            rep = representative(arts.get(issue.id, []), self.trust)
            if rep is not None and foreign(issue.anchor_title):
                out.append(rep.id)
        return out

    def _translate(self, run_id: int, reps: list[int], tally) -> NewsRun | None:
        """번역 결과(수·걸린 시간·토큰)를 회차 기록 stats.translate·usage에 더한다. 번역이 실패해도 회차는 성공 그대로."""
        try:
            got = run_translations(self.db, self.ai, self.fetcher, reps, utcnow())
        except Exception:  # 번역이 회차 결과를 바꾸지 않게
            log.exception("브리핑 번역 단계 실패(회차 %s)", run_id)
            return None
        with self.db.open() as s:
            run = s.get(NewsRun, run_id)
            run.stats = {**(run.stats or {}), "translate": got, **(tally.stats() if tally is not None else {})}
            if tally is not None:
                run.ai_calls, run.input_tokens, run.output_tokens = tally.calls, tally.input_tokens, tally.output_tokens
                run.usage = tally.as_dict()
            s.commit()
            s.refresh(run)
            s.expunge(run)
            return run

    # ---- 1 수집 ----

    def _fetch_source(self, src: dict) -> tuple[list[FeedItem], dict]:
        t0 = time.monotonic()
        info = {"name": src["name"], "ok": False, "items": 0, "new": 0}
        try:
            r = self.fetcher.get(src["url"], conditional=True)
            if r.status == 304:
                info.update(ok=True, not_modified=True)
                return [], info
            if r.status >= 400:
                raise RuntimeError(f"HTTP {r.status}")
            items = parse_anthropic(r.content, src["url"]) if src.get("kind") == "anthropic" else parse_feed(r.content, r.url)
            if src.get("filter") == "ai":
                items = [i for i in items if is_ai_related(i)]
            if src.get("signal_only"):
                for i in items:
                    i.title = google_news_title(i.title)[0]
                    i.summary = ""
            info.update(ok=True, items=len(items))
            return items, info
        except Exception as e:
            info["error"] = f"{type(e).__name__}: {e}"[:300]
            return [], info
        finally:
            info["ms"] = int((time.monotonic() - t0) * 1000)

    def _previous_sources(self, s) -> dict:
        prev = s.scalar(select(NewsRun.sources).where(NewsRun.status != "running", NewsRun.sources.is_not(None))
                        .order_by(NewsRun.slot_at.desc()).limit(1))
        return prev or {}

    def collect(self, s) -> None:
        enabled = [src for src in self.cfg["sources"] if src.get("enabled", True)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(self._fetch_source, enabled))
        prev = self._previous_sources(s)
        stale = self.now - timedelta(hours=self.cfg["open_hours"])
        cap = int(self.cfg.get("per_source_max", 30))
        seen_urls: set[str] = set()
        for src, (items, info) in zip(enabled, results):
            streak = int((prev.get(src["id"]) or {}).get("fail_streak", 0))
            info["fail_streak"] = 0 if info["ok"] else streak + 1
            if info["fail_streak"] > 3:
                info["warn"] = f"{info['fail_streak']}회차 이어 실패"
            fresh = [i for i in items if i.published is None or i.published >= stale]
            fresh.sort(key=lambda i: i.published or self.now, reverse=True)
            urls = {}
            for i in fresh[:cap]:
                u = clean_url(i.url)
                if u not in seen_urls:
                    urls[u] = i
            known = set(s.scalars(select(NewsArticle.url).where(NewsArticle.url.in_(list(urls))))) if urls else set()
            for u, i in urls.items():
                if u in known:
                    continue
                seen_urls.add(u)
                s.add(NewsArticle(url=u[:2048], source=src["id"], perspective=src["perspective"], title=i.title[:1024],
                                  summary=i.summary or None, published_at=i.published, fetched_at=self.now,
                                  image_url=(i.image or None) and i.image[:2048], signal_only=bool(src.get("signal_only"))))
                info["new"] += 1
            self.source_info[src["id"]] = info
        s.flush()
        self.stats["collected"] = sum(i["new"] for i in self.source_info.values())
        self.stats["sources_failed"] = sorted(k for k, v in self.source_info.items() if not v["ok"])

    # ---- 2 같은 사건 묶기 + 관점 점수 ----

    def _cluster_prompt(self, perspective: str, articles: list[NewsArticle], issues: list[NewsIssue]) -> str:
        p = self.cfg["perspectives"][perspective]
        return json.dumps({
            "task": (f"'{p['label']}' 관점의 뉴스 편집. 새 기사들을 같은 사건끼리 묶고, 열린 이슈와 같은 사건이면 그 이슈 id에 붙여라. "
                     "묶음마다 이 관점에서의 중요도를 아래 기준(anchor)으로 0~10점 매겨라. 이 관점과 무관하거나 제외 주제면 0점. "
                     "기존 이슈에 붙인 묶음은 그 이슈에 의미 있는 새 진전인지(progress)와 바뀐 점 한 줄(change, 한국어)을 적어라. "
                     "모든 기사 id는 정확히 한 묶음에만 넣어라. "
                     "묶음마다 그 사건을 가장 잘 말하는 제목의 기사 id 하나를 lead로 골라라."),
            "same_event": CLUSTER_SAME_EVENT,
            "anchor": p["anchor"],
            "excluded_topics": self.cfg.get("excluded_topics", []),
            "open_issues": [{"id": i.id, "title": i.title_ko or i.anchor_title, "last_change": i.changed_ko} for i in issues],
            "articles": [{"id": a.id, "source": self.sources.get(a.source, {}).get("name", a.source), "title": a.title,
                          "summary": (a.summary or "")[:240]} for a in articles],
            "reply_shape": {"groups": [{"issue": "열린 이슈 id 또는 null(새 이슈)", "articles": ["기사 id"],
                                   "lead": "articles 중 대표 기사 id", "score": "0~10",
                                   "progress": "true|false", "change": "바뀐 점 한 줄 또는 null"}]},
        }, ensure_ascii=False)

    def cluster(self, s) -> None:
        open_since = self.now - timedelta(hours=self.cfg["open_hours"])
        jobs = []
        for perspective in self.cfg["perspectives"]:
            articles = list(s.scalars(select(NewsArticle).where(
                NewsArticle.perspective == perspective, NewsArticle.scored_at.is_(None),
                NewsArticle.fetched_at >= open_since).order_by(NewsArticle.id.desc()).limit(CLUSTER_MAX_ARTICLES)))
            if not articles:
                continue
            issues = list(s.scalars(select(NewsIssue).where(
                NewsIssue.perspective == perspective, NewsIssue.last_article_at >= open_since)
                .order_by(NewsIssue.score.desc()).limit(CLUSTER_MAX_OPEN)))
            jobs.append((perspective, articles, issues, self._cluster_prompt(perspective, articles, issues)))
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(self.ai.ask, "cluster", SYSTEM, prompt) for *_, prompt in jobs]
            answers = [f.result() for f in futures]  # 하나라도 실패하면 AiError가 회차를 실패로
        # 이슈를 만드는 것은 이 파이프라인뿐이라 id를 미리 매긴다(DB에 넣지 않고도 이슈를 가리키게)
        self.next_issue_id = (s.scalar(select(func.max(NewsIssue.id))) or 0) + 1
        for (perspective, articles, issues, _), answer in zip(jobs, answers):
            self._apply_groups(perspective, articles, issues, answer)
            self.scored += articles

    def _apply_groups(self, perspective, articles, issues, answer) -> None:
        by_id = {a.id: a for a in articles}
        open_issues = {i.id: i for i in issues}
        groups = _unwrap(answer, "groups")
        self.stats.setdefault("perspectives", {}).setdefault(perspective, {})["groups"] = len(groups)
        for g in groups:
            if not isinstance(g, dict):
                continue
            ids = [_int(i) for i in (g.get("articles") or []) if isinstance(g.get("articles"), list)]
            arts = list({i: by_id[i] for i in ids if i in by_id and by_id[i].issue_id is None}.values())
            score = _clamp(g.get("score"), 0, 10)
            if not arts or score <= 0:
                continue
            issue = open_issues.get(_int(g.get("issue")))
            if issue is not None:
                progress = g.get("progress") in (True, "true")
                issue.last_article_at = self.now
                if progress:
                    issue.version += 1
                    issue.changed_ko = (str(g.get("change") or "").strip() or None)
                    issue.last_progress_at = self.now
                    issue.score = score
                    self.touched[issue.id] = "update"
                else:
                    issue.score = max(issue.score, score)
            else:
                if all(a.signal_only for a in arts):  # 신호용 제목만으로는 이슈를 만들지 않는다
                    continue
                picked = by_id.get(_int(g.get("lead")))
                lead = picked if picked in arts and not picked.signal_only else max(
                    (a for a in arts if not a.signal_only), key=lambda a: (self.trust.get(a.source, 0.0), -a.id))
                issue = NewsIssue(id=self.next_issue_id, perspective=perspective, anchor_title=lead.title, score=score, version=1,
                                  text_version=0, outlet_count=1,
                                  first_seen_at=self.now, last_progress_at=self.now, last_article_at=self.now)
                self.next_issue_id += 1
                self.new_issues.append(issue)
                open_issues[issue.id] = issue
                self.touched[issue.id] = "new"
            for a in arts:
                a.issue_id = issue.id
        for a in articles:
            a.scored_at = self.now
        st = self.stats.setdefault("perspectives", {}).setdefault(perspective, {})
        st.update(articles=len(articles), dropped_articles=sum(1 for a in articles if a.issue_id is None),
                  new_issues=sum(1 for i, k in self.touched.items() if k == "new" and open_issues.get(i)
                                 and open_issues[i].perspective == perspective),
                  updated_issues=sum(1 for i, k in self.touched.items() if k == "update" and i in open_issues))

    # ---- 3 객관 신호 보정 ----

    def _kind(self, s, issues: list[NewsIssue], slot_at: datetime) -> dict[int, str]:
        """이슈마다 종류 — 이 회차 앞 성공 회차의 스냅샷으로 정한다(생긴 회차가 아니라 실린 회차가 기준)."""
        shown = dict(s.execute(select(NewsRunItem.issue_id, func.max(NewsRun.started_at))
                               .join(NewsRun, NewsRun.id == NewsRunItem.run_id)
                               .where(NewsRun.status == "ok", NewsRun.slot_at < slot_at, NewsRunItem.issue_id.in_([i.id for i in issues]))
                               .group_by(NewsRunItem.issue_id)).all())
        return {i.id: "new" if i.id not in shown else "update" if i.last_progress_at > shown[i.id] else "same" for i in issues}

    def adjust(self, s, slot_at: datetime) -> list[tuple[NewsIssue, float]]:
        open_since = self.now - timedelta(hours=self.cfg["open_hours"])
        issues = list(s.scalars(select(NewsIssue).where(NewsIssue.last_article_at >= open_since))) + self.new_issues
        if not issues:
            return []
        arts = self._issue_articles(s, [i.id for i in issues])
        recent = self.now - timedelta(hours=2)
        scored: dict[str, list] = defaultdict(list)
        for i in issues:
            group = arts.get(i.id, [])
            if not group:
                continue
            outlets = len({a.source for a in group})
            i.outlet_count = outlets
            real = [a for a in group if not a.signal_only] or group
            trust = sum(self.trust.get(a.source, 0.0) for a in real) / len(real)
            fresh = sum(1 for a in group if (a.published_at or a.fetched_at) >= recent)
            surge = 0.5 if fresh >= 3 else 0.25 if fresh >= 2 else 0.0
            value = i.score + min(1.5, 0.5 * (outlets - 1)) + trust + surge
            if value >= self.cfg["min_score"]:
                scored[i.perspective].append((i, round(value, 2)))
        self.kinds = self._kind(s, issues, slot_at)

        def order(t):  # 새 소식 → 업데이트 → 나머지, 그 안에서 점수순(UP-330 A)
            return KINDS.index(self.kinds[t[0].id]), -t[1]

        chosen = []
        for perspective in self.cfg["perspectives"]:
            rows = sorted(scored.get(perspective, []), key=order)
            kept = rows[: self.cfg["per_perspective"]]
            chosen += kept
            st = self.stats.setdefault("perspectives", {}).setdefault(perspective, {})
            st.update(open_issues=sum(1 for i in issues if i.perspective == perspective), passed=len(rows), kept=len(kept))
        chosen.sort(key=order)
        chosen = chosen[: self.cfg["total"]]
        self.stats["candidates"] = len(chosen)
        return chosen

    # ---- 4 본문·이미지 ----

    def _issue_articles(self, s, issue_ids) -> dict[int, list[NewsArticle]]:
        """이슈마다 기사(id 순). 이번에 묶은 기사는 아직 DB에 이슈가 안 적혀 있으니 메모리에서 더한다."""
        out, ids = defaultdict(list), set(issue_ids)
        if ids:
            found = {a.id: a for a in s.scalars(select(NewsArticle).where(NewsArticle.issue_id.in_(ids)))}
            found.update((a.id, a) for a in self.scored if a.issue_id in ids)
            for _, a in sorted(found.items()):
                out[a.issue_id].append(a)
        return out

    def _fetch_page(self, url: str):
        try:
            r = self.fetcher.get(url)
            if r.status >= 400:
                return None
            return extract_page(r.content, r.url)
        except Exception:
            return None

    def pages(self, s, chosen) -> None:
        arts = self._issue_articles(s, [i.id for i, _ in chosen])
        todo: list[NewsArticle] = []
        for issue, _ in chosen:
            group = arts.get(issue.id, [])
            if any(len(a.body or "") >= BODY_OK for a in group):
                continue
            tries = [a for a in group if not a.signal_only and not a.page_tried
                     and not self.sources.get(a.source, {}).get("summary_only")]
            tries.sort(key=lambda a: (self.trust.get(a.source, 0.0), a.published_at or a.fetched_at), reverse=True)
            todo += tries[:2]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda a: self._fetch_page(a.url), todo))
        got = 0
        for a, res in zip(todo, results):
            a.page_tried = True
            if res is None:
                continue
            image, body = res
            a.image_url = a.image_url or ((image or None) and image[:2048])
            if body:
                a.body = body
                got += len(body) >= BODY_OK
        self.stats["pages"] = {"tried": len(todo), "body": got}

    # ---- 5 최종 순위 ----

    def rank(self, s, chosen) -> list[tuple[NewsIssue, float]]:
        if not chosen:
            return []
        arts = self._issue_articles(s, [i.id for i, _ in chosen])
        items = []
        for issue, value in chosen:
            rep = representative(arts.get(issue.id, []), self.trust)
            items.append({"id": issue.id, "perspective": self.cfg["perspectives"][issue.perspective]["label"],
                          "title": issue.title_ko or issue.anchor_title, "summary": ((rep and rep.summary) or "")[:200],
                          "outlets": issue.outlet_count, "score": value})
        prompt = json.dumps({
            "task": ("여러 관점에서 뽑힌 뉴스 이슈들을 한 목록으로 보고, 지금 이 시점 한국 가족(경제·부동산·AI·안드로이드에 관심)에게의 "
                     "'임팩트'를 1~100점으로 매겨라. 관점이 달라도 같은 사건이면 덜 중요한 쪽의 same_as에 다른 쪽 id를 적어라."),
            "items": items,
            "reply_shape": {"ranking": [{"id": "이슈 id", "impact": "1~100", "same_as": "같은 사건인 다른 이슈 id 또는 null"}]},
        }, ensure_ascii=False)
        answer = self.ai.ask("rank", SYSTEM, prompt)
        given = {}
        ranking = _unwrap(answer, "ranking")
        self.stats["ranked_by_ai"] = len(ranking)
        for r in ranking:
            if isinstance(r, dict) and _int(r.get("id")) is not None:
                given[_int(r["id"])] = r
        by_id = {i.id: (i, v) for i, v in chosen}
        impact = {iid: _clamp((given.get(iid) or {}).get("impact"), 1, 100, default=v * 10) for iid, (_, v) in by_id.items()}
        merged = 0
        for iid in list(by_id):
            other = _int((given.get(iid) or {}).get("same_as"))
            if other in by_id and other != iid and iid in impact and other in impact:
                loser = iid if impact[iid] <= impact[other] else other
                impact.pop(loser)
                merged += 1
        self.stats["merged_same_event"] = merged
        return sorted(((by_id[iid][0], score) for iid, score in impact.items()), key=lambda t: -t[1])

    # ---- 6 카드 글 ----

    def write(self, s, ranked) -> None:
        need = [i for i, _ in ranked if i.text_version < i.version]
        if not need:
            self.stats["written"] = 0
            return
        arts = self._issue_articles(s, [i.id for i in need])
        batches = []
        for k in range(0, len(need), WRITE_BATCH):
            chunk = need[k:k + WRITE_BATCH]
            items = []
            for issue in chunk:
                group = arts.get(issue.id, [])
                rep = representative(group, self.trust)
                update_ = bool(issue.title_ko) and issue.version > 1
                group.sort(key=lambda a: (a is not rep, -self.trust.get(a.source, 0.0)))
                items.append({
                    "id": issue.id, "perspective": self.cfg["perspectives"][issue.perspective]["label"],
                    "kind": "update" if update_ else "new",
                    "articles": [{"source": self.sources.get(a.source, {}).get("name", a.source), "title": a.title,
                                  "summary": (a.summary or "")[:300]} for a in group[:5]],
                    "body": ((rep and rep.body) or "")[:2500],
                    **({"previous": {"title": issue.title_ko, "summary": issue.summary_ko}, "change": issue.changed_ko}
                       if update_ else {}),
                })
            batches.append(json.dumps({
                "task": ("이슈마다 카드 글을 한국어로 써라. title: 한국어 제목(해외 기사는 번역, 40자 안), summary: 2~3줄 요약, "
                         "why: 이 소식이 독자(경제·부동산·AI·안드로이드에 관심 있는 한국 가족)의 생활·돈·일에 어떤 영향을 주는지 한 문장, 40자 안, 해요체. "
                         "summary를 되풀이하지 말고, '왜 중요:'를 붙이지 말고, 기사에 없는 사실을 지어내지 마라, changed: kind가 update면 무엇이 바뀌었나 한 문장(아니면 null), "
                         "questions: 이 기사로 노바와 이야기할 추천 질문 2~3개(짧게). 기사에 없는 사실을 지어내지 마라."),
                "issues": items,
                "reply_shape": {"cards": [{"id": "이슈 id", "title": "", "summary": "", "why": "", "changed": None,
                                      "questions": [""]}]},
            }, ensure_ascii=False))
        with ThreadPoolExecutor(max_workers=3) as pool:
            answers = [f.result() for f in [pool.submit(self.ai.ask, "write", SYSTEM, b) for b in batches]]
        by_id = {i.id: i for i in need}
        written = 0
        for answer in answers:
            for c in _unwrap(answer, "cards"):
                issue = by_id.get(_int(c.get("id"))) if isinstance(c, dict) else None
                if issue is None or not str(c.get("title") or "").strip():
                    continue
                issue.title_ko = str(c["title"]).strip()[:512]
                issue.summary_ko = str(c.get("summary") or "").strip() or None
                issue.why_ko = str(c.get("why") or "").strip() or None
                if c.get("changed"):
                    issue.changed_ko = str(c["changed"]).strip()
                qs = [str(q).strip() for q in (c.get("questions") or []) if str(q).strip()]
                issue.questions = qs[:3] or None
                issue.text_version = issue.version
                written += 1
        self.stats["written"] = written

    # ---- 7 스냅샷 ----

    def snapshot(self, s, run_id: int, ranked) -> None:
        counts = Counter()
        for n, (issue, score) in enumerate(ranked, 1):
            state = self.kinds[issue.id]
            counts[state] += 1
            s.add(NewsRunItem(run_id=run_id, issue_id=issue.id, rank=n, score=round(score, 1), perspective=issue.perspective,
                              state=state, questions=issue.questions))
        self.stats["items"] = len(ranked)
        self.stats["states"] = dict(counts)
        self.stats["by_perspective"] = dict(Counter(i.perspective for i, _ in ranked))

    def cleanup(self, s) -> None:
        """본문 14일 뒤 지움(♡ 이슈는 남김). 카드(스냅샷)는 지우지 않는다 — 지난 소식을 이어 본다(집주인 결정 UP-331 B)."""
        liked = select(NewsUserIssue.issue_id).where(NewsUserIssue.liked.is_(True))
        s.execute(update(NewsArticle).where(NewsArticle.fetched_at < self.now - timedelta(days=BODY_KEEP_DAYS),
                                            NewsArticle.body.is_not(None),
                                            (NewsArticle.issue_id.is_(None)) | (NewsArticle.issue_id.not_in(liked)))
                  .values(body=None))
