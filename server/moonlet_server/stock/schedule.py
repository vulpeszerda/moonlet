"""보유 종목 일정(집주인 지시 LEADER-1354 10번, 화면 UP-403 모양 B + 알림 P) — 화면 stock/schedule·하루 전 알림·노바 schedule(month)이
같은 함수(month_events)를 쓴다.

일정 네 가지와 출처
  국내 휴장   공공데이터포털 특일정보 공휴일(출근 알림과 같은 DATAGO_KEY — morning.py) + 근로자의 날(5-1) + 연말 휴장(12-31).
              키가 없거나 부르기에 실패하면 양력 고정 공휴일만(설·추석 같은 음력 공휴일이 빠진다 — Month.notes에 한 줄).
  미국 휴장   NYSE 휴장 규칙을 코드로 센다(새해·마틴 루서 킹 데이·대통령의 날·성금요일·메모리얼 데이·준틴스·독립기념일·노동절·추수감사절·성탄절,
              주말이면 앞뒤 평일로 옮김). 인터넷을 부르지 않는다.
  실적 발표   미국 — Nasdaq 공개 API `api.nasdaq.com/api/analyst/<티커>/earnings-date`(키 없음, 다음 발표 예정일 하나 + 장 시작 전/마감 뒤).
              국내 — DART 거래소 공시 "기업설명회(IR)개최(안내공시)" 중 실적 설명회의 날(DV-14189, info.kr_schedule_got). 회사가 미리 낸 것만.
              DART 키(UP-351)가 없거나 거절되면 국내는 비고 화면 맨 아래 한 줄(KR_NO_EARNINGS)로 알린다.
  배당        미국 — Nasdaq `api.nasdaq.com/api/quote/<티커>/dividends`(배당락일·지급일, 회사가 발표한 것만).
              국내 — DART "현금ㆍ현물배당결정"·"…배당…(기준일)결정" 공시의 배당기준일·지급 예정일(정해진 것만).
- 날짜는 그 시장의 날짜다(미국 실적·배당은 뉴욕 날짜). 휴장은 평일만 일정으로 친다(주말은 원래 장이 없다).
- 바깥 자료는 종목마다 SOURCE_SECONDS 든다. 실패하면 그 종목만 빠지고 Month.failed에 이름이 남는다(화면 한 줄·노바 why).
- 요청 머리말에 사람에 관한 값은 싣지 않는다(info.py와 같다). Nasdaq은 브라우저가 아닌 요청을 받지 않아 일반 브라우저 User-Agent를 쓴다.
"""

from __future__ import annotations

import calendar
import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from .toss import as_dict, as_list

log = logging.getLogger(__name__)

NASDAQ = "https://api.nasdaq.com/api"
NASDAQ_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                  "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT_SECONDS = 8.0
SOURCE_SECONDS = 6 * 3600
FAIL_SECONDS = 600  # 실패한 종목은 이만큼 다시 부르지 않는다(화면이 매번 기다리지 않게)
WEEKDAYS = "월화수목금토일"
_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
_US_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
KR_NO_EARNINGS = "국내 실적 발표일은 아직 못 받아요"

# 국내 양력 고정 공휴일(공공데이터를 못 받을 때) — 음력(설·부처님오신날·추석)과 대체 공휴일은 빠진다
KR_FIXED = {(1, 1): "신정", (3, 1): "삼일절", (5, 5): "어린이날", (6, 6): "현충일", (8, 15): "광복절", (10, 3): "개천절", (10, 9): "한글날",
            (12, 25): "성탄절"}

# 특일정보의 이름 → 화면 이름(미국 휴장과 같은 날이면 한 줄 "국내·미국 휴장 (성탄절)"로 합친다)
KR_NAMES = {"기독탄신일": "성탄절", "1월1일": "신정"}

KIND_COLOR ={"earnings": "accent", "holiday": "danger", "dividend": "success"}  # 달력 점·범례(DS 토큰 — 같은 표를 둘 다 쓴다)
LEGEND = (("earnings", "실적"), ("holiday", "휴장"), ("dividend", "배당"))


