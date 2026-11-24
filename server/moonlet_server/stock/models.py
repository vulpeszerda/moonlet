"""주식 새 표(AR-56 1절). 기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76). 시각은 시간대 없는 UTC."""

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, LargeBinary, String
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


class StockListing(Base):
    """종목 이름 검색용 전체 목록. 시장마다 하루 한 번 통째로 바꿔 넣는다. 누구의 것도 아닌 공개 정보다."""

    __tablename__ = "stock_listings"
    __table_args__ = (Index("ix_stock_listings_name", "name"),)

    market: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    security_type: Mapped[str] = mapped_column(String(32), default="")
    fetched_at: Mapped[datetime]
