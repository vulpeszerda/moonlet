"""그리핀 grok backend(AR-34 PR-4): 이크란 `grok_runner`·`grok_context`와 같아야 하는 동작(AR-34 7절 grok 표)과
Moonlet에서 새로 생긴 동작(레포 폴더 지금 브랜치 · strict·고른 worktree ·뒤 그물 끊기 · tf 창구 막기).

가짜 grok(`fake_grok.py`)으로 돈다. `pytest -m live tests/test_cc_grok.py`면 이 맥의 진짜 grok으로 두 턴을 돌려
와이어 모양(글자 조각 stream_event를 내는지, 도구 이름)을 찍는다 — 레포 내용 대신 빈 시험 레포만 xAI로 간다.
"""

import json
import os
import sys
import time
from pathlib import Path

import pytest

from moonlet_server.ccengine import worker
from moonlet_server.ccengine.backends import grok as gb
from moonlet_server.ccengine.config import EngineConfig
from moonlet_server.ccengine.gate import grok_cut, tf_command

from test_ccengine import EngineRunner, cfg, git_repo, kinds  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다

FAKE = Path(__file__).with_name("fake_grok.py")
HOME = os.path.expanduser("~")


@pytest.fixture
def geng(cfg, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_GROK_LOG", str(tmp_path / "grok.log"))
    monkeypatch.setenv("MOONLET_FAKE_GROK_TF_STATE", str(tmp_path / "tfstate"))
    cfg.grok_bin = f"{sys.executable} {FAKE}"
    cfg.tf_state_dir = tmp_path / "tfstate"
    cfg.grok_sessions = tmp_path / "grok-sessions"
    monkeypatch.setenv("MOONLET_FAKE_GROK_SESSIONS", str(cfg.grok_sessions))
    r = EngineRunner(cfg)
    yield r
    r.stop()


@pytest.fixture
def grepo(tmp_path, geng):
    return geng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})


def calls(tmp_path) -> list[dict]:
    f = tmp_path / "grok.log"
    return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []


def new(geng, grepo, text):
    sid = geng.post("/v1/sessions", {"repo_id": grepo["id"], "text": text, "backend": "grok"})["session"]["id"]
    geng.wait_idle(sid)
    return sid


def send(geng, sid, text):
    geng.post(f"/v1/sessions/{sid}/messages", {"text": text})
    geng.wait_idle(sid)


def ends(geng, sid):
    return [e["data"] for e in geng.events(sid) if e["kind"] == "turn_end"]


# ── 순수 함수 ──

def test_argv_shape():
    """#1: `--single=` 붙인 꼴 · 출력 형식 · 자동 승인 · 모델·규칙·이어 하기는 있을 때만."""
    assert gb.build_argv("grok", "-n 안녕", "", None) == [
        "grok", "--single=-n 안녕", "--output-format", "streaming-messages-json", "--always-approve", "--trust"]
    argv = gb.build_argv("/x/grok", "p", "규칙", "u-1", model="grok-4")
    assert argv[-6:] == ["--model", "grok-4", "--rules", "규칙", "--resume", "u-1"]


def test_tool_name_normalization():
    """#3: 이크란 표 그대로 · read_file의 target_file → file_path · 표에 없는 이름은 그대로."""
    pairs = {"run_terminal_command": "Bash", "read_file": "Read", "search_replace": "Edit", "grep": "Grep", "list_dir": "Glob",
             "web_search": "WebSearch", "web_fetch": "WebFetch", "spawn_subagent": "Task", "edit_notebook": "edit_notebook"}
    for raw, want in pairs.items():
        msg = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": raw, "input": {"target_file": "a"}}]}}
        (name, inp), = gb.normalize(msg)
        assert name == want and msg["message"]["content"][0]["name"] == want
        assert inp == ({"file_path": "a"} if raw == "read_file" else {"target_file": "a"})
    assert gb.normalize({"type": "user"}) == []
    # MCP 도구는 `use_tool`로 온다(진짜 grok 1.0.50 실측, DV-618) → claude 이름과 그 도구의 입력
    msg = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "use_tool",
                                                         "input": {"tool_name": "moonlet_tf__send", "tool_input": {"title": "t"}}}]}}
    assert gb.normalize(msg) == [("mcp__moonlet_tf__send", {"title": "t"})]
    msg = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "use_tool", "input": {"file": "/tmp/x.json"}}]}}
    assert gb.normalize(msg) == [("use_tool", {"file": "/tmp/x.json"})]  # 파일로 부른 꼴은 그대로(그물은 입력 글 전체를 본다)


def test_mcp_toml_passes_env_names_only():
    """설정 파일에는 훅 토큰 값이 아니라 `${이름}`만 — grok이 띄울 때 제 env에서 채운다. TOML로 읽힌다."""
    import tomllib
    from moonlet_server.ccengine.runner import MCP_ENV, mcp_servers
    doc = tomllib.loads(gb.mcp_toml(mcp_servers(), MCP_ENV))["mcp_servers"]
    assert set(doc) == {"moonlet", "moonlet_tf", "moonlet_ui", "moonlet_preview"}
    assert doc["moonlet_tf"]["args"] == ["-m", "moonlet_server.ccengine.tf_mcp"] and doc["moonlet"]["command"] == sys.executable
    assert doc["moonlet"]["env"]["MOONLET_CC_HOOK_TOKEN"] == "${MOONLET_CC_HOOK_TOKEN}" and doc["moonlet"]["tool_timeout_sec"] >= 650
    assert "PYTHONPATH" in doc["moonlet"]["env"]


def test_resume_lost_needs_404():
    """#4: `Failed to restore session`과 (404 | Not Found)가 함께 있을 때만 기록이 사라진 것."""
    assert gb.resume_lost("Error: Failed to restore session from remote: 404 Not Found")
    assert gb.resume_lost("Failed to restore session: Not Found")
    assert not gb.resume_lost("Failed to restore session from remote: 503")
    assert not gb.resume_lost("404 Not Found")


