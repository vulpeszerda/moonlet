"""노바(메뉴별 AI 도우미, 집주인 지시 LEADER-889 · 설계 UX-232): 그리핀 홈 [노바] → 새 대화 → 대화 [⋮] 이전 대화·새 대화.

- 서버: nova 소속 목록·새 대화·열기·보내기(하네스 = 그리핀 팩의 읽기 도구) · 집주인만 · 그리핀 목록에 안 섞임.
- 엔진: nova 소속만 노바 읽기 도구(MCP moonlet_nova)를 실을 수 있고, 그 MCP 하나만 붙는다.
- 읽기 도구(nova_mcp): griffin 소속만 찾고 읽는다 · DB는 읽기 전용.
"""

import json
import sqlite3
import time
from pathlib import Path

import pytest

import cc_fixtures as fx
from cc_fixtures import FakeEngine
from moonlet_server import cc, nova_packs
from moonlet_server.ccengine import nova_mcp
from moonlet_server.ccengine.store import Store
from test_api import OWNER, login
from test_cc import FAMILY
from test_ccengine import cfg, eng, fake_calls  # noqa: F401  (fixture 재사용)
from test_ccengine_scope import harness as tf_harness
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

P = {"scope": "nova", "target": "admin.cc"}
NOVA_TOOLS = list(nova_mcp.TOOLS)


def test_server_pack_names_the_same_read_tools_as_the_engine():
    """서버는 엔진 코드를 import하지 않아(test_cc.test_server_does_not_import_engine) 도구 이름을 따로 적는다 — 둘이 같아야 엔진이 받는다.
    그리핀 팩은 읽기 도구 + tf 창구 다섯(LEADER-934 — 엔진이 nova·admin.cc에만 허락한다, test_cc_nova_tf)."""
    from moonlet_server.ccengine import profile
    assert list(nova_packs.NOVA_READ_TOOLS) == NOVA_TOOLS
    assert nova_packs.TF_TOOLS == profile.TF_TOOLS
    assert nova_packs.pack("admin.cc").tools == nova_packs.NOVA_READ_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
    # 모든 팩이 tf 창구·파일 보내기를 싣고(LEADER-1176·1304), 엔진은 노바면 대상 꼴(`:` 붙은 것 포함)과 상관없이 허락한다
    tail = nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
    for target in ("admin.cc", "news", "news.article:1:u1", "calc", "calc:loan", "stock", "stock:005930"):
        p = nova_packs.pack(target)
        assert p.tools[-len(tail):] == tail, target
        assert set(p.tools) <= set(profile.of("nova").limit("nova", target)), target
        assert profile.tf_allowed("nova", target), target
    assert nova_packs.NEWS_TOOLS == profile.NEWS_TOOLS and set(profile.NOVA_NEWS_TARGETS) == {nova_packs.NEWS}


def _nova(sid, title, status, ago, target="admin.cc", **kw):
    return {**fx._tf_chat(sid, title, status, ago, **kw), "model": "claude-sonnet-5", "scope": "nova", "target": target}


IDLE, RUNNING, ARCHIVED = _nova(41, "버튼 색 얘기한 세션 찾아줘", "idle", 60), _nova(42, "지금 도는 세션은?", "running", 5), \
    _nova(43, "옛 노바 대화", "closed", 86400 * 9)


def engine(client, *rows) -> FakeEngine:
    e = FakeEngine()
    e.scoped_ = list(rows)
    client.app.state.cc = e
    return e


# ── 서버 ──

