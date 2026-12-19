"""우리 집 부동산 4단계 — 관심 단지와 주간 브리핑 새 표 셋(LEADER-1434, UX-462 → DV-16926).
기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76). 모든 읽기·쓰기는 owner_user_id = 지금 사용자로 거른다.
금액은 만원 정수(계산기 폼과 같은 단위). 뉴스는 요약과 링크만 두고 기사 원문은 저장하지 않는다.
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow


class HomeWatch(Base):
    """관심 단지 한 줄."""

    __tablename__ = "home_re_watches"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(40))  # 단지 이름(예 "잠실 ○○")
    region: Mapped[str] = mapped_column(String(40))  # 시·군·구(예 "서울 송파구")
    area: Mapped[float | None] = mapped_column(Float)  # 전용면적 ㎡
    price: Mapped[int] = mapped_column(Integer)  # 생각하는 매수가(만원)
    con_area: Mapped[bool] = mapped_column(Boolean, default=False)  # 조정대상지역(취득세 중과에 쓴다)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class HomeBrief(Base):
    """단지 하나의 한 주 브리핑(week = 그 주 월요일 'YYYY-MM-DD', 단지·주마다 하나).
    deals: 실거래 줄 [{date, floor, price}] — 실거래 API를 아직 쓰지 않으면 None(화면에서 그 칸을 그리지 않는다).
    news: {"lines": [요약 3줄], "links": [{title, url}], "none": 관련 기사 없음, "error": 요약 실패 글}.
    cost: {"price", "acquisition", "commission", "total"}(원, 못 낸 것은 None) + "calcs"(계산 키 → 결과 — 누르면 계산기 결과 화면)."""

    __tablename__ = "home_re_briefs"
    __table_args__ = (UniqueConstraint("watch_id", "week"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(ForeignKey("home_re_watches.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    week: Mapped[str] = mapped_column(String(10))
    deals: Mapped[list | None] = mapped_column(JSON)
    news: Mapped[dict | None] = mapped_column(JSON)
    cost: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class HomeAutoCalls(Base):
    """자동(예약) 계산 API 호출 수 — 하루(KST 날짜)마다 100회 상한(UX-462: 손 계산과 나눠 쓰는 한도 안에서 자동은 하루 100회)."""

    __tablename__ = "home_re_auto_calls"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0)
