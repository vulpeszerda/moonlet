"""생일·기념일 예약(명세 DV-13627 7절) — 브리핑 예약(news/scheduler.py)처럼 서버와 함께 돈다(lifespan에서 시작·끝).

한 바퀴(tick, 스레드)는 판단 없이 코드로만:
- 8:55 KST부터: 메뉴가 켜진 사용자마다 다가올 날을 계산하고, 14일 안인데 그해 선물·초안이 없으면 AI 한 번으로 만든다(gifts.make).
  실패(한도·시간 초과)하면 그날은 다시 부르지 않는다(tried_on) — 다음 날 8:55에 다시.
- 9:00부터: 집주인(User.is_owner)에게만, 오늘이 D-14·D-3인 날을 Android 폰으로 알린다(UP-397 ③). 가족 목록은 화면으로만.
  같은 날 알릴 것은 한 통으로 묶는다. 보내기 전에 sent_d14_at·sent_d3_at을 적어, 서버가 재시작돼도 같은 해 같은 단계는 한 번뿐이다.
  AI가 실패한 날도 날짜는 알린다(선물·초안은 다음 날 다시).
- 서버가 9:00에 꺼져 있었으면 그날 안에 켜질 때 따라잡는다. 하루 내내 꺼져 있었던 단계는 건너뛴다(다음 단계에 알린다).
알림·화면 갱신은 이벤트 루프에서 보낸다(Messenger는 루프 안에서 부른다 — 주식 위임 실행기와 같은 꼴).
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, time

from sqlalchemy import select

from ..models import User, UserStatus, utcnow
from ..views import granted_keys
from . import dates as dt
from . import gifts, store

log = logging.getLogger(__name__)

MENU = "people"
KIND = "people"  # 알림 kind
MAKE_AT = time(8, 55)
SEND_AT = time(9, 0)
TICK_SECONDS = 120.0
STAGES = (14, 3)  # 알리는 날(D-14 · D-3)


@dataclass
class Tell:
    user_id: int
    title: str
    body: str
    link: dict[str, str]


@dataclass
class Tick:
    tells: list[Tell] = field(default_factory=list)
    users: set[int] = field(default_factory=set)  # 화면을 다시 받게 할 사람(선물·초안을 새로 만듦)


def _link(route: str, **params) -> dict[str, str]:
    return {"menu": MENU, "route": route, "params": json.dumps(params)}


def tell_of(uid: int, due: list[store.Occ], budget_of=store.budget_text) -> Tell:
    """오늘 알릴 날(가까운 순) → 알림 한 통. 한 건이면 그 사람 카드로, 여럿이면 목록으로."""
    first = due[0]
    if len(due) == 1:
        o = first
        when = "2주" if o.days == 14 else f"{o.days}일"
        if o.made:
            budget = budget_of(o.person.budget_won)
            body = f"선물 후보 {len(o.rem.gifts)}개{f'({budget} 안)' if budget else ''}와 메시지 초안을 준비했어요."
        else:
            body = "선물 후보와 메시지 초안은 내일 다시 만들어요."
        if o.row.calendar == dt.LUNAR:
            body += f" {store.date_long(o.row)}."
        return Tell(uid, f"{o.title} {when} 전 — {dt.md(o.when)}", body, _link("people/item", id=o.row.id))
    head = "2주" if first.days == 14 else f"{first.days}일"
    body = " · ".join(f"{o.title} {dt.md(o.when)}" for o in due)
    return Tell(uid, f"{head} 뒤 {first.title} · 외 {len(due) - 1}", body, _link("people"))


class PeopleScheduler:
    def __init__(self, db, hub=None, messenger=None, ask: gifts.Ask | None = None):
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
                await self.deliver(await asyncio.to_thread(self.tick))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("people: 예약 한 바퀴가 멈춤")
            await asyncio.sleep(TICK_SECONDS)

    async def deliver(self, done: Tick) -> None:
        for t in done.tells:
            if self.messenger is None:
                continue
            try:
                self.messenger.send(t.user_id, t.title, t.body, kind=KIND, platforms={"android"}, link=t.link)
            except Exception:
                log.exception("people: 알림을 보내지 못함")
        for uid in done.users | {t.user_id for t in done.tells}:
            if self.hub is None:
                continue
            try:
                await self.hub.broadcast({"type": "ui", "topics": [MENU, "home"]}, user_ids={uid})
            except Exception as e:
                log.warning("people: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    def users(self) -> list[tuple[int, bool]]:
        """메뉴가 켜진 활성 사용자 (번호, 집주인인가)."""
        with self.db.open() as s:
            return [(u.id, u.is_owner) for u in s.scalars(select(User).where(User.status == UserStatus.ACTIVE).order_by(User.id))
                    if MENU in granted_keys(u)]

    def tick(self, now: datetime | None = None) -> Tick:
        now = (now or datetime.now(dt.KST)).astimezone(dt.KST)
        out = Tick()
        if now.time() < MAKE_AT:
            return out
        today, stamp = now.date(), now.date().isoformat()
        for uid, owner in self.users():
            with self.db.open() as s:
                for o in [o for o in store.occurrences(s, uid, today) if o.days <= store.SOON and not o.made]:
                    rem = store.reminder(s, o)
                    if rem.tried_on == stamp:
                        continue
                    rem.tried_on = stamp
                    s.commit()
                    try:
                        gifts.make(s, uid, o, self.ask)
                        out.users.add(uid)
                        log.info("people: 사용자 %s 날 %s(%s) 선물·초안 만듦", uid, o.row.id, o.year)
                    except gifts.GiftError as e:
                        s.rollback()
                        log.warning("people: 사용자 %s 날 %s 선물·초안 못 만듦(내일 다시) — %s", uid, o.row.id, e)
                if not owner or now.time() < SEND_AT:
                    continue
                due = []
                for o in store.occurrences(s, uid, today):
                    if o.days not in STAGES:
                        continue
                    rem = store.reminder(s, o)
                    col = "sent_d14_at" if o.days == 14 else "sent_d3_at"
                    if getattr(rem, col) is None:
                        setattr(rem, col, utcnow())
                        due.append(o)
                s.commit()
                if due:
                    out.tells.append(tell_of(uid, due))
                    log.info("people: 집주인 %s에게 알림 %d건 묶어 보냄", uid, len(due))
        return out
