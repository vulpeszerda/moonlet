"""앱 릴리스(인앱 업데이트) 저장소.

<releases_dir>/<platform>/
  ├── <version_code>.apk|.dmg
  ├── latest.json   ← 가장 최근 게시본의 메타데이터
  └── history.jsonl ← 게시할 때마다 한 줄씩 쌓이는 기록(릴리즈 노트 화면, moonlet tf LEADER-418)
"""

import hashlib
import json
import shutil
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

    @property
    def filename(self) -> str:
        return f"{self.version_code}{PLATFORMS[self.platform][0]}"

    @property
    def media_type(self) -> str:
        return PLATFORMS[self.platform][1]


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
    ) -> Release:
        current = self.latest(platform)
        if current and version_code <= current.version_code:
            raise ValueError(f"versionCode {version_code}는 현재 최신({current.version_code})보다 커야 합니다")
        target_dir = self._dir(platform)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{version_code}{PLATFORMS[platform][0]}"
        shutil.copyfile(artifact, target)
        release = Release(
            platform=platform,
            version_code=version_code,
            version_name=version_name,
            sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
            size=target.stat().st_size,
            notes=notes,
            mandatory=mandatory,
            published_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        # 원자적으로 교체해 읽는 쪽이 반쯤 쓰인 파일을 보지 않게 한다.
        tmp = target_dir / "latest.json.tmp"
        tmp.write_text(json.dumps(asdict(release), ensure_ascii=False, indent=2))
        tmp.replace(target_dir / "latest.json")
        with (target_dir / "history.jsonl").open("a") as f:
            f.write(json.dumps(asdict(release), ensure_ascii=False) + "\n")
        return release