def test_link_skills(tmp_path):
    """#8(DV-618): 스킬 폴더에 symlink · 같은 이름(앞머리 name)은 먼저 나온 폴더 · 레포의 진짜 폴더는 둔다 · 대상이 사라진 링크는 지운다."""
    def skill(root, folder, name):
        d = root / "skills" / folder
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: 설명\n---\n본문\n")
        return d
    a, b, dest = tmp_path / "a", tmp_path / "b", tmp_path / "dest"
    skill(a, "alpha", "alpha")
    gone = skill(a, "gone", "gone")
    skill(b, "alpha2", "alpha")  # 같은 name — 덮이면 안 됨
    skill(b, "beta", "beta")
    (a / "skills" / "nofile").mkdir()
    (dest / "beta").mkdir(parents=True)  # 레포에 이미 있는 같은 이름
    assert worker.link_skills([str(a), str(b), str(tmp_path / "없음")], dest) == ["alpha", "gone"]
    assert (dest / "alpha").resolve() == (a / "skills/alpha").resolve() and not (dest / "beta").is_symlink()
    import shutil
    shutil.rmtree(gone)
    assert worker.link_skills([str(a), str(b)], dest) == ["alpha"] and not (dest / "gone").is_symlink()
    # 실제 그리핀 스킬 열 — griffin-tf도 들어간다(전에는 grok에서 뺐다). moonlet-notify·moonlet-screen도 Codex 세션이 같은 자리로 받는다(DV-697·LEADER-1029)
    # moonlet-ui(답 꾸미기 규격, LEADER-1364)
    real = tmp_path / "real"
    assert worker.link_skills(worker.plugin_dirs(tmp_path / "worker"), real) == [
        "griffin-tf", "moonlet-files", "moonlet-image", "moonlet-notify", "moonlet-rename", "moonlet-schedule", "moonlet-screen", "moonlet-sessions",
        "moonlet-spawn", "moonlet-ui"]


def test_tf_command_and_grok_cut():
    """뒤 그물(UP-193 B): 비밀 폴더는 읽기도 · 셸 tf/taskforce 지시 · tf 상태 폴더 쓰기만(읽기는 둔다)."""
    for c in ["tf send /Leader x", "cd a && .venv/bin/tf send x", "FOO=1 taskforce human send", "env -i tf show X",
              "uv run tf send", "echo $(tf inbox)", "bash -c 'tf send /Leader x'", "python -m taskforce send", "ls; sudo tf x"]:
        assert tf_command(c), c
    for c in ["ls tf", "cat tf.txt", "git status", "echo taskforce-engine", "terraform plan", "grep -r tf ."]:
        assert not tf_command(c), c
    prot, state = [f"{HOME}/srv/moonlet/secrets"], f"{HOME}/workspace/moonlet/.taskforce"
    assert "비밀 폴더" in grok_cut("Read", {"file_path": f"{HOME}/srv/moonlet/secrets/a.key"}, prot, state)
    assert "비밀 폴더" in grok_cut("Bash", {"command": "cat ~/srv/moonlet/secrets/a.key"}, prot, state)
    assert "tf(taskforce)" in grok_cut("Bash", {"command": "tf send /Leader x"}, prot, state)
    assert "tf 상태 폴더" in grok_cut("Edit", {"file_path": f"{state}/db.sqlite"}, prot, state)
    assert "tf 상태 폴더" in grok_cut("Bash", {"command": f"rm -rf {state}/x"}, prot, state)
    assert "tf 상태 폴더" in grok_cut("write_file", {"path": f"{state}/x"}, prot, state)  # 모르는 도구는 쓰기로 본다
    assert grok_cut("Read", {"file_path": f"{state}/db.sqlite"}, prot, state) is None
    assert grok_cut("Bash", {"command": f"ls {state}"}, prot, state) is None
    assert grok_cut("Bash", {"command": "uv run pytest"}, prot, state) is None
    # 읽기만 하는 for 반복문은 쓰기가 아니다 — 세션 111 turn 395가 이 명령으로 끊김(DV-695)
    loop = f'cd {state}/homes && for d in */; do echo "=== $d ==="; head -30 "$d/agent.toml" 2>/dev/null; done'
    assert grok_cut("Bash", {"command": loop}, prot, state) is None
    assert "tf 상태 폴더" in grok_cut("Bash", {"command": f"cd {state}/homes && for d in */; do rm -rf $d; done"}, prot, state)
    # 엔진 MCP 도구는 글에 tf 상태 폴더 경로가 있어도 쓰기로 보지 않는다(일은 엔진이 한다) — 비밀 폴더는 그대로 끊는다(DV-618)
    assert grok_cut("mcp__moonlet_tf__send", {"title": "t", "body": f"{state} 폴더 얘기"}, prot, state) is None
    # 글 내용 칸(tf 본문·Edit 글·Grep 패턴)에 비밀 폴더가 적힌 것은 접근이 아니다 — 경로 칸에 쓰면 끊는다(DV-633)
    assert grok_cut("mcp__moonlet_tf__send", {"body": f"{HOME}/srv/moonlet/secrets/a"}, prot, state) is None
    assert grok_cut("Edit", {"file_path": "docs/STATUS.md", "old_string": "a", "new_string": "~/.secrets 는 쓰지 않는다"},
                    [*prot, f"{HOME}/.secrets"], state) is None
    assert grok_cut("Grep", {"pattern": r"\.secrets", "path": "server/moonlet_server/ccengine"}, [f"{HOME}/.secrets"], state) is None
    assert "비밀 폴더" in grok_cut("read_file", {"path": f"{HOME}/.secrets/vault.json"}, [f"{HOME}/.secrets"], state)
    # 세션 87 turn 276 — tf 상태 폴더 안 파일 직접 Edit는 그대로 끊는다
    assert "tf 상태 폴더" in grok_cut("Edit", {"file_path": "~/workspace/moonlet/.taskforce/rules.md",
                                              "old_string": "a", "new_string": "b"}, prot, state)
    assert grok_cut("Edit", {"file_path": "docs/a.md", "old_string": "a", "new_string": f"{state}/rules.md 를 고친다"},
                    prot, state) is None


