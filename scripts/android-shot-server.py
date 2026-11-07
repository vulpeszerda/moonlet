"""android-shot.sh가 띄우는 시험 서버: 개발용 로그인을 켜고, 그리핀 화면은 가짜 세션 엔진(server/tests/cc_fixtures.py)으로.

  cd server && uv run python ../scripts/android-shot-server.py <작업 폴더> <포트> <집주인 이메일>

운영 경로(~/srv/moonlet/)·server/.env·비밀 토큰 저장소·운영 세션 엔진·tf 노드를 쓰지 않는다. DB·releases는 <작업 폴더> 안에.
시험 데이터는 ui-snapshot.sh와 같은 가짜 엔진이라, 에뮬레이터 그림과 JVM 그림을 같은 내용으로 맞대 볼 수 있다.
"""

import os
import sys
from pathlib import Path

work, port, owner = Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[3]
work.mkdir(parents=True, exist_ok=True)
# moonlet_server를 불러오기 전에: 진짜 비밀 토큰 저장소·세션 엔진을 가리키지 않게(server/tests/conftest.py와 같은 이유)
os.environ["SECRETS_VAULT_FILE"] = str(work / "vault.json")
os.environ["MOONLET_CC_ENGINE_URL"] = "http://127.0.0.1:9"
os.environ["MOONLET_CC_TOKEN_FILE"] = str(work / "no-cc-engine.token")
SERVER = Path(__file__).resolve().parent.parent / "server"
sys.path[:0] = [str(SERVER), str(SERVER / "tests")]

import uvicorn  # noqa: E402
from cc_fixtures import FakeEngine  # noqa: E402

from moonlet_server import claude_quota, main  # noqa: E402
from moonlet_server.config import Settings  # noqa: E402

claude_quota.oauth_usage = lambda: None  # 이 맥의 진짜 Claude 로그인(키체인)을 읽지 않게
main.EngineClient = lambda settings: FakeEngine()
nodes = work / "nodes.toml"
nodes.write_text("")  # tf 노드 없음 — 진짜 moonlet tf에 닿지 않게
settings = Settings(
    _env_file=None, owner_email=owner, dev_auth=True, jwt_secret="android-shot-only-0123456789abcdef",
    database_url=f"sqlite:///{work / 'test.db'}", releases_dir=str(work / "releases"),
    tf_nodes_file=str(nodes), tf_watch=False, studio_tools="", studio_watch=False, cc_watch=False, release_repo="",
)
uvicorn.run(main.create_app(settings), host="127.0.0.1", port=port, log_level="warning")
