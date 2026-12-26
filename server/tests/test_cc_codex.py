"""그리핀 Codex backend(DV-471): `codex exec --json` 와이어 번역 · grok과 같은 턴 흐름(항상 worktree · 뒤 그물 · 이어 하기).

가짜 codex(`fake_codex.py`, 실측 줄 꼴)로 돈다. `pytest -m live tests/test_cc_codex.py`면 이 맥의 진짜 codex로 두 턴을 돌린다
— 레포 내용 대신 빈 시험 레포만 OpenAI로 간다.
"""

import json
import os
import shlex
import sys
import time
from pathlib import Path

import pytest

from moonlet_server.ccengine import regen
from moonlet_server.ccengine.backends import codex as cb
from moonlet_server.ccengine.config import EngineConfig

from test_ccengine import EngineRunner, cfg, git_repo, kinds  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다

FAKE = Path(__file__).with_name("fake_codex.py")


def _model(slug, name, default, efforts, visibility="list"):
    return {"slug": slug, "display_name": name, "description": f"{name} 설명", "default_reasoning_level": default,
            "supported_reasoning_levels": [{"effort": e, "description": e} for e in efforts],
            "shell_type": "unified_exec", "visibility": visibility, "supported_in_api": True}


# `~/.codex/models_cache.json` 꼴(2026-11-09 codex-cli 0.166.0 실측에서 줄임): 숨긴 모델 · 모델마다 다른 노력 단계
MODELS_CACHE = {"fetched_at": "2026-11-09T10:18:41Z", "client_version": "0.166.0", "models": [
    _model("gpt-6.1-sol", "GPT-6.1-Sol", "low", ["low", "medium", "high", "xhigh", "max", "ultra"]),
    _model("gpt-reserve", "GPT-Reserve", "medium", ["low", "medium"], visibility="hide"),
    _model("gpt-6-luna", "GPT-6-Luna", "medium", ["low", "medium", "high", "xhigh", "max"]),
]}


@pytest.fixture
def ceng(cfg, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_CODEX_LOG", str(tmp_path / "codex.log"))
    cfg.codex_bin = f"{sys.executable} {FAKE}"
    cfg.tf_state_dir = tmp_path / "tfstate"
    cfg.codex_models = tmp_path / "models_cache.json"
    cfg.codex_models.write_text(json.dumps(MODELS_CACHE))
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def crepo(tmp_path, ceng):
    return ceng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})


def calls(tmp_path) -> list[dict]:
    f = tmp_path / "codex.log"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def new(ceng, crepo, text, **kw):
    sid = ceng.post("/v1/sessions", {"repo_id": crepo["id"], "text": text, "backend": "codex", **kw})["session"]["id"]
    ceng.wait_idle(sid)
    return sid


def send(ceng, sid, text):
    ceng.post(f"/v1/sessions/{sid}/messages", {"text": text})
    ceng.wait_idle(sid)


def ends(ceng, sid):
    return [e["data"] for e in ceng.events(sid) if e["kind"] == "turn_end"]


# ── 순수 함수 ──

def test_argv_shape():
    """새 대화: `exec --json … -- <글>` · 이어 하기: `exec resume … -- <id> <글>` · 샌드박스 끔·승인 안 물음·사용자 설정 안 읽음."""
    a = cb.build_argv("/n /c", "-n 안녕", "규칙 \"따옴표\"\n줄", None)
    assert a[:4] == ["/n", "/c", "exec", "--json"] and a[-2:] == ["--", "-n 안녕"] and "resume" not in a
    assert "--ignore-user-config" in a and 'sandbox_mode="danger-full-access"' in a and 'approval_policy="never"' in a
    di = next(x for x in a if x.startswith("developer_instructions="))
    assert json.loads(di.split("=", 1)[1]) == "규칙 \"따옴표\"\n줄"
    r = cb.build_argv("codex", "p", "", "t-1")
    assert r[:3] == ["codex", "exec", "resume"] and r[-3:] == ["--", "t-1", "p"]
    assert not any(x.startswith("developer_instructions=") for x in r)


