"""증권 키 등록·교체·삭제와 토스 조회(AR-56 3·4·5·9·10절). 동기 함수라 부르는 쪽은 스레드에서 부른다.

user_id는 로그인한 사람의 것만 넘긴다. 계좌는 등록할 때 그 키의 계좌 목록에서 고른 account_seq만 쓴다.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, insert, or_, select
from sqlalchemy.exc import IntegrityError

from ..config import Settings
from ..db import Database
from ..models import User, UserStatus
from . import attest, calc, errors
from .approvers import Phones
from .crypto import load_kek, seal, unseal
from .errors import StockError
from .info import StockInfo
from .alerts import Alerts
from .mandates import Mandates
from .models import StockCredential, StockListing
from .orders import Orders
from .schedule import Schedule
from .toss import Sent, TossApi, as_dict, as_list
from .tokens import Tokens

log = logging.getLogger(__name__)

MARKETS = ("KOSPI", "KOSDAQ", "KR_ETC", "NASDAQ", "NYSE", "AMEX", "US_ETC")
MAX_SYMBOLS = 200
LISTING_PACE_SECONDS = 1.1  # 종목 목록의 초당 횟수를 몰라 시장 사이를 띄운다
KST = timedelta(hours=9)
PUBLIC_IP_URL = "https://www.cloudflare.com/cdn-cgi/trace"
PUBLIC_IP_SECONDS = 600
# 국내는 6자리지만 영문이 섞이고(0101N0) 미국은 .·-도 쓴다 — 숫자만으로 막지 않는다
_SYMBOL = re.compile(r"[A-Za-z0-9.\-]{1,20}")
_KEY_VALUE = re.compile(r"[\x21-\x7e]{1,512}")
# 다른 곳에서 새 토큰을 받아 끊겼거나 만료됐을 때만 한 번 다시 받는다. 그 밖의 401은 토큰만 버린다.
_RENEW = {"token-revoked", "expired-token"}

# 시장·종목 정보(LEADER-1142) — 드는 시간(초). 토스 한도: 시세 15·봉 20·지표 10·순위·섹터 5회/초(overview.md)
QUOTE_SECONDS = 15  # 지수 현재가·순위
CHART_SECONDS = 30  # 봉
TREND_SECONDS = 30  # 유의사항·투자자 동향·섹터
DAY_SECONDS = 86_400  # 섹터 분류·수수료율
# 장 운영 구간·지금 환율은 한도가 문서에 없고 홈마다 부르면 429가 잦았다(issue #949). 장 구간은 시각이 든 값이라 들어도 판정이 맞는다
CALENDAR_SECONDS = 300
FX_SECONDS = 60  # 토스 환율은 1분마다 바뀐다
HISTORY_SECONDS = 600  # 매매 거래내역 전부(실현손익·환차손익, LEADER-1354) — 홈이 열릴 때마다 처음부터 받지 않게
HISTORY_PAGES = 40  # 100건씩 — 4,000건 넘는 계좌는 '끝까지 못 받음'으로 센다
MEMO_CAP = 2000
DAY_PAGES = 3  # 하루 1분봉을 받는 쪽 수(200개씩)
DAY_GAP = timedelta(minutes=60)  # 1분봉 사이가 이보다 벌어지면 다른 거래 구간(밤·주말)
CHANGE_MAX, CHANGE_WORKERS = 20, 5  # day_changes 한 번에 볼 종목 수·나란히 부르는 수(봉 한도 초당 20회 안)
SECTOR_MAP_MAX, SECTOR_PACE_SECONDS = 40, 0.25
INDICATORS = ("KOSPI", "KOSDAQ")
INDICATOR_NAMES = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}
_INDICATOR = re.compile(r"KOSPI|KOSDAQ|KR_BOND_(2|3|5|10|20|30)Y")
RANKINGS = ("MARKET_TRADING_AMOUNT", "MARKET_TRADING_VOLUME", "TOP_GAINERS", "TOP_LOSERS", "TOSS_SECURITIES_TRADING_AMOUNT",
            "TOSS_SECURITIES_TRADING_VOLUME")
TRANSACTION_TYPES = ("BUY", "SELL", "SECURITIES_TRANSFER_IN", "SECURITIES_TRANSFER_OUT", "DEPOSIT", "WITHDRAWAL", "EXCHANGE_IN", "EXCHANGE_OUT",
                     "DIVIDEND", "INTEREST", "FEE")
_SECTOR_ID = re.compile(r"[A-Za-z0-9_\-]{1,40}")
_CURSOR = re.compile(r"[\x21-\x7e]{1,512}")
_BEFORE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{5,18}(Z|[+-][0-9]{2}:[0-9]{2})")


@dataclass(frozen=True)
class Account:
    """등록할 때 고를 계좌. 번호는 고르는 동안 끝 4자만 보이고 저장하지 않는다."""

    seq: int
    kind: str
    tail: str = field(repr=False, default="")


@dataclass(frozen=True)
class Registered:
    """saved=False면 계좌가 여럿이라 저장하지 않았다 — accounts에서 골라 account_seq와 함께 다시 부른다."""

    saved: bool
    accounts: list[Account]


@dataclass(frozen=True)
class _Credential:
    ver: int
    account_seq: int = field(repr=False)
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _account_list(body: Any) -> list[Account]:
    out = []
    for a in as_list(body):
        seq = a.get("accountSeq")
        if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0:
            out.append(Account(seq, str(a.get("accountType") or ""), str(a.get("accountNo") or "")[-4:]))
    return out


def _symbol(value: str) -> str:
    if not isinstance(value, str) or not _SYMBOL.fullmatch(value):
        raise StockError("bad_symbol", errors.MSG_INPUT)
    return value


def _symbols(values: Iterable[str]) -> str:
    items = [_symbol(v) for v in values]
    if not 1 <= len(items) <= MAX_SYMBOLS:
        raise StockError("bad_symbol", errors.MSG_INPUT)
    return ",".join(items)


def _one_of(value: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise StockError("bad_input", errors.MSG_INPUT)
    return value


def _indicator(value: str) -> str:
    if not isinstance(value, str) or not _INDICATOR.fullmatch(value):
        raise StockError("bad_symbol", errors.MSG_INPUT)
    return value


def _sector_id(value: str) -> str:
    if not isinstance(value, str) or not _SECTOR_ID.fullmatch(value):
        raise StockError("bad_input", errors.MSG_INPUT)
    return value


def _before(value: Any) -> str | None:
    """봉 쪽 넘김 값 — 토스가 준 ISO 시각만 그대로 넘긴다."""
    return value if isinstance(value, str) and _BEFORE.fullmatch(value) else None


def _at(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else None


def _run(out: list[dict[str, Any]], page: list[dict[str, Any]]) -> int | None:
    """page(최신이 먼저)를 out 뒤에 잇고, 앞 봉과 DAY_GAP보다 벌어진 첫 자리(그 앞까지가 한 구간)를 돌린다. 없으면 None.
    시각을 못 읽는 봉은 건너뛴다. 빈 쪽은 끝(0이 아닌 len)."""
    if not page:
        return len(out)
    for c in page:
        at = _at(c.get("timestamp"))
        if at is None:
            continue
        prev = next((p for p in (_at(x.get("timestamp")) for x in reversed(out)) if p), None)
        if prev is not None and prev - at > DAY_GAP:
            return len(out)
        out.append(c)
    return None


class StockService:
    def __init__(self, settings: Settings, db: Database, transport: httpx.BaseTransport | None = None,
                 tokens: Tokens | None = None, sleep: Callable[[float], None] = time.sleep,
                 now_ms: Callable[[], int] = lambda: int(time.time() * 1000),
                 verify: Callable[[list[str], bytes], attest.Attested] = attest.verify):
        self._settings = settings  # 열쇠는 쓸 때마다 꺼낸다(Settings의 repr에는 안 나온다)
        self._db = db
        self._toss = TossApi(transport)
        self._tokens = tokens or Tokens()
        self._sleep = sleep
        self._write = threading.Lock()  # 등록·삭제를 한 줄로(ver가 겹치지 않게). 토스를 부르는 동안은 쥐지 않는다
        self._listing = threading.Lock()
        self._kinds: dict[int, tuple[int, int, str]] = {}  # 사람 → (ver, account_seq, 계좌 종류). 계좌 조회는 초당 1번뿐이라 키마다 한 번만
        self._ip: tuple[float, str] | None = None
        self._ip_client = httpx.Client(timeout=3.0, trust_env=False, follow_redirects=False,
                                       transport=transport or httpx.HTTPTransport(local_address="0.0.0.0"))  # IPv4로만
        self._empty: dict[str, date] = {}  # 빈 응답을 준 시장 → 받은 한국 날짜. 줄이 없어 표에는 안 남는다(_listing을 쥐고 쓴다)
        self._memo: dict[tuple, tuple[float, Any]] = {}  # (_kept) 키 → (끝나는 monotonic, 값)
        self._memo_lock = threading.Lock()
        self._sector_of: dict[str, tuple[str, str]] = {}  # 종목 → 대분류 섹터 (id, 이름)
        self._sector_day: date | None = None
        self._sector_lock = threading.Lock()
        self.info = StockInfo(settings, transport)  # 토스 밖 보충 자료(뉴스·DART·SEC, UP-347)
        self.now_ms = now_ms
        self.orders_desk = Orders(self, db, now_ms)  # 주문 엔진. orders()는 토스의 주문 목록 조회다
        self.phones = Phones(settings, db, now_ms, verify)  # 주문용 휴대폰과 지문 서명 검사기(phones.approver)
        self.mandates = Mandates(self, db, now_ms)  # 노바 전략 위임장과 그 검사기(mandates.approver, LEADER-1141)
        self.alerts = Alerts(self, db, now_ms)  # 가격 알림(LEADER-1354 8번) — 확인은 stock/alert_watch.py
        self.schedule = Schedule(self, transport)  # 보유 종목 일정(LEADER-1354 10번) — 휴장·실적·배당

    def close(self) -> None:
        self._toss.close()
        self._ip_client.close()
        self.info.close()
        self.schedule.close()

    def public_ip(self) -> str | None:
        """이 서버가 밖으로 나가는 IPv4 주소(토스 허용 IP 칸에 적을 값). 못 얻으면 None. 사람에 관한 값은 보내지 않는다."""
        now = time.monotonic()
        if self._ip and now - self._ip[0] < PUBLIC_IP_SECONDS:
            return self._ip[1]
        try:
            r = self._ip_client.get(PUBLIC_IP_URL)
            found = re.search(r"^ip=([0-9]{1,3}(?:\.[0-9]{1,3}){3})$", r.text, re.M) if r.is_success else None
        except httpx.HTTPError:
            found = None
        if found is None:
            return None
        self._ip = (now, found.group(1))
        return found.group(1)

    # ---- 키 등록·교체·삭제 ----

    def registered_at(self, user_id: int) -> datetime | None:
        """등록한 때(UTC). 화면에는 "등록됨 · 날짜"만 보인다 — 키의 글자는 돌려주지 않는다."""
        with self._db.open() as s:
            return s.scalar(select(StockCredential.updated_at).where(StockCredential.user_id == user_id))

    def register(self, user_id: int, client_id: str, client_secret: str, account_seq: int | None = None,
                 accept_unknown: bool = False) -> Registered:
        """등록·교체. 계좌 조회로 검증한 뒤에만 저장한다. 실패하면 앞 키를 그대로 둔다.

        기다리던 주문 초안은 취소된다. 보내는 중인 주문이 있으면 거절, 확인 필요 주문이 있으면 accept_unknown일 때만 바꾼다.
        """
        kek = load_kek(self._settings.stock_key)
        client_id, client_secret = client_id.strip(), client_secret.strip()
        if not _KEY_VALUE.fullmatch(client_id) or not _KEY_VALUE.fullmatch(client_secret):
            raise StockError("bad_key", errors.MSG_BAD_KEY)
        self._check_user(user_id)
        with self._db.open() as s:  # 새 토큰이 보내는 중인 주문의 토큰을 끊지 않게 먼저 본다(커밋하지 않아 초안은 그대로다)
            self.orders_desk.hold(s, user_id, accept_unknown)
        self._tokens.allow(user_id)
        token, ttl = self._toss.issue_token(client_id, client_secret)
        accounts = _account_list(self._toss.get("/api/v1/accounts", token))
        if not accounts:
            raise StockError("no_account", errors.MSG_NO_ACCOUNT)
        if account_seq is None:
            if len(accounts) > 1:
                return Registered(False, accounts)
            account_seq = accounts[0].seq
        elif account_seq not in {a.seq for a in accounts}:
            raise StockError("account_gone", errors.MSG_ACCOUNT_GONE)
        with self._write, self._db.open() as s:
            self._check_user(user_id)  # 검증하는 사이 지워지거나 정지됐을 수 있다
            self.orders_desk.hold(s, user_id, accept_unknown)
            row = s.get(StockCredential, user_id)
            ver = max(int(time.time()), row.ver + 1 if row else 0)
            nonce, ct = seal(kek, user_id, ver, client_id, client_secret)
            if row is None:
                row = StockCredential(user_id=user_id)
                s.add(row)
            row.ver, row.kek_id, row.nonce, row.ct = ver, kek.id, nonce, ct
            row.account_seq = account_seq
            row.verified_at = row.updated_at = _now()
            try:
                s.commit()
            except IntegrityError:  # 저장 직전에 구성원이 지워졌거나 다른 프로세스가 먼저 넣음
                raise StockError("key_changed", errors.MSG_CHANGED) from None
            self._tokens.forget(user_id, issues=False)
            self._tokens.put(user_id, ver, token, ttl)
            self._kinds[user_id] = (ver, account_seq, next(a.kind for a in accounts if a.seq == account_seq))
        return Registered(True, accounts)

    def remove(self, user_id: int, accept_unknown: bool = False) -> bool:
        """키를 지운다(주문이 남았을 때는 register와 같다). 돌려주는 것: 지운 것이 있었나."""
        with self._write, self._db.open() as s:
            self.orders_desk.hold(s, user_id, accept_unknown)
            gone = s.execute(delete(StockCredential).where(StockCredential.user_id == user_id)).rowcount > 0
            s.commit()
            self._tokens.forget(user_id, issues=False)
        return gone

    def forget(self, user_id: int) -> None:
        """구성원 삭제·정지 뒤 메모리에서 그 사람의 토큰을 없애고 기다리던 초안을 취소한다. 암호문은 삭제면 CASCADE로 사라지고 정지면 남는다."""
        self._tokens.forget(user_id)
        self.orders_desk.drop_waiting(user_id)

    def _check_user(self, user_id: int) -> None:
        with self._db.open() as s:
            status = s.scalar(select(User.status).where(User.id == user_id))
        if status is None or status == UserStatus.DISABLED:
            raise StockError("user", errors.MSG_USER)

    def _active_ver(self, user_id: int) -> int | None:
        with self._db.open() as s:
            return s.scalar(select(StockCredential.ver).join(User, User.id == StockCredential.user_id)
                            .where(StockCredential.user_id == user_id, User.status != UserStatus.DISABLED))

    def _credential(self, user_id: int) -> _Credential:
        kek = load_kek(self._settings.stock_key)
        self._check_user(user_id)
        with self._db.open() as s:
            row = s.get(StockCredential, user_id)
        if row is None:
            raise StockError("not_registered", errors.MSG_NOT_REGISTERED)
        client_id, client_secret = unseal(kek, user_id, row.ver, row.kek_id, row.nonce, row.ct)
        return _Credential(row.ver, row.account_seq, client_id, client_secret)

    # ---- 주문 엔진(orders.py)이 쓰는 자리 ----

    def order_key(self, user_id: int) -> tuple[int, int]:
        """지금 키의 (ver, account_seq). 쓸 수 있는 키가 아니면 StockError."""
        cred = self._credential(user_id)
        return cred.ver, cred.account_seq

    def send_once(self, user_id: int, ver: int, account_seq: int, body: str, client_order_id: str | None,
                  orig_order_id: str | None, modify: bool = False) -> Sent:
        """주문·취소·가격 정정(modify, LEADER-1354)을 한 번 보낸다. Orders.confirm만 부른다. 토큰까지 막히면 안 나감이고, 401이어도 다시 보내지 않는다."""
        try:
            cred = self._credential(user_id)
            if (cred.ver, cred.account_seq) != (ver, account_seq):
                return Sent("not_sent", "key_changed")
            token = self._token(user_id, cred)
        except StockError as e:
            return Sent("not_sent", e.code, e.status)
        if orig_order_id is not None and modify:
            sent = self._toss.modify(token, account_seq, body, orig_order_id)
        elif orig_order_id is not None:
            sent = self._toss.cancel(token, account_seq, body, orig_order_id)
        else:
            sent = self._toss.order(token, account_seq, body, client_order_id)
        if sent.status == 401:
            self._tokens.drop(user_id, ver, token)  # 다음 조회가 새로 받는다
        return sent

    # ---- 조회 ----

    def _token(self, user_id: int, cred: _Credential) -> str:
        def issue() -> tuple[str, float]:
            out = self._toss.issue_token(cred.client_id, cred.client_secret)
            if self._active_ver(user_id) != cred.ver:  # 받는 사이 지움·교체·정지 — 메모리에 남기지 않는다
                raise StockError("key_changed", errors.MSG_CHANGED)
            return out

        return self._tokens.get(user_id, cred.ver, issue)

    def _get(self, user_id: int, path: str, params: dict[str, Any] | None = None, account: bool = False) -> Any:
        cred = self._credential(user_id)
        seq = cred.account_seq if account else None
        used = self._token(user_id, cred)
        try:
            return self._toss.get(path, used, params, seq)
        except StockError as e:
            if e.status != 401:
                raise
            self._tokens.drop(user_id, cred.ver, used)
            if e.code not in _RENEW:
                raise
        used = self._token(user_id, cred)
        try:
            return self._toss.get(path, used, params, seq)
        except StockError as e:
            if e.status == 401:
                self._tokens.drop(user_id, cred.ver, used)
            raise

    def accounts(self, user_id: int) -> list[Account]:
        return _account_list(self._get(user_id, "/api/v1/accounts"))

    def account_kind(self, user_id: int) -> str:
        """쓰는 계좌의 종류(BROKERAGE 등). 못 받으면 빈 글자 — 이것 때문에 주문을 막지 않는다."""
        key = self.order_key(user_id)
        if (kept := self._kinds.get(user_id)) and kept[:2] == key:
            return kept[2]
        try:
            kind = next((a.kind for a in self.accounts(user_id) if a.seq == key[1]), "")
        except StockError:
            return ""
        self._kinds[user_id] = (*key, kind)
        return kind

    def holdings(self, user_id: int) -> dict[str, Any]:
        """보유·손익 요약과 items. 빈 응답이면 items는 빈 목록이다."""
        out = as_dict(self._get(user_id, "/api/v1/holdings", account=True))
        return out | {"items": as_list(out.get("items"))}

    def buying_power(self, user_id: int, currency: str) -> dict[str, Any]:
        params = {"currency": _one_of(currency, ("KRW", "USD"))}
        return as_dict(self._get(user_id, "/api/v1/buying-power", params, account=True))

    def sellable_quantity(self, user_id: int, symbol: str) -> dict[str, Any]:
        return as_dict(self._get(user_id, "/api/v1/sellable-quantity", {"symbol": _symbol(symbol)}, account=True))

    def prices(self, user_id: int, symbols: Iterable[str]) -> list[dict[str, Any]]:
        return as_list(self._get(user_id, "/api/v1/prices", {"symbols": _symbols(symbols)}))

    def orderbook(self, user_id: int, symbol: str) -> dict[str, Any]:
        """호가 {currency, timestamp, asks(낮은 가격순), bids(높은 가격순)} — 각 줄 {price, volume}. 국내는 KRX·NXT 통합 호가."""
        out = as_dict(self._get(user_id, "/api/v1/orderbook", {"symbol": _symbol(symbol)}))
        return out | {"asks": as_list(out.get("asks")), "bids": as_list(out.get("bids"))}

    def trades(self, user_id: int, symbol: str, count: int = 10) -> list[dict[str, Any]]:
        """그 종목의 당일 최근 체결(시장 전체, 최대 50건) — 각 줄 {price, volume, timestamp, currency}. 내 체결은 orders(CLOSED)다."""
        return as_list(self._get(user_id, "/api/v1/trades", {"symbol": _symbol(symbol), "count": max(1, min(int(count), 50))}))

    def daily_candles(self, user_id: int, symbol: str, count: int = 100) -> list[dict[str, Any]]:
        """일봉, 최신이 먼저. 첫 봉이 오늘이 아닐 수 있다 — 하루 등락은 봉 날짜를 보고 센다(calc.previous_close)."""
        params = {"symbol": _symbol(symbol), "interval": "1d", "count": max(1, min(int(count), 200))}
        return as_list(as_dict(self._get(user_id, "/api/v1/candles", params)).get("candles"))

    def market_calendar(self, user_id: int, country: str, day: date | None = None, fresh: bool = False) -> dict[str, Any]:
        """장 운영 구간. 미국은 현지 날짜(day)를 꼭 넣는다 — 안 넣으면 오늘이 어느 날인지 문서에 없다.
        화면·노바는 CALENDAR_SECONDS 동안 든 값을 쓴다(issue #949). 주문 검사는 fresh로 늘 새로 본다."""
        _one_of(country, ("KR", "US"))
        if country == "US" and day is None:
            raise StockError("bad_input", errors.MSG_INPUT)
        params = {"date": day.isoformat() if day else None}
        get = lambda: self._get(user_id, f"/api/v1/market-calendar/{country}", params)  # noqa: E731
        if fresh:
            return as_dict(get())
        # 날짜를 안 넣은 국내도 한국 날짜로 나눠 든다 — 자정을 넘겨 어제 달력을 쓰지 않게
        on = day or (datetime.fromtimestamp(self.now_ms() / 1000, UTC) + KST).date()
        return as_dict(self._kept(("calendar", country, params["date"], on), CALENDAR_SECONDS, get, user_id))

    def exchange_rate(self, user_id: int, at: datetime | None = None, fresh: bool = False) -> dict[str, Any]:
        """1달러의 원화 참고 환율 {rate, midRate(매매기준율), rateChangeType…}(1분마다 바뀜, 실제 거래 환율과 다를 수 있음).
        at을 주면 그때의 환율(정시로 내려 한 시간 든다 — 홈의 원/달러 등락이 하루 전 값을 쓴다).
        분 단위로 맞추면 1분마다 새 키라 지금 환율과 함께 매분 토스를 두 번 불러 429가 났다(issue #1020).
        지금 환율은 FX_SECONDS 동안 든다(issue #949). 주문 검사는 fresh로 늘 새로 본다."""
        params = {"baseCurrency": "USD", "quoteCurrency": "KRW",
                  "dateTime": at.astimezone(UTC).replace(minute=0, second=0, microsecond=0).isoformat().replace("+00:00", "Z") if at else None}
        if at is None and fresh:
            return as_dict(self._get(user_id, "/api/v1/exchange-rate", params))
        if at is None:
            return as_dict(self._kept(("fx", None), FX_SECONDS, lambda: self._get(user_id, "/api/v1/exchange-rate", params), user_id))
        return as_dict(self._kept(("fx", params["dateTime"]), DAY_SECONDS / 24, lambda: self._get(user_id, "/api/v1/exchange-rate", params), user_id))

    def stocks(self, user_id: int, symbols: Iterable[str]) -> list[dict[str, Any]]:
        return as_list(self._get(user_id, "/api/v1/stocks", {"symbols": _symbols(symbols)}))

    def orders(self, user_id: int, status: str, symbol: str | None = None, since: date | None = None,
               until: date | None = None, cursor: str | None = None, limit: int = 20) -> dict[str, Any]:
        """주문 목록 {orders, nextCursor, hasNext}. cursor·limit은 CLOSED에만 듣는다."""
        params = {"status": _one_of(status, ("OPEN", "CLOSED")), "symbol": _symbol(symbol) if symbol else None,
                  "from": since.isoformat() if since else None, "to": until.isoformat() if until else None}
        if status == "CLOSED":
            params |= {"cursor": cursor, "limit": max(1, min(int(limit), 100))}
        out = as_dict(self._get(user_id, "/api/v1/orders", params, account=True))
        return {"orders": as_list(out.get("orders")), "nextCursor": out.get("nextCursor"), "hasNext": out.get("hasNext") is True}

    def order(self, user_id: int, toss_order_id: str) -> dict[str, Any]:
        """주문 하나. 번호는 토스가 준 것이고 꼴은 부르는 쪽(Orders)이 본다."""
        return as_dict(self._get(user_id, f"/api/v1/orders/{toss_order_id}", account=True))

    def price_limits(self, user_id: int, symbol: str) -> dict[str, Any]:
        return as_dict(self._get(user_id, "/api/v1/price-limits", {"symbol": _symbol(symbol)}))

    # ---- 시장·종목 정보(LEADER-1142, UX-335) — 화면과 노바가 같은 함수를 쓴다 ----
    # 계좌와 상관없는 시세성 값은 사람 사이에 함께 짧게 든다(_kept). 계좌 값(거래내역·수수료)은 사람마다 든다.

    def _kept(self, key: tuple, seconds: float, fn: Callable[[], Any], user_id: int | None = None) -> Any:
        """seconds 동안 든 값. user_id를 주면 그 사람이 쓸 수 있는 키가 있을 때만 든 값을 준다(함께 드는 시세성 값)."""
        if user_id is not None and self._active_ver(user_id) is None:
            raise StockError("not_registered", errors.MSG_NOT_REGISTERED)
        now = time.monotonic()
        with self._memo_lock:
            hit = self._memo.get(key)
            if hit and hit[0] > now:
                return hit[1]
        value = fn()
        with self._memo_lock:
            self._memo[key] = (now + seconds, value)
            if len(self._memo) > MEMO_CAP:
                old = [k for k, (until, _) in self._memo.items() if until <= now] or list(self._memo)[: MEMO_CAP // 4]
                for k in old:
                    self._memo.pop(k, None)
        return value

    def candles(self, user_id: int, symbol: str, interval: str = "1d", count: int = 100, before: str | None = None) -> dict[str, Any]:
        """봉 {candles(최신이 먼저), nextBefore}. interval 1m(분봉)·1d(일봉), 한 번에 200개까지 — 더 앞은 nextBefore로."""
        params = {"symbol": _symbol(symbol), "interval": _one_of(interval, ("1m", "1d")), "count": max(1, min(int(count), 200)),
                  "before": _before(before)}
        out = as_dict(self._kept(("candles", *params.values()), CHART_SECONDS, lambda: self._get(user_id, "/api/v1/candles", params), user_id))
        return {"candles": as_list(out.get("candles")), "nextBefore": _before(out.get("nextBefore"))}

    def day_minutes(self, user_id: int, symbol: str, indicator: bool = False) -> list[dict[str, Any]]:
        """마지막 거래 구간의 1분봉(최신이 먼저) — 최신 봉에서 거슬러 DAY_GAP보다 긴 빈틈(밤·주말) 앞에서 끊는다.
        날짜로 자르지 않는다: 미국 데이마켓은 뉴욕 자정을 넘긴다. 200개씩 DAY_PAGES번까지(국내 정규장 390분은 두 번)."""
        out: list[dict[str, Any]] = []
        before = None
        for _ in range(DAY_PAGES):
            page = self.indicator_candles(user_id, symbol, "1m", 200, before) if indicator else self.candles(user_id, symbol, "1m", 200, before)
            cut = _run(out, page["candles"])
            if cut is not None or not page["nextBefore"]:
                return out if cut is None else out[:cut]
            before = page["nextBefore"]
        return out

    def indicator_prices(self, user_id: int, symbols: Iterable[str] = INDICATORS) -> list[dict[str, Any]]:
        """시장 지표(국내 지수·국채) 현재가 {symbol, lastPrice, timestamp}. 등락은 없어 일봉으로 센다(indices)."""
        params = {"symbols": ",".join(_indicator(s) for s in symbols)}
        return as_list(self._kept(("ind-prices", params["symbols"]), QUOTE_SECONDS,
                                  lambda: self._get(user_id, "/api/v1/market-indicators/prices", params), user_id))

    def indicator_candles(self, user_id: int, symbol: str, interval: str = "1d", count: int = 100, before: str | None = None) -> dict[str, Any]:
        """지표 봉 {candles, nextBefore}. 1m은 KOSPI·KOSDAQ만."""
        params = {"interval": _one_of(interval, ("1m", "1d")), "count": max(1, min(int(count), 200)), "before": _before(before)}
        path = f"/api/v1/market-indicators/{_indicator(symbol)}/candles"
        out = as_dict(self._kept(("ind-candles", symbol, *params.values()), CHART_SECONDS, lambda: self._get(user_id, path, params), user_id))
        return {"candles": as_list(out.get("candles")), "nextBefore": _before(out.get("nextBefore"))}

    def indicator_investors(self, user_id: int, symbol: str, interval: str = "1d", count: int = 1) -> list[dict[str, Any]]:
        """KOSPI·KOSDAQ 투자자별 매매대금 기록(최신이 먼저) — 각 {date, updatedAt, individual·foreigner·institution·otherCorporation: {buyAmount, sellAmount}}."""
        path = f"/api/v1/market-indicators/{_one_of(symbol, INDICATORS)}/investor-trading"
        params = {"interval": _one_of(interval, ("1d", "1w", "1mo", "1y")), "count": max(1, min(int(count), 100))}
        out = self._kept(("ind-investors", symbol, *params.values()), TREND_SECONDS, lambda: self._get(user_id, path, params), user_id)
        return as_list(as_dict(out).get("records"))

    def indices(self, user_id: int) -> list[dict[str, Any]]:
        """코스피·코스닥 {symbol, name, last, previous, at}. previous = 현재가 시각의 한국 날짜보다 앞선 마지막 일봉 종가. 못 받은 값은 None."""
        prices = {p.get("symbol"): p for p in self.indicator_prices(user_id)}
        out = []
        for symbol in INDICATORS:
            p = prices.get(symbol, {})
            at = _at(p.get("timestamp"))
            try:
                rows = self.indicator_candles(user_id, symbol, "1d", 5)["candles"]
            except StockError:
                rows = []
            day = (at or _now().replace(tzinfo=UTC)).astimezone(ZoneInfo("Asia/Seoul")).date()
            out.append({"symbol": symbol, "name": INDICATOR_NAMES[symbol], "last": calc.dec(p.get("lastPrice")),
                        "previous": calc.previous_close(rows, day), "at": at})
        return out

    def warnings(self, user_id: int, symbol: str) -> list[dict[str, Any]]:
        """매수 유의사항·VI(지금 걸린 것만) — 각 {warningType, exchange, startDate, endDate}."""
        path = f"/api/v1/stocks/{_symbol(symbol)}/warnings"
        return as_list(self._kept(("warnings", symbol), TREND_SECONDS, lambda: self._get(user_id, path), user_id))

    def investor_trading(self, user_id: int, symbol: str, count: int = 5) -> list[dict[str, Any]]:
        """국내 종목 투자자별 일별 순매수(주, 최신이 먼저) — 각 {date, updatedAt, individual·foreigner·institution: {netBuyVolume…}}.
        당일 잠정 기록은 개인·기타법인이 null이다. 미국 종목은 토스가 400(unsupported-market)."""
        path = f"/api/v1/stocks/{_symbol(symbol)}/investor-trading"
        params = {"count": max(1, min(int(count), 100))}
        out = self._kept(("investors", symbol, params["count"]), TREND_SECONDS, lambda: self._get(user_id, path, params), user_id)
        return as_list(as_dict(out).get("records"))

    def rankings(self, user_id: int, kind: str, country: str, duration: str = "1d", count: int = 10) -> list[dict[str, Any]]:
        """주식 순위(순위 오름차순) — 각 {rank, symbol, currency, price: {lastPrice, basePrice, changeRate}, tradingVolume, tradingAmount}.
        이름은 없다(names로). TOP_GAINERS·TOP_LOSERS는 realtime이 안 된다."""
        params = {"type": _one_of(kind, RANKINGS), "marketCountry": _one_of(country, ("KR", "US")),
                  "duration": _one_of(duration, ("realtime", "1d", "1w", "1mo", "3mo", "6mo", "1y")), "count": max(1, min(int(count), 100))}
        out = self._kept(("rankings", *params.values()), QUOTE_SECONDS, lambda: self._get(user_id, "/api/v1/rankings", params), user_id)
        return as_list(as_dict(out).get("rankings"))

    def investor_rankings(self, user_id: int, count: int = 5) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """국내 외국인·기관·개인 순매수·순매도 상위 {foreigner|institution|individual: {buy: [{rank, symbol, netBuyAmount}], sell: […]}}."""
        params = {"count": max(1, min(int(count), 100))}
        out = as_dict(self._kept(("inv-rankings", params["count"]), TREND_SECONDS,
                                 lambda: self._get(user_id, "/api/v1/rankings/investor-trading", params), user_id))
        return {who: {"buy": as_list(as_dict(out.get(who)).get("netBuyRankings")), "sell": as_list(as_dict(out.get(who)).get("netSellRankings"))}
                for who in ("foreigner", "institution", "individual")}

    def sectors(self, user_id: int) -> list[dict[str, Any]]:
        """토스 섹터 분류 전체 {sectorId, name, depth(0 대·1 중·2 소), parentSectorId}. 자주 안 바뀌어 하루 든다."""
        out = self._kept(("sectors",), DAY_SECONDS, lambda: self._get(user_id, "/api/v1/sectors"), user_id)
        return as_list(as_dict(out).get("sectors"))

    def sector_rankings(self, user_id: int, kind: str = "TOP_GAINERS", country: str = "KR", duration: str = "1d") -> list[dict[str, Any]]:
        """섹터 순위 {rank, sectorId, name, changeRate, tradingAmount, marketCapitalization, currency}(대·중분류)."""
        params = {"type": _one_of(kind, ("TOP_GAINERS", "MARKET_TRADING_AMOUNT")), "marketCountry": _one_of(country, ("KR", "US")),
                  "duration": _one_of(duration, ("1d", "1w", "1mo", "3mo", "6mo", "1y"))}
        out = self._kept(("sector-rankings", *params.values()), TREND_SECONDS, lambda: self._get(user_id, "/api/v1/sectors/rankings", params), user_id)
        return as_list(as_dict(out).get("rankings"))

    def sector(self, user_id: int, sector_id: str, country: str = "KR") -> dict[str, Any]:
        """섹터 하나 {sectorId, name, depth, summary, performance: {changeRates: [{duration, changeRate}]}}."""
        path = f"/api/v1/sectors/{_sector_id(sector_id)}"
        params = {"marketCountry": _one_of(country, ("KR", "US"))}
        return as_dict(self._kept(("sector", sector_id, country), TREND_SECONDS, lambda: self._get(user_id, path, params), user_id))

    def sector_stocks(self, user_id: int, sector_id: str, country: str = "KR") -> list[dict[str, Any]]:
        """섹터(하위 포함) 보통주, 시가총액 큰 순 {symbol, name, volume, tradingAmount, marketCapitalization, currency}. 시세·등락은 없다."""
        path = f"/api/v1/sectors/{_sector_id(sector_id)}/stocks"
        params = {"marketCountry": _one_of(country, ("KR", "US"))}
        return as_list(as_dict(self._kept(("sector-stocks", sector_id, country), TREND_SECONDS,
                                          lambda: self._get(user_id, path, params), user_id)).get("stocks"))

    def sector_of(self, symbol: str) -> tuple[str, str] | None:
        """종목의 대분류 섹터 (id, 이름) — refresh_sector_map이 받아 둔 것. 토스에 종목→섹터 조회가 없어 이 길뿐이다."""
        with self._memo_lock:
            return self._sector_of.get(symbol)

    def refresh_sector_map(self, user_id: int) -> bool:
        """대분류 섹터마다 구성 종목(국내·미국)을 받아 종목 → 섹터 표를 메모리에 만든다(하루 한 번, 섹터 한도 초당 5회라 띄운다).
        화면을 그리는 길에서 부르지 않는다(몇 초 걸림). 다른 사람이 받는 중이면 하지 않는다. 돌려주는 것: 새로 만들었나."""
        today = (_now() + KST).date()
        if self._sector_day == today or not self._sector_lock.acquire(blocking=False):
            return False
        try:
            top = [s for s in self.sectors(user_id) if s.get("depth") == 0 and isinstance(s.get("sectorId"), str) and s.get("name")]
            found: dict[str, tuple[str, str]] = {}
            for i, (s, country) in enumerate((s, c) for s in top[:SECTOR_MAP_MAX] for c in ("KR", "US")):
                if i:
                    self._sleep(SECTOR_PACE_SECONDS)
                try:
                    rows = self.sector_stocks(user_id, s["sectorId"], country)
                except StockError as e:
                    if e.code in ("not_registered", "user"):
                        raise
                    continue
                for x in rows:
                    if isinstance(x.get("symbol"), str):
                        found.setdefault(x["symbol"], (s["sectorId"], str(s["name"])[:40]))
            with self._memo_lock:
                self._sector_of = found
            self._sector_day = today
            return True
        finally:
            self._sector_lock.release()

    def day_changes(self, user_id: int, symbols: Iterable[str]) -> dict[str, tuple[Decimal | None, Decimal | None]]:
        """종목마다 (현재가, 앞 거래일 종가) — 등락을 주는 조회가 따로 없어 현재가 한 번 + 일봉을 나란히(한 번에 CHANGE_MAX개)."""
        wanted = [_symbol(s) for s in symbols][:CHANGE_MAX]
        if not wanted:
            return {}
        prices = {p.get("symbol"): p for p in self.prices(user_id, wanted)}

        def one(symbol: str) -> tuple[Decimal | None, Decimal | None]:
            p = prices.get(symbol, {})
            at = _at(p.get("timestamp"))
            zone = ZoneInfo("America/New_York" if p.get("currency") == "USD" else "Asia/Seoul")
            try:
                rows = self.candles(user_id, symbol, "1d", 5)["candles"]
            except StockError:
                rows = []
            day = (at or _now().replace(tzinfo=UTC)).astimezone(zone).date()
            return calc.dec(p.get("lastPrice")), calc.previous_close(rows, day)

        with ThreadPoolExecutor(max_workers=min(CHANGE_WORKERS, len(wanted))) as pool:
            return dict(zip(wanted, pool.map(one, wanted)))

    def transactions(self, user_id: int, cursor: str | None = None, limit: int = 30, kinds: Iterable[str] = ()) -> dict[str, Any]:
        """거래내역 {transactions(미결제 먼저, 최신순), nextCursor, hasNext} — 매매·입출금·환전·배당·이자·수수료. 사람마다라 들지 않는다."""
        types = ",".join(_one_of(k, TRANSACTION_TYPES) for k in kinds) or None
        params = {"cursor": cursor if isinstance(cursor, str) and _CURSOR.fullmatch(cursor) else None, "limit": max(1, min(int(limit), 100)),
                  "transactionTypes": types}
        out = as_dict(self._get(user_id, "/api/v1/transactions", params, account=True))
        nxt = out.get("nextCursor")
        return {"transactions": as_list(out.get("transactions")), "nextCursor": nxt if isinstance(nxt, str) and _CURSOR.fullmatch(nxt) else None,
                "hasNext": out.get("hasNext") is True}

    def trade_history(self, user_id: int) -> tuple[list[dict[str, Any]], bool]:
        """매매·입출고 거래내역 전부(처음부터) — 실현손익·환차손익(pnl.py)의 재료. (행들, 끝까지 받았나).
        HISTORY_PAGES쪽(100건씩)까지만 받는다. 사람·키마다 HISTORY_SECONDS 동안 든다(홈이 열릴 때마다 처음부터 받지 않게)."""
        def get() -> tuple[list[dict[str, Any]], bool]:
            rows: list[dict[str, Any]] = []
            cursor = None
            for _ in range(HISTORY_PAGES):
                page = self.transactions(user_id, cursor, 100, ("BUY", "SELL", "SECURITIES_TRANSFER_IN", "SECURITIES_TRANSFER_OUT"))
                rows += page["transactions"]
                if not page["hasNext"] or not page["nextCursor"]:
                    return rows, True
                cursor = page["nextCursor"]
            return rows, False

        return self._kept(("trades", user_id, self._active_ver(user_id)), HISTORY_SECONDS, get, user_id)

    def commission_rates(self, user_id: int, cached_only: bool = False) -> dict[str, Decimal]:
        """계좌의 시장별 매매 수수료율 {"KR": 0.00015, "US": …}(소수 비율). 하루 든다. cached_only면 토스를 부르지 않는다(없으면 빈 것)."""
        key = ("commissions", user_id, self._active_ver(user_id))
        if cached_only:
            with self._memo_lock:
                hit = self._memo.get(key)
            return hit[1] if hit and hit[0] > time.monotonic() else {}

        def get() -> dict[str, Decimal]:
            rows = as_list(self._get(user_id, "/api/v1/commissions", account=True))
            return {str(r.get("marketCountry")): d for r in rows if (d := calc.dec(r.get("commissionRate"))) is not None and 0 <= d < 1}

        return self._kept(key, DAY_SECONDS, get)

    # ---- 종목 이름 검색 ----

    def refresh_listings(self, user_id: int) -> int:
        """오늘(한국 날짜) 아직 안 받은 시장만 그 사람의 키로 받아 바꿔 넣는다. 돌려주는 것: 바꾼 시장 수.

        다른 사람이 받는 중이면 하지 않는다. 시장마다 따로 저장해 중간에 막혀도 받은 것은 남는다.
        시장 사이를 띄워 몇 초 걸리므로 화면을 그리는 길에서 부르지 않는다.
        """
        self._credential(user_id)  # 키 없는 사람은 여기서 끝난다
        if not self._listing.acquire(blocking=False):
            return 0
        try:
            done = 0
            for i, market in enumerate(self._stale_markets()):
                if i:
                    self._sleep(LISTING_PACE_SECONDS)
                rows = self._market_rows(market, self._get(user_id, "/api/v1/stocks/all", {"market": market}))
                if not rows:  # 앞 목록을 지우지 않고, 오늘은 다시 묻지 않는다
                    self._empty[market] = (_now() + KST).date()
                    continue
                with self._db.open() as s:
                    s.execute(delete(StockListing).where(StockListing.market == market))
                    s.execute(insert(StockListing), rows)
                    s.commit()
                done += 1
            return done
        finally:
            self._listing.release()

    def _stale_markets(self) -> list[str]:
        today = (_now() + KST).date()
        with self._db.open() as s:
            fetched = dict(s.execute(select(StockListing.market, StockListing.fetched_at).distinct()).all())
        days = {m: (at + KST).date() for m, at in fetched.items()}
        return [m for m in MARKETS if today not in (days.get(m), self._empty.get(m))]

    @staticmethod
    def _market_rows(market: str, body: Any) -> list[dict[str, Any]]:
        now, rows = _now(), {}
        for x in as_list(body):
            symbol, name = x.get("symbol"), x.get("name")
            if isinstance(symbol, str) and _SYMBOL.fullmatch(symbol) and isinstance(name, str) and name:
                rows[symbol] = {"market": market, "symbol": symbol, "name": name[:200],
                                "security_type": str(x.get("securityType") or "")[:32], "fetched_at": now}
        return list(rows.values())

    def has_listings(self) -> bool:
        with self._db.open() as s:
            return s.scalar(select(StockListing.symbol).limit(1)) is not None

    def names(self, user_id: int, symbols: Iterable[str]) -> dict[str, str]:
        """종목 이름(토스 주문에는 없다). 받아 둔 목록에서, 없는 것만 종목 정보로 묻는다. 끝내 모르면 코드."""
        wanted = {s for s in symbols if isinstance(s, str) and _SYMBOL.fullmatch(s)}
        with self._db.open() as s:
            out = dict(s.execute(select(StockListing.symbol, StockListing.name).where(StockListing.symbol.in_(wanted))).all())
        if missing := sorted(wanted - set(out))[:MAX_SYMBOLS]:
            try:
                out |= {x["symbol"]: str(x["name"])[:100] for x in self.stocks(user_id, missing) if x.get("symbol") in missing and x.get("name")}
            except StockError:
                pass
        return {s: out.get(s, s) for s in wanted}

    def search(self, user_id: int, text: str, limit: int = 20) -> list[dict[str, str]]:
        """이름·코드 일부로 저장된 목록에서 찾는다(토스를 부르지 않음). 코드가 같은 것, 앞이 같은 것, 짧은 이름 차례.
        영문으로 적으면 미국 종목의 영문 회사 이름(SEC 회사 목록, 하루 든다)으로도 찾는다(LEADER-1354 2번 — "Apple" → AAPL)."""
        self._credential(user_id)
        text = text.strip()
        if not text:
            return []
        english: list[str] = []
        if text.isascii() and any(c.isalpha() for c in text):
            try:
                english = self.info.tickers_named(text)
            except Exception as e:  # SEC가 막혀도 한글·코드 찾기는 된다
                log.warning("stock search: 영문 이름 목록 실패 %s", type(e).__name__)
        # SEC 티커는 BRK-B, 토스는 BRK.B처럼 적을 수 있다
        symbols = {v for t in english for v in (t, t.replace("-", "."))}
        with self._db.open() as s:
            rows = s.scalars(select(StockListing).where(or_(
                StockListing.name.icontains(text, autoescape=True), StockListing.symbol.icontains(text, autoescape=True),
                StockListing.symbol.in_(symbols)))).all()
        low = text.lower()
        order = {v: i for i, t in enumerate(english) for v in (t, t.replace("-", "."))}

        def rank(r: StockListing) -> tuple:
            symbol, name = r.symbol.lower(), r.name.lower()
            return (low not in (symbol, name), not (name.startswith(low) or symbol.startswith(low) or order.get(r.symbol) == 0),
                    order.get(r.symbol, len(english)), len(name), symbol)

        return [{"symbol": r.symbol, "name": r.name, "market": r.market, "type": r.security_type}
                for r in sorted(rows, key=rank)[:limit]]
