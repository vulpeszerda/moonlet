"""종목 보충 자료 — 토스 밖 공개 자료원(집주인 결정 UP-347 "모두", 화면 UX-335 5절). 화면과 노바가 같은 함수를 쓴다.

  뉴스   구글 뉴스 검색 RSS(브리핑의 피드 읽기 news/fetch.py를 쓴다) — 종목 이름으로 최근 기사(해외 종목은 영문 이름·티커도). 비밀 값 없음. 30분 든다.
  DART   금융감독원 전자공시 오픈API — 국내 종목 최근 공시·분기 실적. 키 DART_API_KEY(비밀 저장소, UP-351)가 없으면 빈 값.
  SEC    미국 증권거래위원회 EDGAR — 미국 종목 분기 실적(XBRL)·공시 목록(submissions, 노바만)·영문 회사 이름(종목 찾기·뉴스). 비밀 값 없음.

- 사람에 관한 값은 보내지 않는다: 머리말 User-Agent는 연락처 없는 앱 이름뿐이다(SEC는 연락처 없이도 답함, 2026-11-26 실측).
- 실패하면 빈 값(None·[])을 돌린다 — 화면은 그 줄만 숨긴다. 노바용 *_got은 빈 까닭(Got.why)도 준다(LEADER-1354).
  키·주소의 글자는 로그에 남기지 않는다(httpx 예외 글을 쓰지 않는다).
- 키는 10분마다 다시 읽는다 — 집주인이 키를 넣으면 서버를 다시 켜지 않아도 보인다.
"""

from __future__ import annotations

import html
import io
import json
import logging
import re
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree

import httpx

from .. import secret_store
from ..news.fetch import google_news_title, parse_feed

log = logging.getLogger(__name__)

USER_AGENT = "MoonletStock/1.0 (family stock reader)"
TIMEOUT_SECONDS = 10.0
NEWS_SECONDS = 1800
FILING_SECONDS = 86_400
KEY_SECONDS = 600
DART = "https://opendart.fss.or.kr/api"
DART_VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_CONCEPT = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/us-gaap/{tag}.json"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"  # 회사 공시 목록(최근 1000건) — 노바 filings(LEADER-1284)
# 노바에 보이는 공시 종류: 연간·분기·수시 보고(미국 회사) + 외국 회사의 연간·수시 보고
SEC_FORMS = frozenset({"10-K", "10-Q", "8-K", "20-F", "6-K", "40-F", "10-K/A", "10-Q/A"})
# DART 정기보고서 코드 → 분기 이름. 사업보고서(11011)의 손익은 1년 치라 "연간"
REPORTS = {"11013": "1분기", "11012": "2분기", "11014": "3분기", "11011": "연간"}
# 매출 개념은 회사마다 다르다 — 가장 최근 분기를 가진 것을 쓴다
SEC_REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet")
SEC_OPERATING, SEC_NET = "OperatingIncomeLoss", "NetIncomeLoss"
_STOCK_CODE = re.compile(r"[0-9A-Z]{6}")
_TICKER = re.compile(r"[A-Z0-9.\-]{1,10}")
_RCEPT = re.compile(r"[0-9]{14}")
# SEC 회사 이름 끝의 법인 꼬리 — 뉴스 검색어로는 떼어 낸다
_SUFFIXES = frozenset({"INC", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "PBC", "LLC", "LP", "NV", "SA", "AG", "SE",
                       "HOLDINGS", "GROUP", "/DE/", "/DE", "THE"})
MEMO_CAP = 1000
# 국내 일정(kr_schedule_got) — 본문에서 날짜를 찾는 이름표와 날짜 꼴. 한 종목에 본문을 이만큼까지만 받는다
SCHEDULE_DOCS = 6
_IR_DAY = re.compile(r"(?:개최\s*)?일\s*시|개최\s*일(?:자)?")
_DIV_BASE = re.compile(r"배당\s*기준\s*일|기\s*준\s*일")
_DIV_PAY = re.compile(r"지급\s*예정\s*일(?:자)?")
# 이름표 뒤에 글자·숫자 없이(칸 구분·쌍점·괄호만) 곧바로 오는 날짜
_DAY = re.compile(r"[^가-힣0-9]{0,15}?(20[0-9]{2})\s*[-./년]\s*([0-9]{1,2})\s*[-./월]\s*([0-9]{1,2})")