def test_shell_tf_cut_only_for_moonlet_tf():
    """집주인 지시 LEADER-688: 셸 tf 그물은 moonlet tf를 겨눌 때만 — tftf 레포 세션이 그 레포의 정식 창구(`bin/taskforce human . send`)를 쓴다."""
    prot, state = [f"{HOME}/srv/moonlet/secrets"], f"{HOME}/workspace/moonlet/.taskforce"
    tftf, moonlet = f"{HOME}/workspace/tftf", f"{HOME}/workspace/moonlet"
    # tftf 세션(그 레포 폴더·그 worktree): 그 인스턴스로 부르는 셸 tf는 통과
    for cmd in ["bin/taskforce human . send -- '지시'", ".venv/bin/python -m taskforce human . board", "tf show tftf.LEADER-1119"]:
        assert grok_cut("Bash", {"command": cmd}, prot, state, cwd=tftf, repo=tftf) is None, cmd
        assert grok_cut("Bash", {"command": cmd}, prot, state, cwd="/wt/tftf/9", repo=tftf) is None, cmd
    # 같은 세션이라도 moonlet tf 폴더를 겨누면(절대·~·상대 경로) 끊는다
    for cmd in [f"taskforce human {moonlet} send x", "taskforce human ~/workspace/moonlet send x",
                "cd ../moonlet && tf send /Leader x"]:
        assert "tf(taskforce)" in grok_cut("Bash", {"command": cmd}, prot, state, cwd=tftf, repo=tftf), cmd
    # 글 옵션에 moonlet 경로를 적은 것은 겨눈 것이 아니다
    assert grok_cut("Bash", {"command": f"bin/taskforce human . send --body '{moonlet} 얘기'"}, prot, state, cwd=tftf, repo=tftf) is None
    # moonlet tf 레포 세션은 레포 폴더·그 worktree 모두 끊는다. cwd를 모르면 끊는다
    assert "tf(taskforce)" in grok_cut("Bash", {"command": "tf send x"}, prot, state, cwd=moonlet, repo=moonlet)
    assert "tf(taskforce)" in grok_cut("Bash", {"command": "tf send x"}, prot, state, cwd="/wt/moonlet/3", repo=moonlet)
    assert "tf(taskforce)" in grok_cut("Bash", {"command": "tf send x"}, prot, state)
    # Claude 훅(돌기 전 거절)도 같은 기준: 엔진이 준 지키는 폴더 목록과 훅 입력의 cwd
    from moonlet_server.ccengine import hook
    env = {"MOONLET_CC_TF_GUARD": moonlet}
    send = {"tool_name": "Bash", "tool_input": {"command": "bin/taskforce human . send -- x"}}
    assert hook.decide({**send, "cwd": moonlet}, env)[0] == "deny"
    assert hook.decide({**send, "cwd": tftf}, env)[0] != "deny"
    wt = {"MOONLET_CC_TF_GUARD": os.pathsep.join([moonlet, "/wt/moonlet/3"])}  # moonlet tf 레포의 worktree 세션
    assert hook.decide({**send, "cwd": "/wt/moonlet/3"}, wt)[0] == "deny"


def test_grok_cut_reads_and_written_paths_pass():
    """LEADER-663(2026-11-10 그리핀 kimi 오탐 셋): tf 상태 폴더 읽기 · 글 옵션에 적은 비밀 폴더 경로는 통과.
    실제 쓰기 · 비밀 폴더 실제 접근 · 셸 tf는 그대로 끊는다."""
    prot, state = [f"{HOME}/srv/moonlet/secrets"], f"{HOME}/workspace/moonlet/.taskforce"
    body = "운영 비밀은 ~/srv/moonlet/secrets/ 아래에 있다 — 읽지 않는다"
    for c in [
        # 사례 1: tf 상태 폴더 목록 보기(오류 숨기기·cd 포함)
        "ls ~/workspace/moonlet/.taskforce/homes/",
        "ls -la ~/workspace/moonlet/.taskforce/homes/ 2>/dev/null",
        "ls ~/workspace/moonlet/.taskforce/homes/ 2>&1 | head -50",
        "cd ~/workspace/moonlet/.taskforce && ls homes/",
        f"cat {state}/homes/DV/MODULE.md &>/dev/null",
        # 사례 2: issue 본문에 비밀 폴더 경로를 글로 적음
        f'gh issue create -R vulpeszerda/moonlet -t "비밀 폴더 정리" --body "{body}"',
        f"gh issue comment 12 -b '{body}'",
        f"gh issue create -t x --body \"$(cat <<'EOF'\n## 배경\n{body}\nEOF\n)\"",
        f"git commit -m '{body}'",
    ]:
        assert grok_cut("Bash", {"command": c}, prot, state, "kimi가") is None, c
    for c, why in [
        # 사례 3: 비밀 폴더 실제 읽기
        ("cat ~/srv/moonlet/secrets/openrouter.key", "비밀 폴더"),
        ("ls ~/srv/moonlet/secrets 2>/dev/null", "비밀 폴더"),
        # 글 옵션 안에서 명령이 돌면 접근이다
        ('gh issue create -t x --body "$(cat ~/srv/moonlet/secrets/openrouter.key)"', "비밀 폴더"),
        ("gh issue create -t x --body \"`cat ~/srv/moonlet/secrets/a`\"", "비밀 폴더"),
        ("gh issue create --body \"$(cat <<'EOF'\nx\nEOF\ncat ~/srv/moonlet/secrets/a\nEOF\n)\"", "비밀 폴더"),
        ("gh issue create --body \"$(cat <<EOF\n$(cat ~/srv/moonlet/secrets/a)\nEOF\n)\"", "비밀 폴더"),
        ('cp -t "~/srv/moonlet/secrets" x.key', "비밀 폴더"),  # gh가 아니면 -t는 글이 아니다
        # tf 상태 폴더 실제 쓰기
        (f"ls {state}/homes > {state}/x.txt", "tf 상태 폴더"),
        (f"echo hi >> {state}/rules.md", "tf 상태 폴더"),
        (f"ls {state} 2>{state}/err.log", "tf 상태 폴더"),
        (f"cd {state} && rm -rf homes/DV", "tf 상태 폴더"),
        (f"touch {state}/a 2>/dev/null", "tf 상태 폴더"),
        # 셸 tf
        ("tf show DV-1 2>/dev/null", "tf(taskforce)"),
        (f"cd {state} && taskforce dir", "tf(taskforce)"),
    ]:
        assert why in (grok_cut("Bash", {"command": c}, prot, state, "kimi가") or ""), c


# ── 가짜 grok으로 엔진 끝에서 끝까지 ──

def same(a, b) -> bool:
    return Path(a).resolve() == Path(b).resolve()


