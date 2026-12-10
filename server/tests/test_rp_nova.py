"""롤플레이 노바(집주인 지시 LEADER-1210, 설계 AR-63 P2, 화면 UX-366): 롤플레이 세션 앱 바 [노바] → 그 롤플레이 전용 노바 대화.

- 서버: 롤플레이 레포(git config `ikran.nova = rp`)의 열린 그리핀 세션 화면 데이터에만 `nova: "rp:<번호>"`. 다른 그리핀 세션·노바 대화·
  tf 모듈 대화·보관한 세션에는 없다. 노바 팩 `rp:<번호>`: 집주인만 · 롤플레이 세션 번호만 · 맥락 줄 `롤플레이 · <세션 제목>`.
- 엔진: 롤플레이 도구(moonlet_rp)는 노바 `rp:<번호>` 대상에만 실린다. 훅은 그 세션 `plays/<번호>/` 안의 설정 파일만 읽고 고친다.
  쓰기는 owner_said가 그 노바 대화의 집주인 메시지에 있어야 돈다. 고친 파일만 커밋한다.
"""

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import cc_fixtures as fx
from moonlet_server import cc_view, nova_packs
from moonlet_server.ccengine import profile, rp_mcp, rpdesk
from moonlet_server.ccengine.errors import EngineError
from test_api import OWNER, login
from test_cc import FAMILY
from test_ccengine import cfg  # noqa: F401  (fixture 재사용)
from test_ccengine import _bare_engine
from test_nova import _nova, engine
from ui_fixtures import env  # noqa: F401  (fixture 재사용)

GREETING = "이 롤플레이의 페르소나·상황·씬을 말로 바꿔요. 고치기 전에 바뀔 내용을 보여 주고 먼저 물어봐요.\ntf에 보내거나 답하기 전엔 먼저 물어봐요"


