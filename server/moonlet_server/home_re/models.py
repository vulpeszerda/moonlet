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


# ---- 3단계: 정책 영향 알림(DV-16925) — 새 빈 표 둘(UP-76) ----


class HomePolicy(Base):
    """브리핑 '부동산' 관점 이슈 하나를 AI가 판정한 결과(이슈마다 한 줄 — 다시 판정하지 않는다).
    change = 세법·대출 규제 변경. 원문은 두지 않고 제목·요약·링크만(UX-462)."""

    __tablename__ = "home_re_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(Integer, unique=True)  # news_issues.id(브리핑 묶음 = 같은 개정 기사 여럿)
    change: Mapped[bool] = mapped_column(Boolean, default=False)
    title: Mapped[str] = mapped_column(String(512))
    summary: Mapped[str | None] = mapped_column(String(512))
    url: Mapped[str | None] = mapped_column(String(2048))
    seen_at: Mapped[datetime]  # 이슈가 처음 잡힌 때(UTC) — 화면의 날짜
    judged_at: Mapped[datetime] = mapped_column(default=utcnow)


class HomePolicyCheck(Base):
    """개정 하나 × 대장이 있는 사람 하나: 그 사람 세금에 반영됐나.
    state: pending(아직 다시 계산 안 함 — 하루 한도로 밀림 포함) · same(다시 계산했는데 금액 그대로 = '계산 반영 전') · changed(금액이 바뀜).
    checked_at은 자동 다시 계산을 한 때 — 한 번의 다시 계산이 그 사람의 열린 줄을 함께 적으므로 (사람, checked_at) 쌍이 한 번이다."""

    __tablename__ = "home_re_policy_checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("home_re_policies.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(8), default="pending")
    before_won: Mapped[int | None] = mapped_column(Integer)
    after_won: Mapped[int | None] = mapped_column(Integer)
    checked_at: Mapped[datetime | None]
    changed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
