"""android-shot.sh가 띄우는 시험 서버: 개발용 로그인을 켜고, 그리핀 화면은 가짜 세션 엔진(server/tests/cc_fixtures.py)으로.
브리핑은 server/tests/news_fixtures.py 회차, 기사 노바 대화는 가짜 엔진이 대상별로 기억한다(DV-1566).

  cd server && uv run python ../scripts/android-shot-server.py <작업 폴더> <포트> <집주인 이메일> [<가족 이메일>]
  가족 이메일을 주면 브리핑을 보는 가족(crew + news)을 하나 만든다 — android-shot.sh --family가 그 계정으로 로그인한다(LEADER-1177).

운영 경로(~/srv/moonlet/)·server/.env·비밀 토큰 저장소·운영 세션 엔진·진짜 tf 노드를 쓰지 않는다. DB·releases·가짜 tf CLI는 <작업 폴더> 안에.
시험 데이터는 ui-snapshot.sh와 같은 가짜 엔진이라, 에뮬레이터 그림과 JVM 그림을 같은 내용으로 맞대 볼 수 있다.
"""

import os
import sys
from pathlib import Path

work, port, owner = Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[3]
guest = sys.argv[4] if len(sys.argv) > 4 else None
work.mkdir(parents=True, exist_ok=True)
# moonlet_server를 불러오기 전에: 진짜 비밀 토큰 저장소·세션 엔진을 가리키지 않게(server/tests/conftest.py와 같은 이유)
os.environ["SECRETS_VAULT_FILE"] = str(work / "vault.json")
os.environ["MOONLET_CC_ENGINE_URL"] = "http://127.0.0.1:9"
os.environ["MOONLET_CC_TOKEN_FILE"] = str(work / "no-cc-engine.token")
# `from moonlet_server import main`이 환경 설정으로 모듈 app을 만들며 서명 키를 검사한다(issue #818) — conftest와 같은 시험용 값(issue #862)
os.environ.setdefault("MOONLET_JWT_SECRET", "test-only-signing-key-0123456789abcdef")
# 파일·서재의 맥미니 '홈'이 이 맥의 진짜 홈이 아니라 시험 파일만 든 폴더가 되게(issue #1202)
os.environ["HOME"] = str(work / "home")
SERVER = Path(__file__).resolve().parent.parent / "server"
sys.path[:0] = [str(SERVER), str(SERVER / "tests")]

import asyncio  # noqa: E402
import json  # noqa: E402
import struct  # noqa: E402
import time  # noqa: E402
import zlib  # noqa: E402

import uvicorn  # noqa: E402
import cc_fixtures  # noqa: E402
from cc_fixtures import TF_LINKS, FakeEngine  # noqa: E402
from news_fixtures import fill_news  # noqa: E402
from novel_fixtures import fill_novels  # noqa: E402
import test_figure as figs  # noqa: E402
from test_chat_ui import block  # noqa: E402
from test_tf import BAND_BOARD  # noqa: E402
from test_ui_snapshot import CHAIN_SHOWS, SHOW_CHAT, with_chains  # noqa: E402
from ui_fixtures import FAKE_CLI, SHOW  # noqa: E402

from moonlet_server import claude_quota, main  # noqa: E402
from moonlet_server.cc import session_topic  # noqa: E402
from moonlet_server.bootstrap import seed  # noqa: E402
from moonlet_server.config import Settings  # noqa: E402
from moonlet_server.db import Database  # noqa: E402
from moonlet_server.models import Role, RolePermission, User, UserStatus  # noqa: E402
from moonlet_server.news.models import NewsIssue  # noqa: E402

claude_quota.oauth_usage = lambda: None  # 이 맥의 진짜 Claude 로그인(키체인)을 읽지 않게

# 보낸 뒤 답이 흘러 들어오는 모습(LEADER-643 — 내 말이 맨 위에 붙고 답이 아래로 채워짐)을 찍게, 보낸 글은 대화에 남기고
# 그 턴의 답은 몇 초에 걸쳐 한 문단씩 늘어난다(진짜 엔진처럼 보낸 글은 바로 user 이벤트, 답은 지금 턴 live.text).
ANSWER = [f"{i}번째 문단이에요. 답이 이 아래로 차례로 채워지고, 화면은 방금 보낸 내 말을 맨 위에 둔 채 따라 내려가지 않아요." for i in range(1, 13)]
STEP = 2.0  # 초마다 한 문단

