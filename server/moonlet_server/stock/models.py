"""주식 새 표(AR-56 1절). 기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76). 시각은 시간대 없는 UTC."""

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, LargeBinary, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class StockCredential(Base):
    """사람마다 증권 키 하나(AES-256-GCM 암호문). 계좌번호는 두지 않고 토스가 준 account_seq만 둔다."""

    __tablename__ = "stock_credentials"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    # 바꿀 때마다 커진다. 처음 값이 epoch 초라서, 지우고 다시 등록해도 옛 번호가 되살아나지 않는다(옛 토큰·옛 초안을 가른다).
    ver: Mapped[int] = mapped_column(BigInteger)
    kek_id: Mapped[str] = mapped_column(String(16))  # 어느 열쇠로 잠갔나(열쇠의 해시 앞자리)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ct: Mapped[bytes] = mapped_column(LargeBinary)
    account_seq: Mapped[int] = mapped_column(BigInteger)
    verified_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class StockOrder(Base):
    """주문 하나(매수·매도·취소). 보낼 것과 보일 것을 만들 때 얼리고 그 뒤 고치지 않는다 — 바뀌는 것은 상태와 결과 칸뿐이다(AR-56 6절).

    waiting → sending → accepted | rejected | not_sent | unknown. 그 밖의 끝: canceled(버림·키 교체·정지) · expired · closed(unknown을 본인이 풂)
    """

    __tablename__ = "stock_orders"
    __table_args__ = (
        UniqueConstraint("user_id", "client_order_id"),
        # 같은 주문의 진행 중 취소는 하나만 — 취소 API에는 멱등 키가 없다
        Index("uq_stock_orders_cancel", "user_id", "orig_order_id", unique=True,
              sqlite_where=text("kind = 'cancel' AND status IN ('waiting', 'sending', 'unknown')")),
        {"sqlite_autoincrement": True},  # 지운 번호를 다시 쓰지 않는다(서명이 번호에 묶인다)
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # ---- 얼린 칸(digest에 들어간다) ----
    kind: Mapped[str] = mapped_column(String(8))  # buy | sell | cancel | modify(가격 정정, LEADER-1354)
    account_seq: Mapped[int] = mapped_column(BigInteger)
    cred_ver: Mapped[int] = mapped_column(BigInteger)
    client_order_id: Mapped[str | None] = mapped_column(String(36))  # 토스의 멱등 키. 취소에는 없다
    orig_order_id: Mapped[str | None] = mapped_column(String(200))  # 취소·정정할 토스 주문 번호
    body: Mapped[str] = mapped_column(Text)  # 토스에 보낼 JSON 글자 그대로
    view: Mapped[str] = mapped_column(Text)  # 확인할 때 보일 값(이름·통화·예상 금액·경고) JSON
    nonce: Mapped[str] = mapped_column(String(64))  # 취소에도 있다 — 없으면 취소 서명을 다시 쓸 수 있다(AR-57)
    expires_ms: Mapped[int] = mapped_column(BigInteger)
    digest: Mapped[str] = mapped_column(String(64))  # 위 칸들의 SHA-256. 확인할 때는 이 칸을 믿지 않고 다시 계산한다
    # ---- 찾기·상태·결과 ----
    symbol: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    created_ms: Mapped[int] = mapped_column(BigInteger)
    sent_ms: Mapped[int | None] = mapped_column(BigInteger)
    done_ms: Mapped[int | None] = mapped_column(BigInteger)
    approver_id: Mapped[int | None]  # 어느 열쇠로 확인했나(AR-57). 외래 키 없음
    toss_order_id: Mapped[str | None] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(60))
    http_status: Mapped[int | None]
    detail: Mapped[str | None] = mapped_column(Text)  # 거절에 딸린 값(다시 열리는 때·호가 단위) JSON


class StockApprover(Base):
    """주문을 확인할 수 있는 휴대폰 하나(AR-57 6절). 비밀 열쇠는 휴대폰 칩 밖으로 나오지 않고 여기에는 공개 열쇠만 있다.

    mac이 맞는 행만 쓴다 — DB 파일에 자기 공개 열쇠를 끼워 넣어도 소용없다. device_id에 외래 키를 걸지 않는 것은 다른 가족이
    같은 기기 번호로 등록하면 devices의 주인이 바뀌어 이 행이 엉뚱하게 지워질 수 있어서다.
    """

    __tablename__ = "stock_approvers"
    __table_args__ = (
        UniqueConstraint("user_id", "device_id"),
        {"sqlite_autoincrement": True},  # 지운 번호를 다시 쓰지 않는다(서명이 번호에 묶인다)
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(40))
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    mac: Mapped[bytes] = mapped_column(LargeBinary)
    created_ms: Mapped[int] = mapped_column(BigInteger)
    used_ms: Mapped[int | None] = mapped_column(BigInteger)


