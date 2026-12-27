import os

import pytest

# server/.env(운영 server.env로의 symlink)·비밀 저장소에는 진짜 Sentry DSN이 있다. 시험이 일부러 낸 예외가 운영 Sentry에
# production으로 쌓이지 않게 DSN을 비운다(#717). fixture가 아니라 여기서 하는 까닭: main.py가 import될 때(시험을 모을 때)
# `app = create_app()`로 Sentry를 켜서 fixture보다 먼저다. env가 .env·저장소보다 앞선다. 연동 시험은 test_crash_report.py.
os.environ["MOONLET_SENTRY_DSN"] = ""
# 서버는 공개된 기본 서명 키로는 시작하지 않는다(issue #818). 시험이 모을 때 import되는 `app = create_app()`은 시험용 키로 띄운다.
# 환경 값이 저장소보다 앞서므로(config._vault_settings) 시험이 진짜 서명 키를 읽지도 않는다. 시험만의 예외다.
os.environ.setdefault("MOONLET_JWT_SECRET", "test-only-signing-key-0123456789abcdef")
# 증권 키를 잠그는 진짜 열쇠도 시험이 읽지 않게 비운다(LEADER-1081). 주식 시험은 자기 열쇠를 넣는다.
os.environ["MOONLET_STOCK_KEY"] = ""


@pytest.fixture(autouse=True)
def _no_real_media_tools(monkeypatch, tmp_path):
    # 기본 도구 위치(~/workspace/image-gen 등)는 이 맥에 실제로 있다. 시험이 진짜 도구를 부르거나 watch를 띄우지 않게
    # 끄고, 미디어 도구 시험(test_tools.py)만 가짜 도구를 넣는다.
    monkeypatch.setenv("MOONLET_STUDIO_TOOLS", "")
    monkeypatch.setenv("MOONLET_STUDIO_WATCH", "false")
    monkeypatch.setenv("MOONLET_GPU_WATCH", "false")  # 이 맥의 진짜 디스패처 파일을 보지 않게(test_gpu_watch.py가 가짜 파일로)
    # 출근 알림(morning.py)은 공공데이터 API·claude를 부른다 — 띄우지 않고, 그날 줄 파일도 임시로(test_morning.py가 가짜로 시험)
    monkeypatch.setenv("MOONLET_MORNING_WATCH", "false")
    monkeypatch.setenv("MOONLET_MORNING_FILE", str(tmp_path / "morning.json"))


