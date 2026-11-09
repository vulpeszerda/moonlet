"""플랫폼별 앱 배포 잠금(집주인 지시 LEADER-617): 같은 앱 배포가 두 개 겹쳐 versionCode가 엉키거나 같은 변경이 두 번 나가지 않게 한다.

잠금은 배포 스크립트(scripts/release-android.sh·release-desktop.sh)가 시작할 때 macOS `lockf(1)`로 잡는다 —
커널 파일 잠금(flock)이라 스크립트가 끝나거나 죽으면 저절로 풀린다(남은 잠금을 치울 일이 없다).
Mac·Windows는 한 스크립트(release-desktop.sh)가 함께 빌드·게시하므로 잠금 하나(desktop)를 같이 쓴다.
서버는 잠금을 잡지 않고 쥐어져 있는지만 본다('지금 배포'를 눌렀을 때 이미 배포 중인지).
'지금 배포'는 scripts/release-now.sh를 서버와 떨어진 프로세스(새 세션)로 띄운다 — 서버가 재시작돼도 배포는 이어 돈다.
"""

import fcntl
import os
import subprocess
from pathlib import Path

LOCKS = {"android": "android", "desktop": "desktop", "windows": "desktop"}  # 릴리스 플랫폼 → 잠금 이름(= 배포 스크립트)


def path(lock_dir: str, platform: str) -> Path:
    return Path(lock_dir).expanduser() / f"release-{LOCKS[platform]}.lock"


def busy(lock_dir: str, platform: str) -> bool:
    """그 플랫폼 배포 스크립트가 지금 잠금을 쥐고 있나. 잠금 파일이 없거나 못 열면 쥐지 않은 것으로 본다."""
    try:
        fd = os.open(path(lock_dir, platform), os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def start(runner: str, lock_dir: str, platform: str, mandatory: bool, notes: str) -> Path:
    """배포 스크립트를 띄우고 기다리지 않는다. 출력은 잠금 폴더의 release-now-<플랫폼>.log(마지막 한 번만 남김)."""
    log_path = Path(lock_dir).expanduser() / f"release-now-{platform}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    args = ["bash", runner, platform, *(["--mandatory"] if mandatory else []), *(["--notes", notes] if notes else [])]
    env = {k: v for k, v in os.environ.items() if k != "MOONLET_RELEASE_LOCKED"}
    env["MOONLET_RELEASE_LOCK_DIR"] = str(Path(lock_dir).expanduser())
    with open(log_path, "w") as log:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env,
                         cwd=str(Path(runner).parent), start_new_session=True)
    return log_path