def test_first_turn_in_repo_folder_then_resumes_by_uuid(geng, grepo, tmp_path):
    """#2·#5·#6·#9: worktree 없이 레포 폴더의 지금 브랜치에서 돌고 두 턴 모두 같은 폴더(LEADER-623) · 첫 턴 UUID 없이 → init UUID로
    다음 턴 `--resume` · stdin 닫힘 · CLAUDE*·ANTHROPIC* 없음 · 규칙에 워커 안내·grok 안내 · 작업 폴더에 MCP 설정·스킬(커밋에 안 섞임, DV-618)."""
    sid = new(geng, grepo, "#tools 읽어 줘")
    s = geng.session(sid)["session"]
    assert s["backend"] == "grok" and s["workspace"] == "none" and s["worktree_path"] is None and s["branch"] is None
    assert not [e for e in geng.events(sid) if e["kind"] == "notice"]
    assert not (tmp_path / "worktrees").exists() or not any((tmp_path / "worktrees").rglob("*"))
    tools = [e["data"]["name"] for e in geng.events(sid) if e["kind"] == "tool"]
    assert tools == ["Bash", "Read", "edit_notebook"]
    read = next(e["data"] for e in geng.events(sid) if e["kind"] == "tool" and e["data"]["name"] == "Read")
    assert read["summary"] == "README.md"  # 바꾼 입력 키(file_path)로 요약이 나온다
    assert ends(geng, sid)[-1]["status"] == "ok"
    send(geng, sid, "이어서")
    first, second = calls(tmp_path)
    uuid = geng.engine.store.session(sid)["claude_session_id"]
    assert first["resume"] is None and "--resume" not in first["argv"] and second["resume"] == uuid and uuid
    for c in (first, second):
        assert same(c["cwd"], grepo["path"])
        assert c["stdin_closed"] and c["argv"][0] == f"--single={c['prompt']}"
        assert not [k for k in c["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))]
        assert c["env"]["MOONLET_CC_SESSION"] == str(sid) and "--always-approve" in c["argv"]
        rules = c["argv"][c["argv"].index("--rules") + 1]
        assert "그리핀" in rules and "grok 세션에서 다른 점" in rules and "use_tool" in rules and "하지 않는다" not in rules
        assert "--trust" in c["argv"]
    assert second["prompt"] == "이어서"
    wt = Path(grepo["path"])
    conf = (wt / ".grok/config.toml").read_text()
    assert "[mcp_servers.moonlet_tf]" in conf and "${MOONLET_CC_HOOK_TOKEN}" in conf and geng.engine.hook_token not in conf
    assert (wt / ".grok/skills/griffin-tf/SKILL.md").is_file()
    import subprocess
    assert subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True).stdout == ""
    assert [e["data"]["text"] for e in geng.events(sid) if e["kind"] == "text"][-1] == "grok 답: 이어서"
    # 대화가 레포 폴더에 묶였으니 브랜치 칩은 새 worktree를 내주지 않는다
    g = geng.get(f"/v1/sessions/{sid}/git")
    assert g["where"] == "repo" and g["bound"] and not g["can_worktree"]
    r = geng.http.post(f"/v1/sessions/{sid}/git", json={"op": "worktree"})
    assert r.status_code == 409 and r.json()["error"] == "bound"


def test_chosen_worktree_kept_and_reattached(geng, grepo, tmp_path):
    """칩에서 [새 worktree에서 시작]을 고른 grok 세션(LEADER-623): 첫 턴부터 `moonlet/<세션 번호>`에서 돌고 다음 턴도 그 폴더 ·
    안내 '전용 작업 폴더'는 이때만 · 보관하며 worktree를 지웠다 다시 열면 남긴 브랜치로 같은 자리에 다시 붙인다(대화가 그 폴더에 묶임)."""
    sid = geng.post("/v1/sessions", {"repo_id": grepo["id"], "text": "읽어 줘", "backend": "grok", "worktree": True})["session"]["id"]
    geng.wait_idle(sid)
    s = geng.session(sid)["session"]
    wt = s["worktree_path"]
    assert s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}" and Path(wt).is_dir()
    assert [e["data"]["text"] for e in geng.events(sid) if e["kind"] == "notice"] == [
        f"grok 세션은 전용 작업 폴더에서 돌아요: worktree `{wt}`(브랜치 `moonlet/{sid}`)"]
    send(geng, sid, "이어서")
    assert geng.post(f"/v1/sessions/{sid}/close", {"worktree": "remove"})["worktree_removed"] and not Path(wt).exists()
    geng.post(f"/v1/sessions/{sid}/reopen")
    send(geng, sid, "다시")
    first, second, third = calls(tmp_path)
    assert all(same(c["cwd"], wt) for c in (first, second, third)) and third["resume"] == second["resume"]
    assert geng.session(sid)["session"]["workspace"] == "worktree"


def test_strict_repo_starts_in_worktree(geng, grepo, tmp_path):
    """strict 레포(ikran.policy=strict): grok에는 첫 쓰기 게이트가 없어 새 대화의 첫 턴 전에 worktree로 — 레포 폴더에 바로 쓰지 않는다."""
    import subprocess
    subprocess.run(["git", "-C", grepo["path"], "config", "ikran.policy", "strict"], check=True)
    sid = new(geng, grepo, "읽어 줘")
    s = geng.session(sid)["session"]
    assert s["workspace"] == "worktree" and s["branch"] == f"moonlet/{sid}"
    assert same(calls(tmp_path)[0]["cwd"], s["worktree_path"])
    assert [e["data"]["text"] for e in geng.events(sid) if e["kind"] == "notice"] == [
        f"항상 worktree(strict) 레포라 grok 세션은 worktree `{s['worktree_path']}`(브랜치 `moonlet/{sid}`)에서 시작해요"]


def test_repo_config_adds_grok_args(geng, grepo, tmp_path):
    """레포 git config ikran.grok*(DV-5461, LEADER-1210): 노력·모델·메모리 끄기를 매 턴(이어 하기 포함) 붙이고,
    그 턴의 모델·노력은 "기본"으로 배우지 않는다(다른 레포 칩의 "기본 · …"이 흔들리지 않게)."""
    import subprocess
    for k, v in (("ikran.grokEffort", "low"), ("ikran.grokModel", "grok-4.7"), ("ikran.grokMemory", "false")):
        subprocess.run(["git", "-C", grepo["path"], "config", k, v], check=True)
    sid = new(geng, grepo, "안녕")
    send(geng, sid, "이어서")
    for c in calls(tmp_path):
        a = c["argv"]
        assert a[a.index("--reasoning-effort") + 1] == "low" and a[a.index("--model") + 1] == "grok-4.7" and "--no-memory" in a
    assert calls(tmp_path)[1]["resume"]
    ev = geng.events(sid)
    assert [e["data"]["repo"] for e in ev if e["kind"] == "turn_start"] == ["grok-4.7", "grok-4.7"]
    assert [e["data"]["repo"] for e in ev if e["kind"] == "effort"] == [{"model": "grok-4.7", "effort": "low"}] * 2
    grok = next(b for b in geng.get("/v1/backends") if b["name"] == "grok")
    assert grok.get("default_model") is None and grok.get("default_effort") is None