def _date_after(text: str, label: re.Pattern) -> date | None:
    """이름표 바로 뒤의 날짜(이름표가 여럿이면 날짜가 붙은 첫 것) — "배당금지급 예정일자 -"처럼 비어 있으면 None."""
    for found in label.finditer(text):
        if day := _DAY.match(text, found.end()):
            try:
                return date(*(int(x) for x in day.groups()))
            except ValueError:
                continue
    return None



@dataclass(frozen=True)
class Article:
    title: str
    press: str
    url: str
    published: datetime | None  # UTC(시각대 없음)


@dataclass(frozen=True)
class Filing:
    title: str
    day: date
    url: str


@dataclass(frozen=True)
class Got:
    """바깥 자료원 결과와 빈 까닭(LEADER-1354 1번 — 노바가 "0건"과 "못 불렀다"를 가려 말하게).

    why: ""(값 있음) · "none"(불렀고 정말 0건) · "no_key"(DART 키 없음, UP-351) · "bad_key"(DART가 키를 거절)
         · "unknown"(DART 회사 목록에 없는 종목 — ETF 등) · "failed"(연결·응답 오류·요청 제한)."""

    rows: tuple
    why: str = ""

    def __bool__(self) -> bool:  # _kept가 빈 결과를 짧게만 들게
        return bool(self.rows)


# DART 상태 코드 — 013 = 조회된 자료 없음, 010·011·012·901 = 키 문제(미등록·사용 불가·접근 불가 IP·만료)
_DART_NONE, _DART_BAD_KEY = "013", frozenset({"010", "011", "012", "901"})


@dataclass(frozen=True)
class Earnings:
    """분기(또는 연간) 실적 한 줄. 값은 (이번, 1년 전 같은 때) — 못 읽은 칸은 None. 통화 KRW·USD."""

    label: str
    currency: str
    revenue: tuple[Decimal | None, Decimal | None]
    operating: tuple[Decimal | None, Decimal | None]
    net: tuple[Decimal | None, Decimal | None]


def _calendar_quarter(start: date, end: date) -> tuple[int, int]:
    """기간 가운데 날이 든 달력 (해, 분기) — 애플 회계 1분기(9월 말~12월 말)는 그해 4분기."""
    mid = start + (end - start) / 2
    return mid.year, (mid.month - 1) // 3 + 1


def _number(value: Any) -> Decimal | None:
    s = str(value if value is not None else "").replace(",", "").strip()
    if not re.fullmatch(r"-?[0-9]{1,20}(\.[0-9]{1,6})?", s):
        return None
    return Decimal(s)


