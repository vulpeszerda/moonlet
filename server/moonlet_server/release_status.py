"""배포 상태 기록 CLI. 배포 스크립트(scripts/release-android.sh, release-desktop.sh)가 시작·실패 때 호출해,
'배포 상태' 화면(ui/screens/releases.py)이 플랫폼마다 배포 중·실패와 그 이유를 보이게 한다(LEADER-551).
게시에 성공하면 release_cli(ReleaseStore.publish)가 기록을 지운다.

uv run python -m moonlet_server.release_status android building --version-name 0.1.56
uv run python -m moonlet_server.release_status windows failed --version-name 1.0.46 --reason "Windows 빌드 실패: <url>"

`check --version-code N`은 기록하지 않고, 배포 잠금을 잡은 스크립트가 빌드 전에 부른다(LEADER-617):
그 플랫폼에 이미 N 이상이 게시돼 있으면 종료 6 — 이 체크아웃의 버전 파일이 뒤처졌다(다른 배포가 먼저 냈다).
"""

import argparse
import sys

from .config import get_settings
from .releases import DEPLOY_STATES, PLATFORMS, ReleaseStore

BEHIND = 6


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Moonlet 앱 배포 상태 기록")
    parser.add_argument("platform", choices=sorted(PLATFORMS))
    parser.add_argument("state", choices=(*DEPLOY_STATES, "check"))
    parser.add_argument("--version-name", default="")
    parser.add_argument("--reason", default="")
    parser.add_argument("--version-code", type=int, default=0)
    args = parser.parse_args(argv)
    store = ReleaseStore(get_settings().releases_dir)
    if args.state == "check":
        latest = store.latest(args.platform)
        if latest and latest.version_code >= args.version_code:
            print(f"✘ {args.platform}에 이미 {latest.version_name}(versionCode {latest.version_code})이 게시돼 있어요 — "
                  f"이 체크아웃의 다음 번호 {args.version_code}가 뒤처졌어요(다른 배포가 먼저 냄, 버전 파일 PR을 main에 넣은 뒤 다시)",
                  file=sys.stderr)
            return BEHIND
        return 0
    store.set_status(args.platform, args.state, args.version_name, args.reason[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