# 차트·그림(LEADER-1092): 그리핀 대화 40(griffin/40)과 tf 티켓 LEADER-1092(tf/LEADER-1092 — 본문·결과). 답 하나에 블록 다섯까지라 둘로 나눈다
FIGURE_SID = 40
_figs = [block({"template": "chart", "data": d}) for d in (*figs.SEVEN, figs.EMPTY)]
_dots = {"size": [304, 70],"desc": "붙어 있는 작은 점 둘과 네모 하나", "draw": [  # 작은 도형 누르기
    {"op": kind, **at, "fill": color, "label": name, "click": {"type": "sheet", "title": name, "body": [{"type": "text", "text": f"{name} 시트"}]}}
    for kind, at, color, name in (("circle", {"cx": 60, "cy": 30, "r": 5}, "chart_1", "왼쪽 점"), ("circle", {"cx": 76, "cy": 30, "r": 5}, "chart_2", "오른쪽 점"),
                                  ("rect", {"x": 220, "y": 24, "w": 12, "h": 12}, "chart_3", "작은 네모"))]}
_photos = {"images": [{"url": f"https://www.gstatic.com/webp/gallery/{i}.jpg"} for i in (1, 2)]}  # 누르면 사진 크게 보기(issue #1202)
FIGURES = ["\n\n".join([block({"template": "canvas", "data": figs.ROOM}), *_figs[:4]]),
           "\n\n".join([*_figs[4:], block({"template": "canvas", "data": _dots})]),
           block({"template": "gallery", "data": _photos})]


def fill_home(home: Path) -> None:
    """서재·파일 메뉴의 시험 파일(issue #1202): 글 하나(문단 60개)와 그림 네 장짜리 만화 폴더. moonlet://files → [홈]."""
    (home / "만화").mkdir(parents=True, exist_ok=True)
    (home / "시험 글.txt").write_text("\n".join(f"{i}번째 문단. 등대의 불이 꺼지자 바다는 조용해졌다. 노인은 성냥을 찾아 주머니를 더듬었다." for i in range(1, 61)))
    w, h = 600, 900
    for i, rgb in enumerate([(230, 230, 230), (250, 220, 200), (200, 230, 250), (210, 240, 210)], 1):
        raw = zlib.compress((b"\0" + bytes(rgb) * w) * h)
        chunks = ((b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)), (b"IDAT", raw), (b"IEND", b""))
        (home / "만화" / f"{i:02}.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(
            struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d)) for k, d in chunks))


fill_home(work / "home")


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
        if sid == FIGURE_SID and sid not in self.sent:
            return [{"seq": i, "session": sid, "turn": i, "kind": "text", "at": time.time() - 60 + i, "data": {"text": t}}
                    for i, t in enumerate(FIGURES, 1)][-limit:]
        evs = super().events(sid, limit)
        if sid in self.sent:
            text, at = self.sent[sid]
            evs = [*evs, {"seq": 10_000, "session": sid, "turn": 10_000, "kind": "user", "at": at, "data": {"text": text}}]
            if text.startswith("cmd"):  # 명령어를 차례로 돌리는 턴(LEADER-880 깜빡임 녹화): 진짜 엔진처럼 tool·tool_result가 흘러 들어온다
                evs += [{"seq": 10_001 + i, "session": sid, "turn": 10_000, "kind": k, "at": at + t, "data": d}
                        for i, (t, k, d) in enumerate(e for e in TOOL_STEPS if e[0] <= time.time() - at)]
        return evs[-limit:]

    def session(self, sid):
        out = super().session(6 if sid == FIGURE_SID else sid)
        if sid == FIGURE_SID:
            out = {**out, "session": {**out["session"], "id": sid, "title": "차트와 그림"}}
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


