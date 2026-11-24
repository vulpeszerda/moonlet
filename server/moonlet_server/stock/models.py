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
    kind: Mapped[str] = mapped_column(String(8))  # buy | sell | cancel
    account_seq: Mapped[int] = mapped_column(BigInteger)
    cred_ver: Mapped[int] = mapped_column(BigInteger)
    client_order_id: Mapped[str | None] = mapped_column(String(36))  # 토스의 멱등 키. 취소에는 없다
    orig_order_id: Mapped[str | None] = mapped_column(String(200))  # 취소할 토스 주문 번호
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


class StockListing(Base):
    """종목 이름 검색용 전체 목록. 시장마다 하루 한 번 통째로 바꿔 넣는다. 누구의 것도 아닌 공개 정보다."""

    __tablename__ = "stock_listings"
    __table_args__ = (Index("ix_stock_listings_name", "name"),)

    market: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    security_type: Mapped[str] = mapped_column(String(32), default="")
    fetched_at: Mapped[datetime]