class StockInfo:
    def __init__(self, settings, transport: httpx.BaseTransport | None = None, now: Callable[[], datetime] | None = None,
                 vault: Callable[[str], str | None] = secret_store.get):
        self._settings = settings
        self._client = httpx.Client(timeout=TIMEOUT_SECONDS, trust_env=False, follow_redirects=True, transport=transport,
                                    headers={"User-Agent": USER_AGENT})
        self._now = now or (lambda: datetime.now(UTC))
        self._vault = vault
        self._memo: dict[tuple, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._key: tuple[float, str] | None = None

    def close(self) -> None:
        self._client.close()

    # ---- 공통 ----

    def _kept(self, key: tuple, seconds: float, fn: Callable[[], Any]) -> Any:
        """든 값(실패해서 빈 값이어도 든다 — 막힌 자료원을 화면마다 다시 부르지 않게. 빈 값은 1/6만 든다)."""
        now = time.monotonic()
        with self._lock:
            hit = self._memo.get(key)
            if hit and hit[0] > now:
                return hit[1]
        value = fn()
        with self._lock:
            self._memo[key] = (now + (seconds if value else seconds / 6), value)
            if len(self._memo) > MEMO_CAP:
                for k in [k for k, (until, _) in self._memo.items() if until <= now] or list(self._memo)[: MEMO_CAP // 4]:
                    self._memo.pop(k, None)
        return value

    def _fetch(self, what: str, url: str, params: dict[str, Any] | None = None) -> bytes | None:
        try:
            r = self._client.get(url, params=params)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            log.info("stock info %s: 연결 실패 %s", what, type(e).__name__)
            return None
        if not r.is_success:
            log.info("stock info %s: HTTP %s", what, r.status_code)
            return None
        return r.content

    def _json(self, what: str, url: str, params: dict[str, Any] | None = None) -> Any:
        body = self._fetch(what, url, params)
        try:
            return json.loads(body) if body is not None else None
        except ValueError:
            log.info("stock info %s: JSON 아님", what)
            return None

    # ---- 뉴스(구글 뉴스 검색 RSS) ----

    def news(self, name: str, count: int = 3, english: str = "", ticker: str = "") -> list[Article]:
        """종목 이름으로 찾은 최근 7일 기사, 새 것부터. 이름이 짧거나 없으면 빈 것(news_got의 기사만)."""
        return list(self.news_got(name, count, english, ticker).rows)

    def news_got(self, name: str, count: int = 3, english: str = "", ticker: str = "") -> Got:
        """한글 이름(한국판 구글 뉴스) + 해외 종목이면 영문 이름·티커(미국판, LEADER-1354 3번)로 찾아 겹친 기사를 빼고 합친다.
        why: 기사가 없을 때 "failed"(검색 하나라도 막힘 — 구글 429 등) 또는 "none"."""
        name, english = (" ".join(str(x or "").split())[:40] for x in (name, english))
        ticker = str(ticker or "").upper() if _TICKER.fullmatch(str(ticker or "").upper()) else ""
        queries = [(f'"{name}"', "ko")] if len(name) >= 2 else []
        if words := [f'"{w}"' for w in (english if len(english) >= 2 else "", f"{ticker} stock" if ticker else "") if w]:
            queries.append((" OR ".join(words), "en"))
        got = [self._kept(("news", q, lang), NEWS_SECONDS, lambda q=q, lang=lang: self._news(q, lang)) for q, lang in queries]
        seen, out = set(), []
        for a in sorted((a for g in got for a in g.rows), key=lambda a: a.published or datetime.min, reverse=True):
            keys = {a.url, re.sub(r"\W+", "", a.title.lower())}
            if not keys & seen:
                seen |= keys
                out.append(a)
        why = "" if out else "failed" if any(g.why == "failed" for g in got) else "none"
        return Got(tuple(out[:count]), why)

    def _news(self, q: str, lang: str) -> Got:
        where = "hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "hl=en-US&gl=US&ceid=US:en"
        body = self._fetch("news", f"https://news.google.com/rss/search?q={quote(q + ' when:7d')}&{where}")
        if body is None:
            return Got((), "failed")
        try:
            items = parse_feed(body)
        except ElementTree.ParseError:
            log.info("stock info news: 피드 아님")
            return Got((), "failed")
        out = []
        for it in items:
            title, press = google_news_title(it.title)
            if it.url.startswith("https://"):
                out.append(Article(title[:200], press[:40], it.url, it.published))
        out.sort(key=lambda a: a.published or datetime.min, reverse=True)
        return Got(tuple(out[:10]), "" if out else "none")

    # ---- DART ----

    def dart_key(self) -> str:
        """DART 인증키 — Settings(MOONLET_DART_API_KEY) 또는 비밀 저장소 DART_API_KEY(Leader가 정한 이름). 없으면 빈 글자."""
        if self._settings.dart_api_key:
            return self._settings.dart_api_key
        now = time.monotonic()
        if self._key is None or now - self._key[0] > KEY_SECONDS:
            try:
                value = self._vault("DART_API_KEY") or self._vault("MOONLET_DART_API_KEY") or ""
            except Exception as e:  # 저장소 파일이 깨졌어도 화면은 그린다
                log.warning("stock info dart: 키를 읽지 못함 %s", type(e).__name__)
                value = ""
            self._key = (now, value.strip())
        return self._key[1]

    def _corp_codes(self, key: str) -> dict[str, str] | str:
        """종목 코드(6자리) → DART 고유번호(8자리). 전체 목록 zip(약 3MB)을 하루 한 번 받는다. 못 받으면 까닭("failed"·"bad_key").
        키별로 든다 — 집주인이 키를 바꾸면 바로 다시 받는다. 실패(빈 Got)는 _kept가 1/6만 든다."""

        def get() -> dict[str, str] | Got:
            body = self._fetch("dart corpCode", f"{DART}/corpCode.xml", {"crtfc_key": key})
            if body is None:
                return Got((), "failed")
            try:
                with zipfile.ZipFile(io.BytesIO(body)) as z:
                    root = ElementTree.fromstring(z.read(z.namelist()[0]))
            except (zipfile.BadZipFile, ElementTree.ParseError, IndexError, KeyError):
                # 키가 틀리면 zip 대신 오류 XML(<status>010</status> 등)이 온다
                status = re.search(rb"<status>\s*([0-9]{3})\s*</status>", body)
                log.info("stock info dart corpCode: zip·XML 아님 status %s", status.group(1).decode() if status else "-")
                return Got((), "bad_key" if status and status.group(1).decode() in _DART_BAD_KEY else "failed")
            out = {}
            for el in root.iter("list"):
                stock, corp = (el.findtext("stock_code") or "").strip(), (el.findtext("corp_code") or "").strip()
                if _STOCK_CODE.fullmatch(stock) and re.fullmatch(r"[0-9]{8}", corp):
                    out[stock] = corp
            return out or Got((), "failed")

        got = self._kept(("dart-corp", key), FILING_SECONDS, get)
        return got.why if isinstance(got, Got) else got

    def _dart(self, what: str, params: dict[str, Any]) -> list[dict[str, Any]] | str:
        """DART 목록 — 못 받으면 까닭("none" = 013 자료 없음, "bad_key", "failed")."""
        out = self._json(f"dart {what}", f"{DART}/{what}.json", params)
        if not isinstance(out, dict):
            return "failed"
        status = str(out.get("status") or "")
        if status != "000":
            if status == _DART_NONE:
                return "none"
            log.info("stock info dart %s: status %s", what, status)
            return "bad_key" if status in _DART_BAD_KEY else "failed"
        return [x for x in out.get("list") or [] if isinstance(x, dict)]

    def _dart_corp(self, symbol: str) -> tuple[str, str] | str:
        """(키, DART 고유번호) 또는 까닭 — "no_key"·"bad_key"·"failed"·"unknown"(국내 코드가 아님·DART 회사 목록에 없음)."""
        key = self.dart_key()
        if not key:
            return "no_key"
        if not _STOCK_CODE.fullmatch(symbol or ""):
            return "unknown"
        codes = self._corp_codes(key)
        if isinstance(codes, str):
            return codes
        return (key, codes[symbol]) if symbol in codes else "unknown"

    def filings(self, symbol: str, count: int = 3) -> list[Filing]:
        """국내 종목의 최근 90일 공시, 새 것부터. 키가 없거나 모르는 종목이면 빈 것(까닭은 filings_got)."""
        return list(self.filings_got(symbol, count).rows)

    def filings_got(self, symbol: str, count: int = 3) -> Got:
        corp = self._dart_corp(symbol)
        if isinstance(corp, str):
            return Got((), corp)
        got = self._kept(("dart-list", symbol), FILING_SECONDS / 4, lambda: self._filings(*corp))
        return Got(got.rows[:count], got.why)

    def _filings(self, key: str, corp: str) -> Got:
        since = (self._now() + timedelta(hours=9) - timedelta(days=90)).strftime("%Y%m%d")
        rows = self._dart("list", {"crtfc_key": key, "corp_code": corp, "bgn_de": since, "page_count": 10})
        if isinstance(rows, str):
            return Got((), rows)
        out = []
        for x in rows:
            no, title = str(x.get("rcept_no") or ""), " ".join(str(x.get("report_nm") or "").split())
            try:
                day = datetime.strptime(str(x.get("rcept_dt") or ""), "%Y%m%d").date()
            except ValueError:
                continue
            if _RCEPT.fullmatch(no) and title:
                out.append(Filing(title[:120], day, DART_VIEW + no))
        out.sort(key=lambda f: f.day, reverse=True)
        return Got(tuple(out), "" if out else "none")

    def _report(self, key: str, corp: str, year: int, code: str) -> dict[str, tuple[Decimal | None, Decimal | None]] | str:
        """정기보고서 하나의 손익(연결 우선) {"revenue"·"operating"·"net": (이번, 1년 전 같은 때)} 또는 까닭."""
        rows = self._dart("fnlttSinglAcnt", {"crtfc_key": key, "corp_code": corp, "bsns_year": str(year), "reprt_code": code})
        if isinstance(rows, str):
            return rows
        fs = "CFS" if any(r.get("fs_div") == "CFS" for r in rows) else "OFS"
        income = [r for r in rows if r.get("fs_div") == fs and r.get("sj_div") in ("IS", "CIS")]

        def pick(*names: str) -> tuple[Decimal | None, Decimal | None]:
            row = next((r for n in names for r in income if str(r.get("account_nm") or "").replace(" ", "").startswith(n)), None)
            return (_number(row.get("thstrm_amount")), _number(row.get("frmtrm_amount"))) if row else (None, None)

        out = {"revenue": pick("매출액", "수익(매출액)", "영업수익"), "operating": pick("영업이익"), "net": pick("당기순이익", "분기순이익", "반기순이익")}
        return out if any(v[0] is not None for v in out.values()) else "none"

    def kr_earnings(self, symbol: str) -> Earnings | None:
        """국내 종목의 가장 최근 정기보고서 손익(연결 우선) — 매출·영업이익·순이익과 1년 전 같은 때. 키가 없으면 None(종목 화면 실적 칸)."""
        corp = self._dart_corp(symbol)
        if isinstance(corp, str):
            return None
        return self._kept(("dart-earn", symbol), FILING_SECONDS, lambda: self._kr_earnings(*corp))

    def _kr_earnings(self, key: str, corp: str) -> Earnings | None:
        year = (self._now() + timedelta(hours=9)).year
        # 연초에는 올해 보고서도 작년 사업보고서(보통 3월)도 아직 없다 — 작년 3분기까지 본다(issue #1229)
        for y, code in [(year, "11014"), (year, "11012"), (year, "11013"), (year - 1, "11011"), (year - 1, "11014")]:
            got = self._report(key, corp, y, code)
            if not isinstance(got, str):
                return Earnings(f"{y}년 {REPORTS[code]}", "KRW", got["revenue"], got["operating"], got["net"])
        return None

    def kr_quarters_got(self, symbol: str, count: int = 8) -> Got:
        """국내 종목의 최근 분기 실적 count개, 새 것부터(값 = (이번, 1년 전 같은 분기), 원) — 미국 us_quarters와 같은 꼴(LEADER-1354 9번).

        DART 분기·반기·3분기 보고서의 손익은 그 3개월 값, 1년 전 칸은 전년 같은 분기다. 4분기는 사업보고서(1년) − 1~3분기.
        올해·작년 보고서로 8분기가 안 차면(연초) 재작년 보고서까지 본다. 하루 든다."""
        corp = self._dart_corp(symbol)
        if isinstance(corp, str):
            return Got((), corp)
        got = self._kept(("dart-quarters", symbol), FILING_SECONDS, lambda: self._kr_quarters(*corp))
        return Got(got.rows[:count], got.why)

    def _kr_quarters(self, key: str, corp: str) -> Got:
        year = (self._now() + timedelta(hours=9)).year
        quarter = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}
        # {(해, 분기 1~3 또는 4=연간): {칸: 값}}
        seen: dict[tuple[int, int], dict[str, Decimal]] = {}
        whys: set[str] = set()

        def table() -> dict[tuple[int, int], dict[str, Decimal]]:
            out = {k: v for k, v in seen.items() if k[1] < 4}
            for (y, q), total in seen.items():
                parts = [seen.get((y, n)) for n in (1, 2, 3)]
                if q == 4 and all(parts):
                    q4 = {c: total[c] - sum(p[c] for p in parts) for c in total if all(c in p for p in parts)}
                    if q4:
                        out[(y, 4)] = q4
            return out

        for y in (year, year - 1, year - 2):
            if y < year and len(table()) >= 8:
                break
            for code, q in quarter.items():
                got = self._report(key, corp, y, code)
                if isinstance(got, str):
                    whys.add(got)
                    continue
                for c, (now_, ago_) in got.items():
                    if now_ is not None:
                        seen.setdefault((y, q), {})[c] = now_
                    if ago_ is not None:
                        seen.setdefault((y - 1, q), {}).setdefault(c, ago_)
        quarters = table()
        rows = []
        for y, q in sorted(quarters, reverse=True):
            now_, ago_ = quarters[(y, q)], quarters.get((y - 1, q), {})
            if not any(c in now_ for c in ("revenue", "net")):
                continue
            rows.append(Earnings(f"{y}년 {q}분기", "KRW", *((now_.get(c), ago_.get(c)) for c in ("revenue", "operating", "net"))))
        if rows:
            return Got(tuple(rows))
        return Got((), next((w for w in ("bad_key", "failed") if w in whys), "none"))

    def kr_schedule_got(self, symbol: str) -> Got:
        """국내 종목이 미리 알린 일정(LEADER-1354 10번, DV-14189) — rows [(날짜, "earnings"|"dividend", 이름)], 날짜순.

        실적 결과 공시는 발표 뒤에 나오지만, 거래소 공시 중 두 가지는 날짜를 미리 알린다:
          기업설명회(IR)개최(안내공시)   본문 "일시"의 날 — 본문에 "실적"이 든 설명회만("실적 발표"). 다른 설명회는 뺀다.
          현금ㆍ현물배당결정 · …배당…(기준일)결정   본문 "배당기준일"("기준일")과 "지급 예정일"(정해졌을 때만).
        회사가 공시를 내지 않으면 빈 칸이다(0건 = 일정이 없다는 뜻이 아니다). 정정 공시는 최종본만(last_reprt_at=Y).
        최근 90일 거래소 공시 목록 → 맞는 공시 본문(document.xml, 공시마다 한 번 받아 일주일 든다). 목록은 6시간 든다."""
        corp = self._dart_corp(symbol)
        if isinstance(corp, str):
            return Got((), corp)
        return self._kept(("dart-schedule", symbol), FILING_SECONDS / 4, lambda: self._kr_schedule(*corp))

    def _kr_schedule(self, key: str, corp: str) -> Got:
        since = (self._now() + timedelta(hours=9) - timedelta(days=90)).strftime("%Y%m%d")
        rows = self._dart("list", {"crtfc_key": key, "corp_code": corp, "bgn_de": since, "pblntf_ty": "I", "last_reprt_at": "Y",
                                   "page_count": 100})
        if isinstance(rows, str):
            return Got((), rows)
        picked = []
        for x in rows:
            no, title = str(x.get("rcept_no") or ""), "".join(str(x.get("report_nm") or "").split())
            if _RCEPT.fullmatch(no) and ("기업설명회" in title or ("배당" in title and "결정" in title)):
                picked.append((no, "ir" if "기업설명회" in title else "div"))
        picked.sort(reverse=True)  # 접수번호 = 날짜순 — 새 것부터
        out: dict[tuple[date, str], tuple[date, str, str]] = {}
        failed = False
        for no, kind in picked[:SCHEDULE_DOCS]:
            text = self._kept(("dart-doc", no), FILING_SECONDS * 7, lambda no=no: self._dart_text(key, no))
            if not text:
                failed = True
                continue
            if kind == "ir":
                if "실적" in text and (d := _date_after(text, _IR_DAY)):
                    out.setdefault((d, "ir"), (d, "earnings", "실적 발표 (기업설명회)"))
            else:
                for pattern, label in ((_DIV_BASE, "배당 기준일"), (_DIV_PAY, "배당 지급")):
                    if d := _date_after(text, pattern):
                        out.setdefault((d, label), (d, "dividend", label))
        got = tuple(sorted(out.values()))
        return Got(got, "" if got else "failed" if failed else "none")

    def _dart_text(self, key: str, no: str) -> str:
        """공시 원문(document.xml — 원문 XML 파일들의 zip)을 태그 없는 한 줄 글로. 못 받으면 빈 글자."""
        body = self._fetch("dart document", f"{DART}/document.xml", {"crtfc_key": key, "rcept_no": no})
        if body is None:
            return ""
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                raw = b" ".join(z.read(n) for n in z.namelist()[:5])
        except zipfile.BadZipFile:
            status = re.search(rb"<status>\s*([0-9]{3})\s*</status>", body)
            log.info("stock info dart document: zip 아님 status %s", status.group(1).decode() if status else "-")
            return ""
        for enc in ("utf-8", "euc-kr"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("utf-8", "replace")
        return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text)).split())

    # ---- SEC EDGAR ----

    def _sec_rows(self) -> dict[str, tuple[int, str]]:
        """SEC 회사 목록 {티커: (CIK, 영문 회사 이름)} — 하루 든다."""

        def get() -> dict[str, tuple[int, str]]:
            out = self._json("sec tickers", SEC_TICKERS)
            rows = out.values() if isinstance(out, dict) else []
            return {str(r["ticker"]).upper(): (r["cik_str"], " ".join(str(r.get("title") or "").split())[:120]) for r in rows
                    if isinstance(r, dict) and isinstance(r.get("cik_str"), int) and isinstance(r.get("ticker"), str)}

        return self._kept(("sec-ciks",), FILING_SECONDS, get)

    def english_name(self, ticker: str) -> str:
        """미국 종목의 영문 이름(SEC 회사 이름에서 Inc.·Corp 같은 꼬리를 뗀 것, 예 "Apple Inc." → "Apple"). 모르면 빈 글자."""
        ticker = str(ticker or "").upper()
        rows = self._sec_rows()
        title = (rows.get(ticker) or rows.get(ticker.replace(".", "-")) or (0, ""))[1]
        words = title.replace(",", " ").split()
        while len(words) > 1 and words[-1].upper().rstrip(".").replace(".", "") in _SUFFIXES:
            words.pop()
        return " ".join(words)

    def tickers_named(self, text: str, limit: int = 200) -> list[str]:
        """영문 회사 이름에 text가 든 미국 티커(대소문자 무시, LEADER-1354 2번 — find_stock("Apple")). 단어 앞이 맞는 것부터."""
        low = " ".join(str(text or "").lower().split())
        if len(low) < 2 or not low.isascii():
            return []
        hits = [(not re.search(r"(^|\W)" + re.escape(low), title.lower()), len(title), t)
                for t, (_, title) in self._sec_rows().items() if low in title.lower()]
        return [t for *_, t in sorted(hits)[:limit]]

    def _quarters(self, cik: int, tag: str) -> dict[tuple[int, int], Decimal]:
        """XBRL 개념 하나의 달력 분기 값 {(해, 분기): 값}.

        기간(start~end)이 약 3개월인 값을 그 기간 가운데 날이 든 달력 분기로 모은다(SEC frame CYyyyyQn과 같은 자리).
        회계연도 4분기는 10-K에 1년 값으로만 나오므로 1년 값 − 그 안의 세 분기로 채운다(issue #996).
        같은 기간 값이 여러 공시에 있으면 가장 늦게 낸 것(고쳐 낸 값)을 쓴다."""
        out = self._json("sec concept", SEC_CONCEPT.format(cik=cik, tag=tag))
        rows = ((out or {}).get("units") or {}).get("USD") if isinstance(out, dict) else None
        spans: dict[tuple[date, date], tuple[str, Decimal]] = {}
        for r in rows if isinstance(rows, list) else []:
            v = _number(r.get("val")) if isinstance(r, dict) else None
            if v is None:
                continue
            try:
                s, e = date.fromisoformat(str(r.get("start"))), date.fromisoformat(str(r.get("end")))
            except ValueError:
                continue
            filed = str(r.get("filed") or "")
            if filed >= spans.get((s, e), ("", v))[0]:
                spans[(s, e)] = (filed, v)
        quarters = {k: v for k, (_, v) in sorted(spans.items()) if 80 <= (k[1] - k[0]).days <= 100}
        found = {_calendar_quarter(s, e): v for (s, e), v in quarters.items()}
        for (s, e), (_, total) in spans.items():
            if not 350 <= (e - s).days <= 380:
                continue
            inner = sorted(k for k in quarters if k[0] >= s - timedelta(days=3) and k[1] <= e + timedelta(days=3))
            if len(inner) != 3:
                continue
            gaps = [(s, inner[0][0] - timedelta(days=1)), *((a[1] + timedelta(days=1), b[0] - timedelta(days=1)) for a, b in zip(inner, inner[1:])),
                    (inner[-1][1] + timedelta(days=1), e)]
            gap = max(gaps, key=lambda g: g[1] - g[0])
            if 80 <= (gap[1] - gap[0]).days <= 100:
                found.setdefault(_calendar_quarter(*gap), total - sum(quarters[k] for k in inner))
        return found

    def _cik(self, ticker: str) -> int | None:
        ticker = str(ticker or "").upper()
        if not _TICKER.fullmatch(ticker):
            return None
        rows = self._sec_rows()
        return (rows.get(ticker) or rows.get(ticker.replace(".", "-")) or (None, ""))[0]

    def _us_tables(self, ticker: str) -> tuple[dict, dict, dict] | None:
        """(매출, 영업이익, 순이익) 달력 분기 표 — 하루 든다. 모르는 종목이면 None."""

        def get() -> tuple[dict, dict, dict] | None:
            cik = self._cik(ticker)
            if cik is None:
                return None
            revenue: dict[tuple[int, int], Decimal] = {}
            for tag in SEC_REVENUE:
                got = self._quarters(cik, tag)
                if got and (not revenue or max(got) > max(revenue)):
                    revenue = got
            return revenue, self._quarters(cik, SEC_OPERATING), self._quarters(cik, SEC_NET)

        return self._kept(("sec-tables", str(ticker or "").upper()), FILING_SECONDS, get)

    def us_quarters(self, ticker: str, count: int = 8) -> list[Earnings]:
        """미국 종목의 최근 달력 분기 실적 count개, 새 것부터(값 = (이번, 1년 전 같은 분기), 달러). 모르면 빈 것."""
        tables = self._us_tables(ticker)
        if not tables:
            return []
        revenue, operating, net = tables
        keys = sorted(set(revenue) | set(net), reverse=True)[:count]

        def pair(d: dict, q: tuple[int, int]) -> tuple[Decimal | None, Decimal | None]:
            return d.get(q), d.get((q[0] - 1, q[1]))

        return [Earnings(f"{q[0]}년 {q[1]}분기", "USD", pair(revenue, q), pair(operating, q), pair(net, q)) for q in keys]

    def us_earnings(self, ticker: str) -> Earnings | None:
        """미국 종목의 가장 최근 달력 분기 매출·영업이익·순이익과 1년 전 같은 분기(달러). 모르면 None."""
        got = self.us_quarters(ticker, 1)
        return got[0] if got else None

    def sec_filings(self, ticker: str, count: int = 5) -> list[Filing]:
        """미국 종목의 최근 1년 주요 공시(SEC_FORMS — 10-K·10-Q·8-K 등), 새 것부터. title = 공시 종류(form)와 설명. 모르면 빈 것."""
        cik = self._cik(ticker)
        if cik is None:
            return []
        return self._kept(("sec-list", cik), FILING_SECONDS / 4, lambda: self._sec_filings(cik))[:count]

    def _sec_filings(self, cik: int) -> list[Filing]:
        out = self._json("sec submissions", SEC_SUBMISSIONS.format(cik=cik))
        recent = ((out or {}).get("filings") or {}).get("recent") if isinstance(out, dict) else None
        if not isinstance(recent, dict):
            return []
        since = (self._now() - timedelta(days=365)).date()
        cols = [recent.get(k) if isinstance(recent.get(k), list) else [] for k in ("form", "filingDate", "accessionNumber", "primaryDocument",
                                                                                     "primaryDocDescription")]
        found = []
        for form, day, acc, doc, desc in zip(*cols, strict=False):
            if form not in SEC_FORMS or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", str(acc)):
                continue
            try:
                d = date.fromisoformat(str(day))
            except ValueError:
                continue
            if d < since:
                continue
            folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{str(acc).replace('-', '')}/"
            doc = str(doc or "")
            url = folder + doc if re.fullmatch(r"[A-Za-z0-9._\-]{1,120}", doc) else f"{folder}{acc}-index.htm"
            desc = " ".join(str(desc or "").split())[:80]
            found.append(Filing(f"{form} {desc}".strip() if desc and desc != form else str(form), d, url))
        found.sort(key=lambda f: f.day, reverse=True)
        return found[:20]
