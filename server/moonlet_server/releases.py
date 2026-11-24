"""앱 릴리스(인앱 업데이트) 저장소.

<releases_dir>/<platform>/
  ├── <version_code>.apk|.dmg
  ├── latest.json   ← 가장 최근 게시본의 메타데이터
  ├── history.jsonl ← 게시할 때마다 한 줄씩 쌓이는 기록(릴리즈 노트 화면, moonlet tf LEADER-418)
  ├── changes.jsonl ← 게시한 버전마다 그 버전에 들어간 머지(sha·제목·머지 시각) 한 줄(버전 상세, LEADER-970).
                      history.jsonl과 따로 둔다 — 옛 줄을 고치지 않고 이 파일만 새로 쌓인다.
  └── status.json   ← 지금 배포 중이거나 마지막 배포가 실패했을 때만(배포 스크립트가 release_status로 남김,
                      '배포 상태' 화면 LEADER-551). 게시에 성공하면 지운다.
"""

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

# 플랫폼 → (파일 확장자, 다운로드 MIME)
PLATFORMS: dict[str, tuple[str, str]] = {
    "android": (".apk", "application/vnd.android.package-archive"),
    "desktop": (".dmg", "application/x-apple-diskimage"),  # macOS 데스크톱 앱(이름은 호환 때문에 desktop)
    "windows": (".msi", "application/x-msi"),  # Windows 데스크톱 앱
}

# 릴리스 플랫폼 → 알림 받을 기기 플랫폼(devices.platform). 데스크톱 앱은 OS와 무관하게 기기 플랫폼이 desktop이다.
DEVICE_PLATFORMS = {"android": "android", "desktop": "desktop", "windows": "desktop"}


@dataclass(frozen=True)
class Release:
    platform: str
    version_code: int
    version_name: str
    sha256: str
    size: int
    notes: str
    mandatory: bool
    published_at: str
    # 데스크톱(desktop·windows)만: "플랫폼·버전·해시"에 대한 Ed25519 서명(base64, release_signing). 옛 게시본은 "".
    signature: str = ""

    @property
    def filename(self) -> str:
        return f"{self.version_code}{PLATFORMS[self.platform][0]}"

    @property
    def media_type(self) -> str:
        return PLATFORMS[self.platform][1]


DEPLOY_STATES = ("building", "failed")


@dataclass(frozen=True)
class DeployStatus:
    """배포 스크립트가 남긴 그 플랫폼의 지금 상태. building = 빌드·게시 중, failed = 마지막 시도가 게시 전에 실패."""
    state: str
    version_name: str
    reason: str
    at: str  # ISO 시각(UTC)


class ReleaseStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _dir(self, platform: str) -> Path:
        if platform not in PLATFORMS:
            raise ValueError(f"지원하지 않는 플랫폼: {platform}")
        return self.root / platform

    def latest(self, platform: str) -> Release | None:
        manifest = self._dir(platform) / "latest.json"
        if not manifest.exists():
            return None
        return Release(**json.loads(manifest.read_text()))

    def history(self, platform: str) -> list[Release]:
        """게시한 순서대로. history.jsonl이 생기기 전 게시본은 latest.json만 있어 그것도 넣는다."""
        path = self._dir(platform) / "history.jsonl"
        rows = [Release(**json.loads(line)) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []
        latest = self.latest(platform)
        if latest and all(r.version_code != latest.version_code for r in rows):
            rows.append(latest)
        return rows

    def changes(self, platform: str) -> dict[str, list[dict]]:
        """versionName → 게시 때 기록한 들어간 변경([{sha, subject, merged_at}], 최신순). 기록이 없는 버전은 없다."""
        path = self._dir(platform) / "changes.jsonl"
        out: dict[str, list[dict]] = {}
        for line in path.read_text().splitlines() if path.exists() else []:
            try:
                row = json.loads(line)
                out[row["version_name"]] = list(row["changes"])
            except (ValueError, KeyError, TypeError):
                continue
        return out

    def record_changes(self, platform: str, version_code: int, version_name: str, head: str, changes: list[dict]) -> None:
        target_dir = self._dir(platform)
        target_dir.mkdir(parents=True, exist_ok=True)
        row = {"version_code": version_code, "version_name": version_name, "head": head, "changes": changes}
        with (target_dir / "changes.jsonl").open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def status(self, platform: str) -> DeployStatus | None:
        path = self._dir(platform) / "status.json"
        try:
            return DeployStatus(**json.loads(path.read_text()))
        except (OSError, ValueError, TypeError):
            return None

    def set_status(self, platform: str, state: str, version_name: str = "", reason: str = "") -> DeployStatus:
        if state not in DEPLOY_STATES:
            raise ValueError(f"모르는 배포 상태: {state}")
        target_dir = self._dir(platform)
        target_dir.mkdir(parents=True, exist_ok=True)
        # 초 아래까지 남긴다 — 화면이 '지금 배포' 요청 시각과 앞뒤를 비교한다
        status = DeployStatus(state, version_name, reason, datetime.now(UTC).isoformat())
        tmp = target_dir / "status.json.tmp"
        tmp.write_text(json.dumps(asdict(status), ensure_ascii=False))
        tmp.replace(target_dir / "status.json")
        return status

    def clear_status(self, platform: str) -> None:
        (self._dir(platform) / "status.json").unlink(missing_ok=True)

    def artifact(self, platform: str, version_code: int) -> Path | None:
        path = self._dir(platform) / f"{version_code}{PLATFORMS[platform][0]}"
        return path if path.exists() else None

    def publish(
        self,
        platform: str,
        artifact: Path,
        version_code: int,
        version_name: str,
        notes: str = "",
        mandatory: bool = False,
        signer: Callable[[str, int, str], str] | None = None,
    ) -> Release:
        """signer(platform, version_code, sha256) → 서명. 주면 latest.json·history.jsonl에 함께 남긴다."""
        current = self.latest(platform)
        if current and version_code <= current.version_code:
            raise ValueError(f"versionCode {version_code}는 현재 최신({current.version_code})보다 커야 합니다")
        target_dir = self._dir(platform)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{version_code}{PLATFORMS[platform][0]}"
        shutil.copyfile(artifact, target)
        sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
        release = Release(
            platform=platform,
            version_code=version_code,
            version_name=version_name,
            sha256=sha256,
            size=target.stat().st_size,
            notes=notes,
            mandatory=mandatory,
            published_at=datetime.now(UTC).isoformat(timespec="seconds"),
            signature=signer(platform, version_code, sha256) if signer else "",
        )
        # 원자적으로 교체해 읽는 쪽이 반쯤 쓰인 파일을 보지 않게 한다.
        tmp = target_dir / "latest.json.tmp"
        tmp.write_text(json.dumps(asdict(release), ensure_ascii=False, indent=2))
        tmp.replace(target_dir / "latest.json")
        with (target_dir / "history.jsonl").open("a") as f:
            f.write(json.dumps(asdict(release), ensure_ascii=False) + "\n")
        self.clear_status(platform)
        return release
