"""엔진 설정. 기본값이 운영 값이고, 시험·시험용 엔진만 환경 변수로 바꾼다(server.env를 쓰지 않는다)."""

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from .. import claude_token

HOME = Path.home()


def _path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default).expanduser()


@dataclass
class EngineConfig:
    port: int = 8793
    data_dir: Path = HOME / "srv/moonlet/data/cc"
    token_file: Path = HOME / "srv/moonlet/secrets/cc-engine.token"
    worktrees_dir: Path = HOME / "srv/moonlet/worktrees"
    # 등록할 수 있는 레포는 repo_root 아래, forbidden_roots 아래는 안 된다(배포 클론 ~/srv/moonlet/app은 pull만, 층 규칙 2절).
    repo_root: Path = HOME
    forbidden_roots: list[Path] = field(default_factory=lambda: [HOME / "srv"])
    # 세션 안 도구가 건드리면 훅이 거절하는 경로(사고 방지 그물, 설계 5절).
    # ~/.secrets는 맥 전체 비밀 토큰 저장소(vault.json, DV-535)의 자리 — UP-219 답 B로 더함(DV-559).
    # `secret get`은 이 그물을 거치지 않으므로 여전히 값을 꺼낼 수 있다(남은 한계, 결과에 적음).
    protected_dirs: list[Path] = field(
        default_factory=lambda: [HOME / "srv/moonlet/secrets", HOME / ".secrets"]
    )
    # 그리핀 사용자 덮어쓰기(context.md·skills/·plugins/·mcp/, DV-436). 없으면 <data_dir>/worker.
    worker_dir: Path | None = None
    claude_bin: str = "claude"
    # 자동 실행용 Claude 1년 토큰 파일(UP-379 가, moonlet_server/claude_token.py). 있으면 claude 턴에만 CLAUDE_CODE_OAUTH_TOKEN으로
    # 넣고, 없으면 지금처럼 키체인 사본. 턴마다 읽는다. 시험이 진짜 파일을 읽지 않게 기본값도 환경 변수를 먼저 본다.
    claude_token_file: Path = field(default_factory=lambda: _path("MOONLET_CC_CLAUDE_TOKEN_FILE", Path(claude_token.DEFAULT_FILE)))
    max_running: int = 3
    turn_timeout: float = 2 * 60 * 60
    # 답 뒤 백그라운드 명령(local_bash·모르는 종류)을 기다리는 상한과, 멈추기 요청 뒤 끝 줄을 기다리는 시간(AR-35 4.5, Leader 결정).
    # 재시작 절차(AR-30 6.2)의 15분 기다림보다 짧아야 걸린 명령이 재시작을 막지 않는다.
    bg_limit: float = 10 * 60
    stop_grace: float = 15.0
    # 에이전트 세션의 `!` 명령(LEADER-740, bang.py) 시간 제한 — 넘으면 멈춘다. 상태 줄 글이 이 값을 분으로 보인다
    shell_timeout: float = 10 * 60
    # 답 끝에 바로 넣은 메시지의 되울림을 result 뒤 기다리는 시간(AR-35 4.4, Ikran과 같음)
    echo_grace: float = 60.0
    ask_timeout: float = 10 * 60
    ping_seconds: float = 15.0
    # tf 창구(AR-32): 그리핀에서 지시를 보낼 moonlet tf 노드. 노드 목록은 tf 엔진이 쓰는 nodes.toml에서 찾는다.
    tf_nodes_file: Path = HOME / ".config/taskforce/nodes.toml"
    tf_node: str = "moonlet:/"
    tf_timeout: float = 60.0
    # 보고·결정이 오면 Claude를 깨우는 규칙(AR-32 4.3, Leader 결정 D3). 바꾸려면 PR로 고친다.
    wake_batch: float = 2 * 60  # 첫 소식 뒤 모으는 시간
    wake_gap: float = 10 * 60  # 직전 깨우기 뒤 이만큼은 모은다
    wake_per_session: int = 6  # 세션당 하루
    wake_total: int = 20  # 엔진 전체 하루
    # OpenRouter 채팅(AR-33 4.6). 키는 매 호출 이 파일에서 읽는다(UP-192: 이크란 키 파일로의 symlink).
    openrouter_key_file: Path = HOME / "srv/moonlet/secrets/openrouter.key"
    openrouter_url: str = "https://openrouter.ai/api/v1"
    openrouter_default_model: str = "deepseek/deepseek-chat"
    openrouter_system_prompt: str = (
        "너는 Moonlet 앱 안에서 집주인과 대화하는 도우미다. 한국어로 답하고, 마크다운으로 간결하게 쓴다."
    )
    openrouter_context_tokens: int = 60000
    # bash 세션(AR-34 4.5): 따로 띄운 tmux 서버. launchd로 뜬 엔진의 PATH에 /opt/homebrew/bin이 없을 수 있어 절대 경로.
    tmux_bin: str = "/opt/homebrew/bin/tmux"
    tmux_server: str = ""  # 비우면 tmux_socket(운영 data_dir이면 moonlet-cc)
    # grok 세션(AR-34 4.3). 같은 까닭으로 절대 경로. 로그인은 이 맥 사용자 ~/.grok(이크란과 같이 씀).
    grok_bin: str = str(HOME / ".local/bin/grok")
    grok_sessions: Path = HOME / ".grok/sessions"  # 대화마다 grok이 쓰는 기록(summary.json의 실제 모델·노력, LEADER-708)
    # Codex 세션(DV-471). npm 전역 설치본은 `#!/usr/bin/env node` 스크립트라 node도 절대 경로로. 로그인은 ~/.codex.
    codex_bin: str = "/opt/homebrew/bin/node /opt/homebrew/bin/codex"
    # Codex CLI가 받아 둔 모델 목록(모델마다 고를 수 있는 노력 단계) — 그리핀 모델 칩이 읽는다(DV-608). 없으면 기본 모델만
    codex_models: Path = HOME / ".codex/models_cache.json"
    # grok·Codex·OpenCode·Kimi가 쓰면 턴을 끊는 moonlet tf 상태 폴더(UP-193 B — tf 지시가 그리핀 창구의 집주인 확인(owner_said)을 건너뛰고 나가지 않게, LEADER-753·769)
    tf_state_dir: Path = HOME / "workspace/moonlet/.taskforce"
    # 브리핑 구성 폴더(config.json·config-log.jsonl, 설계 AR-52 4절) — 서버 news/config.config_path와 같은 곳. 노바 구성 쓰기 훅만 쓴다
    news_dir: Path = HOME / "srv/moonlet/data/news"
    # OpenCode 세션(UP-197, DV-470). npm 전역 설치(opencode-ai). 모델·키는 OpenRouter 채팅 것을 같이 쓴다.
    opencode_bin: str = "/opt/homebrew/bin/opencode"
    # Kimi Code 세션(DV-654). npm 전역 설치(@moonshot-ai/kimi-code) — Codex처럼 node도 절대 경로로. 로그인·모델 별칭은 ~/.kimi-code.
    kimi_bin: str = "/opt/homebrew/bin/node /opt/homebrew/bin/kimi"
    kimi_config: Path = HOME / ".kimi-code/config.toml"  # 모델 칩이 읽는 모델 별칭([models.*]) — 키는 읽지 않는다
    # 그리핀 화면 보기(moonlet-screen, LEADER-1029): Moonlet 서버 로컬 창구(rc_local.py)와 그 토큰. moonlet-rc와 같은 값.
    # 토큰은 엔진만 읽는다 — 세션은 비밀 폴더를 못 읽는다(protected_dirs).
    rc_url: str = "http://127.0.0.1:8792"
    rc_token_file: Path = HOME / "srv/moonlet/secrets/rc-local.token"
    # 미리보기 관문(LEADER-1472, 설계 AR-69 PR-1, preview.py): 127.0.0.1에만 묶는다. 0이면 관문을 열지 않는다(시험 엔진).
    # 바깥 길은 터널 와일드카드 규칙(별도 ops) — 그 전에는 밖에서 닿지 않는다. 주소는 `pv-<id>.<preview_domain>`(UP-443 A)
    preview_port: int = 8794
    preview_domain: str = "stella-forge.com"

    @classmethod
    def from_env(cls) -> "EngineConfig":
        c = cls()
        c.port = int(os.environ.get("MOONLET_CC_PORT") or c.port)
        c.data_dir = _path("MOONLET_CC_DATA", c.data_dir)
        c.token_file = _path("MOONLET_CC_TOKEN_FILE", c.token_file)
        c.worktrees_dir = _path("MOONLET_CC_WORKTREES", c.worktrees_dir)
        c.repo_root = _path("MOONLET_CC_REPO_ROOT", c.repo_root)
        if os.environ.get("MOONLET_CC_WORKER_DIR"):
            c.worker_dir = _path("MOONLET_CC_WORKER_DIR", c.data_dir / "worker")
        c.claude_bin = os.environ.get("MOONLET_CC_CLAUDE_BIN") or c.claude_bin
        c.ask_timeout = float(os.environ.get("MOONLET_CC_ASK_TIMEOUT") or c.ask_timeout)
        c.turn_timeout = float(os.environ.get("MOONLET_CC_TURN_TIMEOUT") or c.turn_timeout)
        c.bg_limit = float(os.environ.get("MOONLET_CC_BG_LIMIT") or c.bg_limit)
        c.shell_timeout = float(os.environ.get("MOONLET_CC_SHELL_TIMEOUT") or c.shell_timeout)
        c.tf_nodes_file =_path("MOONLET_CC_TF_NODES", c.tf_nodes_file)
        c.tf_node = os.environ.get("MOONLET_CC_TF_NODE") or c.tf_node
        c.openrouter_key_file = _path("MOONLET_CC_OPENROUTER_KEY_FILE", c.openrouter_key_file)
        c.tmux_bin = os.environ.get("MOONLET_CC_TMUX_BIN") or c.tmux_bin
        c.tmux_server = os.environ.get("MOONLET_CC_TMUX_SERVER") or c.tmux_server
        c.grok_bin = os.environ.get("MOONLET_CC_GROK_BIN") or c.grok_bin
        c.grok_sessions = _path("MOONLET_CC_GROK_SESSIONS", c.grok_sessions)
        c.codex_bin = os.environ.get("MOONLET_CC_CODEX_BIN") or c.codex_bin
        c.codex_models = _path("MOONLET_CC_CODEX_MODELS", c.codex_models)
        c.opencode_bin = os.environ.get("MOONLET_CC_OPENCODE_BIN") or c.opencode_bin
        c.kimi_bin = os.environ.get("MOONLET_CC_KIMI_BIN") or c.kimi_bin
        c.kimi_config = _path("MOONLET_CC_KIMI_CONFIG", c.kimi_config)
        c.news_dir = _path("MOONLET_CC_NEWS_DIR", c.news_dir)
        c.rc_url = os.environ.get("MOONLET_CC_RC_URL") or c.rc_url
        c.rc_token_file = _path("MOONLET_CC_RC_TOKEN_FILE", c.rc_token_file)
        c.preview_port = int(os.environ.get("MOONLET_CC_PREVIEW_PORT") or c.preview_port)
        c.preview_domain = os.environ.get("MOONLET_CC_PREVIEW_DOMAIN") or c.preview_domain
        return c

    @property
    def tmux_socket(self) -> str:
        """시험 엔진(다른 data_dir)이 켤 때 셸 정리로 운영 셸을 죽이지 않게, 운영이 아니면 data_dir마다 다른 이름."""
        if self.tmux_server:
            return self.tmux_server
        if self.data_dir == HOME / "srv/moonlet/data/cc":
            return "moonlet-cc"
        return "moonlet-cc-" + hashlib.sha1(str(self.data_dir).encode()).hexdigest()[:8]

    @property
    def worker(self) -> Path:
        return self.worker_dir or self.data_dir / "worker"
