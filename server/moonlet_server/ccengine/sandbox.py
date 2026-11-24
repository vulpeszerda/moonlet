"""그리핀 claude 프로세스의 OS 수준 제한(issue #819) — macOS `sandbox-exec` 프로필.

훅(`gate.touches_protected`)은 경로를 글자로 맞춰 보는 사고 방지 그물이라, 이어 붙인 경로·글롭·`cd` 뒤 상대 경로는 못 잡는다.
그래서 그리핀 턴의 claude를 `sandbox-exec -p <프로필>`로 띄워, claude와 그 자식(Bash 명령·훅·MCP 서버) 모두가
커널에서 아래를 거절받게 한다(EPERM). 그 밖은 모두 열어 둔다(`allow default`) — 레포 쓰기·git·gh·빌드·moonlet-rc 그대로.

| 막는 것 | 무엇 | 왜 |
|---|---|---|
| 읽기 | 엔진 토큰(`token_file`, symlink면 대상도) · 엔진 DB(`engine.db`·`-wal`·`-shm`·`-journal`) · 비밀 저장소 `~/.secrets` | 토큰으로 자기 승인 카드에 [허용], DB 직접 읽기·고치기 |
| 쓰기 | 엔진 코드가 도는 체크아웃(운영 = 배포 클론 `~/srv/moonlet/app`) · 엔진 데이터 `data_dir`(단 `worker/` 빼고) · 훅을 돌리는 파이썬(`sys.prefix`·`sys.base_prefix`) | 훅·MCP 코드를 고쳐 다음 검사부터 끄기 |

- `data_dir/worker/`(집주인 덮어쓰기 context.md·common.md·skills·plugins·mcp)는 집주인이 그리핀으로 고치는 자리라 쓰기를 연다.
- 훅·MCP 설정 파일(`hooks.json`·`*mcp.json`)은 claude가 켤 때 읽어야 해서 읽기는 연다(쓰기는 `data_dir`이라 막힘). 비밀 값은 없다.
- `rc-local.token`(moonlet-rc)과 `~/srv/moonlet/secrets`의 다른 파일은 막지 않는다(앱 배포 서명 등 레포 작업이 쓴다).
- 이미 샌드박스 안인 프로세스는 샌드박스를 또 걸 수 없다(`sandbox_apply: Operation not permitted`). 그래서 세션 안에서
  샌드박스를 스스로 거는 도구(확인한 것: Chrome 헤드리스 — `--no-sandbox`면 됨. Xcode·SwiftPM의 샌드박스 단계도 같을 것으로 봄, 미확인)는 이 안에서 안 된다.
  Codex를 감싸지 않는 까닭(backends/codex.py)과 같다.
- `sandbox-exec`가 없는 곳(macOS 밖)에서는 감싸지 않는다.
"""

import os
import sys
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
SERVER_DIR = Path(__file__).resolve().parents[2]  # server/ — 훅·MCP 자식이 moonlet_server를 찾는 곳
DB_SUFFIXES = ("", "-wal", "-shm", "-journal")
VAULT_DIR = Path.home() / ".secrets"  # 맥 전체 비밀 토큰 저장소(vault.json, DV-535)


def _q(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _paths(p: Path) -> list[str]:
    """샌드박스는 실제 경로로 맞춘다(/var → /private/var 등). symlink면 링크 자리와 대상 둘 다."""
    out = [os.path.realpath(p.parent) + "/" + p.name, os.path.realpath(p)]
    return list(dict.fromkeys(out))


def profile(cfg) -> str:
    """cfg(EngineConfig)로 만든 SBPL 프로필 글."""
    read_deny = [*_paths(cfg.token_file), *(x for s in DB_SUFFIXES for x in _paths(cfg.data_dir / f"engine.db{s}"))]
    read_sub = [os.path.realpath(VAULT_DIR)]
    write_sub = [os.path.realpath(SERVER_DIR.parent), os.path.realpath(cfg.data_dir),
                 os.path.realpath(sys.prefix), os.path.realpath(sys.base_prefix)]
    write_open = [os.path.realpath(cfg.worker)]
    lines = ["(version 1)", "(allow default)",
             "(deny file-read* " + " ".join(f"(literal {_q(p)})" for p in read_deny)
             + " " + " ".join(f"(subpath {_q(p)})" for p in read_sub) + ")",
             "(deny file-write* " + " ".join(f"(subpath {_q(p)})" for p in dict.fromkeys(write_sub)) + ")",
             # 뒤 규칙이 앞 규칙을 이긴다: 집주인 덮어쓰기 자리만 다시 연다
             "(allow file-write* " + " ".join(f"(subpath {_q(p)})" for p in write_open) + ")"]
    return "\n".join(lines) + "\n"


def wrap(argv: list[str], cfg) -> list[str]:
    """그리핀 claude argv를 sandbox-exec로 감싼다(없으면 그대로)."""
    if not os.path.exists(SANDBOX_EXEC):
        return argv
    return [SANDBOX_EXEC, "-p", profile(cfg), *argv]