@pytest.fixture(autouse=True)
def _no_real_cc_engine(monkeypatch, tmp_path):
    # 이 맥에는 운영 세션 엔진(127.0.0.1:8793, 진짜 토큰 파일)이 뜬다. 서버 시험이 거기에 닿지 않게
    # 없는 토큰 파일·닫힌 포트를 가리키고 이벤트 이어 받기를 끈다. 엔진 시험은 test_ccengine.py·test_cc.py가 따로 띄운다.
    monkeypatch.setenv("MOONLET_CC_ENGINE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("MOONLET_CC_TOKEN_FILE", str(tmp_path / "no-cc-engine.token"))
    monkeypatch.setenv("MOONLET_CC_WATCH", "false")
    # 브리핑 회차 작업은 진짜 뉴스 사이트와 claude(구독)를 부른다 — 시험에서는 띄우지 않는다(test_news.py가 가짜로 시험).
    monkeypatch.setenv("MOONLET_NEWS_WATCH", "false")
    # 생일·기념일 예약도 claude(구독)를 부르고 알림을 보낸다 — 시험에서는 띄우지 않는다(test_people.py가 tick을 직접 부른다).
    monkeypatch.setenv("MOONLET_PEOPLE_WATCH", "false")
    # 우리 집 부동산 예약 둘(관심 단지 주간 브리핑·정책 영향 알림)도 claude·계산 API를 부르고 알림을 보낸다 — 띄우지 않는다
    # (test_home_re_watch.py·test_home_re_policy.py가 tick을 직접 부른다).
    monkeypatch.setenv("MOONLET_HOME_RE_WATCH", "false")
    # 파일 정리안 예약도 이 맥의 진짜 다운로드 폴더를 읽고 claude를 부른다 — 띄우지 않는다(test_files_tidy.py가 tick·run을 직접 부른다).
    monkeypatch.setenv("MOONLET_FILES_TIDY_WATCH", "false")
    # 주식 AI 에이전트도 claude(구독)를 부르고 알림을 보낸다 — 띄우지 않는다(test_stock_ai.py가 tick을 직접 부른다).
    monkeypatch.setenv("MOONLET_STOCK_AI_WATCH", "false")
    # 주식 가격 알림·하루 전 알림 감시도 띄우지 않는다(test_stock_alerts.py가 tick을 직접 부른다).
    monkeypatch.setenv("MOONLET_STOCK_WATCH", "false")
    # 기사 모음에 고르는 다른 에이전트(LEADER-1101 6)의 진짜 CLI·기록 폴더·키 파일도 쓰지 않게(test_news_ai.py가 가짜로 시험).
    for name in ("CODEX_BIN", "KIMI_BIN", "KIMI_CONFIG", "KIMI_SESSIONS", "GROK_BIN", "GROK_SESSIONS", "OPENROUTER_KEY_FILE"):
        monkeypatch.setenv(f"MOONLET_NEWS_{name}", str(tmp_path / "news-agents" / name.lower()))
    monkeypatch.setenv("MOONLET_NEWS_OPENROUTER_URL", "http://127.0.0.1:9")
    from moonlet_server.ui.screens import news_ai
    news_ai._grok.clear()


@pytest.fixture(autouse=True)
def _no_real_vault(monkeypatch, tmp_path):
    # 이 맥에는 진짜 비밀 토큰 저장소(~/.secrets/vault.json)가 있다. 시험이 읽거나 쓰지 않게 임시 폴더를 가리킨다.
    monkeypatch.setenv("SECRETS_VAULT_FILE", str(tmp_path / "secrets" / "vault.json"))
    # 자동 실행용 Claude 1년 토큰 파일(~/.secrets/claude-code-oauth-token, UP-379 가)도 — 서버·엔진 모두 없는 파일을 가리킨다
    monkeypatch.setenv("MOONLET_CLAUDE_TOKEN_FILE", str(tmp_path / "secrets" / "no-claude-token"))
    monkeypatch.setenv("MOONLET_CC_CLAUDE_TOKEN_FILE", str(tmp_path / "secrets" / "no-claude-token"))


@pytest.fixture(autouse=True)
def _no_real_novels(monkeypatch, tmp_path):
    # 이 맥에는 집주인의 진짜 소설 폴더가 있다. 시험이 제목·본문을 읽지 않게 없는 임시 폴더를 가리킨다(test_novel.py가 지어낸 글로 채운다).
    monkeypatch.setenv("MOONLET_NOVEL_DIR", str(tmp_path / "novels"))


@pytest.fixture(autouse=True)
def _no_real_release_repo(monkeypatch):
    # 기본값은 이 체크아웃이다. 시험이 진짜 GitHub에서 fetch하지 않게 끄고, test_release_queue.py만 임시 저장소를 준다.
    monkeypatch.setenv("MOONLET_RELEASE_REPO", "")


@pytest.fixture(autouse=True)
def _no_real_release_locks(monkeypatch, tmp_path):
    # 기본 잠금 폴더(~/srv/moonlet/locks)는 운영 배포가 쓴다. 배포가 도는 동안 시험이 '배포 중'을 읽지 않게
    # 모든 시험의 기본값을 임시 폴더로 둔다(#446). 잠금 시험은 이 폴더나 자기 폴더에 잠금을 직접 잡는다.
    monkeypatch.setenv("MOONLET_RELEASE_LOCK_DIR", str(tmp_path / "locks"))


@pytest.fixture(autouse=True)
def _fresh_tf_caches():
    # tf 화면의 기억(모듈 이름·board·답한 결정)은 모듈 전역이고 노드 ID("tftf:/")·티켓 ID로 찾는다. 시험마다 같은 ID를 쓰니
    # 앞 시험이 남긴 값이 다음 시험에 보였다 — 병렬 실행에서 시험 순서가 바뀔 때만 드러났다(#492). 시험마다 비운다.
    from moonlet_server import tf
    from moonlet_server.ui.screens import cc, tf as tf_screen

    for cache in (tf_screen._NAMES, cc._TF_BOARDS, cc._TF_PREFIXES, cc._TF_ANSWERS, tf.CHANGED_AT):
        cache.clear()


@pytest.fixture(autouse=True)
def _fresh_cooking(monkeypatch):
    # 요리 화면의 바꾼 양·냉장고 찾기는 모듈 전역이고 (사람 id, 레시피 id)로 찾는다 — 시험마다 같은 id라 비운다(tf 캐시와 같은 까닭, #492).
    # 유튜브 자막은 진짜 yt-dlp·스킬을 부르지 않게 막는다(test_cooking.py가 가짜로 바꿔 시험).
    from moonlet_server import cooking
    from moonlet_server.ui.screens import cooking as cooking_screen

    cooking_screen._VIEWS.clear()
    cooking_screen._FRIDGE.clear()
    monkeypatch.setattr(cooking, "youtube_text", lambda *a: (_ for _ in ()).throw(AssertionError("진짜 유튜브")))


@pytest.fixture(autouse=True)
def _no_real_claude_usage(monkeypatch):
    # 이 맥에는 진짜 Claude 로그인이 있다. 시험이 키체인을 읽거나 Anthropic을 부르지 않게 조회를 끈다(UP-177).
    # 조회 자체는 test_claude_quota.py가 가짜 토큰·응답으로 시험한다.
    from moonlet_server import claude_quota

    monkeypatch.setattr(claude_quota, "oauth_usage", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_agent_clis(monkeypatch, tmp_path):
    # 'AI 사용량'(agent_usage.py)은 이 맥의 진짜 CLI(brew·npm·grok)와 Codex·Kimi 로그인 토큰을 쓴다. 시험이 진짜 CLI를
    # 업데이트하거나 토큰을 읽지 않게 모든 경로를 없는 임시 경로로 돌리고, `claude auth status`도 띄우지 않는다.
    # 가짜 명령은 test_agent_usage.py가 이 경로에 직접 만든다.
    from moonlet_server import agent_usage
    from moonlet_server.claude_login import ClaudeLoginManager, ClaudeStatus

    fake = tmp_path / "agent-clis"
    for name, value in {"BREW": fake / "brew", "NPM": fake / "npm", "CLAUDE": fake / "claude", "GROK": fake / "grok"}.items():
        monkeypatch.setattr(agent_usage, name, str(value))
    for name in ("NPM_ROOT", "CODEX_HOME", "KIMI_HOME"):
        monkeypatch.setattr(agent_usage, name, fake / name.lower())
    monkeypatch.setattr(agent_usage, "http_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("진짜 한도 조회")))
    monkeypatch.setattr(ClaudeLoginManager, "status_now", lambda self: ClaudeStatus(True))
    # 로그아웃으로 보이면 status()가 ~/.claude 인증 파일을 진짜 키체인에 옮기려 한다(DV-6314) — 시험에서는 막는다.
    from moonlet_server import claude_login
    monkeypatch.setattr(claude_login, "_sync_keychain_from_file", lambda: False)
    # 업데이트 대기 파일(agent_updates.py) 기본값은 releases_dir 옆(이 체크아웃의 server/data) — 시험마다 임시 파일로
    monkeypatch.setenv("MOONLET_AGENT_UPDATE_FILE", str(tmp_path / "agent-updates.json"))
    agent_usage.forget()
    agent_usage._failed.clear()


@pytest.fixture(autouse=True)
def _no_title_check(monkeypatch):
    # 제목 점검 안내(LEADER-774)는 첫 턴 글 뒤에 제목을 실어 붙는다. 가짜 에이전트는 글의 낱말(#slow 등)로 시나리오를 고르고
    # 시험은 받은 글을 그대로 비교하니, 모든 시험에서 끄고 test_title_check_*만 켠다.
    from moonlet_server.ccengine import runner

    monkeypatch.setattr(runner, "title_check_turn", lambda n: False)
