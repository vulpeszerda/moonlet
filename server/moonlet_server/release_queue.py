"""배포 대기 변경(LEADER-533): 마지막 앱 게시 뒤 main에 머지됐지만 아직 기기에 나가지 않은 클라이언트 커밋.

moonlet tf(DV)는 클라이언트 머지를 바로 배포하지 않고 30분 조용할 때 묶어 배포한다(DV-261). 그 사이 쌓인 것을
'배포 상태' 화면이 보이고, 집주인은 '지금 배포'로 기다리지 않고 배포를 요청한다(ui/screens/releases.py).

기준은 DV의 배포 판단(dvops.py release-due)과 같다:
  - 앱마다 마지막 게시 = `client/apps/<앱>/version.properties`를 바꾼 마지막 커밋(배포 스크립트가 올린 버전 PR).
  - 그 뒤 `client/apps/<앱>`·`client/shared`를 바꾼 커밋(시험 코드만 바꾼 것은 뺀다).
운영 서버는 배포 클론(`~/srv/moonlet/app`)에서 돈다. 서버 반영은 서버 PR이 있을 때만 하므로 클론의 origin/main은
클라이언트만 바꾼 머지를 모른다. 그래서 `git fetch origin main`(원격 추적 ref만 바꾸고 작업 트리·브랜치는 그대로)으로 맞추고,
FETCH_SECONDS 안에는 다시 하지 않는다. fetch가 실패하면 마지막으로 아는 origin/main으로 보이고 그렇다고 알린다.
"""

import logging
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

APPS = {"android": "Android", "desktop": "데스크톱"}
FETCH_SECONDS = 60
GIT_TIMEOUT = 15


def _paths(app: str) -> list[str]:
    return [f"client/apps/{app}", "client/shared", ":(exclude,glob)**/src/*Test/**"]


@dataclass(frozen=True)
class Change:
    sha: str
    subject: str
    merged_at: float
    apps: tuple[str, ...]


@dataclass
class Queue:
    changes: list[Change] = field(default_factory=list)
    fetched: bool = True  # False면 fetch가 실패해 마지막으로 아는 main 기준


class ReleaseQueue:
    def __init__(self, repo: str):
        self.repo = Path(repo).expanduser() if repo else None
        self._lock = threading.Lock()
        self._fetched_at = 0.0
        self._fetch_ok = True
        # 집주인이 '지금 배포'를 누른 (시각, moonlet tf 티켓) — 서버 메모리에만(재시작하면 잊는다)
        self.requested: tuple[float, str] | None = None

    def _git(self, *args: str) -> str:
        p = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.strip()[:200])
        return p.stdout

    def _fetch(self) -> bool:
        with self._lock:
            if time.monotonic() - self._fetched_at < FETCH_SECONDS and self._fetched_at:
                return self._fetch_ok
            try:
                self._git("fetch", "--quiet", "origin", "main")
                self._fetch_ok = True
            except (OSError, subprocess.TimeoutExpired, RuntimeError) as e:
                log.warning("배포 대기 변경: git fetch 실패 — 마지막으로 아는 main으로 보임: %s", e)
                self._fetch_ok = False
            self._fetched_at = time.monotonic()
            return self._fetch_ok

    def pending(self) -> Queue | None:
        """None이면 볼 수 없음(저장소 없음·git 실패). 커밋은 최신순, 두 앱에 다 실리면 한 줄."""
        if self.repo is None:
            return None
        fetched = self._fetch()
        try:
            found: dict[str, Change] = {}
            for app in APPS:
                last = self._git("log", "-1", "--format=%H", "origin/main", "--", f"client/apps/{app}/version.properties").strip()
                if not last:
                    continue
                out = self._git("log", "--format=%H%x00%ct%x00%s", f"{last}..origin/main", "--", *_paths(app))
                for line in out.splitlines():
                    sha, ts, subject = line.split("\x00", 2)
                    old = found.get(sha)
                    found[sha] = Change(sha, subject, float(ts), (old.apps if old else ()) + (app,))
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as e:
            log.warning("배포 대기 변경을 읽지 못함: %s", e)
            return None
        return Queue(sorted(found.values(), key=lambda c: c.merged_at, reverse=True), fetched)
