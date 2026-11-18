"""배포 대기 변경(LEADER-533): 마지막 앱 게시 뒤 main에 머지됐지만 아직 기기에 나가지 않은 클라이언트 커밋.

moonlet tf(DV)는 클라이언트 머지를 바로 배포하지 않고 30분 조용할 때 묶어 배포한다(DV-261). 그 사이 쌓인 것을
'배포 상태' 화면이 보이고, 집주인은 '지금 배포'로 기다리지 않고 바로 배포한다(ui/screens/releases.py).

기준은 DV의 배포 판단(dvops.py release-due)과 같다:
  - 릴리스 플랫폼(android·desktop=macOS·windows)마다 마지막 게시 = 그 버전 파일(VERSION_FILES)을 바꾼 마지막 커밋
    (배포 스크립트가 올린 버전 PR). Mac·Windows는 같은 코드(`client/apps/desktop`)를 따로 게시한다(LEADER-551).
  - 그 뒤 그 앱 코드·`client/shared`를 바꾼 커밋(시험 코드만 바꾼 것은 뺀다).
운영 서버는 배포 클론(`~/srv/moonlet/app`)에서 돈다. 서버 반영은 서버 PR이 있을 때만 하므로 클론의 origin/main은
클라이언트만 바꾼 머지를 모른다. 그래서 `git fetch origin main`(원격 추적 ref만 바꾸고 작업 트리·브랜치는 그대로)으로 맞추고,
FETCH_SECONDS 안에는 다시 하지 않는다. fetch가 실패하면 마지막으로 아는 origin/main으로 보이고 그렇다고 알린다.

센 결과는 그 origin/main 커밋과 함께 캐시한다(issue #498 — 열 때마다 git을 여러 번 돌려 p95 5.5초였다).
화면은 캐시만 읽고, FETCH_SECONDS가 지났으면 fetch·다시 세기를 뒤에서 띄운다(그 열기는 직전 목록, 다음 열기부터 새 목록).
서버가 켜질 때 뒤에서 한 번 채워 두고(warm, issue #708), 그 전에 열었을 때와 '지금 배포'(pending(wait=True))만 그 자리에서 센다.
"""

import logging
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

APPS = {"android": "Android", "desktop": "데스크톱(Mac)", "windows": "데스크톱(Windows)"}
SOURCES = {"android": "android", "desktop": "desktop", "windows": "desktop"}  # 릴리스 플랫폼 → client/apps/<앱>
MAC_FILE = "client/apps/desktop/version.properties"
VERSION_FILES = {"android": "client/apps/android/version.properties", "desktop": MAC_FILE,
                 "windows": "client/apps/desktop/version-windows.properties"}
FETCH_SECONDS = 60
GIT_TIMEOUT = 15


