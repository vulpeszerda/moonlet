"""주식 알림 감시(집주인 지시 LEADER-1354 8·10번) — 위임장 실행기(mandate_runner.py)처럼 서버와 함께 돈다(lifespan에서 시작·끝).

한 바퀴(tick, 스레드)는 판단 없이 코드로만:
- 가격 알림(UP-402 안 C): 켜진 알림을 (사람, 통화)로 묶어, 그 시장이 정규장일 때만 alerts.CHECK_SECONDS(5분)마다 시세를 본다.
  울리면 만든 사람의 기기에만 푸시(누르면 그 종목 화면). 장 밖·휴장일엔 토스 시세를 부르지 않는다.
- 하루 전 알림(UP-403 알림 P): 한국 시각 20:00부터 그날 안에, 증권 키가 있고 알림을 끄지 않은 사람마다 내일 일정(휴장 + 내 보유 종목의
  실적·배당)을 한 통으로 묶어 본인 기기에만. 보내기 전에 sent_day를 적어, 서버가 다시 켜져도 하루 한 번이다.
  일정을 못 받으면(토스 오류) 그 사람은 RETRY_SECONDS 뒤에 다시 본다.
알림·화면 갱신은 이벤트 루프에서 보낸다(Messenger는 루프 안에서 부른다).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from decimal import Decimal

from sqlalchemy import select

from ..models import User, UserStatus
from . import checks
from .alerts import CHECK_SECONDS
from .errors import StockError
from .models import StockCredential, StockScheduleSetting

log = logging.getLogger(__name__)

TICK_SECONDS = 60
REMIND_AT = clock(20, 0)  # KST
RETRY_SECONDS = 600
KIND = "stock"
ALERTS_ROUTE, SCHEDULE_ROUTE, ITEM_ROUTE = "stock/alerts", "stock/schedule", "stock/item"


@dataclass
class Tell:
    user_id: int
    title: str
    body: str
    route: str
    params: dict


@dataclass
class Tick:
    tells: list[Tell] = field(default_factory=list)
    users: set[int] = field(default_factory=set)  # 가격 알림 화면을 다시 받게 할 사람(스위치가 꺼짐)


def remind_text(events: list) -> tuple[str, str]:
    """내일 일정 → (제목, 글). 하나면 "내일 마이크론 실적 발표 (장 마감 뒤)", 여럿이면 "내일 일정 2개" + 줄을 · 로."""
    if len(events) == 1:
        return f"내일 {events[0].text}", "주식 일정"
    return f"내일 일정 {len(events)}개", " · ".join(e.text for e in events)


def remind_on(db, user_id: int) -> bool:
    with db.open() as s:
        row = s.get(StockScheduleSetting, user_id)
        return True if row is None else row.remind


def set_remind(db, user_id: int, on: bool) -> None:
    with db.open() as s:
        row = s.get(StockScheduleSetting, user_id)
        if row is None:
            s.add(StockScheduleSetting(user_id=user_id, remind=bool(on)))
        else:
            row.remind = bool(on)
        s.commit()


class AlertWatch:
    def __init__(self, stock, db, hub=None, messenger=None):
        self.stock, self.db, self.hub, self.messenger = stock, db, hub, messenger
        self._task: asyncio.Task | None = None
        self._checked: dict[tuple[int, str], float] = {}  # (사람, 통화) → 마지막 확인(monotonic)
        self._closes: dict[tuple[str, date], Decimal | None] = {}  # (종목, 거래일) → 어제 종가(하루 등락률)
        self._retry: dict[int, float] = {}  # 사람 → 하루 전 알림을 다시 볼 때(monotonic)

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
                log.exception("stock watch: 한 바퀴가 멈춤")
            await asyncio.sleep(TICK_SECONDS)

    async def deliver(self, done: Tick) -> None:
        for t in done.tells:
            if self.messenger is None:
                continue
            try:
                self.messenger.send(t.user_id, t.title, t.body, kind=KIND, link={"menu": "stock", "route": t.route, "params": json.dumps(t.params)})
            except Exception:
                log.exception("stock watch: 알림을 보내지 못함")
        for uid in done.users:
            if self.hub is None:
                continue
            try:
                await self.hub.broadcast({"type": "ui", "topics": [ALERTS_ROUTE]}, user_ids={uid})
            except Exception as e:
                log.warning("stock watch: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    def tick(self, mono: float | None = None) -> Tick:
        mono = time.monotonic() if mono is None else mono
        out = Tick()
        now = datetime.fromtimestamp(self.stock.now_ms() / 1000, UTC)
        self.alerts(now, mono, out)
        self.remind(now.astimezone(checks.KST), mono, out)
        return out

    # ---- 가격 알림 ----

    def alerts(self, now: datetime, mono: float, out: Tick) -> None:
        if len(self._closes) > 500:
            self._closes.clear()
        for (user_id, currency), alerts in self.stock.alerts.watching().items():
            key = (user_id, currency)
            if mono - self._checked.get(key, -CHECK_SECONDS) < CHECK_SECONDS:
                continue
            session = checks.session_now(self.stock, user_id, currency, now)
            if not (isinstance(session, list) and session[0] == "regularMarket"):
                continue
            self._checked[key] = mono
            try:
                fired = self.stock.alerts.check(user_id, alerts, self._closes)
            except StockError as e:
                log.info("stock watch: 사람 %s 가격 알림을 보지 못함 code=%s", user_id, e.code)
                continue
            for a, text in fired:
                log.info("stock watch: 가격 알림 %s 울림(%s)", a.id, a.kind)
                out.tells.append(Tell(user_id, text, "가격 알림" if a.kind != "below" else "손절가 알림 — 자동으로 팔지 않아요", ITEM_ROUTE,
                                      {"symbol": a.symbol}))
                out.users.add(user_id)

    # ---- 하루 전 알림 ----

    def users(self) -> list[int]:
        """증권 키가 있는 활성 사용자."""
        with self.db.open() as s:
            return list(s.scalars(select(StockCredential.user_id).join(User, User.id == StockCredential.user_id)
                                  .where(User.status == UserStatus.ACTIVE).order_by(StockCredential.user_id)))

    def remind(self, now: datetime, mono: float, out: Tick) -> None:
        if now.time() < REMIND_AT:
            return
        today = now.date()
        tomorrow, stamp = today + timedelta(days=1), today.isoformat()
        for user_id in self.users():
            with self.db.open() as s:
                row = s.get(StockScheduleSetting, user_id)
                if row is not None and (not row.remind or row.sent_day == stamp):
                    continue
            if mono < self._retry.get(user_id, 0):
                continue
            try:
                events = self.stock.schedule.month_events(user_id, tomorrow.year, tomorrow.month).on(tomorrow)
            except StockError as e:
                self._retry[user_id] = mono + RETRY_SECONDS
                log.info("stock watch: 사람 %s 내일 일정을 못 받음 code=%s(나중에 다시)", user_id, e.code)
                continue
            with self.db.open() as s:  # 보내기 전에 적는다 — 그 사이 끈 사람·이미 보낸 날이면 건너뛴다
                row = s.get(StockScheduleSetting, user_id)
                if row is None:
                    row = StockScheduleSetting(user_id=user_id, remind=True)
                    s.add(row)
                if not row.remind or row.sent_day == stamp:
                    continue
                row.sent_day = stamp
                s.commit()
            if events:
                title, body = remind_text(events)
                out.tells.append(Tell(user_id, title, body, SCHEDULE_ROUTE, {"day": tomorrow.isoformat()}))
                log.info("stock watch: 사람 %s에게 내일 일정 %d개 알림", user_id, len(events))