class StockMandate(Base):
    """노바 전략 위임장 하나(집주인 지시 LEADER-1141, 명세 UX-334 2단계). 한도 칸은 만들 때 얼리고 그 뒤 고치지 않는다 —
    서명할 글(mandates.mandate_text)이 이 칸들로만 만들어지고, 검사기가 주문마다 다시 만들어 서명과 맞댄다.

    draft(서명 대기) → active(진행 중) → ended(end_reason: expired · revoked · done · discarded · lapsed)
    """

    __tablename__ = "stock_mandates"
    __table_args__ = ({"sqlite_autoincrement": True},)  # 지운 번호를 다시 쓰지 않는다(서명이 번호에 묶인다)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # ---- 얼린 칸(서명할 글에 들어간다) ----
    symbol: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    sides: Mapped[str] = mapped_column(String(8))  # sell(매도만) | both(매수·매도)
    max_quantity: Mapped[int] = mapped_column(BigInteger)  # 합계 최대 주 수
    price_min: Mapped[str | None] = mapped_column(String(30))  # 주당 하한(원). 없으면 None
    price_max: Mapped[str | None] = mapped_column(String(30))
    day_count: Mapped[int] = mapped_column(BigInteger)
    day_amount: Mapped[str] = mapped_column(String(30))  # 하루 최대 금액(원)
    starts_ms: Mapped[int] = mapped_column(BigInteger)
    ends_ms: Mapped[int] = mapped_column(BigInteger)
    said: Mapped[str] = mapped_column(Text)  # 사람 말 원문
    sign_by_ms: Mapped[int] = mapped_column(BigInteger)  # 이때까지 서명하지 않으면 저절로 버려진다(24시간)
    # ---- 상태·서명 ----
    status: Mapped[str] = mapped_column(String(8), index=True)
    end_reason: Mapped[str | None] = mapped_column(String(16))
    created_ms: Mapped[int] = mapped_column(BigInteger)
    signed_ms: Mapped[int | None] = mapped_column(BigInteger)
    ended_ms: Mapped[int | None] = mapped_column(BigInteger)
    approver_id: Mapped[int | None]  # 서명한 휴대폰 열쇠 번호(stock_approvers.id). 외래 키 없음 — 해제되면 검사기가 거절한다
    sig: Mapped[str | None] = mapped_column(String(200))
    last_slot: Mapped[str | None] = mapped_column(String(20))  # 실행기가 마지막으로 깨운 30분 칸(KST "2026-11-27T09:30")
    last_note: Mapped[str | None] = mapped_column(Text)  # 마지막 판단 한 줄(쉼 이유·검사기 거절)


