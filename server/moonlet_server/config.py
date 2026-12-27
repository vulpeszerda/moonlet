import logging
import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import claude_token, secret_store

SERVER_ROOT = Path(__file__).resolve().parent.parent
# 레포에 공개된 개발용 서명 키. 운영(dev_auth 꺼짐)에서 이 값이나 짧은 키로는 시작하지 않는다(issue #818).
DEV_JWT_SECRET = "dev-only-insecure-secret-change-me-please"
MIN_JWT_SECRET_BYTES = 32

log = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MOONLET_",
        env_file=SERVER_ROOT / ".env",
        extra="ignore",
    )

    # 집주인(최초 Captain) 계정. 서버 시작 시 이 이메일이 Captain으로 보장된다.
    owner_email: str = ""
    # 세션 토큰(JWT) 서명 키. 운영에서는 비밀 토큰 저장소(MOONLET_JWT_SECRET, "서버가 씀")에 긴 랜덤 값으로 둔다(DV-559).
    jwt_secret: str = DEV_JWT_SECRET
    jwt_ttl_days: int = 30
    # Google ID 토큰의 aud로 허용할 OAuth 클라이언트 ID들(쉼표 구분: android,ios,web,desktop).
    google_client_ids: str = ""
    # 개발용 이메일 로그인(/api/auth/dev) 허용 여부. 운영에서는 끈다.
    dev_auth: bool = False
    database_url: str = f"sqlite:///{SERVER_ROOT / 'data' / 'moonlet.db'}"
    # 웹 클라이언트 개발 서버 등 브라우저 Origin 허용 목록(쉼표 구분).
    cors_origins: str = "http://localhost:8080"
    # FCM HTTP v1 발송용 Firebase 서비스 계정 키(JSON) 경로. 비어 있으면 FCM 없이 웹소켓만 쓴다.
    fcm_credentials_file: str = ""
    # 웹소켓으로 보낸 메시지의 ack를 이 시간(초) 안에 못 받으면 FCM으로 다시 보낸다.
    ws_ack_timeout_seconds: float = 3.0
    # 이 시간(초) 동안 클라이언트에게서 아무 프레임도 없으면 끊긴 연결로 보고 정리한다.
    ws_idle_timeout_seconds: float = 60.0
    # 인앱 업데이트용 앱 릴리스 보관 위치. 플랫폼별 하위 폴더에 APK와 latest.json을 둔다.
    releases_dir: str = str(SERVER_ROOT / "data" / "releases")
    # 'AI 사용량' 업데이트 대기 요청 저장 파일(agent_updates.py). 비우면 releases_dir 옆 agent-updates.json.
    agent_update_file: str = ""
    # VPN 터널 안에서 기기가 쓸 DNS(쉼표 구분). 노드를 거쳐 나가므로 해외 위치 기준으로 응답한다.
    vpn_dns: str = "1.1.1.1,1.0.0.1"
    vpn_mtu: int = 1280
    # 노드 에이전트가 이 시간(초) 안에 peer 목록을 가져갔으면 온라인으로 본다(에이전트는 5초마다 가져간다).
    vpn_node_online_seconds: float = 30.0
    # 앱에서 로그인을 대신 진행할 Claude Code CLI. 설정 폴더가 비어 있으면 기본값(~/.claude)을 쓴다.
    claude_bin: str = "claude"
    claude_config_dir: str = ""
    # 승인 URL을 받은 뒤 코드를 넣기까지 기다리는 시간(초). 지나면 로그인 프로세스를 정리한다.
    claude_login_ttl_seconds: float = 600.0
    # tf(taskforce) 노드 목록. 비어 있으면 tf 기본 위치(~/.config/taskforce/nodes.toml).
    tf_nodes_file: str = ""
    tf_cli_timeout_seconds: float = 20.0
    tf_chat_timeout_seconds: float = 300.0  # 모듈과 대화(LEADER-733) — 한 답을 기다리는 시간
    # 노드마다 `taskforce watch`를 띄워 화면을 실시간 갱신할지. 노드 목록은 tf_scan_seconds마다 다시 읽는다.
    tf_watch: bool = True
    tf_scan_seconds: float = 15.0
    # 진행 한 줄처럼 잦은 사건은 이 시간(초) 동안 모았다가 한 번에 알린다.
    tf_flush_seconds: float = 1.5
    # 미디어 스튜디오의 생성 도구 CLI(계약 moonlet-media/1, tools.py). 쉼표 구분. 계약을 내놓지 않는 도구는 쓰지 않는다.
    studio_tools: str = "~/workspace/image-gen/.venv/bin/image-gen,~/workspace/shorts-factory/.venv/bin/shorts"
    studio_cli_timeout_seconds: float = 20.0
    # 도구마다 `watch`를 띄워 기록 상태·화면을 실시간 갱신할지. 도구 준비 여부는 studio_scan_seconds마다 다시 본다.
    studio_watch: bool = True
    studio_scan_seconds: float = 15.0
    # GPU 디스패처(미디어 도구의 GPU 작업을 줄 세우는 상시 프로세스)가 멈추면 집주인에게 알린다(gpu_watch.py). 시험은 끈다.
    gpu_watch: bool = True
    # 평일 아침 출근 알림(morning.py, 결정 UP-396): 8:05 KST에 모아 AI가 고르고 8:10에 집주인 Android로. 시험은 끈다.
    morning_watch: bool = True
    # 그날 아침 줄을 둘 파일. 비우면 releases_dir 옆 morning.json.
    morning_file: str = ""
    # 원격 조종(rc.py) 로컬 창구 포트. 0이면 기능 꺼짐. 켜면 127.0.0.1에만 연다(공개 포트·Tunnel에는 없다).
    rc_local_port: int = 0
    # 로컬 창구 토큰 파일. 없으면 서버가 만든다(0600). 맥미니의 CLI(scripts/moonlet-rc)가 같은 파일을 읽는다.
    rc_token_file: str = str(Path.home() / "srv" / "moonlet" / "secrets" / "rc-local.token")
    # 기기가 결과를 이 시간(초) 안에 안 보내면 "결과를 모름"으로 돌려준다. 다시 보내지 않는다.
    rc_timeout_seconds: float = 10.0
    rc_shot_timeout_seconds: float = 20.0
    # Claude Code 세션 엔진(ccengine, 따로 도는 launchd). 서버는 손님일 뿐 아무것도 저장하지 않는다(cc.py).
    # 토큰 파일은 엔진이 만든다 — 없으면 화면이 "세션 엔진이 꺼져 있어요".
    cc_engine_url: str = "http://127.0.0.1:8793"
    cc_token_file: str = str(Path.home() / "srv" / "moonlet" / "secrets" / "cc-engine.token")
    cc_watch: bool = True
    # 자동 실행용 Claude 1년 토큰 파일(UP-379 가, claude_token.py). 있으면 브리핑·주식 위임의 `claude`에만 넣는다. 없으면 키체인 사본.
    claude_token_file: str = claude_token.DEFAULT_FILE
    # 요리(LEADER-1343, cooking.py): 레시피 정리·냉장고 사진은 claude_bin(집주인 구독)으로, 유튜브 자막은 그리핀 스킬 yt-transcript 스크립트로.
    cooking_yt_script: str = str(Path.home() / ".claude" / "skills" / "yt-transcript" / "yt_transcript.py")
    cooking_dir: str = ""  # 올린 사진을 잠깐 두는 곳. 비우면 releases_dir 옆 cooking/
    # '소설' 메뉴(novel/store.py, LEADER-1507)가 읽기만 하는 폴더. 그 아래 폴더 하나가 작품 하나다.
    novel_dir: str = str(Path.home() / "Documents" / "소설")
    # 브리핑 회차 작업(news/scheduler.py, LEADER-987): 정해진 시각마다 뉴스를 받아 집주인이 고른 에이전트(기본 Claude 구독, claude_bin)로
    # 고른다(news/ai.py). 시험은 끈다.
    news_watch: bool = True
    # 생일·기념일 예약(people/scheduler.py, LEADER-1344 · UP-397): 매일 8:55 KST 선물·초안 만들기, 9:00 집주인 Android 알림. 시험은 끈다.
    people_watch: bool = True
    # 우리 집 부동산 예약 둘(이 스위치 하나로 함께 켜고 끈다). 시험은 끈다.
    # - 관심 단지 주간 브리핑(home_re/weekly.py, DV-16926): 월요일 7:30 KST부터 단지마다 만들고 집주인 Android 알림.
    # - 정책 영향 알림(home_re/policy.py, LEADER-1434·1435 → DV-16925): 10분마다 브리핑 '부동산' 이슈를 판정(AI)하고,
    #   세법·대출 규제 변경이면 대장 세금을 다시 계산(하루 100회까지) → 바뀌면 집주인 Android 알림.
    home_re_watch: bool = True
    # 파일 노바 주간 정리안(files_tidy.py, LEADER-1362 3번 · UP-419): 기본 일요일 10:00 KST 다운로드·데스크톱 정리안 → 집주인 Android. 시험은 끈다.
    files_tidy_watch: bool = True
    # 주식 AI 에이전트(stock/ai_agent.py, LEADER-1356): 국장·미장 장 시작 전 찬반 토론, 9:00 KST 보유 종목 아침 정리 → 집주인 Android. 시험은 끈다.
    stock_ai_watch: bool = True
    # 주식 가격 알림·보유 종목 하루 전 알림(stock/alert_watch.py, LEADER-1354 8·10번). 시험은 끈다.
    stock_watch: bool = True
    # 기사 모음에 고를 수 있는 다른 에이전트(LEADER-1101 6). 값은 세션 엔진(ccengine/config.py)과 같다 — 서버는 엔진을 import하지 않는다.
    # npm 전역 설치본은 `#!/usr/bin/env node` 스크립트라 node도 절대 경로로. 로그인은 이 맥 사용자 것(~/.codex·~/.kimi-code·~/.grok).
    news_codex_bin: str = "/opt/homebrew/bin/node /opt/homebrew/bin/codex"
    news_kimi_bin: str = "/opt/homebrew/bin/node /opt/homebrew/bin/kimi"
    news_kimi_config: str = str(Path.home() / ".kimi-code" / "config.toml")  # 모델마다 받는 노력([models] 칸만 읽는다)
    news_kimi_sessions: str = str(Path.home() / ".kimi-code" / "sessions")
    news_grok_bin: str = str(Path.home() / ".local" / "bin" / "grok")
    news_grok_sessions: str = str(Path.home() / ".grok" / "sessions")
    # OpenRouter 키는 부를 때마다 이 파일에서 읽는다(값을 두지 않는다).
    news_openrouter_key_file: str = str(Path.home() / "srv" / "moonlet" / "secrets" / "openrouter.key")
    news_openrouter_url: str = "https://openrouter.ai/api/v1"
    news_openrouter_model: str = "deepseek/deepseek-chat"  # 모델 "기본"
    # 그리핀이 tf 지시를 보내는 노드(엔진 MOONLET_CC_TF_NODE와 같게, AR-32). 이 노드의 사람 앞 티켓을 연결된 대화로 돌려보낸다.
    cc_tf_node: str = "moonlet:/"
    # '배포 상태' 화면의 배포 대기 변경(LEADER-533): 이 git 클론(운영은 배포 클론)의 origin/main을 fetch해
    # 마지막 앱 게시 뒤 머지된 클라이언트 커밋을 보인다(release_queue.py). 비우면 목록을 보이지 않는다.
    release_repo: str = str(SERVER_ROOT.parent)
    # '지금 배포'·'다시 시도'가 띄우는 배포 스크립트(LEADER-617 — tf를 거치지 않는다). 비우면 버튼이 거절한다.
    release_runner: str = str(SERVER_ROOT.parent / "scripts" / "release-now.sh")
    # 플랫폼별 배포 잠금 파일 폴더 — 배포 스크립트(scripts/release-lock.sh)와 같은 곳. 서버는 쥐어져 있는지만 본다.
    release_lock_dir: str = str(Path.home() / "srv" / "moonlet" / "locks")
    # 서버 예외를 보낼 Sentry DSN(crash_report.py, LEADER-900). 비어 있으면 Sentry를 켜지 않는다. 레포에 쓰지 않는다.
    sentry_dsn: str = ""
    sentry_environment: str = "production"
    # 부동산계산기 API(calcapi.fran.kr) 키(realcalc.py, LEADER-1031). 비밀 저장소 MOONLET_REALCALC_API_KEY가 채운다. 비면 계산을 부르지 않는다.
    realcalc_api_key: str = ""
    # 사람마다 등록한 증권 키를 잠그는 열쇠(stock/crypto.py, LEADER-1081, UP-310 A) — urlsafe base64 32바이트. 비밀 저장소
    # MOONLET_STOCK_KEY가 채운다. 비면 등록·조회를 거절한다. 바꾸거나 지우면 등록된 증권 키를 풀 수 없다.
    stock_key: str = Field(default="", repr=False)
    # 금감원 DART 오픈API 인증키(stock/info.py — 주식 종목 공시·국내 분기 실적, LEADER-1142·UP-351). 비면 비밀 저장소의
    # DART_API_KEY(Leader가 정한 이름)를 10분마다 다시 읽는다. 둘 다 없으면 공시·국내 실적 줄만 숨긴다.
    dart_api_key: str = Field(default="", repr=False)

    @property
    def vpn_dns_list(self) -> list[str]:
        return [d.strip() for d in self.vpn_dns.split(",") if d.strip()]

    @property
    def google_client_id_list(self) -> list[str]:
        return [c.strip() for c in self.google_client_ids.split(",") if c.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


class UnsafeSettings(RuntimeError):
    """이 설정으로는 서버를 띄우면 안 된다(fail-closed, issue #818)."""


def startup_problems(settings: Settings) -> list[str]:
    """서버를 띄우면 안 되는 설정 문제들(값은 담지 않는다 — 로그에 그대로 남는다).
    - 운영(dev_auth 꺼짐)인데 서명 키가 공개된 기본값·빈 값·32바이트 미만: 누구나 집주인 토큰을 만들 수 있다.
    - dev_auth가 켜졌는데 Google 클라이언트 ID가 채워짐: 운영 설정에서 이메일만으로 로그인되는 길이 열린다."""
    problems = []
    if not settings.dev_auth:
        if settings.jwt_secret == DEV_JWT_SECRET:
            problems.append("MOONLET_JWT_SECRET이 없어 레포에 공개된 개발용 기본값을 쓰게 됨")
        elif len(settings.jwt_secret.encode()) < MIN_JWT_SECRET_BYTES:
            problems.append(f"MOONLET_JWT_SECRET이 {MIN_JWT_SECRET_BYTES}바이트보다 짧음")
    elif settings.google_client_id_list:
        problems.append("MOONLET_DEV_AUTH=true인데 MOONLET_GOOGLE_CLIENT_IDS가 채워져 있음(운영 설정에 개발용 로그인)")
    return problems


def check_startup(settings: Settings) -> None:
    problems = startup_problems(settings)
    if problems:
        for p in problems:
            log.error("서버 시작 거부: %s", p)
        raise UnsafeSettings("서버 시작 거부: " + "; ".join(problems))


def _vault_settings() -> dict[str, str]:
    """비밀 토큰 저장소(~/.secrets/vault.json, DV-535)의 MOONLET_ 값 중 Settings 칸에 드는 것(칸 이름 → 값).
    서버 비밀 키(JWT_SECRET 등)를 server.env 대신 vault에 두는 자리(UP-219 답 B, DV-559).
    우선순위는 그대로: 프로세스 환경 > vault > server.env > 기본값 — 환경에 이미 있는 이름은 넘기지 않는다.
    os.environ에는 넣지 않는다 — 넣으면 서버가 띄우는 모든 자식 프로세스(tf·스튜디오 도구·claude)가 물려받는다(issue #824)."""
    prefix = secret_store.SERVER_PREFIX
    return {name[len(prefix):].lower(): value
            for name, value in secret_store.values(prefix).items()
            if name not in os.environ and name[len(prefix):].lower() in Settings.model_fields}


@lru_cache
def get_settings() -> Settings:
    return Settings(**_vault_settings())
