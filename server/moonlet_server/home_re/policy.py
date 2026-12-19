"""우리 집 부동산 3단계 — 정책 영향 알림(집주인 지시 LEADER-1434 초안 1번 · LEADER-1435 "변경 감지 뒤 재계산 알림", 설계 UX-462 → DV-16925).

뉴스는 새로 모으지 않는다. 브리핑 회차(news/pipeline.py)가 하루 5번 모은 '부동산'(real_estate) 관점 이슈를 쓴다.
이슈는 브리핑이 같은 사건 기사 여럿을 묶은 것이라, 같은 개정을 다룬 기사 여러 건은 이미 하나다.

한 바퀴(tick, 스레드 — 브리핑·생일 예약처럼 서버와 함께 돈다):
1 판정: 아직 안 본 '부동산' 이슈를 AI 한 번으로 "세법·대출 규제 변경인가" 판정해 home_re_policies에 남긴다(이슈마다 한 번).
  대상은 보유세·양도세·취득세·임대소득세·종부세, LTV·DSR 같은 대출 규제. 전망·시세 기사는 뺀다. 앞서 잡은 개정과 같은 개정이면 뺀다.
  변경이면 대장이 있는 사람마다 확인 줄(pending)을 만든다. AI가 실패하면 남기지 않아 다음 바퀴가 다시 본다.
2 다시 계산: 열린 확인 줄이 있는 사람마다 1단계 store.recompute를 한 번 부른다 — pending은 바로, same(금액 그대로)은 하루 한 번.
  자동 다시 계산은 하루(KST) 100회까지 — 손 계산·계산기 노바와 나눠 쓰는 계산 API 한도(1시간 500회·하루 3,000회)를 지키려고.
  넘으면 pending으로 두어 다음 날 한다.
3 견주기: 다시 계산 전 합계(대장을 고칠 때마다 recompute가 든 값)와 새 합계.
  - 달라짐 → changed. 집주인(User.is_owner)에게만 Android 푸시(UP-298 A — 가족에게 가는 알림은 따로 승인), '바뀐 정책'에 한 줄.
  - 같음 → same. 푸시 없이 세금 카드 기준 날짜 줄에 "· 세법 개정 감지 · 계산 반영 전"(계산 API가 아직 개정을 반영 안 했을 수 있다).
  - 어느 쪽이든 다 계산하지 못했거나(API 실패) 해가 바뀌어 기준연도가 달라졌으면 견주지 않는다(pending/same 그대로 — 다음에 다시).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from ..models import User, utcnow
from ..people.dates import KST, today_kst
from . import store
from .models import HomeAsset, HomePolicy, HomePolicyCheck

log = logging.getLogger(__name__)

MENU = "home_re"
KIND = "home_re"  # 알림 kind
PERSPECTIVE = "real_estate"
DAILY_CAP = 100  # 자동 다시 계산(사람 × 한 번) 하루 상한
TICK_SECONDS = 600.0
LOOKBACK = timedelta(days=2)  # 처음 켤 때 지난 이슈를 몽땅 판정하지 않게 — 이만큼 안에 잡힌 이슈만 본다
JUDGE_MAX = 40  # AI 한 번에 보내는 이슈 수(남으면 다음 바퀴)
KNOWN_DAYS = 30  # 같은 개정인지 견줄 앞선 개정의 기간
PENDING, SAME, CHANGED = "pending", "same", "changed"
OPEN = (PENDING, SAME)

Ask = Callable[[str, str], Any]  # (system, prompt) → 답 JSON

SYSTEM = ("너는 한국 가족의 부동산 세금 도우미다. 받은 JSON의 task대로 판정하고, 설명 없이 reply_shape와 같은 모양의 JSON 하나만 답한다. "
          "사람용 글은 자연스러운 한국어로 쓴다.")

TASK = ("부동산 뉴스 이슈마다 '세법·대출 규제가 바뀌었거나 바뀌는 것이 정해진 소식'인지 판정해라. "
        "대상: 보유세(재산세)·종합부동산세·양도소득세·취득세·임대소득세의 세율·공제·과세 기준, LTV·DSR 같은 주택담보대출 규제. "
        "정부 발표·국회 통과·시행령 개정처럼 제도가 바뀌는 소식만 change=true. "
        "전망·시세·분양·거래량·청약·금리 동향·'검토 중'·'~할 듯' 같은 추측 기사는 change=false. "
        "known은 이미 잡은 개정이다. 같은 개정을 다룬 이슈면 change=false로 하고 same_as에 그 id를 적어라. "
        "change=true면 summary에 무엇이 어떻게 바뀌는지 한 줄(40자 안)을 써라. 기사에 없는 사실을 지어내지 마라.")


def _utc(now: datetime) -> datetime:
    """시간대 있는 시각 → UTC(시간대 없음, DB 시각과 같은 꼴)."""
    return now.astimezone(UTC).replace(tzinfo=None, microsecond=0)


def _kst_day_start_utc(now: datetime) -> datetime:
    """now가 속한 KST 날의 0시 → UTC(시간대 없음)."""
    k = now.astimezone(KST)
    return _utc(datetime(k.year, k.month, k.day, tzinfo=KST))


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def delta_text(before: int | None, after: int | None) -> str | None:
    """합계 차이 → '−86만원'·'+12만원'(만원 반올림 글은 store.won_text)."""
    if before is None or after is None:
        return None
    d = after - before
    sign = "−" if d < 0 else "+"
    return sign + store.won_text(abs(d))


# ---- 1 판정 ----


def _unjudged(s, now_utc: datetime) -> list:
    from ..news.models import NewsIssue
    done = select(HomePolicy.issue_id)
    return list(s.scalars(select(NewsIssue).where(
        NewsIssue.perspective == PERSPECTIVE, NewsIssue.first_seen_at >= now_utc - LOOKBACK, NewsIssue.id.not_in(done))
        .order_by(NewsIssue.id).limit(JUDGE_MAX)))


def _articles(s, issue_ids: list[int]) -> dict[int, list]:
    from ..news.models import NewsArticle
    out: dict[int, list] = {}
    for a in s.scalars(select(NewsArticle).where(NewsArticle.issue_id.in_(issue_ids)).order_by(NewsArticle.id)):
        out.setdefault(a.issue_id, []).append(a)
    return out


def judge_prompt(issues: list, arts: dict[int, list], known: list[HomePolicy]) -> str:
    return json.dumps({
        "task": TASK,
        "known": [{"id": p.issue_id, "title": p.title, "summary": p.summary} for p in known],
        "issues": [{"id": i.id, "title": i.title_ko or i.anchor_title,
                    "articles": [{"title": a.title, "summary": (a.summary or "")[:240]} for a in arts.get(i.id, [])[:3]]}
                   for i in issues],
        "reply_shape": {"verdicts": [{"id": "이슈 id", "change": "true|false", "same_as": "known id 또는 null",
                                      "summary": "바뀌는 것 한 줄 또는 null"}]},
    }, ensure_ascii=False)


def _verdicts(answer) -> dict[int, dict]:
    from ..news.pipeline import _unwrap  # 한 겹 감싼 답·목록만 온 답도 받는다(브리핑과 같다)
    out = {}
    for v in _unwrap(answer, "verdicts"):
        if isinstance(v, dict) and _int(v.get("id")) is not None:
            out[_int(v["id"])] = v
    return out


def _link(arts: list) -> str | None:
    """누르면 열 기사 — 본문을 얻은 기사(구글 뉴스 경유가 아닌 것) 먼저."""
    real = [a for a in arts if not a.signal_only] or arts
    return real[0].url if real else None


def judge(s, ask: Ask, now_utc: datetime) -> list[HomePolicy]:
    """안 본 '부동산' 이슈를 판정해 남긴다 → 새로 잡은 개정(change). AI가 실패하면 아무것도 남기지 않는다(다음 바퀴가 다시)."""
    issues = _unjudged(s, now_utc)
    if not issues:
        return []
    arts = _articles(s, [i.id for i in issues])
    known = list(s.scalars(select(HomePolicy).where(HomePolicy.change.is_(True), HomePolicy.judged_at >= now_utc - timedelta(days=KNOWN_DAYS))))
    got = _verdicts(ask(SYSTEM, judge_prompt(issues, arts, known)))
    known_ids = {p.issue_id for p in known}
    new: list[HomePolicy] = []
    for i in issues:
        v = got.get(i.id) or {}
        same = _int(v.get("same_as")) in known_ids
        change = v.get("change") in (True, "true") and not same
        summary = str(v.get("summary") or "").strip()[:200] or None
        p = HomePolicy(issue_id=i.id, change=change, title=(i.title_ko or i.anchor_title)[:512],
                       summary=summary or (i.summary_ko and i.summary_ko[:512]), url=_link(arts.get(i.id, [])),
                       seen_at=i.first_seen_at, judged_at=now_utc)
        s.add(p)
        if change:
            new.append(p)
    s.flush()
    owners = list(s.scalars(select(HomeAsset.owner_user_id).distinct()))
    for p in new:
        for uid in owners:
            s.add(HomePolicyCheck(policy_id=p.id, owner_user_id=uid, state=PENDING))
    s.commit()
    if new:
        log.info("home_re: 세법·대출 규제 변경 %d건 감지(판정 %d건) — %s", len(new), len(issues), " · ".join(p.title for p in new))
    return new


# ---- 2·3 다시 계산과 견주기 ----


@dataclass
class Tell:
    user_id: int
    title: str
    body: str


@dataclass
class Tick:
    tells: list[Tell] = field(default_factory=list)
    users: set[int] = field(default_factory=set)  # 화면을 다시 받을 사람
    judged: int = 0
    recomputed: int = 0
    deferred: int = 0  # 하루 한도로 밀린 사람


def used_today(s, now: datetime) -> int:
    """오늘(KST) 자동 다시 계산 수 — (사람, checked_at) 쌍 하나가 한 번."""
    since = _kst_day_start_utc(now)
    return len(set(s.execute(select(HomePolicyCheck.owner_user_id, HomePolicyCheck.checked_at)
                             .where(HomePolicyCheck.checked_at >= since)).all()))


def due_users(s, now: datetime) -> list[int]:
    """다시 계산할 사람(오래 기다린 순): pending이 있거나, same이 있고 오늘 아직 자동 다시 계산을 안 한 사람."""
    since = _kst_day_start_utc(now)
    rows = s.scalars(select(HomePolicyCheck).where(HomePolicyCheck.state.in_(OPEN)).order_by(HomePolicyCheck.id))
    out: list[int] = []
    for c in rows:
        if c.owner_user_id in out:
            continue
        if c.state == PENDING or c.checked_at is None or c.checked_at < since:
            out.append(c.owner_user_id)
    return out


def _total(t: dict | None) -> tuple[int | None, int | None]:
    """든 세금 결과 → (합계, 기준연도). 다 계산하지 못했으면 합계 None(견주지 않는다)."""
    if not t or not t.get("complete", True) or not t.get("lines"):
        return None, None
    year = ((t.get("calcs") or {}).get("holding") or {}).get("values", {}).get("baseYear")
    return t["total"], year


def recheck(s, uid: int, now: datetime) -> Tell | None:
    """그 사람 세금을 다시 계산하고 열린 확인 줄을 정리한다. 바뀌었고 집주인이면 알림 한 통."""
    checks = list(s.scalars(select(HomePolicyCheck).where(HomePolicyCheck.owner_user_id == uid, HomePolicyCheck.state.in_(OPEN))
                            .order_by(HomePolicyCheck.id)))
    if not checks:
        return None
    stamp = _utc(now)
    if not store.assets(s, uid):  # 대장을 다 지웠으면 볼 세금이 없다 — 줄을 지운다(다시 계산 안 함)
        for c in checks:
            s.delete(c)
        s.commit()
        return None
    before, year_before = _total(store.household(s, uid).taxes)
    after_t = store.recompute(s, uid, today_kst(now))  # 대장 → 세금(1단계 함수 그대로). commit까지 한다
    after, year_after = _total(after_t)
    for c in checks:
        c.checked_at = stamp
    if after is None:  # 계산 API 실패 — 견줄 수 없다. pending은 pending으로(오늘 한도에는 셈)
        s.commit()
        return None
    if before is None or year_before != year_after or before == after:
        for c in checks:
            c.state = SAME
        s.commit()
        return None
    for c in checks:
        c.state, c.before_won, c.after_won, c.changed_at = CHANGED, before, after, stamp
    s.commit()
    user = s.get(User, uid)
    if user is None or not user.is_owner:  # 집주인에게만(UP-298 A) — 다른 사람은 화면에만
        return None
    latest = s.get(HomePolicy, checks[-1].policy_id)
    more = f" 외 {len(checks) - 1}건" if len(checks) > 1 else ""
    return Tell(uid, f"세법 개정 반영 — 우리 집 올해 세금 {delta_text(before, after)}", f"{latest.title}{more}")


def tick(db, ask: Ask | None, now: datetime | None = None) -> Tick:
    now = (now or datetime.now(KST)).astimezone(KST)
    now_utc = _utc(now)
    out = Tick()
    with db.open() as s:
        if ask is not None:
            try:
                out.judged = len(judge(s, ask, now_utc))
            except Exception as e:  # AI 실패(한도·시간 초과) — 다음 바퀴가 같은 이슈를 다시 본다
                s.rollback()
                log.warning("home_re: 정책 판정 실패(다음 바퀴에 다시) — %s", e)
        users = due_users(s, now)
        room = DAILY_CAP - used_today(s, now)
        for uid in users:
            if room <= 0:
                out.deferred += 1
                continue
            room -= 1
            out.recomputed += 1
            try:
                tell = recheck(s, uid, now)
            except Exception:
                s.rollback()
                log.exception("home_re: 사용자 %s 세금 다시 계산 실패", uid)
                continue
            out.users.add(uid)
            if tell:
                out.tells.append(tell)
        if out.deferred:
            log.info("home_re: 자동 다시 계산 하루 %d회를 넘어 %d명을 다음 날로 미룸", DAILY_CAP, out.deferred)
    return out


# ---- 화면이 읽는 것 ----


def changed_rows(s, uid: int) -> list[tuple[HomePolicy, HomePolicyCheck]]:
    """'바뀐 정책' 줄(최근 것부터): 그 사람 세금이 바뀐 개정."""
    rows = s.execute(select(HomePolicy, HomePolicyCheck).join(HomePolicyCheck, HomePolicyCheck.policy_id == HomePolicy.id)
                     .where(HomePolicyCheck.owner_user_id == uid, HomePolicyCheck.state == CHANGED)
                     .order_by(HomePolicyCheck.changed_at.desc(), HomePolicy.id.desc())).all()
    return [(p, c) for p, c in rows]


def unreflected(s, uid: int) -> bool:
    """개정을 감지했는데 아직 금액에 안 보인다(pending·same) — 기준 날짜 줄 끝 표시."""
    return s.scalar(select(HomePolicyCheck.id).where(HomePolicyCheck.owner_user_id == uid, HomePolicyCheck.state.in_(OPEN)).limit(1)) is not None


# ---- 예약 ----


class PolicyWatch:
    """서버와 함께 도는 바퀴(lifespan에서 시작·끝). 알림·화면 갱신은 이벤트 루프에서(PeopleScheduler와 같은 꼴)."""

    def __init__(self, db, hub=None, messenger=None, ask: Ask | None = None):
        self.db, self.hub, self.messenger, self.ask = db, hub, messenger, ask
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                await self.deliver(await asyncio.to_thread(tick, self.db, self.ask))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("home_re: 정책 알림 한 바퀴가 멈춤")
            await asyncio.sleep(TICK_SECONDS)

    async def deliver(self, done: Tick) -> None:
        for t in done.tells:
            if self.messenger is None:
                continue
            try:
                self.messenger.send(t.user_id, t.title, t.body, kind=KIND, platforms={"android"},
                                    link={"menu": MENU, "route": MENU, "params": "{}"})
            except Exception:
                log.exception("home_re: 알림을 보내지 못함")
        for uid in done.users:
            if self.hub is None:
                continue
            try:
                await self.hub.broadcast({"type": "ui", "topics": [MENU]}, user_ids={uid})
            except Exception as e:
                log.warning("home_re: 갱신 알림을 보내지 못함 %s", type(e).__name__)
