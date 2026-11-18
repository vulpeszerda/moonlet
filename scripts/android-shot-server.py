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

import asyncio  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402

import uvicorn  # noqa: E402
from cc_fixtures import TF_LINKS, FakeEngine  # noqa: E402
from test_tf import BAND_BOARD  # noqa: E402
from test_ui_snapshot import CHAIN_SHOWS, SHOW_CHAT, with_chains  # noqa: E402
from ui_fixtures import FAKE_CLI, SHOW  # noqa: E402

from moonlet_server import claude_quota, main  # noqa: E402
from moonlet_server.cc import session_topic  # noqa: E402
from moonlet_server.config import Settings  # noqa: E402

claude_quota.oauth_usage = lambda: None  # 이 맥의 진짜 Claude 로그인(키체인)을 읽지 않게

# 보낸 뒤 답이 흘러 들어오는 모습(LEADER-643 — 내 말이 맨 위에 붙고 답이 아래로 채워짐)을 찍게, 보낸 글은 대화에 남기고
# 그 턴의 답은 몇 초에 걸쳐 한 문단씩 늘어난다(진짜 엔진처럼 보낸 글은 바로 user 이벤트, 답은 지금 턴 live.text).
ANSWER = [f"{i}번째 문단이에요. 답이 이 아래로 차례로 채워지고, 화면은 방금 보낸 내 말을 맨 위에 둔 채 따라 내려가지 않아요." for i in range(1, 13)]
STEP = 2.0  # 초마다 한 문단


class ShotEngine(FakeEngine):
    sent: dict = {}  # 세션 → (보낸 글, 보낸 시각)
    queued: dict = {}  # 답하는 중에 보낸 글 → 대기 말풍선(LEADER-656). 요청마다 새 엔진이라 클래스에 둔다

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.waiting = self.queued

    def send(self, sid, text, files=None, cid=None, **extra):
        super().send(sid, text, files, cid, **extra)
        if sid in self.sent:  # 답하는 중 — 진짜 엔진처럼 대화에 끼우지 않고 기다린다
            w = self.waiting.setdefault(sid, {"items": [], "now": True})
            w["items"].append({"id": len(w["items"]) + 1, "text": text, "files": []})
            return {"queued": True}
        self.sent[sid] = (text, time.time())
        return {"queued": False}

    def events(self, sid, limit=30):
        evs = super().events(sid, limit)
        if sid in self.sent:
            text, at = self.sent[sid]
            evs = [*evs, {"seq": 10_000, "session": sid, "turn": 10_000, "kind": "user", "at": at, "data": {"text": text}}]
            if text.startswith("cmd"):  # 명령어를 차례로 돌리는 턴(LEADER-880 깜빡임 녹화): 진짜 엔진처럼 tool·tool_result가 흘러 들어온다
                evs += [{"seq": 10_001 + i, "session": sid, "turn": 10_000, "kind": k, "at": at + t, "data": d}
                        for i, (t, k, d) in enumerate(e for e in TOOL_STEPS if e[0] <= time.time() - at)]
        return evs[-limit:]

    def session(self, sid):
        out = super().session(sid)
        if sid in self.sent:
            text, at = self.sent[sid]
            gone = time.time() - at
            if text.startswith("cmd"):
                n = max(0, min(len(ANSWER), int((gone - TOOL_STEPS[-1][0]) / STEP)))
                status = "생각하는 중…" if n == 0 else "답 쓰는 중"
            else:
                n, status = min(len(ANSWER), int(gone / STEP)), "생각하는 중…"
            out = {**out, "session": {**out["session"], "status": "running"},
                   "live": {"text": "\n\n".join(ANSWER[:n]), "status": status, "todos": []}}
        return out


# 보낸 뒤 (초, 종류, 데이터): 명령어 넷을 2초 간격으로 돌린 뒤 답을 쓴다
TOOL_STEPS = [(1 + 2 * i + (k == "tool_result"), k, {"id": f"c{i}", "name": "Bash", "summary": f"grep -n flicker log-{i}.txt"} if k == "tool"
               else {"id": f"c{i}", "ok": True, "summary": f"{i + 1}줄 찾음"})
              for i in range(4) for k in ("tool", "tool_result")]


main.EngineClient = lambda settings: ShotEngine()
# tf 노드는 서버 시험의 가짜 CLI(ui_fixtures.FAKE_CLI) 하나뿐 — 진짜 moonlet tf에 닿지 않는다.
# 세션 8 대화에 tf 진행 버블(LEADER-590)이 뜨게 시험(test_progress_band_above_composer)과 같은 board·연결을 쓴다.
# 티켓 상세 상태 카드 장면(LEADER-902: tf/moonlet.LEADER-849·850·852·853·851, UX-234)은 ui-snapshot과 같은 사슬 티켓을 더한다.
tfbin = work / "tfbin"
tfbin.mkdir(exist_ok=True)
cli = tfbin / "taskforce"
cli.write_text(FAKE_CLI.format(python=sys.executable))
cli.chmod(0o755)
board = {**BAND_BOARD, "modules": with_chains(BAND_BOARD["modules"])}
(tfbin / "data.json").write_text(json.dumps({"board": board, "show": SHOW, "shows": {**CHAIN_SHOWS, "LEADER-470": SHOW_CHAT}},
                                            ensure_ascii=False))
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
app = main.create_app(settings)


async def ticker():
    """진짜 엔진 감시(CcWatcher)처럼 답이 늘 때마다 그 세션 화면을 다시 받으라고 웹소켓으로 알린다(cc_watch는 꺼 둠)."""
    while True:
        await asyncio.sleep(1.0)
        hub = getattr(app.state, "hub", None)
        if hub and ShotEngine.sent:
            await hub.broadcast({"type": "ui", "topics": [session_topic(s) for s in ShotEngine.sent]})


async def serve():
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    tick = asyncio.create_task(ticker())
    await server.serve()
    tick.cancel()


asyncio.run(serve())