def _git(path: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def rp_repo(root: Path, mark: str | None = "rp") -> Path:
    """롤플레이 레포 꼴: plays/ · templates/play.md · (가짜) tools/rp.py. mark가 있으면 git config ikran.nova."""
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    if mark:
        _git(root, "config", "ikran.nova", mark)
    (root / "plays").mkdir()
    (root / "plays" / ".gitkeep").write_text("")
    (root / "templates").mkdir()
    (root / "templates" / "play.md").write_text("# 롤플레이 설정\n\n## 캐릭터\n- 이름:\n")
    (root / "tools").mkdir()
    # 씬 고르기는 레포 도구(tools/rp.py scene)에 맡긴다 — 가짜는 받은 인자를 state.json에 남긴다
    (root / "tools" / "rp.py").write_text(
        "import json, sys, pathlib\n"
        "a = sys.argv[1:]\n"
        "sid, name = a[a.index('--session') + 1], a[a.index('scene') + 1]\n"
        "p = pathlib.Path(__file__).resolve().parent.parent / 'plays' / sid\n"
        "(p / 'state.json').write_text(json.dumps({'scene': name}))\n"
        "print(f\"씬을 '{name}'(으)로 바꿨다. 다음 `rp turn`부터 실린다.\")\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "처음")
    return root


def _griffin(sid, title, path, status="idle"):
    return {**fx._s(sid, title, status, "", 60), "repo_id": 61, "repo_name": "롤플레이", "repo_path": str(path)}


# ── 서버 ──

def test_server_pack_names_the_same_tools_as_the_engine():
    """서버는 엔진 코드를 import하지 않아 도구 이름을 글로 적는다 — 둘이 같아야 엔진이 받는다."""
    assert nova_packs.RP_TOOLS == profile.RP_TOOLS == rp_mcp.TOOLS
    p = nova_packs.pack("rp:338")
    assert p.tools == nova_packs.RP_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS and p.label == "롤플레이"
    assert set(p.tools) <= set(profile.of("nova").limit("nova", "rp:338"))
    assert nova_packs.greeting(p) == GREETING
    from moonlet_server.ccengine.api import HarnessIn
    HarnessIn(prompt=p.prompt, model=nova_packs.MODEL, cwd="/tmp", tools=list(p.tools))


def test_only_roleplay_repo_sessions_carry_nova(env, tmp_path):
    client, _ = env
    owner = login(client, OWNER)
    play = rp_repo(tmp_path / "roleplay")
    other = rp_repo(tmp_path / "plain", mark=None)
    rows = (_griffin(338, "비 오는 포장마차", play), _griffin(339, "보관한 상황극", play, "closed"),
            _griffin(340, "표시 없는 레포", other), _nova(341, "말투 바꿔줘", "idle", 60, target="rp:338"))
    engine(client, *rows)
    v = client.get("/api/cc/sessions/338", headers=owner).json()
    assert v["nova"] == "rp:338" and "glyph" not in v  # 롤플레이 세션 자체는 그리핀 세션 — 문양 없음
    for sid in (339, 340, 341, 3, 2):  # 보관 · 표시 없는 레포 · 노바 대화 · 다른 그리핀 세션들
        assert "nova" not in client.get(f"/api/cc/sessions/{sid}", headers=owner).json(), sid
    assert cc_view.nova_of({"id": 1, "status": "idle", "repo_path": ""}) is None
    assert cc_view.nova_of({"id": 7, "status": "idle", "repo_path": str(play), "scope": "tf_module"}) is None


def test_roleplay_session_fixture_for_the_app(env, tmp_path):
    """앱 시험(NovaTest.kt roleplaySessionBar…)이 그리는 롤플레이 세션 데이터는 이 서버 응답 그대로다(test_nova 고정본과 같은 방식).
    레포 경로는 시험마다 달라 맥락 글에는 나오지 않는다(레포 이름만)."""
    from test_nova import APP_FIXTURES
    client, _ = env
    owner = login(client, OWNER)
    engine(client, _griffin(338, "비 오는 포장마차에서 우연히 다시 만난 첫사랑", rp_repo(tmp_path / "roleplay")))
    got = client.get("/api/cc/sessions/338", headers=owner).json()
    got.pop("last_at", None)  # 시각은 시험마다 다르다
    for item in got.get("items") or []:
        if item.get("type") == "time":
            item.update(label="오후 1:00", h="time")
    assert got["nova"] == "rp:338"
    f = APP_FIXTURES / "rp-session.json"
    if not f.exists():
        f.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n")
    assert json.loads(f.read_text()) == got


def test_roleplay_nova_new_list_start_and_view(env, tmp_path):
    client, _ = env
    owner = login(client, OWNER)
    play = rp_repo(tmp_path / "roleplay")
    other = rp_repo(tmp_path / "plain", mark=None)
    e = engine(client, _griffin(338, "비 오는 포장마차", play), _griffin(340, "표시 없는 레포", other),
               _griffin(339, "보관한 상황극", play, "closed"), _griffin(342, "", play),
               _nova(341, "말투 바꿔줘", "idle", 60, target="rp:338"), _nova(343, "다른 롤플레이 노바", "idle", 60, target="rp:342"))
    P = {"scope": "nova", "target": "rp:338"}
    d = client.get("/api/cc/new", params=P, headers=owner).json()
    assert (d["title"], d["subtitle"], d["glyph"], d["start"]) == ("노바", "롤플레이 · 비 오는 포장마차", "nova", P)
    assert d["greeting"]["note"] == GREETING
    assert d["menu"] == [{"icon": "history", "title": "이전 대화", "note": "이 메뉴에서 노바와 나눈 대화를 봐요",
                          "do": {"route": "admin.cc", "params": P}}]
    # 제목 없는 롤플레이는 번호로
    assert client.get("/api/cc/new", params={**P, "target": "rp:342"}, headers=owner).json()["subtitle"] == "롤플레이 #342"
    # 이전 대화: 이 롤플레이의 노바 대화만(다른 롤플레이 노바 343은 안 섞인다)
    lst = client.get("/api/cc/list", params=P, headers=owner).json()
    assert [s["id"] for s in lst["sessions"]] == [341] and lst["subtitle"] == "노바 · 롤플레이 · 비 오는 포장마차"
    # 노바 대화 화면: 앱 바 아래 줄 = 롤플레이 · <그 세션 제목>
    v = client.get("/api/cc/sessions/341", headers=owner).json()
    assert (v["subtitle"], v["glyph"]) == ("롤플레이 · 비 오는 포장마차", "nova") and "nova" not in v
    # 첫 메시지: 롤플레이 팩 하네스(롤플레이 도구 + tf 창구)
    r = client.post("/api/cc/sessions", json={"text": "말투를 반말로 바꿔줘", "backend": "claude", **P}, headers=owner)
    assert r.status_code == 200, r.text
    [(*_, extra)] = [c for c in e.calls if c[0] == "create_session"]
    assert (extra["scope"], extra["target"]) == ("nova", "rp:338")
    assert extra["harness"]["tools"] == list(nova_packs.RP_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)
    assert "1. 이대로 고치기 · 2. 다르게 · 3. 그만" in extra["harness"]["prompt"] and "owner_said" in extra["harness"]["prompt"]
    # 롤플레이가 아닌 세션 · 보관한 세션 · 없는 세션 · 꼴이 틀린 대상은 노바가 없다
    for bad in ("rp:340", "rp:339", "rp:3", "rp:999", "rp:", "rp:x", "rp:338:1"):  # 정확히 `rp`는 홈 팩(UX-375 — 아래 시험)
        assert client.get("/api/cc/new", params={**P, "target": bad}, headers=owner).status_code == 400, bad
        assert client.post("/api/cc/sessions", json={"text": "x", **P, "target": bad}, headers=owner).status_code == 400, bad


def test_family_member_cannot_open_roleplay_nova(env, tmp_path):
    client, _ = env
    owner = login(client, OWNER)
    engine(client, _griffin(338, "비 오는 포장마차", rp_repo(tmp_path / "roleplay")))
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    kid = login(client, FAMILY)
    P = {"scope": "nova", "target": "rp:338"}
    assert client.get("/api/cc/new", params=P, headers=kid).status_code == 403
    assert client.post("/api/cc/sessions", json={"text": "말투 바꿔줘", **P}, headers=kid).status_code == 403


# ── 엔진 ──

def _h(home, tools):
    return {"prompt": "너는 노바다.", "model": "claude-sonnet-5", "cwd": str(home), "tools": list(tools)}


def test_engine_allows_rp_tools_only_for_rp_targets(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    assert e._check_harness(_h(home, profile.RP_TOOLS), "nova", "rp:338")["tools"] == list(profile.RP_TOOLS)
    for scope, target in (("nova", "admin.cc"), ("nova", "stock"), ("nova", "calc"), ("nova", "rp"), ("nova", "rp:"), ("nova", "rp:x"),
                          ("nova", "rp:1:2"), ("nova", "rp:１"), ("griffin", "rp:338"), ("tf_module", "rp:338")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, profile.RP_TOOLS[:1]), scope, target)
        assert err.value.code == "bad_harness", (scope, target)
    p = profile.of("nova").with_harness(e._check_harness(_h(home, nova_packs.pack("rp:338").tools), "nova", "rp:338"), {})
    assert p.servers() == ("moonlet_tf", "moonlet_rp", "moonlet_share", "moonlet_ui") and p.env == profile.MCP_ENV
    assert e.engine_servers(("moonlet_rp",))["moonlet_rp"]["args"] == ["-m", "moonlet_server.ccengine.rp_mcp"]


@pytest.fixture
def desk(cfg, tmp_path):  # noqa: F811
    """롤플레이 레포 하나(세션 338 · 339) + 표시 없는 레포 세션 340 + 노바 대화(rp:338)."""
    e = _bare_engine(cfg)
    e._live_turn = lambda s, t: SimpleNamespace(session_id=s, id=t)
    root = rp_repo(tmp_path / "roleplay")
    plain = rp_repo(tmp_path / "plain", mark=None)
    rid = e.store.add_repo("롤플레이", str(root))["id"]
    pid = e.store.add_repo("plain", str(plain))["id"]
    play = e.store.add_session(rid, "비 오는 포장마차", None, None, "grok")["id"]
    other_play = e.store.add_session(rid, "다른 상황극", None, None, "grok")["id"]
    plain_s = e.store.add_session(pid, "그냥 세션", None, None, "claude")["id"]
    nova = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target=f"rp:{play}")["id"]
    base = root / "plays" / str(play)
    (base / "scenes").mkdir(parents=True)
    (base / "play.md").write_text("# 롤플레이 설정\n\n## 캐릭터\n- 이름: 서하\n- 말투: 존댓말\n\n길이: 900-1200\n")
    (base / "scenes" / "포장마차.md").write_text("비 오는 밤 포장마차.\n")
    (base / "summary.md").write_text("둘은 포장마차에서 만났다.\n")
    (root / "plays" / str(other_play)).mkdir()
    (root / "plays" / str(other_play) / "play.md").write_text("남의 설정\n")
    return SimpleNamespace(e=e, root=root, play=play, other_play=other_play, plain=plain_s, nova=nova, base=base)


def _call(d, op, args=None, sid=None):
    return asyncio.run(rpdesk.call(d.e, sid or d.nova, 1, op, args or {}))


def test_hook_reads_only_this_play(desk):
    got = _call(desk, "read_play")
    assert got["ok"] and got["session"] == desk.play and got["scene"] == ""
    assert set(got["files"]) == {"play.md", "scenes/포장마차.md"} and "말투: 존댓말" in got["files"]["play.md"]
    assert got["summary"] == "둘은 포장마차에서 만났다.\n" and "남의 설정" not in json.dumps(got, ensure_ascii=False)


def test_hook_write_needs_owner_said_and_stays_inside_the_play(desk):
    new = "# 롤플레이 설정\n\n## 캐릭터\n- 이름: 서하\n- 말투: 반말, 짧게 끊는 말\n\n길이: 900-1200"
    # 확인 말 없음 · 대화에 없는 확인 말 → 거절, 파일 그대로
    for said in ("", "이대로 고쳐"):
        got = _call(desk, "write_file", {"path": "play.md", "text": new, "owner_said": said})
        assert got["ok"] is False and "owner_said" in got["error"], said
    assert "존댓말" in (desk.base / "play.md").read_text()
    desk.e.store.add_event(desk.nova, None, "user", {"text": "말투를 반말로 바꿔줘"})
    desk.e.store.add_event(desk.nova, None, "user", {"text": "1"})
    got = _call(desk, "write_file", {"path": "play.md", "text": new, "owner_said": "1"})
    assert got["ok"] and (got["done"], got["commit"]) == ("바꿈", "커밋함"), got
    assert "반말, 짧게 끊는 말" in (desk.base / "play.md").read_text()
    # 고친 파일만 커밋됐다(되돌리기용) — 다른 롤플레이 파일·씬은 커밋에 없다
    assert _git(desk.root, "show", "--name-only", "--format=", "HEAD").splitlines() == [f"plays/{desk.play}/play.md"]
    # 새 씬 · 지침 파일 쓰기, 빈 글이면 지움
    assert _call(desk, "write_file", {"path": "scenes/시장.md", "text": "새벽 시장", "owner_said": "1"})["done"] == "새로 씀"
    assert _call(desk, "write_file", {"path": "prompts/문체.md", "text": "짧은 문장", "owner_said": "1"})["ok"]
    assert _call(desk, "write_file", {"path": "prompts/문체.md", "text": "", "owner_said": "1"})["done"] == "지움"
    assert not (desk.base / "prompts" / "문체.md").exists()
    assert _call(desk, "write_file", {"path": "play.md", "text": " ", "owner_said": "1"})["ok"] is False
    # 이 롤플레이 폴더 밖 · 허락 안 된 파일 → 거절
    for path in ("../x.md", f"../{desk.other_play}/play.md", "scenes/../../x.md", "log/turns.jsonl", "state.json", "summary.md",
                 "scenes/a/b.md", "scenes/x.txt", "/etc/hosts", "", "library/서하.md"):
        got = _call(desk, "write_file", {"path": path, "text": "x", "owner_said": "1"})
        assert got["ok"] is False, path
    assert (desk.root / "plays" / str(desk.other_play) / "play.md").read_text() == "남의 설정\n"
    assert not (desk.root / "x.md").exists() and not (desk.root / "plays" / "x.md").exists()
    # 씬 고르기: 있는 씬만, 레포 도구(tools/rp.py scene)로
    assert _call(desk, "use_scene", {"name": "없는씬", "owner_said": "1"})["ok"] is False
    got = _call(desk, "use_scene", {"name": "시장", "owner_said": "1"})
    assert got["ok"] and json.loads((desk.base / "state.json").read_text()) == {"scene": "시장"}
    assert _call(desk, "use_scene", {"name": "시장"})["ok"] is False  # 확인 말 없음


def test_hook_refuses_other_sessions_and_non_roleplay_targets(desk):
    e = desk.e
    for scope, target in (("griffin", ""), ("nova", "admin.cc"), ("nova", "stock"), ("nova", "rp:x")):
        sid = e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope=scope, target=target)["id"]
        assert _call(desk, "read_play", sid=sid) == {"ok": False, "error": "이 대화는 롤플레이 설정을 볼 수 없다"}, (scope, target)
    # 대상 번호가 롤플레이 레포 세션이 아님 · 없는 세션 · 노바 세션 · 보관한 세션
    for n in (desk.plain, 9999, desk.nova):
        sid = e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target=f"rp:{n}")["id"]
        got = _call(desk, "read_play", sid=sid)
        assert got["ok"] is False and str(n) in got["error"], n
    e.store.update_session(desk.play, status="closed")
    assert _call(desk, "read_play")["ok"] is False