class StockMandateCurrency(Base):
    """위임장의 통화(미국 종목 위임장, 집주인 지시 LEADER-1354 7번). 줄이 없으면 KRW — 그 전에 만든 위임장은 모두 국내라
    stock_mandates 표에 열을 더하지 않고 새 표에 둔다(재시작 때 빈 표만 생긴다, UP-76). 만들 때 함께 적고 고치지 않는다(얼린 칸 — 서명할 글에 들어간다)."""

    __tablename__ = "stock_mandate_currencies"

    mandate_id: Mapped[int] = mapped_column(ForeignKey("stock_mandates.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    currency: Mapped[str] = mapped_column(String(8))  # USD(국내 KRW는 줄을 두지 않는다)


class StockMandateOrder(Base):
    """위임장으로 낸 주문 하나(stock_orders 한 줄에 잇는다). 검사기가 누적·하루 한도를 셀 때 쓴다."""

    __tablename__ = "stock_mandate_orders"

    order_id: Mapped[int] = mapped_column(ForeignKey("stock_orders.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    mandate_id: Mapped[int] = mapped_column(ForeignKey("stock_mandates.id", ondelete="CASCADE"), index=True)
    side: Mapped[str] = mapped_column(String(8))  # buy | sell | cancel
    quantity: Mapped[int] = mapped_column(BigInteger)
    price: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(Text, default="")  # 노바가 적은 이유 한 줄
    created_ms: Mapped[int] = mapped_column(BigInteger)
    filled: Mapped[str] = mapped_column(String(30), default="0")  # 체결된 수량(토스 조회로 채운다)
    avg_price: Mapped[str | None] = mapped_column(String(30))
    closed: Mapped[bool] = mapped_column(default=False)  # 토스 주문이 끝났다(다 체결·취소·만료)


class StockWatch(Base):
    """관심 종목 하나(집주인 지시 LEADER-1356, 결정 UP-406 A). 사람마다 10개까지 — 보유 종목은 따로 세고 늘 토론한다(stock/ai_agent.py)."""

    __tablename__ = "stock_watchlist"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    market: Mapped[str] = mapped_column(String(2))  # KR(국내 6자리 코드) | US(미국 티커)
    name: Mapped[str] = mapped_column(String(200))
    added_at: Mapped[datetime]
    added_by: Mapped[str] = mapped_column(String(8))  # nova | screen


class StockReport(Base):
    """AI 리포트 하나(LEADER-1356) — 9시 아침 정리(brief) · 찬반 토론(debate). 30일 보관.

    (user_id, kind, market, symbol, day)이 유일 — 같은 날 같은 시장은 두 번 돌지 않는다. SQLite의 유일 제약은 NULL끼리 겹치지 않으므로
    '빈 칸'은 NULL 대신 ""다: 아침 정리는 market "", 시장 하나의 토론 묶음(상태·순서·푸시 여부)은 symbol "".
    """

    __tablename__ = "stock_reports"
    __table_args__ = (UniqueConstraint("user_id", "kind", "market", "symbol", "day"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # brief | debate
    market: Mapped[str] = mapped_column(String(2))  # KR | US | ""(아침 정리)
    symbol: Mapped[str] = mapped_column(String(32))  # 종목 코드 | ""(묶음·아침 정리)
    day: Mapped[str] = mapped_column(String(10), index=True)  # 한국 날짜 YYYY-MM-DD
    body: Mapped[str] = mapped_column(Text)  # JSON
    created_at: Mapped[datetime]


class StockPriceAlert(Base):
    """가격 알림 하나(집주인 지시 LEADER-1354 8번, UP-402 안 C). 알림만이다 — 주문·자동 매도는 없다(UP-352).

    kind: above(목표가 이상) · below(손절가 이하) · day_move(하루 등락률 ±value%). above·below는 한 번 울리면 꺼지고,
    day_move는 그 시장 거래일에 한 번만 울리고 켜진 채 남는다.
    """

    __tablename__ = "stock_price_alerts"
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    market: Mapped[str] = mapped_column(String(16))
    currency: Mapped[str] = mapped_column(String(8))  # KRW | USD — 값(value)의 단위. day_move는 %
    kind: Mapped[str] = mapped_column(String(8))
    value: Mapped[str] = mapped_column(String(30))
    enabled: Mapped[bool] = mapped_column(default=True)
    created_ms: Mapped[int] = mapped_column(BigInteger)
    fired_ms: Mapped[int | None] = mapped_column(BigInteger)  # 마지막으로 울린 때


class StockScheduleSetting(Base):
    """보유 종목 일정의 하루 전 알림 설정(LEADER-1354 10번, UP-403 알림 P) — 사람마다 한 줄. 줄이 없으면 켜짐.
    sent_day: 마지막으로 하루 전 알림을 보낸 한국 날짜(서버가 다시 켜져도 같은 날 두 번 보내지 않는다)."""

    __tablename__ = "stock_schedule_settings"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    remind: Mapped[bool] = mapped_column(default=True)
    sent_day: Mapped[str | None] = mapped_column(String(10))


class StockListing(Base):
    """종목 이름 검색용 전체 목록. 시장마다 하루 한 번 통째로 바꿔 넣는다. 누구의 것도 아닌 공개 정보다."""

    __tablename__ = "stock_listings"
    __table_args__ = (Index("ix_stock_listings_name", "name"),)

    market: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    security_type: Mapped[str] = mapped_column(String(32), default="")
    fetched_at: Mapped[datetime]