def test_roleplay_answer_drops_english_notes_only_in_roleplay(geng, grepo, tmp_path):
    """LEADER-1234: 롤플레이 레포(ikran.nova = rp) 세션의 grok 답에서 영어 점검 메모와 그 앞 초안을 걷어 내고 고친 판만 남긴다.
    턴 끝 result 글도 같게. 그리핀(보통 레포) 대화의 답은 그대로 둔다 — 영어 코드·로그가 정상이다."""
    import subprocess
    plain = new(geng, grepo, "#meta 보통")
    raw = [e["data"] for e in geng.events(plain) if e["kind"] == "text"][-1]
    assert "Wait I used" in raw["text"] and "meta_cut" not in raw
    rp_repo = geng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/rp")), "name": "rp"})
    subprocess.run(["git", "-C", rp_repo["path"], "config", "ikran.nova", "rp"], check=True)
    sid = new(geng, rp_repo, "#meta 롤플레이")
    t = [e["data"] for e in geng.events(sid) if e["kind"] == "text"][-1]
    assert "Wait" not in t["text"] and "Full text" not in t["text"] and "chars" not in t["text"]
    assert t["text"].endswith("마지막 판.") and t["text"].count("창가에") == 12 and t["meta_cut"] > 0
    assert "Wait" not in ends(geng, sid)[-1]["result"]


def rp_repo(geng, tmp_path):
    import subprocess
    r = geng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/rp")), "name": "rp"})
    subprocess.run(["git", "-C", r["path"], "config", "ikran.nova", "rp"], check=True)
    return r


def texts(geng, sid):
    return [e["data"] for e in geng.events(sid) if e["kind"] == "text"]


def test_roleplay_answer_refined_by_fast_model(geng, grepo, tmp_path):
    """LEADER-1234 · UP-373 가: 롤플레이 메뉴 grok 답은 빠른 모델(grok-4.7-build-fast · low, 도구 없음)로 문체를 다듬은 글만 남는다.
    대사는 그대로 · 턴 끝 result(알림 미리보기)도 다듬은 글 · 다듬기 비용·시간이 턴 몫에 더해진다. 그리핀 대화는 다듬지 않는다."""
    from moonlet_server.ccengine import rp_refine
    plain = new(geng, grepo, "#rp 보통")
    assert texts(geng, plain)[-1]["text"] == fg_answer() and "refine" not in texts(geng, plain)[-1]
    assert len(calls(tmp_path)) == 1

    sid = new(geng, rp_repo(geng, tmp_path), "#rp 롤플레이")
    [t] = texts(geng, sid)  # 원문 글 줄이 따로 남지 않는다 — 다듬은 글 하나
    assert "서하는 덧붙이면서 코끝이 조금 시큰했다" in t["text"] and "덧붙인 말이" not in t["text"]
    assert rp_refine.QUOTE.findall(t["text"]) == rp_refine.QUOTE.findall(fg_answer())
    assert t["refine"]["ok"] and t["refine"]["cost_usd"] == 0.04 and t["refine"]["model"] == "grok-4.7-build-fast"
    end = ends(geng, sid)[-1]
    assert end["status"] == "ok" and "코끝이" in end["result"] and abs(end["cost_usd"] - 0.065) < 1e-9
    a = calls(tmp_path)[-1]["argv"]
    assert a[a.index("--model") + 1] == "grok-4.7-build-fast" and a[a.index("--reasoning-effort") + 1] == "low"
    assert a[a.index("--tools") + 1] == "" and "--no-memory" in a and "--resume" not in a
    assert calls(tmp_path)[-1]["cwd"] != calls(tmp_path)[-2]["cwd"]  # 레포가 아닌 빈 임시 폴더에서


def fg_answer():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fake_grok", FAKE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.RP_ANSWER


@pytest.mark.parametrize("mode,why", [("fail", "코드 1"), ("quote", "대사가 바뀜"), ("chatty", "문단 수가 바뀜"), ("slow", "초 넘음")])
def test_roleplay_refine_falls_back_to_original(geng, tmp_path, monkeypatch, mode, why):
    """다듬기가 실패하거나·대사를 바꾸거나·설명을 덧붙이거나·너무 오래 걸리면 원문 답을 그대로 보낸다(답이 안 오는 일이 없게)."""
    from moonlet_server.ccengine import rp_refine
    monkeypatch.setenv("MOONLET_FAKE_REFINE", mode)
    monkeypatch.setattr(rp_refine, "TIMEOUT", 2.0)
    sid = new(geng, rp_repo(geng, tmp_path), "#rp 롤플레이")
    [t] = texts(geng, sid)
    assert t["text"] == fg_answer() and not t["refine"]["ok"] and why in t["refine"]["why"]
    assert ends(geng, sid)[-1]["status"] == "ok"


def test_roleplay_refine_only_last_answer(geng, tmp_path):
    """도구 앞 안내 글은 마지막 답이 아니라 그대로 바로 내보내고, 도구 뒤 마지막 답만 다듬는다."""
    sid = new(geng, rp_repo(geng, tmp_path), "#rp #rppre 롤플레이")
    pre, last = texts(geng, sid)
    assert pre["text"] == "장면 확인할게요." and "refine" not in pre
    assert last["refine"]["ok"] and "코끝이" in last["text"]
    assert len(calls(tmp_path)) == 2  # 답 한 번 + 다듬기 한 번


def test_refine_reject_rules():
    """다듬은 글을 쓰는 조건: 대사·*…* 표시·문단 수가 같고 길이가 0.7~1.4배."""
    from moonlet_server.ccengine.rp_refine import reject
    b = '*서하는 앉았다.*\n\n덧붙인 말이 조금 시큰했다. "밥은 먹었어?"'
    assert reject(b, '*서하는 앉았다.*\n\n서하는 덧붙이면서 코끝이 조금 시큰했다. "밥은 먹었어?"') == ""
    assert reject(b, '*서하는 앉았다.*\n\n서하는 덧붙이면서 코끝이 조금 시큰했다. "밥 먹었어?"') == "대사가 바뀜"
    assert reject(b, '서하는 앉았다.\n\n서하는 덧붙이면서 코끝이 조금 시큰했다. "밥은 먹었어?"') == "*…* 표시 수가 바뀜"
    assert reject(b, '*서하는 앉았다.* 서하는 덧붙이면서 코끝이 조금 시큰했다. "밥은 먹었어?"') == "문단 수가 바뀜"
    assert reject(b, "") == "빈 글"
    assert reject(b, b + "\n" + "가" * 60).startswith("길이가")


def test_repo_config_absent_or_bad_keeps_argv(geng, grepo, tmp_path):
    """설정이 없으면 지금 그대로 · `-`로 시작하거나 공백이 든 값은 옵션으로 새지 않게 뺀다 · 메모리는 false일 때만 끈다."""
    import subprocess
    sid = new(geng, grepo, "안녕")
    for k, v in (("ikran.grokEffort", "--always-approve"), ("ikran.grokModel", "a b"), ("ikran.grokMemory", "true")):
        subprocess.run(["git", "-C", grepo["path"], "config", k, v], check=True)
    send(geng, sid, "이어서")
    for c in calls(tmp_path):
        assert not {"--reasoning-effort", "--model", "--no-memory"} & set(c["argv"])
    assert gb.repo_argv({"effort": "low"}) == ["--reasoning-effort", "low"] and gb.repo_argv({}) == []


