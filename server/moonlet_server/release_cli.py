"""릴리스 게시 CLI. 배포 스크립트(scripts/release-android.sh, release-desktop.sh)가 호출한다.

uv run python -m moonlet_server.release_cli android path/to/app.apk \
    --version-code 2 --version-name 0.1.1 --notes "변경 내용" [--mandatory] [--no-announce]
"""

import argparse
import sys
from pathlib import Path

import httpx
from sqlalchemy import select

from .config import get_settings
from .db import Database
from .models import User
from .releases import PLATFORMS, ReleaseStore
from .security import issue_session_token


def _owner_token(settings) -> str:
    """집주인(Captain) 명의의 짧은 수명 토큰으로 announce API를 호출한다."""
    db = Database(settings.database_url)
    with db.open() as session:
        owner = session.scalar(select(User).where(User.is_owner.is_(True)))
    if owner is None:
        raise SystemExit("집주인 계정이 없습니다(MOONLET_OWNER_EMAIL 확인)")
    return issue_session_token(owner.id, settings.jwt_secret, ttl_days=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Moonlet 앱 릴리스 게시")
    parser.add_argument("platform", choices=sorted(PLATFORMS))
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--version-code", type=int, required=True)
    parser.add_argument("--version-name", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--mandatory", action="store_true")
    parser.add_argument("--no-announce", action="store_true", help="기기 알림을 보내지 않는다")
    parser.add_argument("--server", default="http://127.0.0.1:8790")
    args = parser.parse_args(argv)

    settings = get_settings()
    release = ReleaseStore(settings.releases_dir).publish(
        args.platform,
        args.artifact,
        version_code=args.version_code,
        version_name=args.version_name,
        notes=args.notes,
        mandatory=args.mandatory,
    )
    print(f"게시 완료: {release.platform} {release.version_name} ({release.version_code}) sha256={release.sha256[:12]}…")

    if not args.no_announce:
        try:
            response = httpx.post(
                f"{args.server}/api/app/{args.platform}/announce",
                headers={"Authorization": f"Bearer {_owner_token(settings)}"},
                timeout=10,
            )
            response.raise_for_status()
            print("모든 구성원 기기에 업데이트 알림을 보냈습니다")
        except httpx.HTTPError as e:
            # 게시 자체는 끝났으므로 실패로 처리하지 않는다. 앱은 다음 실행·포그라운드 때 스스로 확인한다.
            print(f"경고: 기기 알림 전송 실패(서버가 꺼져 있나요?): {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