def test_list_new_and_start_open_nova_with_griffin_read_pack(env):
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, IDLE, RUNNING, ARCHIVED, fx.TF_CHAT_RUNNING)
    # 새 대화(버튼을 누르면 늘 여기): 제목 '노바' · 문양 · 아래 줄 메뉴 이름만 · 입력창 아랫줄 모델 칩 · 소속을 실어 연다(UX-251)
    d = client.get("/api/cc/new", params=P, headers=owner).json()
    assert (d["title"], d["subtitle"], d["glyph"], d["start"]) == ("노바", "그리핀", "nova", P)
    assert d["greeting"] == {"title": "노바에게 물어봐요", "icon": "chat",
                             "note": "그리핀 세션을 찾고, tf에 일을 맡기거나 소식을 읽어요\ntf에 보내거나 답하기 전엔 먼저 물어봐요"}
    # 에이전트 칩 줄: 노바가 고를 수 있는(도구 제한을 실행 전에 지키는, #733) 에이전트 중 엔진에 있는 것 — 그리핀 새 세션 칩 그대로
    assert [a["id"] for a in d["agents"]] == list(nova_packs.BACKENDS) and (d["agent"], d["draft"]) == ("claude", True)
    [chip] = d["composer"]["tools"]
    assert (chip["type"], chip["model"], chip["effort"], chip["op"]) == ("model", "claude-sonnet-5", "", "draft")
    assert [c["id"] for c in chip["choices"]] == ["claude-sonnet-5", "fable", "opus", "sonnet", "haiku"] and "max" in chip["efforts"]  # fable도(LEADER-1481)
    assert next(c for c in chip["choices"] if c["id"] == "fable")["note"] == "가장 어렵고 긴 작업"
    assert {"attach", "plus"}.isdisjoint(d["composer"])  # 첨부·[+]는 그대로 없다
    assert "value" not in d["composer"]
    # 첫 질문 미리 채우기 p(뷰어 열기 실패 [노바에게 묻기], LEADER-1360 UX-433 ①'): 입력창에만 — 보내기는 사람이
    pre = client.get("/api/cc/new", params={**P, "p": "이 파일이 왜 안 열리는지 봐 줘"}, headers=owner).json()
    assert pre["composer"]["value"] == "이 파일이 왜 안 열리는지 봐 줘" and pre["start"] == P
    # 앱 바 [⋮]: 보내기 전에도 '이전 대화' 한 줄(새 대화 줄은 뺀다 — LEADER-952 · UX-253)
    assert d["menu"] == [{"icon": "history", "title": "이전 대화", "note": "이 메뉴에서 노바와 나눈 대화를 봐요",
                          "do": {"route": "admin.cc", "params": P}}]
    # 그리핀 본 세션의 새 세션 화면에는 [⋮]가 없다(지금 모습 그대로)
    assert "menu" not in client.get("/api/cc/new", headers=owner).json()
    # 모델 칩에서 고르면(draft) 첫 메시지에 실린다
    from test_cc import action
    assert action(client, owner, "admin.cc/new", "draft", params=P, args={"model": "opus"}, form={"backend": "claude"}).status_code == 200
    assert action(client, owner, "admin.cc/new", "draft", params=P, args={"effort": "high"}, form={"backend": "claude"}).status_code == 200
    chip = client.get("/api/cc/new", params=P, headers=owner).json()["composer"]["tools"][0]
    assert (chip["model"], chip["effort"]) == ("opus", "high")
    assert not [c for c in e.calls if c[0] == "create_session"], "새 대화 화면만 열어서는 대화가 생기지 않는다(첫 메시지 때)"
    # 이전 대화: 이 메뉴의 노바 대화만(tf 모듈 대화·그리핀 세션 없음)
    d = client.get("/api/cc/list", params=P, headers=owner).json()
    assert (d["title"], d["subtitle"]) == ("이전 대화", "노바 · 그리핀")
    assert [s["id"] for s in d["sessions"]] == [41, 42] and d["topics"] == [cc.scope_topic("nova")]
    assert d["fab"]["do"] == {"route": "admin.cc/new", "params": P}
    assert [(a["icon"], a["do"]) for a in d["actions"]] == [("archive", {"route": "admin.cc/archive", "params": P})]
    assert [s["id"] for s in client.get("/api/cc/list", params={**P, "archive": 1}, headers=owner).json()["sessions"]] == [43]
    # 그리핀 홈·목록에는 노바 대화가 없다
    home = client.get("/api/cc/list", params={"v": 4}, headers=owner).json()
    assert not {41, 42, 43} & {s["id"] for s in home["sessions"]}
    # 첫 메시지 → 엔진 세션: nova 소속 · 메뉴 키 target · 그리핀 팩 하네스(읽기 도구 + tf 창구, 기본 Sonnet 5) · 고른 모델·노력
    r = client.post("/api/cc/sessions", json={"text": "버튼 색 얘기한 세션 찾아줘", "cid": "n1", "backend": "claude", **P}, headers=owner)
    assert r.status_code == 200, r.text
    [(_, repo_id, text, files, extra)] = [c for c in e.calls if c[0] == "create_session"]
    assert (repo_id, files, extra["scope"], extra["target"]) == (0, [], "nova", "admin.cc")
    assert (extra["backend"], extra["model"], extra["effort"]) == ("claude", "opus", "high")
    h = extra["harness"]
    assert (h["tools"], h["model"]) == (NOVA_TOOLS + list(nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS), "claude-sonnet-5") and Path(h["cwd"]).is_dir()
    assert "너는 노바다" in h["prompt"] and "moonlet://griffin/" in h["prompt"] and "owner_said" in h["prompt"]
    # 보냈으니 고른 것은 잊는다 — 다음 새 대화는 기본(Sonnet 5 · 기본 노력)
    chip = client.get("/api/cc/new", params=P, headers=owner).json()["composer"]["tools"][0]
    assert (chip["model"], chip["effort"]) == ("claude-sonnet-5", "")
    # 없는 메뉴 · 파일 첨부 · 노바가 고를 수 없는 백엔드(OpenRouter 채팅·bash — 도구를 못 부르거나 셸뿐)는 거절
    assert client.get("/api/cc/new", params={**P, "target": "admin.nope"}, headers=owner).status_code == 400
    assert client.post("/api/cc/sessions", json={"text": "이거", "files": ["st_1-a.png"], **P}, headers=owner).status_code == 400
    for b in ("openrouter", "bash"):
        assert client.post("/api/cc/sessions", json={"text": "이거", "backend": b, **P}, headers=owner).status_code == 400