# 브리핑 기사 노바(DV-1566): 첫 질문으로 대화를 열면 엔진처럼 대상(news.article:<기사>:u<사람>)으로 목록에 남아, 같은 기사를 다시 열면
# 서버가 그 대화를 이어 갈 번호로 준다. 답은 NOVA_STEP초마다 한 문단씩 흐르고, 다 오면 쉬는 대화(내 말·답·턴 끝)가 된다.
NOVA_ANSWER = ["연준이 금리를 그대로 두면 국내 은행도 대출 금리를 서둘러 내리기 어려워요.",
               "변동금리 대출이라면 다음 금리 조정 때 지금과 비슷한 이자가 나올 가능성이 커요.",
               "다만 한은이 따로 움직일 수 있으니 1월 금통위 결과를 함께 보면 좋아요."]
NOVA_STEP = 2.0
GUEST_TF_SID = 950  # --family: 가족 기사 토론 대화(tf 카드·진행 띠, 아래 seed에서 만든다)
GUEST_TF_EVENTS = [cc_fixtures._ev(1, "user", {"text": "다크 모드 있으면 좋겠어. tf에 보내 줘"}, GUEST_TF_SID),
                   cc_fixtures._ev(2, "tf_ticket", {"ticket": "LEADER-590", "title": "다크 모드 요청", "node": "tftf:/"}, GUEST_TF_SID),
                   cc_fixtures._ev(3, "text", {"text": "LEADER-590으로 보냈어요. 집주인 결정 UP-14를 기다리고 있어요."}, GUEST_TF_SID),
                   cc_fixtures._ev(4, "tf_ticket", {"ticket": "UP-14", "title": "머지 요청: PR #370", "node": "tftf:/"}, GUEST_TF_SID),
                   cc_fixtures._ev(5, "turn_end", {"status": "ok", "duration_ms": 4000}, GUEST_TF_SID)]


class ShotNovaEngine(ShotEngine):
    nova: dict = {}  # 세션 번호 → 연 질문(요청마다 새 엔진이라 클래스에 둔다)

    def create_session(self, repo_id, text, files=None, **extra):
        if extra.get("scope") != "nova":
            return super().create_session(repo_id, text, files, **extra)
        self._go("create_session", repo_id, text, files or [], extra)
        cid = extra.get("cid")
        if cid in self.commands:
            return {**self.scoped_[-1], "again": True}
        sid = 900 + len(self.nova)
        now = time.time()
        self.scoped_.append({**cc_fixtures.SESSIONS[0], "id": sid, "repo_id": 0, "title": text[:40], "status": "idle",
                             "scope": "nova", "target": extra.get("target"), "backend": extra.get("backend") or "claude",
                             "created_at": now, "updated_at": now})
        self.nova[sid] = text
        self.sent[sid] = (text, now)
        if cid:
            self.commands[cid] = sid
        return self.scoped_[-1]

    def _nova_done(self, sid):
        return time.time() - self.sent[sid][1] >= len(NOVA_ANSWER) * NOVA_STEP

    def events(self, sid, limit=30):
        if sid == GUEST_TF_SID:
            return GUEST_TF_EVENTS[-limit:]
        if sid not in self.nova:
            return super().events(sid, limit)
        text, at = self.sent[sid]
        evs = [{"seq": 1, "session": sid, "turn": 1, "kind": "user", "at": at, "data": {"text": text}}]
        if self._nova_done(sid):
            evs += [{"seq": 2, "session": sid, "turn": 1, "kind": "text", "at": at + 6, "data": {"text": "\n\n".join(NOVA_ANSWER)}},
                    {"seq": 3, "session": sid, "turn": 1, "kind": "turn_end", "at": at + 6,
                     "data": {"status": "ok", "cost_usd": 0.01, "duration_ms": 6000, "num_turns": 1}}]
        return evs[-limit:]

    def session(self, sid):
        if sid not in self.nova:
            return super().session(sid)
        out = FakeEngine.session(self, sid)
        if self._nova_done(sid):
            return out
        n = int((time.time() - self.sent[sid][1]) / NOVA_STEP)
        return {**out, "session": {**out["session"], "status": "running"},
                "live": {"text": "\n\n".join(NOVA_ANSWER[:n]), "status": "생각하는 중…" if n == 0 else "답 쓰는 중", "todos": []}}


