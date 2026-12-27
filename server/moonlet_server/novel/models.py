"""소설 읽던 자리 새 표 하나(집주인 지시 LEADER-1507). 기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76).

작품 제목·화 제목은 넣지 않는다. 글은 자리를 다시 찾는 짧은 조각(snip)만 둔다.
"""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class NovelReading(Base):
    """한 사람이 한 작품에서 읽던 자리. n·pos·snip·length는 "n화의 어디"(모든 위치는 앱이 센 글자 수) — 책갈피만 찍었으면 n이 없다.
    글이 고쳐지면 앱이 pos 가까이에서 snip을 찾고, 없으면 pos/length 비율로 간다. pos == length면 그 화를 끝까지 읽은 것이다."""

    __tablename__ = "novel_reading"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    work: Mapped[str] = mapped_column(String(16), primary_key=True)  # 폴더 이름의 해시(store.work_id)
    n: Mapped[int | None] = mapped_column(Integer)
    pos: Mapped[int] = mapped_column(Integer, default=0)
    snip: Mapped[str] = mapped_column(String(80), default="")
    length: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[list] = mapped_column(JSON, default=list)  # 다 읽은 화 번호
    marks: Mapped[list] = mapped_column(JSON, default=list)  # 책갈피 [{n, pos, snip, len}]
    at: Mapped[datetime | None]  # 자리를 마지막으로 고친 때(작품 순서)
