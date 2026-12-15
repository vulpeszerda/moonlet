"""주식 AI 에이전트(집주인 지시 LEADER-1356, 설계 UX-431, 결정 LEADER-1359 — UP-405 A · UP-406 A · UP-407 나 · UP-408 원래대로).

1. 관심 종목(stock_watchlist): 사람마다 10개까지. 보유 종목은 따로 세고 늘 토론한다. 11번째·보유 종목은 넣지 않고 까닭을 돌려준다.
2. 찬반 토론(debate): 시장마다 그날 정규장 시작 전에 한 번 — 국장 = 국내 정규장 시작 −60분(평소 08:00), 미장 = 미국 정규장 시작 −90분
   (겨울 22:00, 서머타임 21:00). 시각은 토스 장 운영 정보(checks.regular_market — checks.session_now와 같은 market_calendar)로 그날 센다.
   종목마다 사자·팔자 두 역할을 함께 묻고(도구 없는 Claude 호출 — mandate_runner.claude_ask 꼴), 정리 역할이 두 글과 어제 리포트로
   결론 JSON을 낸다(종목당 3번). 숫자 인용 규칙은 노바와 같은 글(nova_packs.NUMBER_RULES). 묶음에 없는 링크는 코드가 지운다.
3. 아침 정리(brief): 09:00 KST. 전날 국내 정규장 또는 지난밤 미국 정규장이 있었던 날만 보낸다 — 일·월요일 아침·휴장 다음 날은
   건너뛴다(UP-407 나). 보유 종목 밤사이 등락 · 종목당 뉴스·공시 요점 3줄(AI 한 번) · 원화·달러 평가금 변화(환율은 하루 전과 견줌) ·
   국장 토론 결론. AI가 못 돈 날은 숫자만 보내고 끝에 "AI가 못 돌았어요". 서버가 9시에 꺼져 있었으면 정오 전까지만 따라잡는다.
4. 국장 결론 따로: 아침 정리에 국장 결론이 실리지 못한 날(건너뛴 날·늦은 개장·9시까지 못 끝남)은 토론이 끝나고 9시가 지나면 결론만 보낸다.
   미장 결론은 토론이 끝나면 바로 보낸다.

- 알림은 집주인 Android에만(kind stock_ai, 가족·데스크톱 없음). 주문·주문 초안·위임장은 어디에도 만들지 않는다.
- 같은 날 같은 시장은 한 번: stock_reports의 묶음 행(symbol "")을 먼저 넣은 쪽만 돈다(유일 제약).
- 재시작: 묶음 행이 '도는 중'인데 이 프로세스가 돌리지 않으면, 장 시작 전이면 남은 종목만 잇고, 지났으면 그날은 거기서 끝낸다(로그 한 줄).
  묶음 행이 없는 채로 장 시작이 지났으면 그날은 건너뛴다(로그 한 줄).
- 실제 토큰은 호출마다 로그에, 묶음·아침 정리 행 body의 tokens에 남긴다(UP-408 — 첫 주 합계를 집주인께 알린다).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from ..models import User, utcnow
from . import checks
from .calc import dec
from .errors import StockError
from .models import StockReport, StockWatch
from .toss import as_dict

log = logging.getLogger(__name__)

KST = checks.KST
TICK_SECONDS = 120.0
AI_TIMEOUT = 300.0
KIND = "stock_ai"  # 알림 kind
MENU, REPORT, REPORT_ONE, WATCH = "stock", "stock/report", "stock/report/one", "stock/watch"
WATCH_MAX = 10
KEEP_DAYS = 30
LEAD = {"KR": timedelta(minutes=60), "US": timedelta(minutes=90)}  # 장 시작 몇 분 전에 토론을 시작하나
BRIEF_AT, BRIEF_UNTIL = time(9, 0), time(12, 0)  # 아침 정리 시각 · 꺼졌다 켜지면 따라잡는 끝
MARKET_NAME = {"KR": "국장", "US": "미장"}
VERDICTS = {"buy": "사자 우세", "sell": "팔자 우세", "hold": "지켜보기"}
VERDICT_COLOR = {"buy": "danger", "sell": "info", "hold": "text_muted"}  # 오름 빨강·내림 파랑(UP-314)

MSG_FULL = "관심 종목이 가득 찼어요(10/10). 하나를 빼 주세요"
MSG_HELD = "보유 종목은 늘 토론해요"
MSG_HAVE = "이미 관심 종목이에요"
MSG_NO_AI = "AI가 못 돌았어요"

Ask = Callable[[str, str], tuple[Any, dict[str, int]]]  # (system, prompt) → (답 JSON, 토큰 {input, output})


# ---- 관심 종목 -------------------------------------------------------------------


def market_of(symbol: str, currency: str | None = None) -> str:
    """KR(국내 6자리 코드) | US(미국 티커). 통화를 알면 통화로."""
    if currency:
        return "KR" if currency == "KRW" else "US"
    return "KR" if re.fullmatch(r"[0-9A-Z]{6}", symbol) and any(c.isdigit() for c in symbol) else "US"


def watchlist(db, user_id: int) -> list[StockWatch]:
    with db.open() as s:
        return list(s.scalars(select(StockWatch).where(StockWatch.user_id == user_id).order_by(StockWatch.added_at, StockWatch.symbol)))


def held(stock, user_id: int) -> list[tuple[str, str, str]]:
    """보유 종목 [(코드, 이름, 시장)]. 못 받으면 StockError."""
    out = []
    for x in stock.holdings(user_id)["items"]:
        x = as_dict(x)
        if sym := str(x.get("symbol") or ""):
            out.append((sym, str(x.get("name") or sym), market_of(sym, str(x.get("currency") or "") or None)))
    return out


@dataclass
class Added:
    ok: bool
    message: str
    count: int


def watch_add(stock, user_id: int, symbol: str, by: str) -> Added:
    """넣기. 가득 참·보유 종목·이미 있음은 넣지 않고 까닭(ok False). 없는 종목은 StockError."""
    symbol = symbol.strip().upper()[:32]
    db = stock._db
    have = watchlist(db, user_id)
    if any(w.symbol == symbol for w in have):
        return Added(False, MSG_HAVE, len(have))
    try:
        if any(sym == symbol for sym, _, _ in held(stock, user_id)):
            return Added(False, MSG_HELD, len(have))
    except StockError:
        pass  # 보유를 못 받아도 넣는다 — 토론 때 보유와 겹치면 한 번만 돈다
    if len(have) >= WATCH_MAX:
        return Added(False, MSG_FULL, len(have))
    info = next((x for x in stock.stocks(user_id, [symbol]) if as_dict(x).get("symbol") == symbol), None)
    if info is None:
        raise StockError("no_stock", "없는 종목이에요. 이름으로 찾아 주세요")
    with db.open() as s:
        s.add(StockWatch(user_id=user_id, symbol=symbol, market=market_of(symbol, str(info.get("currency") or "") or None),
                         name=str(info.get("name") or symbol)[:200], added_at=utcnow(), added_by=by))
        try:
            s.commit()
        except IntegrityError:
            return Added(False, MSG_HAVE, len(have))
    return Added(True, f"{info.get('name') or symbol}을(를) 관심 종목에 넣었어요({len(have) + 1}/{WATCH_MAX})", len(have) + 1)


def watch_remove(db, user_id: int, symbol: str) -> bool:
    with db.open() as s:
        n = s.execute(delete(StockWatch).where(StockWatch.user_id == user_id, StockWatch.symbol == symbol.strip().upper())).rowcount
        s.commit()
    return bool(n)


def targets(stock, user_id: int, market: str) -> list[tuple[str, str]]:
    """그 시장의 토론 대상 [(코드, 이름)] — 보유 먼저, 그다음 관심(겹치면 한 번). 보유를 못 받으면 관심만."""
    out: dict[str, str] = {}
    try:
        for sym, name, m in held(stock, user_id):
            if m == market:
                out.setdefault(sym, name)
    except StockError as e:
        log.warning("stock ai: 사용자 %s 보유를 못 받아 관심 종목만 토론 code=%s", user_id, e.code)
    for w in watchlist(stock._db, user_id):
        if w.market == market:
            out.setdefault(w.symbol, w.name)
    return list(out.items())


# ---- 리포트 행 -------------------------------------------------------------------


def _load(row: StockReport | None) -> dict[str, Any] | None:
    return None if row is None else json.loads(row.body)


def report(db, user_id: int, kind: str, market: str, symbol: str, day: str) -> dict[str, Any] | None:
    with db.open() as s:
        return _load(s.scalar(select(StockReport).where(StockReport.user_id == user_id, StockReport.kind == kind, StockReport.market == market,
                                                        StockReport.symbol == symbol, StockReport.day == day)))


def reports(db, user_id: int, day: str | None = None, symbol: str | None = None) -> list[StockReport]:
    q = select(StockReport).where(StockReport.user_id == user_id)
    if day:
        q = q.where(StockReport.day == day)
    if symbol is not None:
        q = q.where(StockReport.symbol == symbol)
    with db.open() as s:
        return list(s.scalars(q.order_by(StockReport.day.desc(), StockReport.id)))


def days_with(db, user_id: int) -> list[str]:
    """리포트가 있는 날(새것부터)."""
    with db.open() as s:
        return list(s.scalars(select(StockReport.day).where(StockReport.user_id == user_id).distinct().order_by(StockReport.day.desc())))


def put(db, user_id: int, kind: str, market: str, symbol: str, day: str, body: dict[str, Any]) -> bool:
    """새 행. 이미 있으면 False(다른 쪽이 먼저 넣었다)."""
    with db.open() as s:
        s.add(StockReport(user_id=user_id, kind=kind, market=market, symbol=symbol, day=day, body=json.dumps(body, ensure_ascii=False),
                          created_at=utcnow()))
        try:
            s.commit()
        except IntegrityError:
            return False
    return True


def update(db, user_id: int, kind: str, market: str, symbol: str, day: str, **changes: Any) -> dict[str, Any] | None:
    with db.open() as s:
        row = s.scalar(select(StockReport).where(StockReport.user_id == user_id, StockReport.kind == kind, StockReport.market == market,
                                                 StockReport.symbol == symbol, StockReport.day == day))
        if row is None:
            return None
        body = json.loads(row.body) | changes
        row.body = json.dumps(body, ensure_ascii=False)
        s.commit()
        return body


def prune(db, today: date) -> int:
    with db.open() as s:
        n = s.execute(delete(StockReport).where(StockReport.day < (today - timedelta(days=KEEP_DAYS)).isoformat())).rowcount
        s.commit()
    return n


def verdict_line(name: str, body: dict[str, Any]) -> str:
    """'삼성전자 사자 우세 — 한 줄' · 못 한 종목은 '오늘 토론 못 함(이유)'."""
    if body.get("error"):
        return f"{name} 오늘 토론 못 함({body['error']})"
    return f"{name} {VERDICTS.get(body.get('verdict'), '지켜보기')} — {body.get('line') or ''}".rstrip(" —")


# ---- AI 호출 ----------------------------------------------------------------------


def claude_ask(settings, model: str) -> Ask:
    """집주인 Claude 구독으로 도구 없는 한 번(mandate_runner.claude_ask 꼴). 사자·팔자를 함께 묻도록 호출마다 집계를 따로 둔다."""
    from ..news.ai import ClaudeCli, Tally

    def ask(system: str, prompt: str) -> tuple[Any, dict[str, int]]:
        tally = Tally()
        cli = ClaudeCli(settings.claude_bin, settings.claude_config_dir, timeout=AI_TIMEOUT, tally=tally, token_file=settings.claude_token_file)
        try:
            return cli.ask("stock_ai", model, system, prompt), _tokens(tally)
        finally:
            s = tally.stages.get("stock_ai") or {}
            log.info("stock ai: AI 한 번 토큰 입력 %s(캐시 읽기 %s·쓰기 %s)·출력 %s · %sms", s.get("input_tokens"), s.get("cache_read"),
                     s.get("cache_write"), s.get("output_tokens"), s.get("ms"))

    return ask


def _tokens(tally) -> dict[str, int]:
    return {"calls": tally.calls, "input": tally.input_tokens, "output": tally.output_tokens}


def _add(total: dict[str, int], more: dict[str, int] | None) -> dict[str, int]:
    for k, v in (more or {}).items():
        total[k] = total.get(k, 0) + int(v or 0)
    return total


def _why(e: Exception) -> str:
    """AI·토스 실패를 화면 한 줄로."""
    if isinstance(e, StockError):
        return e.message
    why = getattr(e, "why", None)
    return {"limit": "AI 사용량 한도", "auth": "AI 로그인이 끊김", "timeout": "AI가 제때 답하지 않음"}.get(why or "", "AI가 답하지 못함")


def _prompts() -> tuple[str, str, str, str]:
    from ..nova_packs import NUMBER_RULES
    role = """너는 노바다. Moonlet 앱 주식 메뉴의 AI 도우미이고, 오늘 장 시작 전 '찬반 토론'에서 {side} 쪽을 맡았다.
