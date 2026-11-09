"""그리핀 세션(`claude -p`)에 세션마다 넣는 것 — Ikran `ikran.worker`와 같은 틀(DV-436, LEADER-480).

세션 안의 Claude는 자기가 Moonlet 앱 안에서 돈다는 것(창구·파일·선택지·git 규칙)을 모른다. 그래서 턴마다:
- 컨텍스트(`--append-system-prompt`): 이 패키지의 `context.md`(늘) + 사용자 `<worker>/context.md`(있으면 뒤에).
- 스킬(`--plugin-dir`): 이 패키지가 곧 플러그인(`.claude-plugin/plugin.json` + `skills/`).
  사용자 `<worker>/skills/`가 있으면 `<worker>` 자체가 두 번째 플러그인, `<worker>/plugins/*/`(manifest가 있는 것)는 각각 플러그인.
- MCP(`--mcp-config` 여러 번): 엔진이 만든 moonlet 설정(늘 처음) + `<worker>/mcp/*.json` + `MOONLET_CC_MCP_CONFIG`(os.pathsep로 여럿).
  `--strict-mcp-config`는 주지 않아 레포의 `.mcp.json`도 함께 붙는다.
grok·Codex·OpenCode 세션도 같은 컨텍스트·스킬·엔진 MCP를 받는다(DV-618) — 스킬은 각 CLI가 스스로 찾는 폴더에 symlink(`link_skills`).
모두 덧붙이기만 한다(무엇도 무엇을 가리지 않는다). 패키지 것이 늘 앞이다. 매 턴 새로 읽어, 사용자 파일을 고치면 다음 턴부터 바뀐다.
전역 `~/.claude`에는 아무것도 설치하지 않는다. `<worker>` 기본값은 `<data>/worker`(운영 `~/srv/moonlet/data/cc/worker`),
`MOONLET_CC_WORKER_DIR`로 바꾼다. 배포 클론 밖이라 서버 반영이 건드리지 않는다.
"""

import json
import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

PACKAGE_DIR = Path(__file__).resolve().parent
TOOL = PACKAGE_DIR / "moonlet_cc.py"  # 스킬들이 부르는 CLI(세션 env `MOONLET_CC_TOOL`)
USER_PLUGIN = {"name": "moonlet-user", "version": "0.1.0", "description": "그리핀 사용자 스킬(<worker>/skills)."}


def base_context(worker: Path) -> str:
    """패키지 context.md + 사용자 context.md. 사용자 파일이 없거나 비면 패키지 것만, 못 읽으면 경고하고 패키지 것만."""
    parts = [(PACKAGE_DIR / "context.md").read_text(encoding="utf-8").strip()]
    user = worker / "context.md"
    try:
        parts.append(user.read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("그리핀 사용자 context.md를 못 읽음(%s): %s", user, e)
    return "\n\n".join(p for p in parts if p)


def plugin_dirs(worker: Path) -> list[str]:
    """패키지 플러그인(늘 처음) → `<worker>`(skills/ 안에 폴더가 있을 때, manifest는 없으면 만든다) → `<worker>/plugins/*`(이름순)."""
    dirs = [str(PACKAGE_DIR)]
    skills = worker / "skills"
    if skills.is_dir() and any(c.is_dir() for c in skills.iterdir()):
        manifest = worker / ".claude-plugin" / "plugin.json"
        try:
            if not manifest.exists():
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(json.dumps(USER_PLUGIN, ensure_ascii=False, indent=2), encoding="utf-8")
            dirs.append(str(worker))
        except OSError as e:
            log.warning("그리핀 사용자 플러그인 manifest를 못 만듦(%s): %s", manifest, e)
    plugins = worker / "plugins"
    if plugins.is_dir():
        dirs += [str(p) for p in sorted(plugins.iterdir()) if (p / ".claude-plugin" / "plugin.json").is_file()]
    return dirs


def _front_matter(text: str) -> dict[str, str]:
    """`SKILL.md` 앞머리(`---` 사이)의 한 줄짜리 `key: value`. 없으면 빈 dict."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and key.strip():
            fields[key.strip()] = value.strip()
    return fields


def skills(dirs: list[str]) -> dict[str, Path]:
    """`<dir>/skills/<폴더>/SKILL.md`가 있는 스킬 폴더(폴더 이름 → 경로). 폴더 안은 이름순, 같은 이름(앞머리 name)은 먼저 나온 폴더가 이긴다."""
    seen: set[str] = set()
    out: dict[str, Path] = {}
    for d in dirs:
        root = Path(d) / "skills"
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            try:
                meta = _front_matter((entry / "SKILL.md").read_text(encoding="utf-8"))
            except OSError:
                continue
            name = meta.get("name") or entry.name
            if name in seen or entry.name in out:
                continue
            seen.add(name)
            out[entry.name] = entry.resolve()
    return out


def link_skills(dirs: list[str], root: Path) -> list[str]:
    """grok·Codex·OpenCode처럼 `--plugin-dir`이 없는 에이전트가 스스로 찾는 스킬 폴더(`root`)에 그리핀 스킬을 symlink로 둔다(DV-618).
    root에 같은 이름의 진짜 폴더·파일(레포 것)이 있으면 그것을 둔다. 대상이 사라진 symlink는 지운다. root 기준 상대 경로 목록(둔 것)."""
    made: list[str] = []
    try:
        root.mkdir(parents=True, exist_ok=True)
        for link in root.iterdir():
            if link.is_symlink() and not link.exists():
                link.unlink()
        for name, src in skills(dirs).items():
            link = root / name
            if link.is_symlink():
                if link.resolve() == src:
                    made.append(name)
                    continue
                link.unlink()
            elif link.exists():
                continue
            link.symlink_to(src, target_is_directory=True)
            made.append(name)
    except OSError as e:
        log.warning("그리핀 스킬을 %s에 두지 못함: %s", root, e)
    return made


def hide_from_git(workdir: str, paths: list[str]) -> None:
    """엔진이 작업 폴더에 둔 파일(에이전트 설정·스킬 symlink)이 커밋에 섞이지 않게 레포의 `info/exclude`에 그 경로를 더한다(DV-618).
    worktree는 레포 하나의 exclude를 함께 쓴다. git 레포가 아니면 아무것도 안 한다. 이미 있는 줄은 다시 쓰지 않는다."""
    try:
        common = subprocess.run(["git", "-C", workdir, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=10)
        if common.returncode:
            return
        exclude = Path(common.stdout.strip()) / "info" / "exclude"
        have = set(exclude.read_text(encoding="utf-8").splitlines()) if exclude.exists() else set()
        add = [f"/{p}" for p in paths if f"/{p}" not in have]
        if add:
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as f:
                f.write("".join(f"{line}\n" for line in add))
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("그리핀 설정을 git에서 감추지 못함(%s): %s", workdir, e)


def mcp_configs(base: Path, worker: Path, env: dict | None = None) -> list[str]:
    """moonlet 설정(늘 처음) → `<worker>/mcp/*.json`(이름순) → `MOONLET_CC_MCP_CONFIG`의 경로들."""
    env = os.environ if env is None else env
    configs = [str(base)]
    mcp = worker / "mcp"
    if mcp.is_dir():
        configs += [str(p) for p in sorted(mcp.glob("*.json")) if p.is_file()]
    elif mcp.exists():
        log.warning("그리핀 사용자 mcp가 폴더가 아님: %s", mcp)
    configs += [p for p in (env.get("MOONLET_CC_MCP_CONFIG") or "").split(os.pathsep) if p]
    return configs