def test_nova_agent_chip_switches_model_chip_and_opens_that_agent(env):
    """에이전트 칩에서 Codex를 고르면(draft backend) 아랫줄 모델 칩이 Codex 목록으로, 모델은 Codex 기본("")으로 —
    Claude 노바 기본 모델(claude-sonnet-5)을 Codex에 넘기지 않는다. 보내면 그 에이전트로 열린다(#733)."""
    from test_cc import action
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client)
    assert action(client, owner, "admin.cc/new", "draft", params=P, form={"backend": "codex"}).status_code == 200
    d = client.get("/api/cc/new", params=P, headers=owner).json()
    assert d["agent"] == "codex"
    [chip] = d["composer"]["tools"]
    assert chip["model"] == "" and chip["choices"][0]["id"] == "" and "claude-sonnet-5" not in [c["id"] for c in chip["choices"]]
    r = client.post("/api/cc/sessions", json={"text": "세션 찾아줘", "backend": "codex", **P}, headers=owner)
    assert r.status_code == 200, r.text
    [(*_, extra)] = [c for c in e.calls if c[0] == "create_session"]
    assert extra["backend"] == "codex" and "model" not in extra and "effort" not in extra
    assert extra["harness"]["tools"] == NOVA_TOOLS + list(nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)
    # grok(모델을 못 고름) — 모델 칩은 기본만 보여 주고, 보내면 모델 없이
    assert action(client, owner, "admin.cc/new", "draft", params=P, form={"backend": "grok"}).status_code == 200
    r = client.post("/api/cc/sessions", json={"text": "또", "backend": "grok", **P}, headers=owner)
    assert r.status_code == 200, r.text
    assert "model" not in [c for c in e.calls if c[0] == "create_session"][-1][-1]


def test_server_nova_backends_match_the_engine_profile():
    """서버 칩에 내는 노바 에이전트 = 엔진이 노바 대화에 받는 백엔드(엔진 profile.PROFILES['nova'].backends)."""
    from moonlet_server.ccengine import profile
    assert nova_packs.BACKENDS == profile.PROFILES["nova"].backends and nova_packs.BACKEND == nova_packs.BACKENDS[0]


def test_every_pack_harness_fits_the_engine_api():
    """DV-3745: 모든 팩의 하네스(팩 도구 + tf 다섯)가 엔진 API 입력 검사(HarnessIn)를 통과한다 —
    주식 팩이 15개가 되어 tools 최대 10에 걸려 운영에서 대화가 안 열렸다(422)."""
    from moonlet_server.ccengine.api import HarnessIn
    for p in nova_packs.PACKS.values():
        HarnessIn(prompt=p.prompt, model=nova_packs.MODEL, cwd="/tmp", tools=list(p.tools))


