"""SDUI 기능용 범용 저장소(`Record`) 도우미."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Record, utcnow


def records(session: Session, collection: str) -> list[Record]:
    return list(session.scalars(select(Record).where(Record.collection == collection).order_by(Record.created_at, Record.id)))


def get(session: Session, collection: str, record_id: int) -> Record | None:
    record = session.get(Record, record_id)
    return record if record is not None and record.collection == collection else None


def add(session: Session, collection: str, data: dict[str, Any], created_by_id: int | None = None) -> Record:
    record = Record(collection=collection, data=data, created_by_id=created_by_id)
    session.add(record)
    session.commit()
    return record


def update(session: Session, record: Record, **changes: Any) -> Record:
    # JSON 컬럼은 내부 변경을 감지하지 못하므로 새 dict로 바꿔 끼운다.
    record.data = {**record.data, **changes}
    record.updated_at = utcnow()
    session.commit()
    return record


def delete(session: Session, record: Record) -> None:
    session.delete(record)
    session.commit()
