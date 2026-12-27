from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    # hide_parameters: 오류 문구에 넣으려던 값이 실려 로그·Sentry로 나가지 않게(DV-1788)
    engine = create_engine(url, connect_args={"check_same_thread": False}, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


class Database:
    def __init__(self, url: str):
        self.engine = make_engine(url)
        self._sessionmaker = sessionmaker(self.engine, expire_on_commit=False)

    def create_all(self) -> None:
        from . import models  # noqa: F401  (테이블 등록)
        from .news import models as news_models  # noqa: F401  (브리핑 새 표, LEADER-987)
        from .stock import models as stock_models  # noqa: F401  (주식 새 표, LEADER-1081)
        from .people import models as people_models  # noqa: F401  (생일·기념일 새 표, LEADER-1344)
        from .home_re import models as home_re_models  # noqa: F401  (우리 집 부동산 새 표, LEADER-1434)
        from .home_re import watch_models as home_re_watch_models  # noqa: F401  (관심 단지·주간 브리핑 새 표, DV-16926)
        from .novel import models as novel_models  # noqa: F401  (소설 읽던 자리 새 표, LEADER-1507)

        Base.metadata.create_all(self.engine)

    def open(self) -> Session:
        return self._sessionmaker()

    def session(self) -> Iterator[Session]:
        """FastAPI 의존성용 제너레이터."""
        with self.open() as session:
            yield session
