"""배포 상태 기록 CLI. 배포 스크립트(scripts/release-android.sh, release-desktop.sh)가 시작·실패 때 호출해,
'배포 상태' 화면(ui/screens/releases.py)이 플랫폼마다 배포 중·실패와 그 이유를 보이게 한다(LEADER-551).
게시에 성공하면 release_cli(ReleaseStore.publish)가 기록을 지운다.

uv run python -m moonlet_server.release_status android building --version-name 0.1.56
uv run python -m moonlet_server.release_status windows failed --version-name 1.0.46 --reason "Windows 빌드 실패: <url>"
"""

import argparse
import sys

from .config import get_settings
from .releases import DEPLOY_STATES, PLATFORMS, ReleaseStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Moonlet 앱 배포 상태 기록")
    parser.add_argument("platform", choices=sorted(PLATFORMS))
    parser.add_argument("state", choices=DEPLOY_STATES)
    parser.add_argument("--version-name", default="")
    parser.add_argument("--reason", default="")
    args = parser.parse_args(argv)
    ReleaseStore(get_settings().releases_dir).set_status(args.platform, args.state, args.version_name, args.reason[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