아래 '자료 묶음'(서버가 토스 시세·주가, 구글 뉴스, DART·SEC 공시·실적에서 모은 것)만 보고 이 종목을 {what} 근거를 가장 강하게 세운다.
반대쪽 근거는 쓰지 않는다(다른 역할이 쓴다). 웹은 볼 수 없다.
JSON 하나만 답한다(다른 말 없이):
{{"points": [{{"text": "근거 한두 문장(한국어)", "source_url": "묶음에 있는 링크 또는 null", "date": "그 자료의 날짜 YYYY-MM-DD 또는 null"}}]}}
근거는 2~4개, 센 것부터. 지킬 것:
- 묶음에 있는 숫자·링크만 쓴다. 묶음에 없는 숫자·링크·전망·목표주가를 지어내지 마라. 묶음이 비었거나 why가 있으면 그만큼 근거가 약하다고 쓴다.
- 시세·주가 흐름·실적처럼 링크가 없는 자료는 source_url을 null로 두고 text에 어디서 왔는지(예 '토스 시세', 'DART 분기 실적', 'SEC 분기 실적') 쓴다.
""" + NUMBER_RULES
    buy = role.format(side="사자(사는)", what="지금 사거나 더 담아야 할")
    sell = role.format(side="팔자(파는)", what="지금 팔거나 줄여야 할")
    judge = """너는 노바다. Moonlet 앱 주식 메뉴의 AI 도우미이고, 오늘 장 시작 전 '찬반 토론'의 정리 역할이다.