def test_folder_runs_in_place_without_worktree(geng, tmp_path):
    """git이 아닌 폴더(LEADER-559): worktree 없이 그 폴더에서 돌고, 새 대화 첫 턴에만 폴더 안내를 붙인다."""
    folder = tmp_path / "work/notes"
    folder.mkdir(parents=True)
    rid = geng.post("/v1/repos", {"path": str(folder)})["id"]
    sid = new(geng, {"id": rid}, "읽어 줘")
    s = geng.session(sid)["session"]
    assert s["workspace"] == "folder" and s["worktree_path"] is None and ends(geng, sid)[-1]["status"] == "ok"
    send(geng, sid, "이어서")
    first, second = calls(tmp_path)
    assert first["cwd"] == str(folder) and second["cwd"] == str(folder)
    assert first["prompt"].startswith("(Moonlet 안내) 이 세션의 작업 폴더는 git 레포의 맨 위 폴더가 아니다") and second["prompt"] == "이어서"
    assert not (tmp_path / "worktrees").exists() or not any((tmp_path / "worktrees").rglob("*"))


@pytest.mark.parametrize("tag,word",[("#secret", "비밀 폴더"), ("#tfshell", "tf(taskforce)"), ("#tfwrite", "tf 상태 폴더")])
def test_backstop_cuts_turn(geng, grepo, tag, word):
    """#9 뒤 그물: 도구 줄이 비밀 폴더·셸 tf·tf 상태 폴더 쓰기면 그 턴을 끊고(뒤 글이 남지 않음) 까닭을 담은 오류 턴 끝."""
    t0 = time.time()
    sid = new(geng, grepo, f"{tag} 해 줘")
    assert time.time() - t0 < 4  # 가짜 grok은 5초 뒤에 글을 낸다 — 그 전에 끊겼다
    ev = geng.events(sid)
    assert "새면 안 되는 글" not in json.dumps(ev, ensure_ascii=False)
    end = ends(geng, sid)[-1]
    assert end["status"] == "error" and word in end["error"]
    assert geng.session(sid)["session"]["status"] == "idle"


def test_resume_lost_retries_fresh_once_but_flaky_keeps_id(geng, grepo, tmp_path):
    """#4: 404 기록 없음 → id를 비우고 알림 뒤 한 번 새로(새 UUID) · 503 → 오류로 끝내고 id 유지 · #7 result 없이 끝나면 stderr/코드."""
    sid = new(geng, grepo, "처음")
    old = geng.engine.store.session(sid)["claude_session_id"]
    send(geng, sid, "#lost 이어서")
    texts = [e["data"]["text"] for e in geng.events(sid) if e["kind"] == "notice"]
    assert "이전 grok 대화를 찾지 못해 새로 시작해요" in texts
    new_id = geng.engine.store.session(sid)["claude_session_id"]
    assert new_id and new_id != old and ends(geng, sid)[-1]["status"] == "ok"
    assert [c["resume"] for c in calls(tmp_path)][-2:] == [old, None]
    send(geng, sid, "#flaky 이어서")
    end = ends(geng, sid)[-1]
    assert end["status"] == "error" and "503" in end["error"]
    assert geng.engine.store.session(sid)["claude_session_id"] == new_id
    send(geng, sid, "#crash")
    assert ends(geng, sid)[-1]["error"] == "grok이 코드 3로 끝났어요"  # claude 쪽 글과 같은 꼴


def test_lingering_process_after_result_is_answered_then_ended(geng, grepo, monkeypatch):
    """AR-35 4.7: result 뒤 프로세스가 안 끝나면 답 끝으로 두고, 답 뒤 bg_limit에 프로세스를 끝낸다. 턴은 ok, 답은 남는다."""
    monkeypatch.setattr(gb, "EXIT_GRACE", 0.3)
    geng.engine.cfg.bg_limit = 1.0
    sid = geng.post("/v1/sessions", {"repo_id": grepo["id"], "text": "#linger 찾아 줘", "backend": "grok"})["session"]["id"]
    s = geng.wait(lambda: (geng.session(sid)["live"] or {}).get("answered") and geng.session(sid), 15, "답 끝")
    assert s["live"]["status"] == "답 끝 · 백그라운드 작업 1개 실행 중"
    geng.wait_idle(sid, 20)
    assert [e["status"] for e in ends(geng, sid)] == ["ok"] and ends(geng, sid)[0]["result"].startswith("grok 답")
    evs = geng.events(sid)
    assert [e["kind"] for e in evs].count("answered") == 1
    assert any("grok 프로세스" in (e["data"].get("text") or "") and "프로세스를 끝냈어요" in e["data"]["text"]
               for e in evs if e["kind"] == "notice")
    send(geng, sid, "다음")  # 보통 턴(곧 끝남)은 답 끝을 내지 않는다
    assert [e["kind"] for e in geng.events(sid)].count("answered") == 1


def test_options_tf_and_stop(geng, grepo, tmp_path):
    """목록 밖 model·effort 거절(DV-5464) · tf 연결 대상(tf_root·훅 tf 창구 — DV-618로 열림) · 중지는 프로세스를 끝내고 turn_end를 남기지 않는다 · 글자 조각은 live로."""
    for extra, code in (({"model": "grok-4"}, "bad_model"), ({"effort": "none"}, "bad_effort"), ({"effort": "xhigh"}, "bad_effort"),
                        ({"model": "grok-4.6", "effort": "max"}, "bad_effort")):
        r = geng.http.post("/v1/sessions", json={"repo_id": grepo["id"], "text": "x", "backend": "grok", **extra})
        assert r.status_code == 400 and r.json()["error"] == code, extra
    r = geng.http.post("/v1/sessions", json={"repo_id": grepo["id"], "text": "x", "backend": "grok", "tf_root": "LEADER-1"})
    assert r.status_code == 200
    geng.wait_idle(r.json()["session"]["id"])
    sid = geng.post("/v1/sessions", {"repo_id": grepo["id"], "text": "#slow", "backend": "grok"})["session"]["id"]
    live = geng.wait(lambda: (geng.session(sid).get("live") or {}).get("text"), what="글자 조각")
    assert live.startswith("천")
    turn = geng.engine.turns[sid]
    out = geng.http.post("/v1/hook/tf", json={"session": sid, "turn": turn.id, "op": "inbox", "args": {}},
                         headers={"Authorization": f"Bearer {geng.engine.hook_token}"}).json()
    assert "에이전트 세션" not in str(out.get("error"))  # 창구 문을 지났다(이 시험엔 tf 노드가 없어 그 다음에 실패할 수 있다)
    assert geng.http.patch(f"/v1/sessions/{sid}", json={"effort": "ultra"}).status_code == 400
    geng.post(f"/v1/sessions/{sid}/stop")
    geng.wait_idle(sid, timeout=10)
    assert ends(geng, sid) == [] and geng.session(sid)["session"]["status"] == "idle"
    b = next(x for x in geng.get("/v1/backends") if x["name"] == "grok")
    assert b["pick"] == "repo" and b["agent"] is True and b["options"] == ["model", "effort"] and "note" not in b
    assert [m["id"] for m in b["models"]] == ["grok-4.7", "grok-4.7-build-fast", "grok-4.6", "grok-4.5"]
    assert all(m["efforts"] == ["low", "medium", "high"] for m in b["models"])
    assert "models" not in next(x for x in geng.get("/v1/backends") if x["name"] == "opencode")  # grok 목록을 물려받지 않는다