def test_mcp_server_relays_tools(monkeypatch):
    seen = []
    monkeypatch.setattr(rp_mcp, "_post", lambda path, body, env: seen.append((path, body)) or {"ok": True})
    listed = rp_mcp.handle({"id": 1, "method": "tools/list"}, {})["result"]["tools"]
    assert tuple(t["name"] for t in listed) == rp_mcp.OPS + rp_mcp.HOME_OPS
    out = rp_mcp.handle({"id": 2, "method": "tools/call", "params": {"name": "read_play", "arguments": {}}}, {})
    assert seen == [("/v1/hook/rp", {"op": "read_play", "args": {}})] and "isError" not in out["result"]
    rp_mcp.handle({"id": 4, "method": "tools/call", "params": {"name": "read_common", "arguments": {}}}, {})
    assert seen[-1] == ("/v1/hook/rp", {"op": "read_common", "args": {}})
    assert rp_mcp.handle({"id": 3, "method": "tools/call", "params": {"name": "commit"}}, {})["error"]["code"] == -32602
    # 쓰기 도구는 owner_said가 필수 칸
    for t in listed:
        if t["name"] not in ("read_play", "read_common", "list_plays", "read_any_play"):
            assert "owner_said" in t["inputSchema"]["required"], t["name"]


# ── 롤플레이 홈 노바(집주인 지시 LEADER-1229, 화면 UX-375): 대상 정확히 `rp` — 롤플레이 전반(공통 파일) ──