아래 사자 쪽 글·팔자 쪽 글·어제 리포트(있으면)를 보고 오늘 결론을 낸다. JSON 하나만 답한다(다른 말 없이):
{"verdict": "buy 또는 sell 또는 hold", "line": "결론 한 줄(한국어, 40자 안팎)", "changed": ["어제와 달라진 점"],
 "buy": [{"text": "…", "source_url": "링크 또는 null", "date": "YYYY-MM-DD 또는 null"}], "sell": [같은 꼴]}
- verdict: buy = 사자 우세, sell = 팔자 우세, hold = 지켜보기(어느 쪽도 뚜렷하지 않음).
- buy·sell은 두 글에 있는 근거만 고른다(쪽마다 1~3개, 센 것부터). 글에 없는 숫자·링크를 새로 쓰지 마라 — 링크·날짜는 글에 있던 그대로.
- changed는 1~3줄. 어제 리포트가 없으면 ["첫 토론이에요"]. 있으면 결론·근거가 어제와 어떻게 달라졌는지.
- 투자 판단은 집주인 몫이다. 몇 주를 사라·팔라 같은 주문 권유는 쓰지 않는다.
""" + NUMBER_RULES
    brief = """너는 노바다. Moonlet 앱 주식 메뉴의 AI 도우미이고, 집주인에게 보낼 '보유 종목 아침 정리'의 요점을 쓴다.