def test_mcp_args_parse_as_toml():
    """엔진 MCP 서버 둘을 `-c mcp_servers.<이름>.<키>=<값>`으로 — 값이 TOML로 읽히고, 훅 API 값은 이름(env_vars)만 넘긴다(DV-618).
    도구 기한은 선택지 카드 대기(10분)보다 길다(실측: Codex 기본 60초면 끊긴다)."""
    import tomllib
    from moonlet_server.ccengine.runner import MCP_ENV, mcp_servers
    args = cb.mcp_args(mcp_servers(), MCP_ENV)
    assert args[::2] == ["-c"] * (len(args) // 2)
    doc = tomllib.loads("\n".join(a for a in args[1::2]))  # 점 경로 줄들을 그대로 한 TOML로
    srv = doc["mcp_servers"]
    assert set(srv) == {"moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"} and srv["moonlet_tf"]["args"] == ["-m", "moonlet_server.ccengine.tf_mcp"]
    assert srv["moonlet"]["env_vars"] == list(MCP_ENV) and "PYTHONPATH" in srv["moonlet"]["env"]
    assert srv["moonlet"]["tool_timeout_sec"] >= 650
    assert not any("MOONLET_CC_HOOK_TOKEN=" in a or "Bearer" in a for a in args)


def test_unwrap_shell():
    """`/bin/zsh -lc "…"` 안쪽을 꺼낸다(그물이 `tf`를 맨 앞 단어로 보게). 감싸지 않은 것·깨진 것은 그대로."""
    assert cb.unwrap(f"/bin/zsh -lc {shlex.quote('tf send /Leader x')}") == "tf send /Leader x"
    assert cb.unwrap("bash -c 'ls -l'") == "ls -l"
    assert cb.unwrap("ls -l") == "ls -l"
    assert cb.unwrap("/bin/zsh -lc 'unterminated") == "/bin/zsh -lc 'unterminated"


def test_translate_real_wire():
    """실측 줄(codex-cli 0.166.0) → claude 꼴: 시작·글·명령(시작/끝)·파일 바꿈(경로 → [받기])·생각 버림·턴 끝·실패."""
    st: dict = {}
    t = lambda m: cb.translate(m, st)  # noqa: E731
    assert t({"type": "thread.started", "thread_id": "01a1"}) == [{"type": "system", "subtype": "init", "session_id": "01a1", "model": None}]
    assert t({"type": "turn.started"}) == []
    c = {"id": "item_1", "type": "command_execution", "command": "/bin/zsh -lc 'ls -l'", "aggregated_output": "", "exit_code": None}
    (use,) = t({"type": "item.started", "item": c})
    assert use["message"]["content"][0] == {"type": "tool_use", "id": "item_1", "name": "Bash", "input": {"command": "ls -l"}}
    (res,) = t({"type": "item.completed", "item": {**c, "aggregated_output": "a\n", "exit_code": 1}})  # 시작 줄을 냈으면 결과만
    assert res["message"]["content"][0] == {"type": "tool_result", "tool_use_id": "item_1", "is_error": True, "content": "a\n"}
    fc = {"id": "item_2", "type": "file_change", "changes": [{"path": "/w/a.md", "kind": "add"}, {"path": "/w/b.md", "kind": "delete"}]}
    out = t({"type": "item.completed", "item": {**fc, "status": "completed"}})  # 끝 줄만 와도 도구 줄을 낸다
    assert [m["message"]["content"][0].get("name") for m in out] == ["Write", "Delete", None, None]
    assert out[0]["message"]["content"][0]["input"] == {"file_path": "/w/a.md"}
    assert t({"type": "item.completed", "item": {"id": "item_3", "type": "reasoning", "text": "x"}}) == []
    t({"type": "item.completed", "item": {"id": "item_4", "type": "agent_message", "text": "끝"}})
    assert t({"type": "turn.completed", "usage": {}})[0] == {"type": "result", "subtype": "success", "is_error": False, "result": "끝"}
    assert t({"type": "turn.failed", "error": {"message": "limit"}})[0]["result"] == "limit"
    mcp = t({"type": "item.started", "item": {"id": "item_5", "type": "mcp_tool_call", "server": "s", "tool": "x", "arguments": {"path": "/p"}}})
    assert mcp[0]["message"]["content"][0]["name"] == "mcp__s__x"


# ── 가짜 codex로 엔진 끝에서 끝까지 ──

def test_first_turn_worktree_tools_then_resume(ceng, crepo, tmp_path):
    """칩에서 고른 worktree(LEADER-623 — 고르지 않으면 레포 폴더) · 도구 줄(파일 바꿈은 [받기] 경로) · 다음 턴 `exec resume <thread>` · stdin 닫힘 · CLAUDE* 없음
    · 안내에 워커 글·Codex 안내 · 엔진 MCP는 argv로 · 스킬은 `.agents/skills/`(커밋에 안 섞임, DV-618)."""
    sid = new(ceng, crepo, "#tools 메모 만들어 줘", worktree=True)
    s = ceng.session(sid)["session"]
    assert s["backend"] == "codex" and s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}"
    ev = ceng.events(sid)
    tools = [e["data"] for e in ev if e["kind"] == "tool"]
    assert [x["name"] for x in tools] == ["Write", "Bash", "Bash"]
    assert tools[0]["path"].endswith("/notes.md") and tools[1]["summary"] == "ls -l notes.md"
    assert [e["data"]["ok"] for e in ev if e["kind"] == "tool_result"] == [True, True, False]
    assert [e["data"]["text"] for e in ev if e["kind"] == "text"][-1] == "Codex 답: #tools 메모 만들어 줘"
    assert ends(ceng, sid)[-1]["status"] == "ok"
    send(ceng, sid, "이어서")
    first, second = calls(tmp_path)
    thread = ceng.engine.store.session(sid)["claude_session_id"]
    assert thread and first["resume"] is None and second["resume"] == thread and second["argv"][:2] == ["exec", "resume"]
    for c in (first, second):
        assert Path(c["cwd"]).resolve() == Path(s["worktree_path"]).resolve() and c["stdin_closed"]
        assert not [k for k in c["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))] and c["env"]["MOONLET_CC_SESSION"] == str(sid)
        di = json.loads(next(x for x in c["argv"] if x.startswith("developer_instructions=")).split("=", 1)[1])
        assert "Codex 세션에서 다른 점" in di and "하지 않는다" not in di
        assert "mcp_servers.moonlet_tf.command=" + json.dumps(sys.executable) in c["argv"]
    assert [e["data"]["text"] for e in ceng.events(sid) if e["kind"] == "text"][-1] == "Codex 답: 이어서"
    wt = Path(s["worktree_path"])
    assert (wt / ".agents/skills/griffin-tf/SKILL.md").is_file() and not (wt / ".grok").exists()
    import subprocess
    assert subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True).stdout == "?? notes.md\n"  # Codex가 만든 것만
    # 고른 worktree라 안내는 한 번, '옮겨 이어서'가 아니라 이 세션의 작업 폴더로(#385)
    notices = [e["data"]["text"] for e in ceng.events(sid) if e["kind"] == "notice"]
    assert notices == [f"Codex 세션은 전용 작업 폴더에서 돌아요: worktree `{s['worktree_path']}`(브랜치 `moonlet/{sid}`)"]


def test_default_runs_in_repo_folder(ceng, crepo, tmp_path):
    """고르지 않으면 Claude Code처럼 레포 폴더의 지금 브랜치에서(LEADER-623) — worktree를 만들지 않고 두 턴 모두 같은 폴더."""
    sid = new(ceng, crepo, "읽어 줘")
    send(ceng, sid, "이어서")
    s = ceng.session(sid)["session"]
    assert s["workspace"] == "none" and s["worktree_path"] is None
    assert [Path(c["cwd"]).resolve() for c in calls(tmp_path)] == [Path(crepo["path"]).resolve()] * 2
    assert not [e for e in ceng.events(sid) if e["kind"] == "notice"]


@pytest.mark.parametrize("tag,word", [("#secret", "비밀 폴더"), ("#tfshell", "tf(taskforce)")])
def test_backstop_cuts_turn(ceng, crepo, tag, word):
    """뒤 그물(UP-199 A — grok과 같은 지켜보다 끊기): 명령 시작 줄에서 끊고, 뒤 글이 남지 않는다."""
    t0 = time.time()
    sid = new(ceng, crepo, f"{tag} 해 줘")
    assert time.time() - t0 < 4
    assert "새면 안 되는 글" not in json.dumps(ceng.events(sid), ensure_ascii=False)
    end = ends(ceng, sid)[-1]
    assert end["status"] == "error" and word in end["error"] and end["error"].startswith("Codex가 ")


def test_lost_failed_and_crash(ceng, crepo, tmp_path):
    """`no rollout found` → id 비우고 알림 뒤 한 번 새로 · turn.failed → 오류 턴(까닭 글) · 줄 없이 죽으면 코드."""
    sid = new(ceng, crepo, "처음")
    old = ceng.engine.store.session(sid)["claude_session_id"]
    send(ceng, sid, "#lost 이어서")
    assert "이전 Codex 대화를 찾지 못해 새로 시작해요" in [e["data"]["text"] for e in ceng.events(sid) if e["kind"] == "notice"]
    assert ceng.engine.store.session(sid)["claude_session_id"] not in (None, old) and ends(ceng, sid)[-1]["status"] == "ok"
    send(ceng, sid, "#fail")
    end = ends(ceng, sid)[-1]
    assert end["status"] == "error" and end["result"] == "usage limit reached"
    send(ceng, sid, "#crash")
    assert ends(ceng, sid)[-1]["error"] == "Codex가 코드 3로 끝났어요"


def test_options_and_backend_row(ceng, crepo, tmp_path):
    """모델·노력은 Codex CLI 목록 안의 것만(DV-608) · tf 지시 잇기는 됨(DV-618) · `/v1/backends` 줄에 목록(숨긴 모델 빼고, 모델마다 노력 단계)."""
    bad = (({"model": "o3"}, "bad_model"), ({"model": "gpt-reserve"}, "bad_model"),  # 숨긴 모델
           ({"model": "gpt-6-luna", "effort": "ultra"}, "bad_effort"), ({"effort": "ultracode"}, "bad_effort"))
    for extra, err in bad:
        r = ceng.http.post("/v1/sessions", json={"repo_id": crepo["id"], "text": "x", "backend": "codex", **extra})
        assert r.status_code == 400 and r.json()["error"] == err, (extra, r.text)
    r = ceng.http.post("/v1/sessions", json={"repo_id": crepo["id"], "text": "x", "backend": "codex", "tf_root": "LEADER-1"})
    assert r.status_code == 200
    ceng.wait_idle(r.json()["session"]["id"])
    b = next(x for x in ceng.get("/v1/backends") if x["name"] == "codex")
    assert b["pick"] == "repo" and b["agent"] is True and b["options"] == ["model", "effort"] and "note" not in b
    assert [(m["id"], m["efforts"][-1], m["default_effort"]) for m in b["models"]] == [
        ("gpt-6.1-sol", "ultra", "low"), ("gpt-6-luna", "max", "medium")]
    # 첫 메시지에 고른 모델·노력이 바로 실린다 → `-c model=… -c model_reasoning_effort=…`
    sid = ceng.post("/v1/sessions", {"repo_id": crepo["id"], "text": "처음", "backend": "codex",
                                     "model": "gpt-6.1-sol", "effort": "ultra"})["session"]["id"]
    ceng.wait_idle(sid)
    argv = calls(tmp_path)[-1]["argv"]
    assert 'model="gpt-6.1-sol"' in argv and 'model_reasoning_effort="ultra"' in argv
    # 노력만 바꿀 때도 지금 모델이 받는 단계인지 본다 · 모델을 바꾸면 다음 턴부터
    assert ceng.http.patch(f"/v1/sessions/{sid}", json={"effort": "ultracode"}).status_code == 400
    ceng.http.patch(f"/v1/sessions/{sid}", json={"model": "gpt-6-luna", "effort": "max"}).raise_for_status()
    send(ceng, sid, "다음")
    argv = calls(tmp_path)[-1]["argv"]
    assert 'model="gpt-6-luna"' in argv and 'model_reasoning_effort="max"' in argv
    # 목록 파일이 없으면 기본 모델만(고르면 거절)
    ceng.engine.cfg.codex_models.unlink()
    assert next(x for x in ceng.get("/v1/backends") if x["name"] == "codex")["models"] == []


def test_default_model_effort_learned_from_rollout(ceng, crepo, tmp_path, monkeypatch):
    """'기본'이 풀린 실제 모델·노력(LEADER-708): 턴 끝에 Codex 대화 기록의 turn_context에서 읽는다.
    노력을 안 주면 기록에는 null이라 그 모델의 목록 기본 노력(default_reasoning_level). 고른 턴은 '기본'으로 배우지 않는다."""
    row = lambda: next(x for x in ceng.get("/v1/backends") if x["name"] == "codex")  # noqa: E731
    assert row()["default_model"] is None and row()["default_effort"] is None  # 아직 안 돌아 모른다(앱에 박지 않는다)
    monkeypatch.setenv("MOONLET_FAKE_CODEX_SESSIONS", str(ceng.engine.cfg.codex_models.parent / "sessions"))
    sid = new(ceng, crepo, "처음")
    got = [(e["kind"], e["data"]) for e in ceng.events(sid) if e["kind"] in ("model", "effort")]
    assert got == [("model", {"model": "gpt-6.1-sol", "asked": ""}), ("effort", {"level": "low", "asked": "", "model": ""})]
    s = ceng.session(sid)["session"]
    assert (s["model_used"], s["effort_used"]) == ("gpt-6.1-sol", "low")
    assert (row()["default_model"], row()["default_effort"]) == ("gpt-6.1-sol", "low")
    ceng.http.patch(f"/v1/sessions/{sid}", json={"model": "gpt-6-luna", "effort": "max"}).raise_for_status()
    assert ceng.session(sid)["session"]["model_used"] is None  # 바꾼 뒤 아직 안 돌아 모른다
    send(ceng, sid, "다음")
    s = ceng.session(sid)["session"]
    assert (s["model_used"], s["effort_used"]) == ("gpt-6-luna", "max")
    assert (row()["default_model"], row()["default_effort"]) == ("gpt-6.1-sol", "low")  # 고른 턴은 기본이 아니다


def test_schedule_from_codex_session_opens_codex(ceng, crepo, tmp_path, monkeypatch):
    """#464: Codex 세션에서 만든 예약은 Codex 세션으로 연다(전에는 늘 Claude라 Codex 모델 이름이 Claude 세션에 들어갔다).
    앱에서 만든 예약(만든 세션 없음)은 전처럼 Claude로."""
    from datetime import datetime, timedelta
    from types import SimpleNamespace

    from test_ccengine import _on_loop
    sid = new(ceng, crepo, "처음", model="gpt-6-luna", effort="max")
    eng = ceng.engine
    monkeypatch.setattr(eng, "_live_turn", lambda s, t: SimpleNamespace(id=None))  # 가짜 codex는 스킬을 못 불러, 턴 안인 것처럼
    sc = _on_loop(ceng, eng.schedule_op, sid, 0, "add", {"name": "점검", "after": "1분", "prompt": "예약 점검"})["schedule"]
    app = ceng.post("/v1/schedules", {"repo_id": crepo["id"], "name": "앱", "cron": "0 9 1 1 *", "prompt": "#text 앱"})
    opened = _on_loop(ceng, eng.run_due, datetime.fromtimestamp(sc["once_at"]) + timedelta(minutes=1))
    assert len(opened) == 1
    ceng.wait_idle(opened[0])
    s = ceng.session(opened[0])["session"]
    assert (s["backend"], s["model"], s["effort"], s["title"]) == ("codex", "gpt-6-luna", "max", "⏰ 점검")
    assert 'model="gpt-6-luna"' in calls(tmp_path)[-1]["argv"]
    now = ceng.post(f"/v1/schedules/{app['id']}/run")["session"]
    ceng.wait_idle(now["id"])
    assert now["backend"] == "claude"
    ceng.http.delete(f"/v1/schedules/{sc['id']}").raise_for_status()
    assert eng.store._q("SELECT COUNT(*) FROM cc_schedule_backends").fetchone()[0] == 0


def test_app_schedule_picks_codex(ceng, crepo, tmp_path):
    """LEADER-701: 앱 예약 화면에서 에이전트를 고른다 — Codex로 만들면 Codex 모델·노력으로 Codex 세션을 연다.
    모델은 그 에이전트 목록 안의 것만, 고치기로 Claude Code로 돌리면 표 8 줄이 지워진다."""
    app = ceng.post("/v1/schedules", {"repo_id": crepo["id"], "name": "앱", "cron": "0 9 1 1 *", "prompt": "#text 앱",
                                      "backend": "codex", "model": "gpt-6-luna", "effort": "max"})
    assert (app["backend"], app["model"], app["effort"]) == ("codex", "gpt-6-luna", "max")
    now = ceng.post(f"/v1/schedules/{app['id']}/run")["session"]
    ceng.wait_idle(now["id"])
    s = ceng.session(now["id"])["session"]
    assert (s["backend"], s["model"], s["effort"], s["title"]) == ("codex", "gpt-6-luna", "max", "⏰ 앱")
    assert 'model="gpt-6-luna"' in calls(tmp_path)[-1]["argv"]
    bad = ceng.http.post("/v1/schedules", json={"repo_id": crepo["id"], "name": "x", "cron": "0 9 * * *", "prompt": "y",
                                                "backend": "codex", "model": "opus"}).json()
    assert bad["error"] == "bad_model"
    # 모델만 바꿔도(에이전트는 그대로) 그 에이전트 목록으로 검사한다
    assert ceng.http.patch(f"/v1/schedules/{app['id']}", json={"model": "sonnet"}).json()["error"] == "bad_model"
    got = ceng.http.patch(f"/v1/schedules/{app['id']}", json={"backend": "claude", "model": "opus", "effort": "high"}).json()
    assert (got["backend"], got["model"], got["effort"]) == ("claude", "opus", "high")
    assert ceng.engine.store._q("SELECT COUNT(*) FROM cc_schedule_backends").fetchone()[0] == 0


def test_spawn_opens_codex_session(ceng, crepo, tmp_path, monkeypatch):
    """#466: Codex 세션이 부른 moonlet-spawn은 Codex 세션을 연다(전에는 늘 claude라 Codex 모델 이름이 Claude 세션에 들어갔다).
    가짜 codex는 스킬을 못 부르니 '도는 턴' 확인만 흉내 내고 훅 API를 직접 부른다."""
    from types import SimpleNamespace
    from test_ccengine import HOOK
    sid = new(ceng, crepo, "처음", model="gpt-6-luna", effort="high")
    monkeypatch.setattr(ceng.engine, "_live_turn", lambda s, t: SimpleNamespace(id=t))
    r = ceng.http.post("/v1/hook/spawn", json={"session": sid, "turn": 1, "prompt": "곁가지 일", "title": "곁가지"},
                       headers={"Authorization": f"Bearer {HOOK}"})
    assert r.status_code == 200, r.text
    nid = r.json()["session"]["id"]
    ceng.wait_idle(nid)
    s = ceng.session(nid)["session"]
    assert (s["backend"], s["repo_id"], s["model"], s["effort"]) == ("codex", crepo["id"], "gpt-6-luna", "high")
    assert 'model="gpt-6-luna"' in calls(tmp_path)[-1]["argv"]


def test_regenerate_starts_fresh_thread_with_earlier_talk(ceng, crepo, tmp_path):
    """[다시 받기](LEADER-642): `codex exec resume`은 thread id로만 잇고 그 답 시점에서 잇기가 없다 —
    새 thread로, 다시 보낼 질문 앞까지의 대화를 맥락으로 붙여 같은 질문을 보낸다. 다음 턴은 새 thread를 잇는다."""
    sid = new(ceng, crepo, "첫 질문")
    send(ceng, sid, "둘째 질문")
    old = ceng.engine.store.session(sid)["claude_session_id"]
    assert ceng.session(sid)["session"]["regen"] is True
    assert ceng.post(f"/v1/sessions/{sid}/regenerate") == {"ok": True, "fork": False}
    ceng.wait(lambda: len(ends(ceng, sid)) >= 3, what="턴 끝 3개")
    ceng.wait_idle(sid)
    c = calls(tmp_path)[-1]
    assert c["resume"] is None and c["prompt"].endswith("\n\n둘째 질문")
    assert "<지난 대화>\n[집주인] 첫 질문\n\n[Codex] Codex 답: 첫 질문\n</지난 대화>" in c["prompt"]
    assert "둘째 질문" not in c["prompt"].split("</지난 대화>")[0]  # 바뀔 답의 질문·옛 답은 맥락에 없다
    new_id = ceng.engine.store.session(sid)["claude_session_id"]
    assert new_id and new_id != old
    shown = [e["data"]["text"] for e in regen.shown(ceng.events(sid)) if e["kind"] in ("user", "text")]
    assert shown == ["첫 질문", "Codex 답: 첫 질문", "둘째 질문", "Codex 답: 둘째 질문"]
    send(ceng, sid, "셋째")
    assert calls(tmp_path)[-1]["resume"] == new_id and calls(tmp_path)[-1]["prompt"] == "셋째"


def test_edit_starts_fresh_thread_without_deleted_talk(ceng, crepo, tmp_path):
    """내 말 [✎ 수정](LEADER-1228): 되감기는 [다시 받기]와 같다 — 새 thread에 고른 말 앞 대화만 맥락으로, 지운 말·답은 없다."""
    sid = new(ceng, crepo, "첫 질문")
    send(ceng, sid, "이름은 토리야")
    send(ceng, sid, "셋째 질문")
    seq = [e for e in ceng.events(sid) if e["kind"] == "user"][1]["seq"]
    assert ceng.post(f"/v1/sessions/{sid}/edit", {"seq": seq, "text": "이름은 비밀이야"}) == {"ok": True, "fork": False}
    ceng.wait(lambda: len(ends(ceng, sid)) >= 4, what="턴 끝 4개")
    ceng.wait_idle(sid)
    c = calls(tmp_path)[-1]
    assert c["resume"] is None and c["prompt"].endswith("\n\n이름은 비밀이야")
    assert "<지난 대화>\n[집주인] 첫 질문\n\n[Codex] Codex 답: 첫 질문\n</지난 대화>" in c["prompt"]
    assert "토리" not in c["prompt"] and "셋째" not in c["prompt"]
    shown = [e["data"]["text"] for e in regen.shown(ceng.events(sid)) if e["kind"] in ("user", "text")]
    assert shown == ["첫 질문", "Codex 답: 첫 질문", "이름은 비밀이야", "Codex 답: 이름은 비밀이야"]


# ── 진짜 codex(이 맥) ──

@pytest.mark.live
def test_live_codex_wire(cfg, tmp_path):  # noqa: F811
    """진짜 codex로 두 턴(도구 한 번 + 이어 하기)."""
    real = EngineConfig().codex_bin
    if not all(os.path.exists(p) for p in shlex.split(real)):
        pytest.skip("codex 없음")
    cfg.codex_bin = real
    eng = EngineRunner(cfg)
    try:
        rid = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "backend": "codex",
                                        "text": "README.md를 읽고 첫 줄만 그대로 답해. 다른 말은 하지 마."})["session"]["id"]
        eng.wait_idle(sid, timeout=300)
        eng.post(f"/v1/sessions/{sid}/messages", {"text": "방금 답을 한 번 더 똑같이 말해."})
        eng.wait_idle(sid, timeout=300)
        ev = eng.events(sid)
        print("이벤트:", kinds(ev))
        print("도구:", [e["data"] for e in ev if e["kind"] == "tool"])
        print("글:", [e["data"]["text"] for e in ev if e["kind"] == "text"])
        print("턴 끝:", [e["data"] for e in ev if e["kind"] == "turn_end"])
        assert [e["data"]["status"] for e in ev if e["kind"] == "turn_end"] == ["ok", "ok"]
        assert eng.engine.store.session(sid)["claude_session_id"]
    finally:
        eng.stop()