HOME_GREETING = ("롤플레이 전체 규칙과 각 롤플레이의 캐릭터·씬을 말로 바꾸거나, 롤플레이 메뉴 개선을 tf에 맡겨요. 고치기 전에 바뀔 내용을 보여 주고 먼저 물어봐요."
                 "\ntf에 보내거나 답하기 전엔 먼저 물어봐요")


def test_home_and_session_packs_differ():
    home, play = nova_packs.pack("rp"), nova_packs.pack("rp:12")
    assert home is nova_packs.RP_HOME and play is nova_packs.PACKS["rp"]
    assert home.prompt != play.prompt and home.label == play.label == "롤플레이"
    assert nova_packs.greeting(home) == HOME_GREETING and nova_packs.greeting(play) == GREETING
    assert home.tools == nova_packs.RP_HOME_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS
    assert not set(nova_packs.RP_HOME_TOOLS) & set(nova_packs.RP_TOOLS)  # 두 팩의 도구는 겹치지 않는다
    # 서버 글 이름 = 엔진 이름, 엔진 한도 안
    assert nova_packs.RP_HOME_TOOLS == profile.RP_HOME_TOOLS == rp_mcp.HOME_TOOLS
    assert set(home.tools) <= set(profile.of("nova").limit("nova", "rp"))
    assert nova_packs.place({"scope_target": "rp"}) == "롤플레이"
    assert len(nova_packs.RP_HOME_TOOLS) == 5 and "mcp__moonlet_rp__use_scene" not in home.tools  # 씬 고르기는 세션 노바 몫
    for line in ("1. 이대로 고치기 · 2. 다르게 · 3. 그만", "owner_said", "read_common", "list_plays", "read_any_play", "write_play_file",
                 "여러 롤플레이에 걸치면", "tools/rp.py"):
        assert line in home.prompt, line
    from moonlet_server.ccengine.api import HarnessIn
    HarnessIn(prompt=home.prompt, model=nova_packs.MODEL, cwd="/tmp", tools=list(home.tools))


