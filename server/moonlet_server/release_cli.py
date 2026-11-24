"""릴리스 게시 CLI. 배포 스크립트(scripts/release-android.sh, release-desktop.sh)가 호출한다.

uv run python -m moonlet_server.release_cli android path/to/app.apk \
    --version-code 2 --version-name 0.1.1 --notes "변경 내용" [--mandatory] [--no-announce]
"""

import argparse
import subprocess
import sys
from pathlib import Path

import httpx
from sqlalchemy import select

from . import release_signing, secret_store
from .config import get_settings
from .db import Database
from .models import User
from .release_queue import changes_between, last_release
from .releases import PLATFORMS, Release, ReleaseStore
from .security import issue_session_token


def _owner_token(settings) -> str:
    """집주인(Captain) 명의의 짧은 수명 토큰으로 announce API를 호출한다."""
    db = Database(settings.database_url)
    with db.open() as session:
        owner = session.scalar(select(User).where(User.is_owner.is_(True)))
    if owner is None:
        raise SystemExit("집주인 계정이 없습니다(MOONLET_OWNER_EMAIL 확인)")
    return issue_session_token(owner.id, settings.jwt_secret, ttl_days=1)


def record_changes(store: ReleaseStore, repo: Path, release: Release) -> None:
    """이 버전에 들어간 변경 = 마지막 게시(버전 파일 커밋) 뒤 빌드한 HEAD까지 — '배포 상태'의 아직 안 나간 변경과 같은 계산.
    버전 파일은 게시 뒤에야 올리므로 HEAD에는 아직 앞 게시가 마지막이다. 못 세면 경고만 — 게시는 이미 끝났다(상세는 '기록 없음')."""
    def git(*a: str) -> str:
        p = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.strip()[:200])
        return p.stdout
    try:
        head = git("rev-parse", "HEAD").strip()
        base = last_release(git, release.platform, "HEAD")
        if not base:
            raise RuntimeError("앞 게시 커밋을 찾지 못함")
        changes = [{"sha": c.sha, "subject": c.subject, "merged_at": c.merged_at}
                   for c in changes_between(git, release.platform, base, head)]
        store.record_changes(release.platform, release.version_code, release.version_name, head, changes)
        print(f"들어간 변경 {len(changes)}개 기록")
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as e:
        print(f"경고: 들어간 변경을 기록하지 못함(게시는 끝남): {e}", file=sys.stderr)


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
    parser.add_argument("--repo", type=Path, help="빌드한 체크아웃 — 그 HEAD로 이 버전에 들어간 변경을 기록한다(LEADER-970)")
    args = parser.parse_args(argv)

    settings = get_settings()
    signer = None
    if args.platform in release_signing.SIGNED_PLATFORMS:
        # 키를 먼저 꺼낸다 — 없으면 파일을 올리기 전에 멈춘다(서명 없는 게시본은 새 데스크톱 앱이 설치하지 않는다, issue #826).
        try:
            key = release_signing.load_key()
        except (release_signing.SigningError, secret_store.SecretError) as e:
            print(f"✘ {e}", file=sys.stderr)
            return 1
        signer = lambda platform, code, sha256: release_signing.sign(key, platform, code, sha256)  # noqa: E731
    release = ReleaseStore(settings.releases_dir).publish(
        args.platform,
        args.artifact,
        version_code=args.version_code,
        version_name=args.version_name,
        notes=args.notes,
        mandatory=args.mandatory,
        signer=signer,
    )
    signed = " 서명함" if release.signature else ""
    print(f"게시 완료: {release.platform} {release.version_name} ({release.version_code}) sha256={release.sha256[:12]}…{signed}")
    if args.repo:
        record_changes(ReleaseStore(settings.releases_dir), args.repo, release)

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