main.EngineClient = lambda settings: ShotNovaEngine()
# tf 노드는 서버 시험의 가짜 CLI(ui_fixtures.FAKE_CLI) 하나뿐 — 진짜 moonlet tf에 닿지 않는다.
# 세션 8 대화에 tf 진행 버블(LEADER-590)이 뜨게 시험(test_progress_band_above_composer)과 같은 board·연결을 쓴다.
# 티켓 상세 상태 카드 장면(LEADER-902: tf/moonlet.LEADER-849·850·852·853·851, UX-234)은 ui-snapshot과 같은 사슬 티켓을 더한다.
tfbin = work / "tfbin"
tfbin.mkdir(exist_ok=True)
cli = tfbin / "taskforce"
cli.write_text(FAKE_CLI.format(python=sys.executable))
cli.chmod(0o755)
FIGURE_SHOW = {**SHOW_CHAT, "id": "LEADER-1092", "title": "차트와 그림", "body": FIGURES[0], "attachments": [], "thread": []}
board = {**BAND_BOARD, "modules": with_chains(BAND_BOARD["modules"])}
(tfbin / "data.json").write_text(json.dumps({"board": board, "show": SHOW, "shows": {**CHAIN_SHOWS, "LEADER-470": SHOW_CHAT, "LEADER-1092": FIGURE_SHOW}},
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
    news_watch=False,  # 진짜 브리핑 회차(출처 가져오기·claude 호출)를 돌리지 않는다
    novel_dir=str(work / "novel"),  # 이 맥의 진짜 소설 폴더를 읽지 않는다 — 아래에서 지어낸 작품 넷을 쓴다
)
# 브리핑 시험 데이터(DV-1566): 서버 시험·ui-snapshot과 같은 회차(news_fixtures). 새 DB라 첫 기사(해외, 연준) 번호는 1 —
# 노바 시트 녹화는 moonlet://news/article?id=1. 그 기사에 추천 질문을 단다(칩을 누르면 시트가 반 높이로 열리고 질문이 간다).
# 롤플레이 대화(UX-371 OOC 칩·지시 칸): moonlet://admin.cc/session?s=350 — 그리핀 목록에는 안 보인다(menu=roleplay)
FakeEngine.scoped_ = [*FakeEngine.scoped_, *cc_fixtures.RP_CHATS]
news_db = Database(settings.database_url)
news_db.create_all()
with news_db.open() as s:
    seed(s, owner)
    owner_id = s.query(User).filter(User.email == owner).one().id
    if guest:  # --family: 브리핑을 보는 가족 하나(crew 역할에 news를 더한다 — 운영 가족 역할과 같은 권한을 흉내)
        crew = s.get(Role, "crew")
        if "news" not in crew.permission_keys:
            crew.permissions.append(RolePermission(permission_key="news"))
        s.add(User(email=guest, display_name="가족", role_key="crew", status=UserStatus.ACTIVE))
        s.commit()
        # 가족 기사 토론 대화(DV-3775, UX-354): tf 카드·진행 띠가 누를 수 없는 읽기 전용으로 보이는지 —
        # moonlet://admin.cc/session?s=950. 지시 셋(띠가 접힌다), 그중 LEADER-590은 집주인 결정 UP-14를 기다린다.
        gid = s.query(User).filter(User.email == guest).one().id
        now = time.time()
        FakeEngine.scoped_ = [*FakeEngine.scoped_, {**cc_fixtures.SESSIONS[0], "id": GUEST_TF_SID, "repo_id": 0, "title": "다크 모드 요청",
                                                    "status": "idle", "scope": "nova", "target": f"news.article:1:u{gid}",
                                                    "backend": "claude", "created_at": now, "updated_at": now}]
        TF_LINKS.extend({**TF_LINKS[0], "id": 40 + i, "session_id": GUEST_TF_SID, "root": r, "title": t}
                        for i, (r, t) in enumerate([("LEADER-581", "세션 목록 아이콘"), ("LEADER-582", "입력창 위 진행 띠"),
                                                    ("LEADER-590", "다크 모드 요청")]))
news = fill_news(news_db, owner_id)
with news_db.open() as s:
    s.get(NewsIssue, news["issues"][0]).questions = ["내 대출 금리엔 어떤 영향이 있어?", "환율은 어떻게 될까?"]
    s.commit()
print("브리핑 기사:", news["issues"][:3], flush=True)
fill_novels(news_db, owner_id, work / "novel")  # moonlet://novel → [이어 읽기]·카드 → 화 목록 → 읽기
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