def test_roleplay_home_list_carries_nova_but_archive_does_not(env):
    from test_roleplay_menu import L, _engine
    client, _ = env
    owner = login(client, OWNER)
    _engine(client)
    d = client.get("/api/cc/list", params=L, headers=owner).json()
    assert d["nova"] == "rp" and [a["icon"] for a in d["actions"]] == ["archive"]
    assert "nova" not in client.get("/api/cc/list", params={**L, "archive": 1}, headers=owner).json()
    # 다른 목록(그리핀 홈·레포 세션 목록)은 그대로
    assert "nova" not in client.get("/api/cc/list", params={"v": 4}, headers=owner).json()
    assert "nova" not in client.get("/api/cc/list", params={"r": 1}, headers=owner).json()
    # SDUI 판(옛 앱)에는 더하지 않는다
    assert "nova" not in json.dumps(client.post("/api/ui/screen", json={"route": "roleplay", "params": {}}, headers=owner).json())
    client.app.state.cc.off = True
    off = client.get("/api/cc/list", params=L, headers=owner).json()
    assert off["off"] and "nova" not in off


def test_roleplay_list_fixture_for_the_app(env):
    """앱 시험(NovaTest.kt roleplayHomeBar…)이 그리는 롤플레이 홈 목록 데이터는 이 서버 응답 그대로다."""
    from test_nova import APP_FIXTURES
    from test_roleplay_menu import L, _engine
    client, _ = env
    owner = login(client, OWNER)
    _engine(client)
    got = client.get("/api/cc/list", params=L, headers={**owner, "X-Moonlet-UI": "40"}).json()
    for s in got["sessions"]:
        s.pop("detail", None)  # 시각 글은 시험마다 다르다
    assert got["nova"] == "rp"
    f = APP_FIXTURES / "rp-list.json"
    if not f.exists():
        f.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n")
    assert json.loads(f.read_text()) == got