@pytest.mark.parametrize("chip,repo,want", [
    ({}, {}, {}),  # 칩 기본 · 레포 설정 없음 → CLI 기본
    ({}, {"ikran.grokModel": "grok-4.7", "ikran.grokEffort": "low"}, {"--model": "grok-4.7", "--reasoning-effort": "low"}),  # 레포 값
    ({"model": "grok-4.6", "effort": "medium"}, {}, {"--model": "grok-4.6", "--reasoning-effort": "medium"}),  # 칩 값
    ({"model": "grok-4.6", "effort": "medium"}, {"ikran.grokModel": "grok-4.7", "ikran.grokEffort": "low"},
     {"--model": "grok-4.6", "--reasoning-effort": "medium"}),  # 칩이 앞선다 — 같은 플래그를 두 번 넘기지 않는다
    ({"effort": "high"}, {"ikran.grokModel": "grok-4.7", "ikran.grokEffort": "low"},
     {"--model": "grok-4.7", "--reasoning-effort": "high"}),  # 칩에 있는 칸만 레포를 덮는다
])
def test_chip_beats_repo_config(geng, grepo, tmp_path, chip, repo, want):
    """모델·노력 칩(DV-5464): 세션 값을 --model·--reasoning-effort로 · 칩에 있는 칸은 레포 git config 칸을 뺀다 ·
    이벤트 repo 칸은 실제로 레포 값을 쓴 칸에만(기본 학습이 틀리지 않게)."""
    import subprocess
    for k, v in repo.items():
        subprocess.run(["git", "-C", grepo["path"], "config", k, v], check=True)
    sid = geng.post("/v1/sessions", {"repo_id": grepo["id"], "text": "안녕", "backend": "grok", **chip})["session"]["id"]
    geng.wait_idle(sid)
    a = calls(tmp_path)[0]["argv"]
    got = {f: a[a.index(f) + 1] for f in ("--model", "--reasoning-effort") if f in a}
    assert got == want and all(a.count(f) <= 1 for f in ("--model", "--reasoning-effort"))
    ev = geng.events(sid)
    start = next(e["data"] for e in ev if e["kind"] == "turn_start")
    assert start.get("repo") == ("grok-4.7" if "ikran.grokModel" in repo and "model" not in chip else None)
    eff = next((e["data"] for e in ev if e["kind"] == "effort"), {})
    rep = {k: repo[f"ikran.grok{k.title()}"] for k in ("model", "effort") if f"ikran.grok{k.title()}" in repo and k not in chip}
    assert eff.get("repo") == (rep or None)


def test_waiting_stop_still_drops_and_resumes(geng, grepo, tmp_path):
    """일반 [중지]는 그대로(#595 — 멈추고 보내기와 따로): 기다리던 글을 알림 줄로 옮겨 버리고 idle, 다음 턴은 같은 대화(--resume)로."""
    sid = new(geng, grepo, "처음")
    uuid = geng.engine.store.session(sid)["claude_session_id"]
    geng.post(f"/v1/sessions/{sid}/messages", {"text": "#slow"})
    geng.wait(lambda: (geng.session(sid).get("live") or {}).get("text"), what="글자 조각")
    geng.post(f"/v1/sessions/{sid}/messages", {"text": "끼어들기"})
    geng.post(f"/v1/sessions/{sid}/stop")
    geng.wait_idle(sid, timeout=10)
    assert geng.session(sid)["waiting"] == {"items": [], "now": False, "now_note": ""}
    notices = [e["data"]["text"] for e in geng.events(sid) if e["kind"] == "notice"]
    assert "중지했어요" in notices and any("끼어들기" in n for n in notices)  # 대기 글은 알림 줄로 옮겨 둔다
    send(geng, sid, "다음")
    assert calls(tmp_path)[-1]["resume"] == uuid and ends(geng, sid)[-1]["status"] == "ok"


def test_send_now_stops_answer_then_sends_waiting_once(geng, grepo, tmp_path):
    """#595·UX-190: 헤드리스 CLI(grok — Codex·OpenCode·Kimi Code도 이 틀)도 [지금 보내기]가 된다 — 버튼 옆 "현재 응답을 멈추고 보내요".
    누르면 지금 답을 멈추고(중지와 같은 "중지했어요"), 기다리던 메시지는 버리지 않고 순서대로 다음 한 턴으로 같은 대화(--resume)에 간다."""
    sid = new(geng, grepo, "처음")
    uuid = geng.engine.store.session(sid)["claude_session_id"]
    geng.post(f"/v1/sessions/{sid}/messages", {"text": "#slow"})
    geng.wait(lambda: (geng.session(sid).get("live") or {}).get("text"), what="글자 조각")
    geng.post(f"/v1/sessions/{sid}/messages", {"text": "끼어들기"})
    geng.post(f"/v1/sessions/{sid}/messages", {"text": "둘째"})
    w = geng.session(sid)["waiting"]
    assert [i["text"] for i in w["items"]] == ["끼어들기", "둘째"]
    assert w["now"] is True and w["now_note"] == "현재 응답을 멈추고 보내요" and "no_now" not in w
    before = len(calls(tmp_path))
    assert geng.http.post(f"/v1/sessions/{sid}/waiting/now").json() == {"ok": True}
    assert geng.http.post(f"/v1/sessions/{sid}/waiting/now").status_code == 200  # 두 번 눌러도 오류 없이 한 번만
    geng.wait(lambda: len(ends(geng, sid)) == 2, what="이어 보낸 턴 끝")
    geng.wait_idle(sid)
    assert geng.session(sid)["waiting"] == {"items": [], "now": False, "now_note": ""}
    evs = geng.events(sid)
    assert [e["data"]["text"] for e in evs if e["kind"] == "user"] == ["처음", "#slow", "끼어들기", "둘째"]
    notices = [e["data"]["text"] for e in evs if e["kind"] == "notice"]
    assert "중지했어요" in notices and not any("취소했어요" in n for n in notices)  # 메시지를 버리지 않는다
    new_calls = calls(tmp_path)[before:]
    assert len(new_calls) == 1 and new_calls[0]["resume"] == uuid  # 다음 턴은 한 번, 같은 대화
    p = new_calls[0]["prompt"]
    assert "#slow" not in p and p.index("끼어들기") < p.index("둘째")
    assert ends(geng, sid)[-1]["status"] == "ok"


