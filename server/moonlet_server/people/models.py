"""생일·기념일 새 표 넷(집주인 지시 LEADER-1344, 결정 UP-397, 명세 DV-13627 4절).
기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76).

모든 읽기·쓰기는 owner_user_id = 지금 사용자로 거른다(UP-397 ② — 가족은 각자 자기 목록). 사람을 지우면 날짜·알림 기록이
외래 키 CASCADE로 함께 지워지고, 구성원을 지우면 그 사람의 목록·말투 예시가 함께 지워진다.
시각은 모두 시간대 없는 UTC(SQLite가 시간대를 버린다 — 다른 표와 같다).
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow


class Person(Base):
    """챙길 사람 하나. budget_won이 없으면 선물 후보를 가격대를 섞어 3개 만든다(UP-397 ⑤)."""

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    relation: Mapped[str] = mapped_column(String(30), default="")
    likes: Mapped[str] = mapped_column(String(200), default="")
    budget_won: Mapped[int | None] = mapped_column(Integer)
    memo: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class PersonDate(Base):
    """사람의 날 하나(생일·기념일). 음력이면 해마다 그해 음력 같은 달·날을 양력으로 바꾼다(people/dates.py).
    year는 몇 번째 생일·몇 주년을 셀 때만 쓴다(모르면 비움)."""

    __tablename__ = "people_dates"

    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # birthday | anniversary
    label: Mapped[str] = mapped_column(String(30), default="")  # 생신·생일·결혼기념일 등(화면 제목)
    calendar: Mapped[str] = mapped_column(String(8))  # solar | lunar
    month: Mapped[int] = mapped_column(Integer)
    day: Mapped[int] = mapped_column(Integer)
    leap: Mapped[bool] = mapped_column(Boolean, default=False)  # 음력 윤달 생일
    year: Mapped[int | None] = mapped_column(Integer)


class PeopleTone(Base):
    """말투 예시 — 집주인이 노바에 붙여 넣은 '보낸 메시지' 글 그대로(UP-397 ④). 가족에게 보이지 않는다(owner_user_id로 거름)."""

    __tablename__ = "people_tone"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    relation: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class PeopleReminder(Base):
    """그날(date_id)의 그해(target_year — 음력 날은 음력 해) 선물·초안과 알림 기록. 같은 해에 같은 단계를 두 번 보내지 않는다.
    tried_on: AI로 만들기를 마지막으로 시도한 날(KST, 'YYYY-MM-DD') — 실패하면 다음 날 다시(하루 한 번)."""

    __tablename__ = "people_reminders"

    date_id: Mapped[int] = mapped_column(ForeignKey("people_dates.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    target_year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    gifts: Mapped[list | None] = mapped_column(JSON)  # [{kind, price_range, why}]
    draft: Mapped[str | None] = mapped_column(Text)
    made_at: Mapped[datetime | None]
    tried_on: Mapped[str | None] = mapped_column(String(10))
    sent_d14_at: Mapped[datetime | None]
    sent_d3_at: Mapped[datetime | None]
