"""android-shot.sh가 띄우는 시험 서버: 개발용 로그인을 켜고, 그리핀 화면은 가짜 세션 엔진(server/tests/cc_fixtures.py)으로.

  cd server && uv run python ../scripts/android-shot-server.py <작업 폴더> <포트> <집주인 이메일>

운영 경로(~/srv/moonlet/)·server/.env·비밀 토큰 저장소·운영 세션 엔진·진짜 tf 노드를 쓰지 않는다. DB·releases·가짜 tf CLI는 <작업 폴더> 안에.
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

import json  # noqa: E402

import uvicorn  # noqa: E402
from cc_fixtures import TF_LINKS, FakeEngine  # noqa: E402
from test_tf import BAND_BOARD  # noqa: E402
from ui_fixtures import FAKE_CLI, SHOW  # noqa: E402

from moonlet_server import claude_quota, main  # noqa: E402
from moonlet_server.config import Settings  # noqa: E402

claude_quota.oauth_usage = lambda: None  # 이 맥의 진짜 Claude 로그인(키체인)을 읽지 않게
main.EngineClient = lambda settings: FakeEngine()
# tf 노드는 서버 시험의 가짜 CLI(ui_fixtures.FAKE_CLI) 하나뿐 — 진짜 moonlet tf에 닿지 않는다.
# 세션 8 대화에 tf 진행 버블(LEADER-590)이 뜨게 시험(test_progress_band_above_composer)과 같은 board·연결을 쓴다.
tfbin = work / "tfbin"
tfbin.mkdir(exist_ok=True)
cli = tfbin / "taskforce"
cli.write_text(FAKE_CLI.format(python=sys.executable))
cli.chmod(0o755)
(tfbin / "data.json").write_text(json.dumps({"board": BAND_BOARD, "show": SHOW}, ensure_ascii=False))
(work / "tftf").mkdir(exist_ok=True)
TF_LINKS.extend([{**TF_LINKS[0], "id": 30, "session_id": 8, "root": "LEADER-581", "title": "세션 목록 아이콘"},
                 {**TF_LINKS[0], "id": 31, "session_id": 8, "root": "LEADER-582", "title": "입력창 위 진행 띠"}])
nodes = work / "nodes.toml"
nodes.write_text(f'[[nodes]]\nid = "tftf:/"\npath = "{work / "tftf"}"\nparent = ""\npid = {os.getpid()}\ncli = "{cli}"\n'
                 f'alive_at = 4102444800\nbeat = 30.0\nstate = "running"\n')
settings = Settings(
    _env_file=None, owner_email=owner, dev_auth=True, jwt_secret="android-shot-only-0123456789abcdef",
    database_url=f"sqlite:///{work / 'test.db'}", releases_dir=str(work / "releases"),
    tf_nodes_file=str(nodes), tf_watch=False, studio_tools="", studio_watch=False, cc_watch=False, release_repo="",
    cc_tf_node="tftf:/",
)
uvicorn.run(main.create_app(settings), host="127.0.0.1", port=port, log_level="warning")
