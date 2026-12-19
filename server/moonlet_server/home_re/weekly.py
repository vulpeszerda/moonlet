"""관심 단지 주간 브리핑 예약(DV-16926) — 생일 예약(people/scheduler.py)처럼 서버와 함께 돈다(lifespan에서 시작·끝).

한 바퀴(tick, 스레드)는 판단 없이 코드로만:
- 월요일 7:30 KST부터 그 주(일요일까지): '우리 집 부동산' 메뉴가 켜진 사용자마다, 이번 주 브리핑이 없는 단지를 하나씩 만든다(watch.make).
  서버가 월요일에 꺼져 있었으면 그 주 안에 켜질 때 따라잡는다. 한 바퀴가 예외로 멈춘 단지는 그 주에 다시 부르지 않는다(_tried).
- 만들었으면 집주인(User.is_owner)에게만 Android 알림 한 통(단지마다): "잠실 ○○ 주간 브리핑 — 실거래 2건 · 총비용 21.4억".
  누르면 그 주 브리핑 화면이 열린다. 가족의 브리핑은 화면으로만.
- 단지를 넣거나 고치면 화면 액션이 kick으로 이번 주 것을 바로 한 번 만든다(손으로 돌리기 — 알림도 같다).
알림·화면 갱신은 이벤트 루프에서 보낸다(Messenger는 루프 안에서 부른다).
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time

from sqlalchemy import select

from ..models import User, UserStatus
from ..people import dates as dt
from ..views import granted_keys
from . import watch as wl

log = logging.getLogger(__name__)

MENU = "home_re"
BRIEF = "home_re/brief"
KIND = "home_re"  # 알림 kind
MAKE_AT = time(7, 30)
TICK_SECONDS = 120.0
_TASKS: set[asyncio.Task] = set()


@dataclass
class Tell:
    user_id: int
    title: str
    body: str
    link: dict[str, str]


@dataclass
class Tick:
    tells: list[Tell] = field(default_factory=list)
    users: set[int] = field(default_factory=set)


def link(wid: int, week: str) -> dict[str, str]:
    return {"menu": MENU, "route": BRIEF, "params": json.dumps({"id": wid, "week": week})}


class HomeWeekly:
    def __init__(self, db, hub=None, messenger=None, ask: wl.Ask | None = None, calc: wl.Calc = wl.api_calc):
        self.db, self.hub, self.messenger, self.ask, self.calc = db, hub, messenger, ask, calc
        self._task: asyncio.Task | None = None
        self._tried: set[tuple[int, str]] = set()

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
                log.exception("home_re: 주간 브리핑 한 바퀴가 멈춤")
            await asyncio.sleep(TICK_SECONDS)

    async def deliver(self, done: Tick) -> None:
        for t in done.tells:
            if self.messenger is None:
                continue
            try:
                self.messenger.send(t.user_id, t.title, t.body, kind=KIND, platforms={"android"}, link=t.link)
            except Exception:
                log.exception("home_re: 브리핑 알림을 보내지 못함")
        for uid in done.users:
            if self.hub is None:
                continue
            try:
                await self.hub.broadcast({"type": "ui", "topics": [MENU]}, user_ids={uid})
            except Exception as e:
                log.warning("home_re: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    def users(self) -> list[tuple[int, bool]]:
        with self.db.open() as s:
            return [(u.id, u.is_owner) for u in s.scalars(select(User).where(User.status == UserStatus.ACTIVE).order_by(User.id))
                    if MENU in granted_keys(u)]

    def _one(self, s, uid: int, owner: bool, w: wl.HomeWatch, now: datetime, today: date, out: Tick) -> None:
        b = wl.make(s, uid, w, now.astimezone(UTC).replace(tzinfo=None), today, self.ask, self.calc)
        out.users.add(uid)
        log.info("home_re: 사용자 %s 단지 %s %s 브리핑 만듦", uid, w.id, b.week)
        if owner:
            out.tells.append(Tell(uid, wl.push_text(w, b), wl.week_label(b.week), link(w.id, b.week)))

    def tick(self, now: datetime | None = None) -> Tick:
        now = (now or datetime.now(dt.KST)).astimezone(dt.KST)
        out = Tick()
        today = now.date()
        if today.weekday() == 0 and now.time() < MAKE_AT:
            return out
        week = wl.week_of(today)
        for uid, owner in self.users():
            with self.db.open() as s:
                for w in wl.watches(s, uid):
                    if (w.id, week) in self._tried or (b := wl.latest(s, w)) is not None and b.week == week:
                        continue
                    self._tried.add((w.id, week))
                    try:
                        self._one(s, uid, owner, w, now, today, out)
                    except Exception:
                        s.rollback()
                        log.exception("home_re: 단지 %s 브리핑을 만들지 못함(이번 주는 다시 안 함)", w.id)
        return out

    def make_now(self, uid: int, wid: int, now: datetime | None = None) -> Tick:
        """단지를 넣거나 고친 뒤 한 번 — 이번 주 것을 새로 만든다."""
        now = (now or datetime.now(dt.KST)).astimezone(dt.KST)
        out = Tick()
        with self.db.open() as s:
            w = wl.watch(s, uid, wid)
            user = s.get(User, uid)
            if w is None or user is None:
                return out
            self._one(s, uid, user.is_owner, w, now, now.date(), out)
        return out

    async def kick(self, uid: int, wid: int) -> None:
        """화면 액션 뒤(이벤트 루프)에서 부른다 — 만들기는 AI·계산을 기다리니 뒤에서 돌리고 바로 돌아간다."""

        async def job() -> None:
            try:
                await self.deliver(await asyncio.to_thread(self.make_now, uid, wid))
            except Exception:
                log.exception("home_re: 단지 %s 브리핑을 바로 만들지 못함", wid)

        task = asyncio.create_task(job())
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
