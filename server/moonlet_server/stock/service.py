"""증권 키 등록·교체·삭제와 토스 조회(AR-56 3·4·5·9·10절). 동기 함수라 부르는 쪽은 스레드에서 부른다.

user_id는 로그인한 사람의 것만 넘긴다. 계좌는 등록할 때 그 키의 계좌 목록에서 고른 account_seq만 쓴다.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import delete, insert, or_, select
from sqlalchemy.exc import IntegrityError

from ..config import Settings
from ..db import Database
from ..models import User, UserStatus
from . import attest, errors
from .approvers import Phones
from .crypto import load_kek, seal, unseal
from .errors import StockError
from .models import StockCredential, StockListing
from .orders import Orders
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
        self.now_ms = now_ms
        self.orders_desk = Orders(self, db, now_ms)  # 주문 엔진. orders()는 토스의 주문 목록 조회다
        self.phones = Phones(settings, db, now_ms, verify)  # 주문용 휴대폰과 지문 서명 검사기(phones.approver)

    def close(self) -> None:
        self._toss.close()
        self._ip_client.close()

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
                  orig_order_id: str | None) -> Sent:
        """주문·취소를 한 번 보낸다. Orders.confirm만 부른다. 토큰까지 막히면 안 나감이고, 401이어도 다시 보내지 않는다."""
        try:
            cred = self._credential(user_id)
            if (cred.ver, cred.account_seq) != (ver, account_seq):
                return Sent("not_sent", "key_changed")
            token = self._token(user_id, cred)
        except StockError as e:
            return Sent("not_sent", e.code, e.status)
        if orig_order_id is not None:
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

    def market_calendar(self, user_id: int, country: str, day: date | None = None) -> dict[str, Any]:
        """장 운영 구간. 미국은 현지 날짜(day)를 꼭 넣는다 — 안 넣으면 오늘이 어느 날인지 문서에 없다."""
        _one_of(country, ("KR", "US"))
        if country == "US" and day is None:
            raise StockError("bad_input", errors.MSG_INPUT)
        params = {"date": day.isoformat() if day else None}
        return as_dict(self._get(user_id, f"/api/v1/market-calendar/{country}", params))

    def exchange_rate(self, user_id: int) -> dict[str, Any]:
        """1달러의 원화 참고 환율(1분마다 바뀜, 실제 거래 환율과 다를 수 있음)."""
        return as_dict(self._get(user_id, "/api/v1/exchange-rate", {"baseCurrency": "USD", "quoteCurrency": "KRW"}))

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
        """이름·코드 일부로 저장된 목록에서 찾는다(토스를 부르지 않음). 코드가 같은 것, 앞이 같은 것, 짧은 이름 차례."""
        self._credential(user_id)
        text = text.strip()
        if not text:
            return []
        with self._db.open() as s:
            rows = s.scalars(select(StockListing).where(or_(
                StockListing.name.icontains(text, autoescape=True), StockListing.symbol.icontains(text, autoescape=True)))).all()
        low = text.lower()

        def rank(r: StockListing) -> tuple:
            symbol, name = r.symbol.lower(), r.name.lower()
            return (low not in (symbol, name), not (name.startswith(low) or symbol.startswith(low)), len(name), symbol)

        return [{"symbol": r.symbol, "name": r.name, "market": r.market, "type": r.security_type}
                for r in sorted(rows, key=rank)[:limit]]
