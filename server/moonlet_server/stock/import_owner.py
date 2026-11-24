"""집주인 키를 한 번 등록하는 명령(UP-312 A, AR-56 10절): `python -m moonlet_server.stock.import_owner`

맥의 기존 키 파일을 읽기만 하고, 앱 등록과 같은 함수(검증 → 암호화 → 저장)를 부른다. 이미 있으면 아무것도 하지 않는다.
값은 인자·출력·로그에 쓰지 않는다. 출력은 성공 여부와 계좌 개수뿐이다.
종료 코드: 0 등록됨 또는 이미 있음 · 1 실패 · 2 계좌가 여럿이라 골라야 함(저장 안 함)
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
from sqlalchemy import select

from ..config import Settings, get_settings
from ..db import Database
from ..models import User
from .errors import StockError
from .service import StockService

KEY_FILE = Path.home() / ".toss-invest.env"
_ID = "TOSSCTL_OPENAPI_KEY"
_SECRET = "TOSSCTL_OPENAPI_SECRET"


def read_key_file(path: Path) -> tuple[str, str] | None:
    """단순 KEY=VALUE 줄. 두 값이 다 있을 때만."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and not name.startswith("#"):
            values[name.strip()] = value.strip()
    return (values[_ID], values[_SECRET]) if values.get(_ID) and values.get(_SECRET) else None


def run(settings: Settings, key_file: Path = KEY_FILE, transport: httpx.BaseTransport | None = None) -> int:
    db = Database(settings.database_url)
    service = StockService(settings, db, transport)
    try:
        with db.open() as s:
            owners = s.scalars(select(User.id).where(User.is_owner)).all()
        if len(owners) != 1:
            print("실패: 집주인 계정을 하나로 정하지 못함")
            return 1
        if service.registered_at(owners[0]) is not None:
            print("이미 등록되어 있어 아무것도 하지 않음")
            return 0
        key = read_key_file(key_file)
        if key is None:
            print("실패: 키 파일에서 두 값을 읽지 못함")
            return 1
        result = service.register(owners[0], *key)
    except StockError as e:
        print(f"실패: {e.code} (HTTP {e.status})")
        return 1
    except Exception as e:  # 예외 글에 값이 섞일 수 있어 종류만 찍는다
        print(f"실패: {type(e).__name__}")
        return 1
    finally:
        service.close()
        db.engine.dispose()
    if not result.saved:
        print(f"저장 안 함: 계좌가 {len(result.accounts)}개라 골라야 함")
        return 2
    print(f"등록됨: 계좌 {len(result.accounts)}개")
    return 0


if __name__ == "__main__":
    sys.exit(run(get_settings()))
