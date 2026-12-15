"""위임장 실행기(집주인 결정 UP-352 안 1) — 장중 30분마다 진행 중 위임장마다 노바를 한 턴 깨운다.

- 장중 = 위임장 종목 시장의 정규장(checks.session_now가 regularMarket, 휴장일이면 열리지 않는다). 국내는 KST 09:00·09:30 … 15:00(하루 13칸),
  미국(LEADER-1354)은 한국 시각 밤 23:30~06:00(서머타임 22:30~05:00) — 하룻밤 약 13칸.
  한 칸에 위임장마다 한 번(Mandates.claim — 바뀐 행이 1일 때만).
- 노바 턴은 도구 없는 헤드리스 호출 하나다(news/ai.ClaudeCli — `--tools ""`, 세션 기록 없음). 서버가 위임장·남은 한도·시세·호가를
  글로 넣고, 노바는 JSON 하나로 "주문 제안"(order) 또는 "이번엔 쉼"(skip)만 낸다. 노바는 주문·취소 API에 닿지 않는다.
- 주문은 늘 이 순서다: 초안(orders.draft, 지정가만) → 위임장 잇기 → orders.confirm(approver = 위임장 검사기) → 토스 한 번.
  검사기가 거절하면 초안을 버리고 그 까닭을 위임장의 마지막 판단 줄에 남긴다.
- 체결은 그 위임장으로 낸 주문을 토스에 다시 물어 본다. 채워진 수량이 늘면 휴대폰 알림을 보낸다.
- 동기 tick()이 스레드에서 돌고, 알림·화면 갱신은 이벤트 루프에서 보낸다(Messenger는 루프 안에서 부른다).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from . import checks
from .approval import Origin
from .calc import dec
from .errors import StockError
from .mandates import PLATFORM, SIDES, TOSS_ENDED, Mandate
from .toss import as_dict

log = logging.getLogger(__name__)

TICK_SECONDS = 60
AI_TIMEOUT = 180.0
ROUTE = "stock/mandate"

PROMPT = """너는 노바다. Moonlet 앱 주식 메뉴의 AI 도우미이고, 집주인이 지문으로 서명한 '전략 위임장' 하나를 맡아 장중 30분마다 판단한다.
아래 '위임장'은 집주인이 서명한 글 그대로다. 너는 그 안에서만 주문할 수 있다. 서버 검사기가 매 주문을 그 글과 맞대 보고 넘으면 거절한다.
'집주인이 한 말'이 이 위임장을 만든 원래 뜻이다 — 시점·나눠 팔기(사기)는 그 뜻에 맞게 네가 정한다.

이번 30분에 낼 것은 둘 중 하나뿐이다. JSON 하나만 답한다(다른 말 없이):
- 주문 제안: {"action": "order", "side": "sell" 또는 "buy", "quantity": 정수(주), "price": "지정가(국내 = 정수 원, 미국 = 달러 소수 둘째 자리까지 — '남은 한도'의 통화)", "reason": "한국어 한 줄"}
- 이번엔 쉼: {"action": "skip", "reason": "한국어 한 줄"}