아래 종목마다 뉴스·공시(서버가 모은 것)를 보고 밤사이·최근 요점을 3줄로 쓴다. JSON 하나만 답한다(다른 말 없이):
{"items": [{"symbol": "코드", "points": ["요점 한 줄", "요점 한 줄", "요점 한 줄"]}]}
- 한 줄은 한국어 40자 안팎. 자료에 있는 것만 쓴다 — 없는 숫자·전망을 지어내지 마라. 자료가 없으면 ["새 소식이 없어요"].
- 투자 판단은 집주인 몫이다. 사라·팔라는 쓰지 않는다.
""" + NUMBER_RULES
    return buy, sell, judge, brief


def _points(x: Any, urls: set[str]) -> list[dict[str, Any]]:
    """근거 목록을 꼴에 맞춘다. 묶음에 없는 링크는 지운다(지어낸 링크를 화면에 걸지 않는다)."""
    out = []
    for p in x if isinstance(x, list) else []:
        p = as_dict(p)
        text = " ".join(str(p.get("text") or "").split())[:400]
        if not text:
            continue
        url = str(p.get("source_url") or "")
        day = str(p.get("date") or "")[:10]
        out.append({"text": text, "source_url": url if url in urls else None, "date": day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else None})
    return out[:4]


def _urls(x: Any) -> set[str]:
    """묶음 안의 모든 링크(url 칸)."""
    found: set[str] = set()
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "url" and isinstance(v, str) and v.startswith("http"):
                found.add(v)
            else:
                found |= _urls(v)
    elif isinstance(x, list):
        for v in x:
            found |= _urls(v)
    return found


# ---- 예약 --------------------------------------------------------------------------


@dataclass
class Tell:
    user_id: int
    title: str
    body: str
    day: str


@dataclass
class Tick:
    tells: list[Tell] = field(default_factory=list)
    starts: list[tuple[int, str, str, str]] = field(default_factory=list)  # (사람, 시장, 날, 장 시작 iso) — 지금 시작할 토론
    users: set[int] = field(default_factory=set)


class StockAi:
    def __init__(self, stock, hub=None, messenger=None, ask: Ask | None = None):
        self.stock, self.hub, self.messenger, self.ask = stock, hub, messenger, ask
        self._task: asyncio.Task | None = None
        self._jobs: set[tuple[int, str, str]] = set()  # 이 프로세스가 지금 돌리는 토론
        self._tasks: set[asyncio.Task] = set()
        self._skipped: set[tuple[int, str, str]] = set()  # 건너뜀을 이미 로그에 남긴 것
        self._pruned: date | None = None

    @property
    def db(self):
        return self.stock._db

    # ---- 루프 ----

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        tasks = [t for t in (self._task, *self._tasks) if t]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                await self.step()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("stock ai: 예약 한 바퀴가 멈춤")
            await asyncio.sleep(TICK_SECONDS)

    async def step(self, now: datetime | None = None) -> None:
        done = await asyncio.to_thread(self.tick, now)
        for start in done.starts:
            task = asyncio.create_task(self._run(*start))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        await self.deliver(done)

    async def _run(self, user_id: int, market: str, day: str, opens: str) -> None:
        try:
            tell = await asyncio.to_thread(self.debate, user_id, market, day, datetime.fromisoformat(opens))
            await self.deliver(Tick(tells=[tell] if tell else [], users={user_id}))
        except Exception:
            log.exception("stock ai: %s 토론이 멈춤(사용자 %s, %s)", MARKET_NAME[market], user_id, day)
        finally:
            self._jobs.discard((user_id, market, day))

    async def deliver(self, done: Tick) -> None:
        for t in done.tells:
            if self.messenger is None:
                continue
            try:
                message = self.messenger.send(t.user_id, t.title, t.body, kind=KIND, platforms={"android"},
                                              link={"menu": MENU, "route": REPORT, "params": json.dumps({"day": t.day})})
                log.info("stock ai: 알림 message=%s '%s'", getattr(message, "id", None), t.title)
            except Exception:
                log.exception("stock ai: 알림을 보내지 못함")
        for uid in done.users | {t.user_id for t in done.tells}:
            if self.hub is None:
                continue
            try:
                await self.hub.broadcast({"type": "ui", "topics": [REPORT, REPORT_ONE, "stock/item"]}, user_ids={uid})
            except Exception as e:
                log.warning("stock ai: 갱신 알림을 보내지 못함 %s", type(e).__name__)

    def owners(self) -> list[int]:
        """집주인 중 증권 키를 등록한 사람(알림은 집주인 Android에만)."""
        with self.db.open() as s:
            ids = list(s.scalars(select(User.id).where(User.is_owner.is_(True)).order_by(User.id)))
        return [u for u in ids if self.stock.registered_at(u) is not None]

    # ---- 한 바퀴(스레드, 판단은 코드로만) ----

    def tick(self, now: datetime | None = None) -> Tick:
        now = (now or datetime.fromtimestamp(self.stock.now_ms() / 1000, UTC)).astimezone(KST)
        today, out = now.date(), Tick()
        if self._pruned != today:
            self._pruned = today
            if n := prune(self.db, today):
                log.info("stock ai: 30일 지난 리포트 %d행 지움", n)
        for uid in self.owners():
            opens: dict[str, datetime] = {}
            for market in ("KR", "US"):
                rm = checks.regular_market(self.stock, uid, market, today)
                if not isinstance(rm, tuple):
                    continue
                opens[market] = rm[0]
                if now >= rm[0] - LEAD[market] and (start := self._due(uid, market, today, rm[0], now)):
                    out.starts.append(start)
                    out.users.add(uid)
            if BRIEF_AT <= now.time() < BRIEF_UNTIL and (tell := self.brief(uid, today, now)):
                out.tells.append(tell)
            if now.time() >= BRIEF_AT and (tell := self._kr_alone(uid, today, opens.get("KR"))):
                out.tells.append(tell)
        return out

    def _due(self, uid: int, market: str, day: date, opens: datetime, now: datetime) -> tuple[int, str, str, str] | None:
        """지금 시작(또는 이어서)할 토론이면 그 표. 이미 돌았거나 도는 중·장 시작이 지났으면 None."""
        key = (uid, market, day.isoformat())
        if key in self._jobs:
            return None
        head = report(self.db, uid, "debate", market, "", key[2])
        if head is None:
            if now >= opens:
                if key not in self._skipped:
                    self._skipped.add(key)
                    log.info("stock ai: %s 장 시작(%s)이 지나 %s 토론을 건너뜀(사용자 %s)", MARKET_NAME[market], opens.isoformat(), key[2], uid)
                return None
            symbols = targets(self.stock, uid, market)
            if not symbols:
                if key not in self._skipped:
                    self._skipped.add(key)
                    log.info("stock ai: %s 토론할 종목이 없음(사용자 %s, %s)", MARKET_NAME[market], uid, key[2])
                return None
            if not put(self.db, uid, "debate", market, "", key[2], {"state": "running", "symbols": symbols, "open": opens.isoformat(),
                                                                     "started": now.isoformat(timespec="seconds"), "pushed": False}):
                return None
        elif head.get("state") != "running":
            return None
        elif now >= opens:  # 꺼졌다 켜졌는데 장 시작이 지났다 — 그날은 여기서 끝(남은 종목은 '오늘 토론 못 함')
            update(self.db, uid, "debate", market, "", key[2], state="done", stopped=True, pushed=True)
            log.info("stock ai: %s 토론이 끊긴 채 장이 시작돼 %s은 여기서 끝냄(사용자 %s)", MARKET_NAME[market], key[2], uid)
            return None
        else:
            log.info("stock ai: 끊긴 %s 토론을 이어 감(사용자 %s, %s)", MARKET_NAME[market], uid, key[2])
        self._jobs.add(key)
        return uid, market, key[2], opens.isoformat()

    # ---- 토론(스레드) ----

    def debate(self, uid: int, market: str, day: str, opens: datetime) -> Tell | None:
        head = report(self.db, uid, "debate", market, "", day) or {}
        tokens: dict[str, int] = dict(head.get("tokens") or {})
        for symbol, name in head.get("symbols") or []:
            if report(self.db, uid, "debate", market, symbol, day) is not None:
                continue
            body = self.one(uid, symbol, name, day)
            _add(tokens, body.get("tokens"))
            put(self.db, uid, "debate", market, symbol, day, body)
        now = datetime.fromtimestamp(self.stock.now_ms() / 1000, UTC).astimezone(KST)
        head = update(self.db, uid, "debate", market, "", day, state="done", done=now.isoformat(timespec="seconds"), tokens=tokens,
                      late=now >= opens) or {}
        log.info("stock ai: %s 토론 끝(사용자 %s, %s) %d종목 · AI %s번 · 토큰 입력 %s·출력 %s", MARKET_NAME[market], uid, day,
                 len(head.get("symbols") or []), tokens.get("calls", 0), tokens.get("input", 0), tokens.get("output", 0))
        if market == "US":  # 미장 결론은 끝나면 바로(KR은 9시 아침 정리에 싣거나 따로 — tick)
            update(self.db, uid, "debate", market, "", day, pushed=True)
            return self.debate_tell(uid, market, day, opens)
        return None

    def debate_tell(self, uid: int, market: str, day: str, opens: datetime | None) -> Tell:
        lines = self.verdict_lines(uid, market, day)
        clock = f" · {opens.astimezone(KST):%H:%M} 장 시작" if opens else ""
        return Tell(uid, f"{MARKET_NAME[market]} 찬반 토론 · {len(lines)}종목{clock}", "\n".join(lines), day)

    def verdict_lines(self, uid: int, market: str, day: str) -> list[str]:
        head = report(self.db, uid, "debate", market, "", day) or {}
        out = []
        for symbol, name in head.get("symbols") or []:
            body = report(self.db, uid, "debate", market, symbol, day)
            out.append(verdict_line(name, body) if body else f"{name} 오늘 토론 못 함(서버가 꺼져 있었어요)")
        return out

    def bundle(self, uid: int, symbol: str) -> dict[str, Any]:
        """토론 자료 묶음 — 노바 도구와 같은 함수(stock_nova: quote · news · filings · earnings · price_history)."""
        from ..ui.screens import stock_nova as nv
        out: dict[str, Any] = {}
        for key, fn in (("quote", lambda: nv.quote(self.stock, uid, symbol)), ("news", lambda: nv.news(self.stock, uid, symbol, 10)),
                        ("filings", lambda: nv.filings(self.stock, uid, symbol, 10)), ("earnings", lambda: nv.earnings(self.stock, uid, symbol)),
                        ("price_history", lambda: nv.price_history(self.stock, uid, symbol, 365))):
            try:
                out[key] = fn()
            except StockError as e:
                out[key] = {"error": e.message}
            except Exception as e:  # 뉴스·공시 사이트 오류 — 그 칸만 비운다
                log.warning("stock ai: %s %s 못 받음 %s", symbol, key, type(e).__name__)
                out[key] = {"error": "못 받음"}
        return out

    def yesterday(self, uid: int, symbol: str, day: str) -> dict[str, Any] | None:
        with self.db.open() as s:
            row = s.scalar(select(StockReport).where(StockReport.user_id == uid, StockReport.kind == "debate", StockReport.symbol == symbol,
                                                     StockReport.day < day).order_by(StockReport.day.desc()).limit(1))
        body = _load(row)
        return None if body is None or body.get("error") else {"day": row.day, **{k: body.get(k) for k in ("verdict", "line", "buy", "sell")}}

    def one(self, uid: int, symbol: str, name: str, day: str) -> dict[str, Any]:
        """종목 하나: 사자·팔자 함께 → 정리. 돌려주는 것: 리포트 body(실패면 error)."""
        tokens: dict[str, int] = {}
        if self.ask is None:
            return {"name": name, "error": "AI가 설정되지 않았어요"}
        try:
            data = self.bundle(uid, symbol)
            urls = _urls(data)
            buy_p, sell_p, judge_p, _ = _prompts()
            prompt = json.dumps({"종목": {"symbol": symbol, "name": name}, "오늘(KST)": day, "자료 묶음": data}, ensure_ascii=False, default=str)
            with ThreadPoolExecutor(2) as ex:
                fb, fs = ex.submit(self.ask, buy_p, prompt), ex.submit(self.ask, sell_p, prompt)
                (buy, tb), (sell, ts) = fb.result(), fs.result()
            _add(tokens, tb), _add(tokens, ts)
            buy_pts, sell_pts = _points(as_dict(buy).get("points"), urls), _points(as_dict(sell).get("points"), urls)
            ask = {"종목": {"symbol": symbol, "name": name}, "오늘(KST)": day, "사자 쪽 글": buy_pts, "팔자 쪽 글": sell_pts,
                   "어제 리포트": self.yesterday(uid, symbol, day) or "없음(첫 토론)"}
            judged, tj = self.ask(judge_p, json.dumps(ask, ensure_ascii=False, default=str))
            _add(tokens, tj)
        except Exception as e:
            log.warning("stock ai: %s 토론 못 함 %s", symbol, type(e).__name__)
            return {"name": name, "error": _why(e), "tokens": tokens}
        j = as_dict(judged)
        verdict = j.get("verdict") if j.get("verdict") in VERDICTS else "hold"
        changed = [" ".join(str(x).split())[:200] for x in (j.get("changed") if isinstance(j.get("changed"), list) else []) if str(x).strip()][:3]
        return {"name": name, "verdict": verdict, "line": " ".join(str(j.get("line") or "").split())[:120], "changed": changed or ["첫 토론이에요"],
                "buy": _points(j.get("buy"), urls) or buy_pts[:3], "sell": _points(j.get("sell"), urls) or sell_pts[:3], "tokens": tokens}

    # ---- 아침 정리 ----

    def had_session(self, uid: int, today: date) -> bool:
        """어제 9시 뒤로 국내 또는 미국 정규장이 하나라도 끝났나(어제 국내 장 · 지난밤 미국 장). 장 정보를 둘 다 못 받으면 요일로(일·월 아침이 아니면 보냄)."""
        got = [checks.regular_market(self.stock, uid, m, today - timedelta(days=1)) for m in ("KR", "US")]
        if all(g is None for g in got):
            return today.weekday() not in (6, 0)
        return any(isinstance(g, tuple) for g in got)

    def brief(self, uid: int, today: date, now: datetime) -> Tell | None:
        """9시 아침 정리 한 번. 건너뛰는 날도 행(state skipped)을 남겨 리포트 화면이 '보내지 않은 날'을 보인다."""
        day = today.isoformat()
        if report(self.db, uid, "brief", "", "", day) is not None:
            return None
        if not self.had_session(uid, today):
            if put(self.db, uid, "brief", "", "", day, {"state": "skipped"}):
                log.info("stock ai: 새 장이 없어 %s 아침 정리를 건너뜀(사용자 %s)", day, uid)
            return None
        if not put(self.db, uid, "brief", "", "", day, {"state": "making"}):
            return None
        try:
            body = self.make_brief(uid, day, now)
        except Exception as e:  # 그래도 행은 끝낸다 — '만드는 중'에 멈추지 않게
            log.exception("stock ai: %s 아침 정리를 만들지 못함(사용자 %s)", day, uid)
            body = {"items": [], "ai": False, "title": "보유 종목 아침 정리", "value_line": f"정리를 만들지 못했어요({type(e).__name__})"}
        kr_head = report(self.db, uid, "debate", "KR", "", day)
        kr = bool(kr_head and kr_head.get("state") == "done" and not kr_head.get("pushed"))
        if kr:
            body["kr"] = self.verdict_lines(uid, "KR", day)
            update(self.db, uid, "debate", "KR", "", day, pushed=True)
        body["state"] = "sent"
        update(self.db, uid, "brief", "", "", day, **body)
        log.info("stock ai: %s 아침 정리 보냄(사용자 %s) 종목 %d · AI %s · 국장 결론 %s · 토큰 %s", day, uid, len(body.get("items") or []),
                 "됨" if body.get("ai") else "못 함", "실음" if kr else "안 실음", body.get("tokens"))
        lines = [it["line"] for it in body.get("items") or []]
        lines += [x for x in (body.get("value_line"),) if x]
        lines += [f"국장 토론: {x}" for x in body.get("kr") or []]
        if not body.get("ai"):
            lines.append(MSG_NO_AI)
        return Tell(uid, body["title"], "\n".join(lines), day)

    def make_brief(self, uid: int, day: str, now: datetime) -> dict[str, Any]:
        from ..ui.screens import stock_nova as nv
        from ..ui.screens import stock_text as t
        out: dict[str, Any] = {"items": [], "ai": False, "title": "보유 종목 아침 정리"}
        try:
            h = self.stock.holdings(uid)
        except StockError as e:
            out |= {"error": e.message, "value_line": f"보유를 못 받았어요({e.message})"}
            return out
        items = [as_dict(x) for x in h["items"] if as_dict(x).get("symbol")]
        rows = []
        for x in items:
            cur, daily = str(x.get("currency") or ""), as_dict(x.get("dailyProfitLoss"))
            rate = dec(daily.get("rate"))
            move = f"{'▲ ' if rate and rate > 0 else '▼ ' if rate and rate < 0 else ''}{t.percent(daily.get('rate'))}" if rate is not None else "등락 모름"
            rows.append({"symbol": x["symbol"], "name": str(x.get("name") or x["symbol"]), "move": move, "rate": str(rate) if rate is not None else None,
                         "amount": t.signed(daily.get("amount"), cur), "points": []})
        # 평가금 변화(원화·달러) — 원화 환산 합은 지금 환율 vs 하루 전 환율
        value = as_dict(as_dict(h.get("marketValue")).get("amount"))
        dpl = as_dict(as_dict(h.get("dailyProfitLoss")).get("amount"))
        krw, usd, dkrw, dusd = (dec(value.get("krw")) or Decimal(0), dec(value.get("usd")) or Decimal(0),
                                dec(dpl.get("krw")) or Decimal(0), dec(dpl.get("usd")) or Decimal(0))
        rate_now = rate_ago = None
        if usd:
            try:
                rate_now = dec(as_dict(self.stock.exchange_rate(uid)).get("rate"))
                rate_ago = dec(as_dict(self.stock.exchange_rate(uid, now - timedelta(days=1))).get("rate"))
            except StockError:
                pass
        parts = []
        if krw or not usd:
            parts.append(f"원화 {t.money(krw, 'KRW')}({t.signed(dkrw, 'KRW')})")
        if usd:
            parts.append(f"달러 {t.money(usd, 'USD')}({t.signed(dusd, 'USD')})")
        total_now = before = None
        if not usd:
            total_now, before = krw, krw - dkrw
        elif rate_now and rate_ago:
            total_now, before = krw + usd * rate_now, (krw - dkrw) + (usd - dusd) * rate_ago
            parts.append(f"환율 {t.plain(rate_ago)} → {t.plain(rate_now)}")
        pct = (total_now - before) / before if total_now is not None and before else None
        if pct is not None:
            out["title"] = f"보유 종목 아침 정리 · 평가금 {'▲ ' if pct > 0 else '▼ ' if pct < 0 else ''}{t.percent(pct)}"
            out["total_rate"] = str(pct)
        out["value_line"] = "평가금 " + " · ".join(parts)
        # 종목당 요점 3줄 — AI 한 번(DV-13950 뉴스·공시 함수 결과를 넣는다)
        if rows and self.ask is not None:
            got = {}
            for r in rows:
                one: dict[str, Any] = {"name": r["name"]}
                for key, fn in (("news", nv.news), ("filings", nv.filings)):
                    try:
                        one[key] = fn(self.stock, uid, r["symbol"], 5)
                    except Exception as e:
                        one[key] = {"error": e.message if isinstance(e, StockError) else "못 받음"}
                got[r["symbol"]] = one
            try:
                _, _, _, system = _prompts()
                answer, tokens = self.ask(system, json.dumps({"오늘(KST)": day, "종목": got}, ensure_ascii=False, default=str))
                out["tokens"] = tokens
                by = {as_dict(i).get("symbol"): as_dict(i).get("points") for i in as_dict(answer).get("items") or []}
                for r in rows:
                    pts = by.get(r["symbol"])
                    r["points"] = [" ".join(str(p).split())[:120] for p in pts if str(p).strip()][:3] if isinstance(pts, list) else []
                out["ai"] = True
            except Exception as e:
                log.warning("stock ai: 아침 정리 AI 못 함 %s", type(e).__name__)
                out["ai_error"] = _why(e)
        for r in rows:
            r["line"] = f"{r['name']} {r['move']}" + (f" · {r['points'][0]}" if r["points"] else "")
        out["items"] = rows
        return out

    def _kr_alone(self, uid: int, today: date, kr_open: datetime | None) -> Tell | None:
        """국장 결론 따로 — 끝났고 아직 안 보냈으면(아침 정리에 못 실음·건너뛴 날·늦은 개장)."""
        day = today.isoformat()
        head = report(self.db, uid, "debate", "KR", "", day)
        if not head or head.get("state") != "done" or head.get("pushed"):
            return None
        update(self.db, uid, "debate", "KR", "", day, pushed=True)
        log.info("stock ai: %s 국장 결론을 따로 보냄(사용자 %s)", day, uid)
        return self.debate_tell(uid, "KR", day, kr_open or (datetime.fromisoformat(head["open"]) if head.get("open") else None))