def test_family_member_cannot_open_or_list_nova(env):
    """그리핀을 볼 수 없는 사람은 노바도 못 연다 — 버튼(그리핀 홈)도, 목록·새 대화·보내기(도구 결과)도 없다."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, IDLE)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    kid = login(client, FAMILY)
    for path, params in (("/api/cc/new", P), ("/api/cc/list", P), ("/api/cc/list", {"v": 4})):
        assert client.get(path, params=params, headers=kid).status_code == 403
    assert client.post("/api/cc/sessions", json={"text": "세션 찾아줘", **P}, headers=kid).status_code == 403
    assert client.post("/api/cc/sessions/41/op/send", json={"args": {"text": "또"}}, headers=kid).status_code == 403


def test_session_view_has_nova_bar_menu_and_send_carries_pack_harness(env):
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, IDLE, RUNNING)
    v = client.get("/api/cc/sessions/41", headers=owner).json()
    # 앱 바: [문양] 대화 제목 / '그리핀'(쉬는 중엔 상태 글 없이), 답하는 중이면 앞에 상태 — 읽기 전용 글은 지웠다(UX-251)
    assert (v["title"], v["subtitle"], v["glyph"]) == ("버튼 색 얘기한 세션 찾아줘", "그리핀", "nova")
    assert client.get("/api/cc/sessions/42", headers=owner).json()["subtitle"] == "답하는 중 · 그리핀"
    # [⋮]: 이전 대화(이 메뉴 노바 목록) · 새 대화 · 대화 링크 복사(맨 끝 — LEADER-1230, DV-5907) — 모두 아이콘·안내 한 줄
    assert [(i["icon"], i["title"], i["do"]) for i in v["menu"]] == [
        ("history", "이전 대화", {"route": "admin.cc", "params": P}), ("add", "새 대화", {"route": "admin.cc/new", "params": P}),
        ("link", "대화 링크 복사", {"copy": "moonlet://griffin/41", "message": "대화 링크를 복사했어요"})]
    assert all(i["note"] for i in v["menu"])
    # 입력창: 보내기·대기열·중지 + 아랫줄 모델 칩(그리핀 대화와 같은 칩, 다음 턴부터) · 첨부·[+]·`!`·칩 줄 없음.
    # tf 띠는 이 대화가 보낸 tf 지시가 있을 때만(이 대화는 없다 — 칸은 열려 있다)
    c = v["composer"]
    assert (c["attach"], c["plus"], c["bang"]) == (None, [], False) and v["chips"] == [] and v["band"] is None
    [chip] = c["tools"]
    assert (chip["type"], chip["model"], "op" in chip) == ("model", "claude-sonnet-5", False)  # 고른 값은 대화의 options로
    assert chip["choices"][0]["id"] == "claude-sonnet-5" and chip["label"]
    r = client.post("/api/cc/sessions/41/op/send", json={"args": {"text": "그 세션 대화도 읽어 줘", "cid": "m1"}}, headers=owner)
    assert r.status_code == 200, r.text
    [send] = [x for x in e.calls if x[0] == "send"]
    assert send[1:5] == (41, "그 세션 대화도 읽어 줘", [], "m1") and send[5]["harness"]["tools"] == NOVA_TOOLS + list(nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)
    # 모델 칩: 그리핀과 같은 options 명령
    r = client.post("/api/cc/sessions/41/op/options", json={"args": {"model": "haiku", "effort": "low"}}, headers=owner)
    assert r.status_code == 200, r.text
    assert [x for x in e.calls if x[0] == "set_options"][-1][1:] == (41, {"model": "haiku", "effort": "low"})
    # 그리핀 대화 화면에는 문양·노바 메뉴가 없다
    g = client.get("/api/cc/sessions/3", headers=owner).json()
    assert "glyph" not in g and "history" not in [i["icon"] for i in g["menu"]]


APP_FIXTURES = Path(__file__).parents[2] / "client/shared/ui/src/jvmTest/resources/griffin"


def test_nova_screen_fixtures_for_the_app(env):
    """앱 시험(NovaTest.kt)이 그리는 노바 새 대화·대화 데이터는 이 서버 응답 그대로다. 서버 글·칸이 바뀌면 여기서 걸린다 —
    고정본을 지우고 이 시험을 다시 돌려 새로 쓰고, 앱 쪽도 맞춘다(test_cc_view.test_new_model_labels_fixture_for_the_app와 같은 방식)."""
    client, _ = env
    owner = login(client, OWNER)
    engine(client, IDLE)
    for name, path, params in (("nova-new", "/api/cc/new", P), ("nova-session", "/api/cc/sessions/41", {})):
        got = client.get(path, params=params, headers=owner).json()
        got.pop("last_at", None)  # 시각은 시험마다 다르다(시험 데이터 시각 = 불러올 때)
        for item in got.get("items") or []:
            if item.get("type") == "time":
                item.update(label="오후 1:00", h="time")
        f = APP_FIXTURES / f"{name}.json"
        if not f.exists():
            f.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n")
        assert json.loads(f.read_text()) == got, name


def test_watcher_and_busy_count_treat_nova_like_other_scoped_chats():
    """노바 대화 이벤트는 그리핀 알림·목록 주제에 안 가고, 업데이트 대기가 세는 '도는 대화'에는 든다(배포가 도는 노바 대화를 끊지 않게)."""
    from moonlet_server.agent_updates import AgentUpdates
    from moonlet_server.config import Settings
    from test_cc import _FakePush

    w = cc.CcWatcher(Settings(_env_file=None), db=None, hub=None, push=_FakePush())
    w.handle({"type": "event", "seq": 1, "session": 41, "kind": "turn_end", "scope": "nova", "data": {"status": "ok", "result": "답"}})
    assert w.pending == {cc.session_topic(41), "chat:scope:nova"} and w.notices == {}
    seen = []

    class Eng:
        def sessions(self, status=None, limit=50, backend=None, scope=None, menu=None):
            seen.append(scope)
            return [{"id": 42}] if (scope, status) == ("nova", "running") else []

    u = AgentUpdates.__new__(AgentUpdates)
    u.engine = Eng()
    assert u.turns("claude") == 1 and "nova" in seen


# ── 엔진 ──

def _nova_body(home, tools=NOVA_TOOLS, scope="nova"):
    return {"text": "버튼 색 얘기한 세션 찾아줘", "scope": scope, "target": "admin.cc",
            "harness": {"prompt": nova_packs.GRIFFIN_PROMPT, "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}}


def test_engine_gives_nova_only_its_read_mcp(eng, tmp_path):  # noqa: F811
    home = tmp_path / "nova"
    home.mkdir()
    sid = eng.post("/v1/sessions", _nova_body(home))["session"]["id"]
    eng.wait_idle(sid)
    [call] = fake_calls(tmp_path)
    argv = call["argv"]
    # 내장 도구는 하나도 없고(파일·명령 없음), 허용 도구는 노바 읽기 도구 + 답 꾸미기 검사(읽기만, LEADER-1014)
    # MCP는 moonlet_nova와 moonlet_ui 둘(--strict-mcp-config)
    ui = "mcp__moonlet_ui__check_ui"
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--allowedTools") + 1] == ",".join((*NOVA_TOOLS, ui))
    assert "--strict-mcp-config" in argv and argv.count("--mcp-config") == 2
    conf = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())["mcpServers"]
    assert list(conf) == ["moonlet_nova"] and conf["moonlet_nova"]["env"]["MOONLET_NOVA_DB"].endswith("engine.db")
    assert list(json.loads(Path([argv[i + 1] for i, a in enumerate(argv) if a == "--mcp-config"][1]).read_text())["mcpServers"]) == ["moonlet_ui"]
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk" and "--permission-prompt-tool" not in argv
    assert not [k for k in call["env"] if k.startswith(("MOONLET_CC_", "TF_"))]
    assert sid not in [s["id"] for s in eng.get("/v1/sessions")]  # 그리핀 목록에 없다
    assert eng.get("/v1/health")  # 엔진 상태는 소속과 상관없이 센다(배포 '도는 턴 0' 판단)


def test_engine_refuses_nova_tools_outside_nova_scope(eng, tmp_path):  # noqa: F811
    home = tmp_path / "home"
    home.mkdir()
    r = eng.http.post("/v1/sessions", json=_nova_body(home, scope="tf_module"))
    assert r.status_code == 400 and "Read·Glob·Grep 안에서만" in r.json()["detail"]
    r = eng.http.post("/v1/sessions", json={**_nova_body(home), "harness": {**tf_harness(home), "tools": ["Read", "Bash"]}})
    assert r.status_code == 400  # nova도 명령 실행 도구는 못 싣는다


# ── 읽기 도구(nova_mcp) ──

@pytest.fixture
def db(tmp_path):
    s = Store(tmp_path / "engine.db")
    repo = s.add_repo("moonlet", str(tmp_path / "repo"))["id"]
    g1 = s.add_session(repo, "앱 바 색 고치기", "opus", None)["id"]
    s.add_event(g1, None, "user", {"text": "노바 버튼 그라데이션 색을 바꿔 줘"})
    s.add_event(g1, None, "text", {"text": "보라에서 주황으로 바꿨어요"})
    g2 = s.add_session(repo, "서버 배포", "opus", None)["id"]
    s.add_event(g2, None, "user", {"text": "배포 스크립트 봐 줘"})
    s.update_session(g2, status="running")
    s.add_ask(g2, None, "choice", {"question": "어느 쪽?"})
    nv = s.add_session(0, "그라데이션 얘기 찾아줘", "claude-sonnet-5", None, scope="nova", target="admin.cc")["id"]
    s.add_event(nv, None, "user", {"text": "그라데이션 얘기한 세션 찾아줘"})
    tfm = s.add_session(0, "모듈 대화", "opus", None, scope="tf_module", target="tftf:/:/DV")["id"]
    s.add_event(tfm, None, "user", {"text": "그라데이션"})
    s.add_schedule(repo, "아침 점검", "0 9 * * *", "점검해", None, None, 1)
    s.close()
    return {"path": tmp_path / "engine.db", "g1": g1, "g2": g2, "nova": nv, "tf": tfm}


def test_reader_finds_and_reads_only_griffin_sessions(db):
    r = nova_mcp.Reader(Store.read_only(db["path"]))
    found = r.find_sessions("그라데이션")
    assert [s["session"] for s in found["sessions"]] == [db["g1"]]  # 노바·tf 모듈 대화는 안 나온다
    hit = found["sessions"][0]
    assert hit["link"] == f"moonlet://griffin/{db['g1']}" and "그라데이션" in hit["match"] and hit["repo"] == "moonlet"
    assert [s["session"] for s in r.find_sessions("배포")["sessions"]] == [db["g2"]]  # 제목에서도
    lines = r.read_session(db["g1"])["lines"]
    assert [(x["who"], x["text"]) for x in lines] == [("집주인", "노바 버튼 그라데이션 색을 바꿔 줘"), ("답", "보라에서 주황으로 바꿨어요")]
    assert [x["who"] for x in r.read_session(db["g1"], query="주황")["lines"]] == ["답"]
    assert "error" in r.read_session(db["nova"]) and "error" in r.read_session(db["tf"])
    st = r.session_status()
    assert [s["session"] for s in st["running"]] == [db["g2"]] and [(s["session"], s["questions"]) for s in st["waiting_owner"]] == [(db["g2"], 1)]
    assert db["nova"] not in [s["session"] for v in st.values() for s in v]
    [sc] = r.list_schedules()["schedules"]
    assert (sc["name"], sc["repo"], sc["when"], sc["paused"]) == ("아침 점검", "moonlet", "cron 0 9 * * *", False)


def test_reader_store_is_read_only_and_mcp_speaks_json_rpc(db):
    ro = Store.read_only(db["path"])
    with pytest.raises(sqlite3.OperationalError):
        ro.add_repo("x", "/x")
    before = db["path"].stat().st_mtime
    reader = nova_mcp.Reader(ro)
    listed = nova_mcp.handle({"id": 1, "method": "tools/list"}, reader)["result"]["tools"]
    assert [t["name"] for t in listed] == ["find_sessions", "read_session", "session_status", "list_schedules"]
    out = nova_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "find_sessions", "arguments": {"query": "그라데이션"}}}, reader)
    body = json.loads(out["result"]["content"][0]["text"])
    assert body["found"] == 1 and not out["result"].get("isError")
    bad = nova_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "open_session", "arguments": {}}}, reader)
    assert bad["error"]["code"] == -32602  # 쓰기 도구는 없다
    off = nova_mcp.handle({"id": 4, "method": "tools/call", "params": {"name": "session_status", "arguments": {}}}, None)
    assert off["result"]["isError"]
    time.sleep(0.01)
    assert db["path"].stat().st_mtime == before
    assert nova_mcp.open_reader({"MOONLET_NOVA_DB": str(db["path"])}) is not None and nova_mcp.open_reader({}) is None