def test_send_now_after_answer_ended_joins_auto_send(geng, grepo):
    """누를 때 이미 답이 끝났으면(기다리던 글은 저절로 갔다) 오류 없이 끝난다 — 토스트가 뜨지 않게."""
    sid = new(geng, grepo, "처음")
    assert geng.http.post(f"/v1/sessions/{sid}/waiting/now").status_code == 200


def _fake_waiting(engine, sid, text="끼어들기"):
    from moonlet_server.ccengine.runner import Turn
    engine.waiting[sid] = [{"id": 99, "data": {"text": text, "queued": True}, "prompt": text, "paths": []}]
    turn = Turn(0, sid)
    engine.turns[sid] = turn
    return turn


def test_waiting_now_note_states(geng, grepo):
    """now·now_note 갈래(UX-190 표): 답하는 중 → 버튼 + "멈추고 보내요" · 멈추는 중 → 버튼 없이 "멈추는 중" · `!` 명령·턴 없음 → 둘 다 없음."""
    sid = new(geng, grepo, "처음")
    eng = geng.engine
    turn = _fake_waiting(eng, sid)
    state = lambda: {k: v for k, v in eng.waiting_of(sid).items() if k != "items"}  # noqa: E731
    try:
        assert state() == {"now": True, "now_note": "현재 응답을 멈추고 보내요"}
        turn.abandoned = True
        assert state() == {"now": False, "now_note": "응답을 멈추는 중이에요. 끝나면 바로 보내요"}
        turn.abandoned, turn.shell = False, True
        assert state() == {"now": False, "now_note": ""}
        eng.turns.pop(sid)
        assert state() == {"now": False, "now_note": ""}  # 턴 없음(자리 기다림)
    finally:
        eng.turns.pop(sid, None)
        eng.waiting.pop(sid, None)


def test_send_now_stop_failure_keeps_waiting(geng, grepo, monkeypatch):
    """멈추지 못하면 성공으로 보이지 않는다: 500 stop_failed + 문구, 대기 글과 [지금 보내기]가 그대로 돌아온다."""
    from moonlet_server.ccengine.backends import BACKENDS
    sid = new(geng, grepo, "처음")
    eng = geng.engine
    turn = _fake_waiting(eng, sid)

    async def broken(engine, t):
        raise OSError("kill 실패")
    monkeypatch.setattr(BACKENDS["grok"], "interrupt", broken)
    try:
        r = geng.http.post(f"/v1/sessions/{sid}/waiting/now")
        assert r.status_code == 500 and r.json()["detail"] == "응답을 멈추지 못했어요. 메시지는 그대로 기다려요"
        assert turn.abandoned is False and [w["id"] for w in eng.waiting[sid]] == [99]
        assert eng.waiting_of(sid)["now"] is True
    finally:
        eng.turns.pop(sid, None)
        eng.waiting.pop(sid, None)


def test_only_claude_and_bash_put_input_live():
    """바로 넣기(live_input)는 claude·bash뿐(LEADER-739) — 나머지는 멈추고 보내기(#595)라 모두 interrupt가 있다."""
    from moonlet_server.ccengine.backends import BACKENDS
    assert sorted(n for n, b in BACKENDS.items() if hasattr(b, "live_input")) == ["bash", "claude"]
    assert all(callable(getattr(b, "interrupt", None)) for b in BACKENDS.values())


def test_default_model_effort_from_init_and_summary(geng, grepo, tmp_path):
    """'기본'이 풀린 실제 값(LEADER-708): 모델은 init 줄, 노력은 grok 대화 기록 summary.json의 reasoning_effort. 턴 전에는 모른다."""
    row = lambda: next(x for x in geng.get("/v1/backends") if x["name"] == "grok")  # noqa: E731
    assert (row()["default_model"], row()["default_effort"]) == (None, None)
    sid = new(geng, grepo, "처음")
    s = geng.session(sid)["session"]
    assert (s["model_used"], s["effort_used"]) == ("grok-code", "high")
    assert (row()["default_model"], row()["default_effort"]) == ("grok-code", "high")
    from moonlet_server.ccengine.backends.grok import GrokBackend
    assert GrokBackend().resolved(geng.engine, "../x", {}) == {} and GrokBackend().resolved(geng.engine, "없는-id", {}) == {}


# ── 진짜 grok(이 맥) ──

@pytest.mark.live
def test_live_grok_wire(cfg, tmp_path):  # noqa: F811
    """진짜 grok으로 두 턴(도구 한 번 + 이어 하기). 글자 조각(stream_event)을 내는지와 도구 이름을 찍는다."""
    real = EngineConfig().grok_bin
    if not Path(real).exists():
        pytest.skip("grok 없음")
    cfg.grok_bin = real
    eng = EngineRunner(cfg)
    try:
        rid = eng.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})["id"]
        sid = eng.post("/v1/sessions", {"repo_id": rid, "backend": "grok",
                                        "text": "README.md를 읽고 첫 줄만 그대로 답해. 다른 말은 하지 마."})["session"]["id"]
        saw_live = eng.wait(lambda: (eng.session(sid).get("live") or {}).get("text") or eng.session(sid)["session"]["status"] == "idle",
                            timeout=180, what="첫 턴")
        eng.wait_idle(sid, timeout=180)
        eng.post(f"/v1/sessions/{sid}/messages", {"text": "방금 답을 한 번 더 똑같이 말해."})
        eng.wait_idle(sid, timeout=180)
        ev = eng.events(sid)
        print("live 조각:", saw_live is not True and bool(saw_live))
        print("이벤트:", kinds(ev))
        print("도구:", [e["data"] for e in ev if e["kind"] == "tool"])
        print("글:", [e["data"]["text"] for e in ev if e["kind"] == "text"])
        print("턴 끝:", [e["data"] for e in ev if e["kind"] == "turn_end"])
        assert [e["data"]["status"] for e in ev if e["kind"] == "turn_end"] == ["ok", "ok"]
        assert eng.engine.store.session(sid)["claude_session_id"]
    finally:
        eng.stop()
