"""우리 집 부동산 새 표 둘(LEADER-1434·1435, UX-462). 기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76).

모든 읽기·쓰기는 owner_user_id = 지금 사용자로 거른다(생일·기념일 people/models.py와 같다). 구성원을 지우면 함께 지워진다.
금액은 모두 만원 정수(계산기 폼과 같은 단위), 날짜는 'YYYYMMDD' 글(계산기 date 칸과 같은 꼴).
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow


class HomeAsset(Base):
    """내 부동산 한 줄. 팔 계획(sell_*)·임대(deposit·rent)는 화면에서 접어 두는 칸이다."""

    __tablename__ = "home_re_assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    price: Mapped[int] = mapped_column(Integer)  # 공시가격(만원)
    acquired: Mapped[str | None] = mapped_column(String(8))  # 취득일 YYYYMMDD
    use: Mapped[str] = mapped_column(String(8), default="live")  # live 거주 | rent 임대 | empty 비어 있음
    city_area: Mapped[bool] = mapped_column(Boolean, default=True)  # 도시지역
    con_area: Mapped[bool] = mapped_column(Boolean, default=False)  # 조정대상지역
    share: Mapped[float] = mapped_column(Float, default=100.0)  # 지분율(%)
    loan: Mapped[int | None] = mapped_column(Integer)  # 대출 잔액(만원, 선택)
    sell_date: Mapped[str | None] = mapped_column(String(8))  # 팔 계획 날짜
    sell_price: Mapped[int | None] = mapped_column(Integer)  # 팔 계획 예상가(만원)
    buy_price: Mapped[int | None] = mapped_column(Integer)  # 취득가(만원) — 양도세 계산에 필요
    deposit: Mapped[int | None] = mapped_column(Integer)  # 임대 보증금(만원)
    rent: Mapped[int | None] = mapped_column(Integer)  # 임대 월세(만원)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class HomeHousehold(Base):
    """우리 집 조건 한 줄(사람마다 하나) + 마지막으로 계산한 세금(taxes)과 계산한 때.
    taxes = {"lines": [세금 줄…], "calcs": {계산 키: {slug, values, summary, tables, basis}}} — 화면을 열 때 API를 다시 부르지 않는다."""

    __tablename__ = "home_re_households"

    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    one_house: Mapped[bool] = mapped_column(Boolean, default=True)  # 1세대 1주택
    age: Mapped[int | None] = mapped_column(Integer)  # 나이(만)
    joint: Mapped[bool] = mapped_column(Boolean, default=False)  # 부부 공동명의
    taxes: Mapped[dict | None] = mapped_column(JSON)
    computed_at: Mapped[datetime | None]