지킬 것:
- 지정가만 낸다. 가격은 호가 단위에 맞게, 위임장 가격 범위 안에서. 수량은 '남은 한도' 안에서.
- 위임장 방향이 '매도만'이면 sell만 낸다. 진행 중(미체결) 주문이 있으면 그 결과를 먼저 기다리는 것도 판단이다.
- 기간 안에 뜻을 이루도록 나눠서 낸다. 한 번에 다 내지 않아도 되고, 장 끝이 가까우면 그것도 헤아린다.
- 아래 숫자만 쓴다. 없는 시세·뉴스를 지어내지 마라. reason에는 판단 근거(가격·호가·남은 기간)를 짧게."""


@dataclass
class Tick:
    """한 번 돈 결과 — 루프가 보낼 알림(사람, 제목, 글, 위임장)과 홈을 다시 받게 할 사람."""

    tells: list[tuple[int, str, str, int]] = field(default_factory=list)
    users: set[int] = field(default_factory=set)


def slot_of(now: datetime) -> str:
    kst = now.astimezone(checks.KST)
    return f"{kst:%Y-%m-%dT%H}:{'00' if kst.minute < 30 else '30'}"


def claude_ask(settings, model: str) -> Callable[[str, str], Any]:
    """집주인 Claude 구독으로 도구 없는 한 번(브리핑 회차와 같은 호출). 돌려주는 것: 답 JSON."""
    from ..news.ai import ClaudeCli
    cli = ClaudeCli(settings.claude_bin, settings.claude_config_dir, timeout=AI_TIMEOUT, token_file=settings.claude_token_file)

    def ask(system: str, prompt: str) -> Any:
        out = cli.ask("mandate", model, system, prompt)
        s = cli.tally.stages.get("mandate") or {}
        log.info("stock mandate: 노바 한 턴 토큰 입력 %s(캐시 읽기 %s·쓰기 %s)·출력 %s · %sms", s.get("input_tokens"), s.get("cache_read"),
                 s.get("cache_write"), s.get("output_tokens"), s.get("ms"))
        cli.tally.stages.clear()
        return out

    return ask


class MandateRunner:
    def __init__(self, stock, hub, messenger=None, ask: Callable[[str, str], Any] | None = None):
        self.stock, self.hub, self.messenger, self.ask = stock, hub, messenger, ask
        self._task: asyncio.Task | None = None

    # ---- 루프 ----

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
                log.exception("stock mandate: 실행기 한 바퀴가 멈춤")
            await asyncio.sleep(TICK_SECONDS)

    async def deliver(self, done: Tick) -> None:
        for user_id, title, body, mid in done.tells:
            if self.messenger is None:
                continue
            try:
                self.messenger.send(user_id, title, body, kind="stock", link={"menu": "stock", "route": ROUTE, "params": json.dumps({"id": mid})})
            except Exception:
                log.exception("stock mandate: 알림을 보내지 못함")
        for user_id in done.users:
            try:
                await self.hub.broadcast({"type": "ui", "topics": ["stock", ROUTE]}, user_ids={user_id})
            except Exception as e:
                log.warning("stock mandate: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    # ---- 한 바퀴(스레드) ----

    def tick(self) -> Tick:
        desk, out = self.stock.mandates, Tick()
        for user_id, mid, reason in desk.sweep():
            out.users.add(user_id)
            if reason == "expired":
                m = desk.get(user_id, mid)
                out.tells.append((user_id, "노바 위임이 끝났어요", f"{m.name} · 기간이 끝났어요 · {self._result(m)}", mid))
        now = datetime.fromtimestamp(self.stock.now_ms() / 1000, UTC)
        slots: dict[tuple[int, str], str | None] = {}
        for user_id, mid in desk.watching():
            try:
                self._watch(user_id, mid, out)
            except StockError as e:
                log.info("stock mandate %s: 체결을 보지 못함 code=%s", mid, e.code)
        for user_id, mid in desk.active():
            key = (user_id, desk.currency(mid))
            if key not in slots:
                slots[key] = self.slot(user_id, now, key[1])
            if slots[key] and desk.claim(user_id, mid, slots[key]):
                out.users.add(user_id)
                self.turn(user_id, mid, now)
        return out

    def slot(self, user_id: int, now: datetime, currency: str = "KRW") -> str | None:
        """지금이 그 시장의 정규장이면 30분 칸 이름, 아니면 None(장 밖·휴장일·장 정보를 못 받음).
        국내 = KRX 정규장(09:00~15:30 KST), 미국 = 미국 정규장(market_calendar US — 한국 시각 23:30~06:00, 서머타임 22:30~05:00, LEADER-1354).
        미국 장은 밤새 30분마다 노바를 깨워 하룻밤 약 13번 돈다."""
        session = checks.session_now(self.stock, user_id, currency, now)
        return slot_of(now) if isinstance(session, list) and session[0] == "regularMarket" else None

    @staticmethod
    def _result(m: Mandate) -> str:
        return f"{m.sold}/{m.max_quantity}주 팖" if m.sides == "sell" else f"매도 {m.sold}주 · 매수 {m.bought}주"

    def _watch(self, user_id: int, mid: int, out: Tick) -> None:
        desk, orders = self.stock.mandates, self.stock.orders_desk
        for order_id, toss_id, before in desk.to_watch(mid):
            o = orders.look(user_id, toss_id)
            execution = as_dict(o.get("execution"))
            got, avg = dec(execution.get("filledQuantity")) or Decimal(0), dec(execution.get("averageFilledPrice"))
            closed = o.get("status") in TOSS_ENDED
            was = dec(before) or Decimal(0)
            desk.filled(order_id, got, avg, closed)
            if got > was:
                m = desk.get(user_id, mid)
                side = {"BUY": "매수", "SELL": "매도"}.get(str(o.get("side")), "")
                price = f" · 평균 {_money(avg, m.currency)}" if avg is not None else ""
                out.tells.append((user_id, "노바 위임 체결", f"{m.name} {side} {format((got - was).normalize(), ',f')}주 체결{price} · {self._result(m)}", mid))
                out.users.add(user_id)
            elif closed:
                out.users.add(user_id)
        if desk.finish_done(user_id, mid):
            m = desk.get(user_id, mid)
            out.tells.append((user_id, "노바 위임이 끝났어요", f"{m.name} · 한도 수량을 다 채웠어요 · {self._result(m)}", mid))
            out.users.add(user_id)

    # ---- 노바 한 턴 ----

    def turn(self, user_id: int, mid: int, now: datetime) -> str:
        """노바에게 한 번 묻고, 주문 제안이면 검사기를 거쳐 낸다. 돌려주는 것: 마지막 판단 줄(위임장에도 남긴다)."""
        desk = self.stock.mandates
        m = desk.get(user_id, mid)
        try:
            if self.ask is None:
                raise StockError("no_ai", "노바를 깨울 AI가 설정되지 않았어요")
            answer = self.ask(PROMPT, self.context(user_id, m, now))
            note = self.act(user_id, m, answer)
        except StockError as e:
            note = f"못 함: {e.message}"
        except Exception as e:  # AI 한도·시간 초과 등 — 이번 칸은 쉬고 다음 칸에 다시
            log.warning("stock mandate %s: 노바를 깨우지 못함 %s", mid, type(e).__name__)
            note = "노바를 깨우지 못해 이번엔 쉼"
        desk.note(mid, f"{t_clock(now)} {note}")
        log.info("stock mandate %s: %s", mid, note)
        return note

    def act(self, user_id: int, m: Mandate, answer: Any) -> str:
        a = as_dict(answer)
        reason = str(a.get("reason") or "").strip().replace("\n", " ")[:200]
        if a.get("action") != "order":
            return f"쉼 — {reason}" if reason else "쉼"
        side, qty, price = a.get("side"), a.get("quantity"), dec(a.get("price"))
        if isinstance(qty, str) and qty.isascii() and qty.isdigit():  # "2"처럼 글자로 온 정수
            qty = int(qty)
        cents = Decimal(1) if m.currency == "KRW" else Decimal("0.01")  # 국내 원 정수, 미국 달러 소수 둘째 자리
        if side not in ("sell", "buy") or isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 \
                or price is None or price <= 0 or price != price.quantize(cents):
            return "노바 답의 꼴이 틀려 쉼"
        return self.place(user_id, m, side, qty, str(int(price)) if m.currency == "KRW" else format(price.quantize(cents), "f"), reason)

    def cancel_open(self, user_id: int, mid: int, toss_ids: list[str]) -> list[str]:
        """철회한 위임장의 미체결 주문을 취소한다(같은 검사기 — 그 위임장의 주문만). 돌려주는 것: 취소하지 못한 까닭들."""
        orders, desk, failed = self.stock.orders_desk, self.stock.mandates, []
        for toss_id in toss_ids:
            try:
                c = orders.draft_cancel(user_id, toss_id, made_on="nova")
                desk.link(c.id, mid, "cancel", 0, "0", "위임 철회")
                with self.stock._db.open() as s:
                    done = orders.confirm(s, user_id, c.id, c.digest, {"mandate": mid}, Origin(user_id, PLATFORM, f"{PLATFORM}:{mid}", self.hub),
                                          desk.approver)
                if done.status != "accepted":
                    failed.append(done.message or done.status)
            except StockError as e:
                if e.code != "not_open":  # 그 사이 다 채워졌거나 끝남 — 취소할 것이 없다
                    failed.append(e.message)
        if failed:
            log.warning("stock mandate %s: 미체결 취소 %s건 실패", mid, len(failed))
        return failed

    def place(self, user_id: int, m: Mandate, side: str, qty: int, price: str, reason: str) -> str:
        """초안 → 위임장에 잇기 → 검사기를 거친 확인 → 토스 한 번. 검사기가 거절하면 초안을 버린다."""
        orders, desk = self.stock.orders_desk, self.stock.mandates
        o = orders.draft(user_id, side, m.symbol, qty, "LIMIT", price, made_on="nova")
        desk.link(o.id, m.id, side, qty, price, reason)
        what = f"{'매도' if side == 'sell' else '매수'} {qty}주 · {_money(Decimal(price), m.currency)}"
        try:
            with self.stock._db.open() as s:
                sent = orders.confirm(s, user_id, o.id, o.digest, {"mandate": m.id}, Origin(user_id, PLATFORM, f"{PLATFORM}:{m.id}", self.hub),
                                      desk.approver)
        except StockError as e:
            orders.discard(user_id, o.id)
            return f"{what} — 거절: {e.message}"
        return f"{what} — {_STATUS.get(sent.status, sent.status)}{' · ' + reason if reason else ''}"

    def context(self, user_id: int, m: Mandate, now: datetime) -> str:
        """노바에게 넣는 글: 위임장(서명한 글) · 사람 말 · 남은 한도 · 지금 · 시세·호가(노바 대화 도구와 같은 함수) · 이 위임장 주문."""
        from ..ui.screens import stock_nova
        left_today = max(0, m.day_count - m.today_count)
        unit = "원" if m.currency == "KRW" else "달러"
        room = {"남은 합계 수량(주)": max(0, m.max_quantity - m.used), "오늘 남은 건수": left_today,
                f"오늘 남은 금액({unit})": str(max(Decimal(0), Decimal(m.day_amount) - m.today_amount)), "통화": m.currency,
                "방향": SIDES[m.sides], "가격 하한": m.price_min, "가격 상한": m.price_max}
        parts = {"위임장(집주인이 서명한 글)": m.text, "집주인이 한 말": m.said, "남은 한도": room,
                 "지금(KST)": now.astimezone(checks.KST).isoformat(timespec="minutes"),
                 "기간 끝(KST)": datetime.fromtimestamp(m.ends_ms / 1000, checks.KST).isoformat(timespec="minutes")}
        for key, fn in (("시세", stock_nova.quote), ("호가", stock_nova.orderbook)):
            try:
                parts[key] = fn(self.stock, user_id, m.symbol)
            except StockError as e:
                parts[key] = f"못 받음: {e.message}"
        parts["이 위임장으로 낸 주문"] = [{"side": o.side, "quantity": o.quantity, "price": o.price, "status": o.status, "filled": o.filled,
                                     "closed": o.closed, "reason": o.reason} for o in m.orders]
        return json.dumps(parts, ensure_ascii=False, default=str, indent=1)


def _money(d: Decimal, currency: str) -> str:
    return f"{d:,f}원" if currency == "KRW" else f"${d:,.2f}"


_STATUS = {"accepted": "접수됨", "rejected": "토스가 거절", "unknown": "확인 필요", "not_sent": "못 보냄", "waiting": "기다림"}


def t_clock(at: datetime) -> str:
    k = at.astimezone(checks.KST)
    return f"{'오전' if k.hour < 12 else '오후'} {k.hour % 12 or 12}:{k.minute:02d}"
