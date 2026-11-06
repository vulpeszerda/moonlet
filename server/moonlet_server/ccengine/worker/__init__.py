"""그리핀 세션(`claude -p`)에 세션마다 넣는 것 — Ikran `ikran.worker`와 같은 틀(DV-436, LEADER-480).

세션 안의 Claude는 자기가 Moonlet 앱 안에서 돈다는 것(창구·파일·선택지·git 규칙)을 모른다. 그래서 턴마다:
- 컨텍스트(`--append-system-prompt`): 이 패키지의 `context.md`(늘) + 사용자 `<worker>/context.md`(있으면 뒤에).
- 스킬(`--plugin-dir`): 이 패키지가 곧 플러그인(`.claude-plugin/plugin.json` + `skills/`).
  사용자 `<worker>/skills/`가 있으면 `<worker>` 자체가 두 번째 플러그인, `<worker>/plugins/*/`(manifest가 있는 것)는 각각 플러그인.
- MCP(`--mcp-config` 여러 번): 엔진이 만든 moonlet 설정(늘 처음) + `<worker>/mcp/*.json` + `MOONLET_CC_MCP_CONFIG`(os.pathsep로 여럿).
  `--strict-mcp-config`는 주지 않아 레포의 `.mcp.json`도 함께 붙는다.
모두 덧붙이기만 한다(무엇도 무엇을 가리지 않는다). 패키지 것이 늘 앞이다. 매 턴 새로 읽어, 사용자 파일을 고치면 다음 턴부터 바뀐다.
전역 `~/.claude`에는 아무것도 설치하지 않는다. `<worker>` 기본값은 `<data>/worker`(운영 `~/srv/moonlet/data/cc/worker`),
`MOONLET_CC_WORKER_DIR`로 바꾼다. 배포 클론 밖이라 서버 반영이 건드리지 않는다.
"""

import json
import logging
import os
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


SKILL_HEAD = ("# 그리핀 스킬\n\n"
              "이 세션에서는 아래 스킬을 쓸 수 있습니다. 설명에 맞는 상황이 되면 먼저 해당 `SKILL.md`를 읽고 그 지시를 따르세요. "
              "거기 나오는 스크립트는 `SKILL.md`가 있는 디렉터리 기준 경로이므로, 그 디렉터리의 절대 경로로 실행하세요.\n\n")


def skill_catalog(dirs: list[str], skip: frozenset[str] = frozenset()) -> str:
    """grok처럼 `--plugin-dir`이 없는 에이전트에 줄 스킬 목록(이크란 `grok_context.skill_catalog`와 같음, AR-34 4.8).
    `<dir>/skills/<이름>/SKILL.md`의 이름·설명·절대 경로, 폴더 안은 이름순, 같은 이름은 먼저 나온 폴더가 이긴다. 없으면 빈 글.
    skip: 목록에서 뺄 스킬(MCP 도구가 있어야 하는 것)."""
    seen: set[str] = set(skip)
    rows: list[str] = []
    for d in dirs:
        root = Path(d) / "skills"
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            md = entry / "SKILL.md"
            try:
                meta = _front_matter(md.read_text(encoding="utf-8"))
            except OSError:
                continue
            name = meta.get("name") or entry.name
            if name in seen:
                continue
            seen.add(name)
            rows.append(f"- `{name}` — {meta.get('description', '')}\n  SKILL.md: `{md.resolve()}`")
    return SKILL_HEAD + "\n".join(rows) if rows else ""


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