def test_roleplay_home_nova_new_start_and_owner_only(env, tmp_path):
    client, _ = env
    owner = login(client, OWNER)
    e = engine(client, _griffin(338, "비 오는 포장마차", rp_repo(tmp_path / "roleplay")), _nova(341, "공통 규칙", "idle", 60, target="rp"),
               _nova(342, "세션 노바", "idle", 60, target="rp:338"))
    P = {"scope": "nova", "target": "rp"}
    d = client.get("/api/cc/new", params=P, headers=owner).json()
    assert (d["title"], d["subtitle"], d["glyph"], d["start"]) == ("노바", "롤플레이", "nova", P)
    assert d["greeting"]["note"] == HOME_GREETING
    # 이전 대화: 홈 노바 대화만(세션 노바 342는 안 섞인다)
    assert [s["id"] for s in client.get("/api/cc/list", params=P, headers=owner).json()["sessions"]] == [341]
    assert client.get("/api/cc/sessions/341", headers=owner).json()["subtitle"] == "롤플레이"
    r = client.post("/api/cc/sessions", json={"text": "모든 롤플레이에서 답을 더 짧게 해 줘", "backend": "claude", **P}, headers=owner)
    assert r.status_code == 200, r.text
    [(*_, extra)] = [c for c in e.calls if c[0] == "create_session"]
    assert (extra["scope"], extra["target"]) == ("nova", "rp")
    assert extra["harness"]["tools"] == list(nova_packs.RP_HOME_TOOLS + nova_packs.TF_TOOLS + nova_packs.SHARE_TOOLS)
    client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
    kid = login(client, FAMILY)
    assert client.get("/api/cc/new", params=P, headers=kid).status_code == 403
    assert client.post("/api/cc/sessions", json={"text": "x", **P}, headers=kid).status_code == 403


def test_engine_splits_home_and_session_tools(cfg, tmp_path):  # noqa: F811
    e = _bare_engine(cfg)
    home = tmp_path / "home"
    home.mkdir()
    assert profile.rp_home_allowed("nova", "rp") and not profile.rp_allowed("nova", "rp")
    assert profile.rp_allowed("nova", "rp:338") and not profile.rp_home_allowed("nova", "rp:338")
    for scope, target in (("griffin", "rp"), ("tf_module", "rp"), ("nova", "rp:"), ("nova", "rpx"), ("nova", "")):
        assert not profile.rp_home_allowed(scope, target), (scope, target)
    assert e._check_harness(_h(home, profile.RP_HOME_TOOLS), "nova", "rp")["tools"] == list(profile.RP_HOME_TOOLS)
    # 엇갈려 실으면 거절: 홈 대상에 세션 도구 · 세션 대상에 홈 도구 · 그리핀·tf 모듈에 홈 도구
    crossed = [((t,), "nova", "rp") for t in profile.RP_TOOLS] + [((t,), "nova", "rp:338") for t in profile.RP_HOME_TOOLS]
    for tools, scope, target in (*crossed, (profile.RP_HOME_TOOLS[:1], "griffin", "rp"), (profile.RP_HOME_TOOLS[:1], "tf_module", "rp"),
                                 (profile.RP_HOME_TOOLS[:1], "nova", "admin.cc")):
        with pytest.raises(EngineError) as err:
            e._check_harness(_h(home, tools), scope, target)
        assert err.value.code == "bad_harness", (tools, scope, target)
    p = profile.of("nova").with_harness(e._check_harness(_h(home, nova_packs.pack("rp").tools), "nova", "rp"), {})
    assert p.servers() == ("moonlet_tf", "moonlet_rp", "moonlet_share", "moonlet_ui") and p.env == profile.MCP_ENV


