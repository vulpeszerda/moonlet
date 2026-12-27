"""배포 대기 변경(LEADER-533): 마지막 앱 게시 뒤 main에 머지됐지만 아직 기기에 나가지 않은 클라이언트 커밋.

moonlet tf(DV)는 클라이언트 머지를 바로 배포하지 않고 30분 조용할 때 묶어 배포한다(DV-261). 그 사이 쌓인 것을
'배포 상태' 화면이 보이고, 집주인은 '지금 배포'로 기다리지 않고 바로 배포한다(ui/screens/releases.py).

기준은 DV의 배포 판단(dvops.py release-due)과 같다:
  - 릴리스 플랫폼(android·desktop=macOS·windows)마다 마지막 게시 = 그 버전 파일(VERSION_FILES)을 바꾼 마지막 커밋
    (배포 스크립트가 올린 버전 PR). Mac·Windows는 같은 코드(`client/apps/desktop`)를 따로 게시한다(LEADER-551).
  - 그 뒤 그 앱 코드·`client/shared`를 바꾼 커밋(시험 코드만 바꾼 것은 뺀다. Android는 PC_ONLY만 바꾼 것도 뺀다).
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
from typing import Callable

log = logging.getLogger(__name__)

APPS = {"android": "Android", "desktop": "데스크톱(Mac)", "windows": "데스크톱(Windows)"}
SOURCES = {"android": "android", "desktop": "desktop", "windows": "desktop"}  # 릴리스 플랫폼 → client/apps/<앱>
MAC_FILE = "client/apps/desktop/version.properties"
VERSION_FILES = {"android": "client/apps/android/version.properties", "desktop": MAC_FILE,
                 "windows": "client/apps/desktop/version-windows.properties"}
# PC 계산 작업 — 공용 코드에 있지만 데스크톱 앱만 켠다. 이것만 바뀌었으면 Android를 배포하지 않는다(scripts/release-now.sh와 같게)
PC_ONLY = "client/shared/core/src/commonMain/kotlin/com/stellaforge/moonlet/core/compute"
FETCH_SECONDS = 60
GIT_TIMEOUT = 15


def _paths(platform: str) -> list[str]:
    # 버전 파일만 바꾼 커밋(버전 PR, Windows 파일을 만든 커밋)은 앱에 실리는 변경이 아니다
    paths = [f"client/apps/{SOURCES[platform]}", "client/shared", ":(exclude,glob)**/src/*Test/**",
             ":(exclude,glob)client/apps/*/version*.properties"]
    return paths + [f":(exclude,glob){PC_ONLY}/**"] if platform == "android" else paths


@dataclass(frozen=True)
class Change:
    sha: str
    subject: str
    merged_at: float
    apps: tuple[str, ...]


Git = Callable[..., str]


def last_release(git: Git, platform: str, ref: str = "origin/main") -> str:
    """ref에서 그 플랫폼을 마지막으로 게시한 커밋(없으면 ""). Windows 버전 파일은 Mac과 나눌 때(LEADER-551) 새로 생겼다 —
    만든 커밋 말고는 아직 바뀐 적이 없으면, 나누기 전 두 OS가 함께 쓰던 Mac 버전 파일의 그 시점 마지막 게시를 쓴다."""
    file = VERSION_FILES[platform]
    if platform == "windows" and not git("log", "-1", "--format=%H", "--diff-filter=M", ref, "--", file).strip():
        added = git("log", "-1", "--format=%H", "--diff-filter=A", ref, "--", file).strip()
        return git("log", "-1", "--format=%H", added or ref, "--", MAC_FILE).strip()
    return git("log", "-1", "--format=%H", ref, "--", file).strip()


def changes_between(git: Git, platform: str, base: str, head: str) -> list[Change]:
    """base 뒤 head까지 그 플랫폼 앱에 실리는 변경(최신순). '배포 상태'의 아직 안 나간 변경과 버전별 들어간 변경
    (게시 때 기록 · 지난 버전 다시 계산, LEADER-970)이 모두 이것 하나로 센다 — 두 화면이 어긋나지 않게."""
    out = git("log", "--format=%H%x00%ct%x00%s", f"{base}..{head}", "--", *_paths(platform))
    rows = [line.split("\x00", 2) for line in out.splitlines()]
    return [Change(sha, subject, float(ts), (platform,)) for sha, ts, subject in rows]


def _version_commits(git: Git, file: str, ref: str, diff_filter: str = "") -> list[tuple[str, str]]:
    """ref에서 그 버전 파일의 versionCode·versionName을 바꾼 커밋(최신순) → [(커밋, 그때 versionName)].
    파일이 몇 줄뿐이라 앞뒤 줄을 넉넉히 받아, versionName이 그대로인 커밋(같은 이름 다시 게시)도 그 이름으로 센다."""
    args = ["log", "--first-parent", "--format=%x00%H", "-p", "--unified=20"]
    out = git(*args, *([f"--diff-filter={diff_filter}"] if diff_filter else []), ref, "--", file)
    found = []
    for block in out.split("\x00")[1:]:
        sha, _, diff = block.partition("\n")
        lines = diff.splitlines()
        if not any(ln.startswith(("+versionCode=", "+versionName=")) for ln in lines):
            continue
        name = next((ln.split("=", 1)[1].strip() for ln in lines if ln.startswith(("+versionName=", " versionName="))), None)
        if name:
            found.append((sha.strip(), name))
    return found


def past_versions(git: Git, platform: str, ref: str = "origin/main",
                  between: Callable[[str, str, str], list[Change]] | None = None) -> dict[str, list[Change]]:
    """지난 버전마다 들어간 변경을 버전 파일(VERSION_FILES) 커밋 사이 범위로 다시 센다(LEADER-970).
    맞출 수 없는 버전은 넣지 않는다: 가장 오래된 버전(앞 기준이 없음), 같은 versionName이 두 번 나온 버전.
    Windows는 last_release와 같게, 나누기 전에는 Mac 버전 파일 커밋을 잇는다."""
    file = VERSION_FILES[platform]
    if platform == "windows":
        added = git("log", "-1", "--format=%H", "--diff-filter=A", ref, "--", file).strip()
        seq = _version_commits(git, file, ref, "M") + (_version_commits(git, MAC_FILE, added) if added else [])
    else:
        seq = _version_commits(git, file, ref)
    names = [n for _, n in seq]
    between = between or (lambda p, b, h: changes_between(git, p, b, h))
    return {name: between(platform, seq[i + 1][0], sha)
            for i, (sha, name) in enumerate(seq[:-1]) if names.count(name) == 1}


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
        self._ranges: dict[tuple[str, str, str], list[Change]] = {}  # past()가 센 (플랫폼, 앞 커밋, 이 커밋) → 변경
        self._past: dict[str, tuple[float, dict[str, list[Change]]]] = {}  # 플랫폼 → (센 때의 _fetched_at, 결과)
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
        return last_release(self._git, platform)

    def past(self, platform: str) -> dict[str, list[Change]]:
        """지난 버전 → 들어간 변경(past_versions, 마지막으로 fetch한 origin/main 기준). 저장소가 없거나 git이 실패하면 {}.
        범위(앞 버전 커밋..이 버전 커밋)는 바뀌지 않으니 한 번 센 범위는 기억해, main이 움직여도 새 버전 몫만 센다."""
        if self.repo is None:
            return {}
        cached = self._past.get(platform)
        if cached and cached[0] == self._fetched_at:  # 마지막 fetch 뒤 그대로면 git을 다시 돌리지 않는다
            return cached[1]
        def between(p: str, base: str, head: str) -> list[Change]:
            key = (p, base, head)
            if key not in self._ranges:
                self._ranges[key] = changes_between(self._git, p, base, head)
            return self._ranges[key]
        try:
            stamp = self._fetched_at
            result = past_versions(self._git, platform, between=between)
            self._past[platform] = (stamp, result)
            return result
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as e:
            log.warning("지난 버전 변경 목록을 읽지 못함(%s): %s", platform, e)
            return {}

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
        threading.Thread(target=self._refresh_in_background, args=(True,), daemon=True).start()

    def _refresh_in_background(self, with_past: bool = False) -> None:
        try:
            self.refresh()
            if with_past:  # 버전 상세의 지난 버전 범위도 미리 센다(처음 한 번은 버전 수만큼 git log)
                for app in APPS:
                    self.past(app)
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
            for c in changes_between(self._git, app, last, "origin/main"):
                old = found.get(c.sha)
                found[c.sha] = Change(c.sha, c.subject, c.merged_at, (old.apps if old else ()) + (app,))
        return sorted(found.values(), key=lambda c: c.merged_at, reverse=True)

    @staticmethod
    def of(queue: Queue, platform: str) -> list[Change]:
        """그 플랫폼에 아직 안 나간 변경만(최신순)."""
        return [c for c in queue.changes if platform in c.apps]