def _paths(platform: str) -> list[str]:
    # 버전 파일만 바꾼 커밋(버전 PR, Windows 파일을 만든 커밋)은 앱에 실리는 변경이 아니다
    return [f"client/apps/{SOURCES[platform]}", "client/shared", ":(exclude,glob)**/src/*Test/**",
            ":(exclude,glob)client/apps/*/version*.properties"]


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
        self._lock = threading.Lock()  # 플래그만 — 네트워크를 기다리며 쥐지 않는다
        # fetch는 한 번에 하나. _lock과 나눠, 뒤에서 fetch(약 5초)가 도는 동안 화면 열기가 기다리지 않게 한다(LEADER-812)
        self._fetch_lock = threading.Lock()
        self._fetched_at = 0.0
        self._fetch_ok = True
        self._cache: tuple[str, Queue] | None = None  # (센 기준 origin/main 커밋, 결과)
        self._refreshing = False
        # 플랫폼마다 집주인이 '지금 배포'를 누른 (시각, 강제 업데이트) — 서버 메모리에만(재시작하면 잊는다)
        self.requested: dict[str, tuple[float, bool]] = {}
        # 집주인이 '강제 업데이트로 배포'를 켜 둔 플랫폼(기본은 꺼짐). 배포를 요청하면 다시 꺼진다.
        self.forced: set[str] = set()

    def _git(self, *args: str) -> str:
        p = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.strip()[:200])
        return p.stdout

    def _fetch(self) -> bool:
        with self._fetch_lock:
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

    def last_release(self, platform: str) -> str:
        """그 플랫폼을 마지막으로 게시한 커밋(없으면 ""). Windows 버전 파일은 Mac과 나눌 때(LEADER-551) 새로 생겼다 —
        만든 커밋 말고는 아직 바뀐 적이 없으면, 나누기 전 두 OS가 함께 쓰던 Mac 버전 파일의 그 시점 마지막 게시를 쓴다."""
        file = VERSION_FILES[platform]
        if platform == "windows" and not self._git("log", "-1", "--format=%H", "--diff-filter=M", "origin/main", "--", file).strip():
            added = self._git("log", "-1", "--format=%H", "--diff-filter=A", "origin/main", "--", file).strip()
            return self._git("log", "-1", "--format=%H", added or "origin/main", "--", MAC_FILE).strip()
        return self._git("log", "-1", "--format=%H", "origin/main", "--", file).strip()

    def pending(self, wait: bool = False) -> Queue | None:
        """None이면 볼 수 없음(저장소 없음·git 실패). 커밋은 최신순, apps = 그 커밋이 아직 안 나간 플랫폼들
        (이미 그 플랫폼에 게시된 커밋은 그 플랫폼 몫에 들지 않는다 — 화면은 플랫폼별로 나눠 보인다).
        wait=False면 캐시가 있을 때 바로 돌려주고, 낡았으면 뒤에서 새로 센다."""
        if self.repo is None:
            return None
        cached = self._cache
        if cached is None or wait:
            return self.refresh()
        with self._lock:
            start = not self._refreshing and time.monotonic() - self._fetched_at >= FETCH_SECONDS
            self._refreshing = self._refreshing or start
        if start:
            threading.Thread(target=self._refresh_in_background, daemon=True).start()
        return cached[1]

    def warm(self) -> None:
        """서버가 켜질 때 캐시를 뒤에서 한 번 채운다(issue #708 — 재시작 뒤 첫 열기가 fetch를 5~10초 기다렸다).
        다 채우기 전에 열면 지금처럼 그 자리에서 센다(fetch는 한 번에 하나라 겹쳐 돌지 않는다)."""
        if self.repo is None:
            return
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True
        threading.Thread(target=self._refresh_in_background, daemon=True).start()

    def _refresh_in_background(self) -> None:
        try:
            self.refresh()
        finally:
            self._refreshing = False

    def refresh(self) -> Queue | None:
        """fetch(FETCH_SECONDS 안이면 건너뜀) 뒤 origin/main이 캐시와 다를 때만 다시 센다. 실패하면 캐시는 그대로."""
        fetched = self._fetch()
        try:
            head = self._git("rev-parse", "origin/main").strip()
            cached = self._cache
            changes = cached[1].changes if cached and cached[0] == head else self._count()
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as e:
            log.warning("배포 대기 변경을 읽지 못함: %s", e)
            return None
        queue = Queue(changes, fetched)
        self._cache = (head, queue)
        return queue

    def _count(self) -> list[Change]:
        found: dict[str, Change] = {}
        for app in APPS:
            last = self.last_release(app)
            if not last:
                continue
            out = self._git("log", "--format=%H%x00%ct%x00%s", f"{last}..origin/main", "--", *_paths(app))
            for line in out.splitlines():
                sha, ts, subject = line.split("\x00", 2)
                old = found.get(sha)
                found[sha] = Change(sha, subject, float(ts), (old.apps if old else ()) + (app,))
        return sorted(found.values(), key=lambda c: c.merged_at, reverse=True)

    @staticmethod
    def of(queue: Queue, platform: str) -> list[Change]:
        """그 플랫폼에 아직 안 나간 변경만(최신순)."""
        return [c for c in queue.changes if platform in c.apps]