@pytest.fixture
def home_desk(desk):
    """desk + 롤플레이 홈 노바 대화(대상 `rp`) + 공통 파일 rules.md."""
    (desk.root / "rules.md").write_text("# 공통 규칙\n- 답은 900-1200자\n")
    _git(desk.root, "add", "-A")
    _git(desk.root, "commit", "-qm", "규칙")
    desk.home = desk.e.store.add_session(0, "노바", "claude-sonnet-5", None, "claude", scope="nova", target="rp")["id"]
    return desk


def test_home_hook_reads_common_files_and_lists_plays(home_desk):
    d = home_desk
    (d.root / ".hidden").mkdir()
    (d.root / ".hidden" / "x.md").write_text("숨은 글\n")
    got = _call(d, "read_common", sid=d.home)
    assert got["ok"] and got["paths"] == ["rules.md", "templates/play.md"], got["paths"]
    assert "답은 900-1200자" in got["files"]["rules.md"]
    dump = json.dumps(got, ensure_ascii=False)
    assert "말투: 존댓말" not in dump and "숨은 글" not in dump and "rp.py" not in dump  # plays/·숨은 폴더·tools/ 밖만
    plays = _call(d, "list_plays", sid=d.home)
    assert plays["ok"] and {p["session"] for p in plays["plays"]} == {d.play, d.other_play}
    mine = next(p for p in plays["plays"] if p["session"] == d.play)
    assert mine["title"] == "비 오는 포장마차" and mine["nova_target"] == f"rp:{d.play}" and "이름: 서하" in mine["play_head"]
    assert d.plain not in {p["session"] for p in plays["plays"]}  # 표시 없는 레포 세션은 아니다


def test_home_hook_write_common_needs_owner_said_and_stays_in_common(home_desk):
    d = home_desk
    new = "# 공통 규칙\n- 답은 600-800자"
    for said in ("", "1"):  # 확인 말 없음 · 대화에 없는 말
        got = _call(d, "write_common", {"path": "rules.md", "text": new, "owner_said": said}, sid=d.home)
        assert got["ok"] is False and "owner_said" in got["error"], said
    d.e.store.add_event(d.home, None, "user", {"text": "모든 롤플레이에서 답을 더 짧게 해 줘"})
    d.e.store.add_event(d.home, None, "user", {"text": "1"})
    got = _call(d, "write_common", {"path": "rules.md", "text": new, "owner_said": "1"}, sid=d.home)
    assert got["ok"] and (got["done"], got["commit"]) == ("바꿈", "커밋함"), got
    assert "다음 턴부터 모든 롤플레이" in got["message"] and "600-800자" in (d.root / "rules.md").read_text()
    assert _git(d.root, "show", "--name-only", "--format=", "HEAD").splitlines() == ["rules.md"]  # 그 파일만 커밋
    assert _call(d, "write_common", {"path": "templates/새틀.md", "text": "틀", "owner_said": "1"}, sid=d.home)["done"] == "새로 씀"
    # 빈 글(지우기) · 밖을 가리키는 길 → 거절
    (d.root / "templates" / "out.md").symlink_to(d.base / "play.md")
    (d.root / "lnk").symlink_to(d.root / "plays")
    for path, text in (("rules.md", " "), ("plays/x.md", "x"), (f"plays/{d.play}/play.md", "x"), ("tools/x.md", "x"), (".git/x.md", "x"),
                       ("../x.md", "x"), ("templates/../../x.md", "x"), ("templates/out.md", "x"), ("lnk/x.md", "x"),
                       ("a/.h/x.md", "x"), ("rules.txt", "x"), ("/etc/x.md", "x"), ("", "x"), (".md", "x")):
        got = _call(d, "write_common", {"path": path, "text": text, "owner_said": "1"}, sid=d.home)
        assert got["ok"] is False, path
    assert "존댓말" in (d.base / "play.md").read_text() and not (d.root.parent / "x.md").exists()
    assert not (d.root / "plays" / "x.md").exists() and not (d.root / "tools" / "x.md").exists()