@dataclass(frozen=True)
class Event:
    day: date
    kind: str  # earnings | holiday | dividend
    text: str  # "마이크론 실적 발표 (장 마감 뒤)" · "국내·미국 휴장 (성탄절)" · "QQQM 배당락"
    symbol: str | None = None

    def view(self) -> dict[str, Any]:
        return {"date": self.day.isoformat(), "kind": self.kind, "text": self.text, "symbol": self.symbol}


@dataclass
class Month:
    year: int
    month: int
    events: list[Event] = field(default_factory=list)
    held_kr: bool = False  # 국내 종목을 갖고 있다
    kr_dart: bool = False  # 국내 종목 일정을 DART에서 받았다(0건 포함) — 아니면 국내 안내 줄(KR_NO_EARNINGS)을 보인다
    failed: list[str] = field(default_factory=list)  # 바깥 자료를 못 받은 종목 이름
    notes: list[str] = field(default_factory=list)

    def on(self, day: date) -> list[Event]:
        return [e for e in self.events if e.day == day]


def weekday(d: date) -> str:
    return WEEKDAYS[d.weekday()]


def day_label(d: date) -> str:
    """"12월 18일 (금)" — 요일은 달력 계산(date.weekday)."""
    return f"{d.month}월 {d.day}일 ({weekday(d)})"


# ---- 휴장 ----


def _nth(year: int, month: int, wd: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(wd - first.weekday()) % 7 + 7 * (n - 1))


def _last(year: int, month: int, wd: int) -> date:
    end = date(year, month, calendar.monthrange(year, month)[1])
    return end - timedelta(days=(end.weekday() - wd) % 7)


def _easter(year: int) -> date:
    """그레고리력 부활절(익명 알고리즘)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return date(year, month, (h + l - 7 * m + 114) % 31 + 1)


def _observed(d: date) -> date:
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def us_holidays(year: int) -> dict[date, str]:
    """NYSE 휴장일(평일만). 새해가 토요일이면 앞 금요일(전해 12-31)에 쉬지 않는다(NYSE 규칙)."""
    out: dict[date, str] = {}
    ny = date(year, 1, 1)
    if ny.weekday() != 5:
        out[_observed(ny)] = "신정"
    out[_nth(year, 1, 0, 3)] = "마틴 루서 킹 데이"
    out[_nth(year, 2, 0, 3)] = "대통령의 날"
    out[_easter(year) - timedelta(days=2)] = "성금요일"
    out[_last(year, 5, 0)] = "메모리얼 데이"
    out[_observed(date(year, 6, 19))] = "준틴스"
    out[_observed(date(year, 7, 4))] = "독립기념일"
    out[_nth(year, 9, 0, 1)] = "노동절"
    out[_nth(year, 11, 3, 4)] = "추수감사절"
    out[_observed(date(year, 12, 25))] = "성탄절"
    return {d: n for d, n in out.items() if d.year == year and d.weekday() < 5}


def _datago_holidays(year: int, month: int) -> dict[date, str]:
    """공공데이터포털 특일정보의 그달 공휴일 {날짜: 이름}. 키가 없거나 실패하면 예외."""
    from .. import morning
    key = morning.datago_key()
    if not key:
        raise LookupError("no_key")
    rows = morning._xml_items(morning._get(morning.HOLIDAY_URL, key, {"solYear": year, "solMonth": f"{month:02d}", "numOfRows": "50"},
                                           morning.JOB_TIMEOUT))
    out = {}
    for r in rows:
        if r.get("isHoliday") == "Y" and re.fullmatch(r"\d{8}", r.get("locdate", "")):
            s = r["locdate"]
            name = r.get("dateName") or "공휴일"
            out[date(int(s[:4]), int(s[4:6]), int(s[6:]))] = KR_NAMES.get(name, name)
    return out


# ---- 하나로 ----


class Schedule:
    def __init__(self, stock, transport: httpx.BaseTransport | None = None, kr_holidays: Callable[[int, int], dict[date, str]] = _datago_holidays,
                 clock: Callable[[], float] = time.monotonic):
        self._stock, self._kr, self._clock = stock, kr_holidays, clock
        self._client = httpx.Client(timeout=TIMEOUT_SECONDS, headers=NASDAQ_HEADERS, transport=transport, follow_redirects=False)
        self._lock = threading.Lock()
        self._kept: dict[tuple, tuple[float, Any]] = {}

    def close(self) -> None:
        self._client.close()

    def _memo(self, key: tuple, seconds: float, fn: Callable[[], Any]) -> Any:
        now = self._clock()
        with self._lock:
            hit = self._kept.get(key)
            if hit and hit[0] > now:
                if isinstance(hit[1], Exception):
                    raise hit[1]
                return hit[1]
        try:
            value = fn()
        except Exception as e:
            with self._lock:
                self._kept[key] = (now + FAIL_SECONDS, e)
            raise
        with self._lock:
            if len(self._kept) > 2000:
                self._kept.clear()
            self._kept[key] = (now + seconds, value)
        return value

    # -- 휴장 --

    def kr_holidays(self, year: int, month: int) -> tuple[dict[date, str], bool]:
        """그달 국내 휴장(평일만) {날짜: 이름}과 공공데이터를 받았나. 못 받으면 양력 고정 공휴일만."""
        try:
            got, ok = self._memo(("kr", year, month), 86_400, lambda: self._kr(year, month)), True
        except Exception as e:
            if not isinstance(e, LookupError):
                log.info("stock schedule: 국내 공휴일을 못 받음 %s", type(e).__name__)
            got, ok = {date(year, m, d): n for (m, d), n in KR_FIXED.items() if m == month}, False
        out = dict(got)
        if month == 5:
            out.setdefault(date(year, 5, 1), "근로자의 날")
        if month == 12:
            out.setdefault(date(year, 12, 31), "연말 휴장")
        return {d: n for d, n in out.items() if d.weekday() < 5}, ok

    # -- Nasdaq --

    def _nasdaq(self, path: str) -> dict[str, Any]:
        r = self._client.get(f"{NASDAQ}{path}")
        r.raise_for_status()
        body = as_dict(r.json())
        return as_dict(body.get("data"))

    def us_earnings(self, ticker: str) -> tuple[date, str] | None:
        """다음 실적 발표 예정일과 때("장 시작 전"·"장 마감 뒤"·"")."""
        data = self._memo(("earn", ticker), SOURCE_SECONDS, lambda: self._nasdaq(f"/analyst/{ticker}/earnings-date"))
        text = str(data.get("reportText") or "")
        found = _US_DATE.search(text)
        if not found:
            return None
        m, d, y = (int(x) for x in found.groups())
        when = "장 마감 뒤" if "after market close" in text.lower() else "장 시작 전" if "before market open" in text.lower() else ""
        try:
            return date(y, m, d), when
        except ValueError:
            return None

    def us_dividends(self, ticker: str) -> list[tuple[date, str]]:
        """배당 [(날짜, "배당락"|"배당 지급")] — 발표된 것 모두(지난 것 포함). 주식 경로가 비면 ETF 경로로 한 번 더."""

        def get() -> dict[str, Any]:
            data = self._nasdaq(f"/quote/{ticker}/dividends?assetclass=stocks")
            return data if as_dict(data.get("dividends")).get("rows") else self._nasdaq(f"/quote/{ticker}/dividends?assetclass=etf")

        data = self._memo(("div", ticker), SOURCE_SECONDS, get)
        out: list[tuple[date, str]] = []
        for row in as_list(as_dict(data.get("dividends")).get("rows"))[:8]:
            for key, label in (("exOrEffDate", "배당락"), ("paymentDate", "배당 지급")):
                if found := _US_DATE.fullmatch(str(row.get(key) or "")):
                    m, d, y = (int(x) for x in found.groups())
                    try:
                        out.append((date(y, m, d), label))
                    except ValueError:
                        pass
        return out

    # -- 한 달 --

    def month_events(self, user_id: int, year: int, month: int, held: list[dict[str, Any]] | None = None) -> Month:
        """그달 일정(날짜순). held: 보유 종목 items(주어지지 않으면 토스에서 받는다 — 하루 전 알림이 이미 받은 것을 넘긴다)."""
        out = Month(year, month)
        first, last = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
        kr, kr_ok = self.kr_holidays(year, month)
        us = {d: n for d, n in us_holidays(year).items() if d.month == month}
        if not kr_ok:
            out.notes.append("국내 음력 공휴일(설·추석 등)을 못 받아 빠졌을 수 있어요")
        for d in sorted(set(kr) | set(us)):
            if d in kr and d in us:
                text = f"국내·미국 휴장 ({kr[d]})" if kr[d] == us[d] else f"국내 휴장 ({kr[d]}) · 미국 휴장 ({us[d]})"
            elif d in kr:
                text = f"국내 휴장 ({kr[d]})"
            else:
                text = f"미국 휴장 ({us[d]})"
            out.events.append(Event(d, "holiday", text))
        items = held if held is not None else self._stock.holdings(user_id)["items"]
        held_list = []  # (종목, 이름, 국내인가)
        for x in items:
            symbol, name = str(x.get("symbol") or ""), str(x.get("name") or x.get("symbol") or "")
            if x.get("currency") == "USD" and _TICKER.fullmatch(symbol):
                held_list.append((symbol, name, False))
            elif x.get("currency") == "KRW":
                out.held_kr = True
                held_list.append((symbol, name, True))
        if held_list:
            with ThreadPoolExecutor(max_workers=min(6, len(held_list))) as pool:
                got = list(pool.map(lambda sn: self._kr_one(sn[0], sn[1]) if sn[2] else (*self._one(sn[0], sn[1]), "us"), held_list))
            for (symbol, name, _), (events, ok, why) in zip(held_list, got):
                if not ok:
                    out.failed.append(name)
                if why in ("", "none"):
                    out.kr_dart = True
                out.events += [e for e in events if first <= e.day <= last]
        out.events.sort(key=lambda e: (e.day, ("holiday", "earnings", "dividend").index(e.kind), e.text))
        return out

    def _one(self, symbol: str, name: str) -> tuple[list[Event], bool]:
        events, ok = [], True
        try:
            if got := self.us_earnings(symbol):
                d, when = got
                events.append(Event(d, "earnings", f"{name} 실적 발표" + (f" ({when})" if when else ""), symbol))
        except Exception as e:
            ok = False
            log.info("stock schedule: %s 실적 발표일을 못 받음 %s", symbol, type(e).__name__)
        try:
            events += [Event(d, "dividend", f"{name} {label}", symbol) for d, label in self.us_dividends(symbol)]
        except Exception as e:
            ok = False
            log.info("stock schedule: %s 배당을 못 받음 %s", symbol, type(e).__name__)
        return events, ok

    def _kr_one(self, symbol: str, name: str) -> tuple[list[Event], bool, str]:
        """국내 종목 — DART가 미리 알린 IR(실적)·배당 일정(info.kr_schedule_got). why: DART의 빈 까닭("" = 값 있음).
        키가 없거나 거절됐거나 DART에 없는 종목(ETF 등)은 실패로 치지 않는다 — 국내 안내 줄이 대신 보인다."""
        try:
            got = self._stock.info.kr_schedule_got(symbol)
        except Exception as e:
            log.info("stock schedule: %s 국내 일정을 못 받음 %s", symbol, type(e).__name__)
            return [], False, "failed"
        events = [Event(d, kind, f"{name} {label}", symbol) for d, kind, label in got.rows]
        return events, got.why != "failed", got.why


def month_of(text: Any, today: date) -> tuple[int, int]:
    """"2026-12" → (2026, 12). 비었으면 이번 달. 꼴이 틀리거나 1년 넘게 떨어지면 ValueError."""
    s = str(text or "").strip()
    if not s:
        return today.year, today.month
    found = re.fullmatch(r"(\d{4})-(\d{1,2})", s)
    if not found:
        raise ValueError("달은 YYYY-MM 꼴이에요")
    y, m = int(found.group(1)), int(found.group(2))
    if not 1 <= m <= 12 or abs((y * 12 + m) - (today.year * 12 + today.month)) > 12:
        raise ValueError("앞뒤 1년 안의 달만 볼 수 있어요")
    return y, m


def shift(year: int, month: int, by: int) -> tuple[int, int]:
    n = year * 12 + (month - 1) + by
    return n // 12, n % 12 + 1


def now_kst(now_ms: int) -> datetime:
    from .checks import KST
    return datetime.fromtimestamp(now_ms / 1000, KST)