def test_home_hook_reads_and_writes_any_play(home_desk):
    """UP-371 B: 홈 노바도 모든 롤플레이의 plays/<번호>/를 읽고 고친다 — 세션 write_file 검사 그대로, 지우기 없음, tools/ 못 씀."""
    d = home_desk
    got = _call(d, "read_any_play", {"play": d.play}, sid=d.home)
    assert got["ok"] and got["session"] == d.play and "말투: 존댓말" in got["files"]["play.md"]
    assert _call(d, "read_any_play", {"play": d.other_play}, sid=d.home)["files"]["play.md"] == "남의 설정\n"
    new = "# 롤플레이 설정\n\n## 캐릭터\n- 이름: 서하\n- 말투: 반말\n\n길이: 900-1200"
    args = {"play": d.play, "path": "play.md", "text": new}
    for said in ("", "1"):  # 확인 말 없음 · 대화에 없는 말
        got = _call(d, "write_play_file", {**args, "owner_said": said}, sid=d.home)
        assert got["ok"] is False and "owner_said" in got["error"], said
    d.e.store.add_event(d.home, None, "user", {"text": "서하 말투를 반말로"})
    d.e.store.add_event(d.home, None, "user", {"text": "1"})
    got = _call(d, "write_play_file", {**args, "owner_said": "1"}, sid=d.home)
    assert got["ok"] and (got["done"], got["commit"]) == ("바꿈", "커밋함"), got
    assert "말투: 반말" in (d.base / "play.md").read_text()
    assert _git(d.root, "show", "--name-only", "--format=", "HEAD").splitlines() == [f"plays/{d.play}/play.md"]  # 그 파일만
    assert _call(d, "write_play_file", {"play": d.other_play, "path": "scenes/시장.md", "text": "새벽 시장", "owner_said": "1"},
                 sid=d.home)["done"] == "새로 씀"
    # 거절: 빈 글(지우기) · 없는 번호 · 꼴이 틀린 번호 · 폴더 밖 · 허락 안 된 파일 · 밖을 가리키는 링크
    (d.root / "plays" / "777").symlink_to(d.root / "tools")
    (d.base / "scenes" / "밖.md").symlink_to(d.root / "tools" / "rp.py")
    for play, path, text in ((d.play, "scenes/포장마차.md", " "), (9999, "play.md", "x"), ("x", "play.md", "x"), (-1, "play.md", "x"),
                             (None, "play.md", "x"), (777, "rp.py", "x"), (777, "play.md", "x"), (d.play, "../x.md", "x"),
                             (d.play, f"../{d.other_play}/play.md", "x"), (d.play, "scenes/../../../tools/rp.py", "x"),
                             (d.play, "summary.md", "x"), (d.play, "state.json", "x"), (d.play, "scenes/밖.md", "x")):
        got = _call(d, "write_play_file", {"play": play, "path": path, "text": text, "owner_said": "1"}, sid=d.home)
        assert got["ok"] is False, (play, path)
    assert (d.base / "scenes" / "포장마차.md").exists() and "rp.py" not in json.dumps(_call(d, "read_common", sid=d.home))
    assert "씬을" in (d.root / "tools" / "rp.py").read_text() and not (d.root / "tools" / "play.md").exists()
    assert (d.root / "plays" / str(d.other_play) / "play.md").read_text() == "남의 설정\n"


def test_hook_refuses_crossed_ops(home_desk):
    d = home_desk
    for op in rpdesk.OPS:  # 홈 대화에서 세션 op
        got = _call(d, op, {"owner_said": "1"}, sid=d.home)
        assert got["ok"] is False and "read_common" in got["error"], op
    for op in rpdesk.HOME_OPS:  # 세션 대화에서 홈 op
        got = _call(d, op, {"owner_said": "1"})
        assert got["ok"] is False and "read_play" in got["error"], op
    sid = d.e.store.add_session(0, "x", "claude-sonnet-5", None, "claude", scope="griffin", target="rp")["id"]
    assert _call(d, "read_common", sid=sid)["ok"] is False  # 그리핀 세션은 여전히 못 쓴다
