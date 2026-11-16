"""그리핀 bash backend(AR-34 PR-3): 이크란 `bash_runner`·`shell_tmux`와 같아야 하는 동작(AR-34 7절 bash 표)과 Moonlet에서 새로 생긴 동작.

진짜 tmux로 돈다. 시험 엔진은 data_dir마다 다른 tmux 서버(`moonlet-cc-<해시>`)를 써서 운영 셸(`moonlet-cc`)에 닿지 않는다.
"""

import shutil
import subprocess
import time
from pathlib import Path

import pytest

from moonlet_server.ccengine.backends import bash as bb
from moonlet_server.ccengine.config import EngineConfig

from test_ccengine import EngineRunner, cfg, git_repo, kinds  # noqa: F401 — cfg 픽스처를 이 파일에서도 쓴다

TMUX = EngineConfig().tmux_bin if Path(EngineConfig().tmux_bin).exists() else shutil.which("tmux")
pytestmark = pytest.mark.skipif(not TMUX, reason="tmux 없음")


@pytest.fixture
def beng(cfg):  # noqa: F811
    cfg.tmux_bin = TMUX
    r = EngineRunner(cfg)
    yield r
    r.stop()
    subprocess.run([TMUX, "-L", cfg.tmux_socket, "kill-server"], capture_output=True)


@pytest.fixture
def brepo(tmp_path, beng):
    path = git_repo(tmp_path / "work/demo")
    (path / "sub").mkdir()
    return beng.post("/v1/repos", {"path": str(path), "name": "demo"})


def has(cfg, sid) -> bool:
    return subprocess.run([TMUX, "-L", cfg.tmux_socket, "has-session", "-t", f"cc-{sid}"], capture_output=True).returncode == 0


def run(beng, brepo, text):
    sid = beng.post("/v1/sessions", {"repo_id": brepo["id"], "text": text, "backend": "bash"})["session"]["id"]
    beng.wait_idle(sid)
    return sid


def send(beng, sid, text):
    beng.post(f"/v1/sessions/{sid}/messages", {"text": text})
    beng.wait_idle(sid)


def texts(beng, sid):
    return [e["data"]["text"] for e in beng.events(sid) if e["kind"] == "text"]


def ends(beng, sid):
    return [e["data"] for e in beng.events(sid) if e["kind"] == "turn_end"]


# ── 순수 함수 ──

def test_region_markers_and_block():
    """#1·#2: 출력은 시작·끝 표지 사이 · 시작 표지가 밀려나면 화면 맨 위부터 · 울타리는 출력의 ```보다 길게 · ANSI 지움."""
    assert bb.region("앞\n@@S_ab@@\nhi\nthere\n@@E_ab@@0@@\n", "ab") == ("hi\nthere", True)
    assert bb.region("밀려난 뒤 줄\n끝 줄\n@@E_ab@@0@@\n", "ab") == ("밀려난 뒤 줄\n끝 줄", False)
    assert bb.block("x") == "```\nx\n```"
    assert bb.block("a ``` b") == "````\na ``` b\n````"
    assert bb.plain("\x1b[31m빨강\x1b[0m \x1b[?25l") == "빨강 "
    long = "y" * (bb.OUTPUT_MAX + 10)
    assert bb.clip(long) == bb.CUT + "y" * bb.OUTPUT_MAX and bb.clip("짧음") == "짧음"


# ── 진짜 tmux ──

def test_bash_backend_listed_and_options(beng, brepo):
    """표에 bash(레포 고름 · 동시 자리 안 씀 · 바꿀 칸 없음). model·effort·파일은 받지 않는다."""
    b = next(x for x in beng.get("/v1/backends") if x["name"] == "bash")
    assert b["pick"] == "repo" and b["agent"] is False and b["options"] == []
    for extra in ({"model": "opus"}, {"effort": "high"}):
        r = beng.http.post("/v1/sessions", json={"repo_id": brepo["id"], "text": "pwd", "backend": "bash", **extra})
        assert r.status_code == 400 and r.json()["error"] == "bad_option", r.text
    sid = run(beng, brepo, "true")
    up = beng.post(f"/v1/sessions/{sid}/files", {"name": "a.txt", "data": "aGk="})
    r = beng.http.post(f"/v1/sessions/{sid}/messages", json={"text": "cat", "files": [up["file_id"]]})
    assert r.status_code == 400 and r.json()["error"] == "bad_file"
    assert beng.http.patch(f"/v1/sessions/{sid}", json={"effort": "high"}).status_code == 400


def test_command_output_cwd_and_persistent_shell(beng, brepo, cfg):  # noqa: F811
    """한 턴 = 명령 하나 · 레포 폴더에서 시작 · 셸이 턴을 넘어 산다(cd가 남음) · 짧은 명령은 notify false · 환경에서 CLAUDE*·ANTHROPIC* 뺌(#6)."""
    sid = run(beng, brepo, "echo hi; pwd")
    real = str(Path(brepo["path"]).resolve())
    assert texts(beng, sid) == [f"```\nhi\n{real}\n```"]
    end = ends(beng, sid)[-1]
    assert end["status"] == "ok" and end["exit_code"] == 0 and end["notify"] is False and end["result"] == f"hi\n{real}"
    send(beng, sid, "cd sub")
    assert texts(beng, sid)[-1] == "(exit 0)"  # 출력이 없으면 종료 코드 한 줄(#2)
    send(beng, sid, "pwd")
    assert texts(beng, sid)[-1] == f"```\n{real}/sub\n```"
    send(beng, sid, "env | grep -cE '^(CLAUDE|ANTHROPIC)' || true")
    assert texts(beng, sid)[-1] == "```\n0\n```"
    assert has(cfg, sid)
    assert beng.session(sid)["session"]["backend"] == "bash"


def test_nonzero_exit_is_error(beng, brepo):
    """#3: 종료 코드가 0이 아니면 오류 · 출력이 없으면 `(exit N)`."""
    sid = run(beng, brepo, "false")
    assert texts(beng, sid) == ["(exit 1)"]
    end = ends(beng, sid)[-1]
    assert end["status"] == "error" and end["exit_code"] == 1 and "코드 1" in end["error"]


def test_coalesce_with_newline_and_live_frame(beng, brepo):
    """도는 중 온 메시지는 줄바꿈으로 이어 다음 명령 하나로(#7) · 도는 동안 지금 턴 카드에 화면이 보인다."""
    sid = beng.post("/v1/sessions", {"repo_id": brepo["id"], "text": "echo 시작; sleep 1.5", "backend": "bash"})["session"]["id"]
    live = beng.wait(lambda: (beng.session(sid).get("live") or {}).get("text"), what="live 화면")
    assert live == "```\n시작\n```"
    assert beng.post(f"/v1/sessions/{sid}/messages", {"text": "echo a"}) == {"queued": True}
    assert beng.post(f"/v1/sessions/{sid}/messages", {"text": "echo b"}) == {"queued": True}
    beng.wait_idle(sid)
    assert texts(beng, sid) == ["```\n시작\n```", "```\na\nb\n```"]
    assert len(ends(beng, sid)) == 2


def test_stop_sends_ctrl_c_and_keeps_shell(beng, brepo, cfg):  # noqa: F811
    """#5: 중지는 Ctrl-C만 — 셸은 산다(변수가 남음) · 버린 턴은 turn_end를 남기지 않는다 · 끝내기는 kill-session."""
    sid = run(beng, brepo, "X=남음")
    beng.post(f"/v1/sessions/{sid}/messages", {"text": "sleep 30"})
    beng.wait(lambda: beng.session(sid)["session"]["status"] == "running", what="running")
    time.sleep(0.5)
    t0 = time.time()
    beng.post(f"/v1/sessions/{sid}/stop")
    beng.wait_idle(sid, timeout=10)
    assert time.time() - t0 < 4
    assert len(ends(beng, sid)) == 1 and has(cfg, sid)
    send(beng, sid, "echo $X")
    assert texts(beng, sid)[-1] == "```\n남음\n```"
    beng.post(f"/v1/sessions/{sid}/close")
    assert not has(cfg, sid)


def test_send_now_feeds_running_command(beng, brepo):
    """LEADER-739: 대기 말풍선 [지금 보내기]는 도는 명령의 입력에 한 줄을 넣는다 — 같은 턴이 그 답을 잇고, 글은 대화 속 내 말풍선으로."""
    sid = run(beng, brepo, "true")
    beng.post(f"/v1/sessions/{sid}/messages", {"text": "read x; echo got $x"})
    beng.wait(lambda: beng.engine.turns.get(sid) and beng.engine.turns[sid].shell_tok, what="명령 들어감")
    assert beng.post(f"/v1/sessions/{sid}/messages", {"text": "hi"}) == {"queued": True}
    w = beng.session(sid)["waiting"]
    assert [i["text"] for i in w["items"]] == ["hi"] and w["now"] is True and w["now_note"] == ""  # 바로 넣기: 옆 글 없음(#595)
    assert beng.post(f"/v1/sessions/{sid}/waiting/now") == {"ok": True}
    beng.wait_idle(sid)
    assert texts(beng, sid)[-1] == "```\ngot hi\n```"
    assert [e["data"]["text"] for e in beng.events(sid) if e["kind"] == "user"] == ["true", "read x; echo got $x", "hi"]
    assert len(ends(beng, sid)) == 2 and beng.session(sid)["waiting"] == {"items": [], "now": False, "now_note": ""}


def test_stop_when_ctrl_c_is_ignored_closes_shell(beng, brepo, cfg, monkeypatch):  # noqa: F811
    """LEADER-739: Ctrl-C에도 프롬프트로 안 돌아오면(신호를 무시하는 명령) 셸을 닫고 알림 줄 — 다음 명령은 새 셸에서 바로 돈다."""
    monkeypatch.setattr(bb, "STOP_GRACE", 1.0)
    sid = run(beng, brepo, "true")
    beng.post(f"/v1/sessions/{sid}/messages", {"text": "trap '' INT; sleep 60"})
    beng.wait(lambda: beng.session(sid)["session"]["status"] == "running", what="running")
    time.sleep(0.5)
    beng.post(f"/v1/sessions/{sid}/stop")
    beng.wait_idle(sid, timeout=10)
    assert bb.STUCK in [e["data"]["text"] for e in beng.events(sid) if e["kind"] == "notice"]
    assert not has(cfg, sid)
    send(beng, sid, "echo 다시")
    assert texts(beng, sid)[-1] == "```\n다시\n```" and ends(beng, sid)[-1]["status"] == "ok"


def test_shell_exit_errors_then_new_shell(beng, brepo, cfg):  # noqa: F811
    """#4: 셸이 죽으면 2초 안팎에 오류로 끝나고, 다음 명령 때 새 셸을 띄운다."""
    sid = run(beng, brepo, "exit")
    end = ends(beng, sid)[-1]
    assert end["status"] == "error" and end["error"] == bb.DEAD and end["exit_code"] is None
    assert not has(cfg, sid)
    send(beng, sid, "echo 다시")
    assert texts(beng, sid)[-1] == "```\n다시\n```" and ends(beng, sid)[-1]["status"] == "ok"


def test_end_marker_found_when_start_scrolled_out(beng, brepo):
    """#1·#7: 출력이 스크롤백을 넘어 시작 표지가 밀려나도 끝남을 놓치지 않는다 · 16,000자를 넘으면 앞을 줄인다."""
    sid = run(beng, brepo, "seq 100000 101000")  # 스크롤백 안: 앞을 줄이지 않는다
    assert texts(beng, sid)[-1].startswith("```\n100000\n")
    send(beng, sid, "seq 100000 106000")  # 스크롤백(3000줄)을 넘음 → 시작 표지가 밀려남
    out = texts(beng, sid)[-1]
    assert out.startswith("```\n" + bb.CUT) and out.endswith("106000\n```")
    send(beng, sid, "seq 100000 104000 | sed 's/$/ 0123456789abcdef/'")  # 16,000자를 넘음
    out = texts(beng, sid)[-1]
    assert out.startswith("```\n" + bb.CUT) and out.endswith("104000 0123456789abcdef\n```")
    assert len(out) <= bb.OUTPUT_MAX + len(bb.CUT) + 8
    assert ends(beng, sid)[-1]["status"] == "ok"


def test_long_command_notifies(beng, brepo, monkeypatch):
    """30초(여기서는 0.3초)보다 오래 걸린 명령은 notify true — 서버가 끝났다고 푸시한다."""
    monkeypatch.setattr(bb, "QUIET", 0.3)
    sid = run(beng, brepo, "sleep 0.6")
    assert ends(beng, sid)[-1]["notify"] is True


def test_boot_reaps_closed_session_shells(cfg, tmp_path):  # noqa: F811
    """엔진이 켤 때 끝난(closed)·없는 세션의 셸은 치우고, 열린 세션의 셸은 그대로 둔다(엔진 재시작을 넘어 산다)."""
    cfg.tmux_bin = TMUX
    first = EngineRunner(cfg)
    try:
        rid = first.post("/v1/repos", {"path": str(git_repo(tmp_path / "work/demo")), "name": "demo"})["id"]
        open_sid = first.post("/v1/sessions", {"repo_id": rid, "text": "true", "backend": "bash"})["session"]["id"]
        first.wait_idle(open_sid)
        closed_sid = first.post("/v1/sessions", {"repo_id": rid, "text": "true", "backend": "bash"})["session"]["id"]
        first.wait_idle(closed_sid)
        first.engine.store.update_session(closed_sid, status="closed")  # 셸을 남긴 채 끝난 세션(예: 끝내기 중 엔진이 죽음)
    finally:
        first.stop()
    subprocess.run([TMUX, "-L", cfg.tmux_socket, "new-session", "-d", "-s", "cc-999", "bash"], check=True)  # 없는 세션
    assert has(cfg, open_sid) and has(cfg, closed_sid) and has(cfg, 999)
    second = EngineRunner(cfg)
    try:
        second.wait(lambda: not has(cfg, closed_sid) and not has(cfg, 999), timeout=5, what="셸 정리")
        assert has(cfg, open_sid)
        second.post(f"/v1/sessions/{open_sid}/messages", {"text": "echo 이어서"})
        second.wait_idle(open_sid)
        assert [e["data"]["text"] for e in second.events(open_sid) if e["kind"] == "text"][-1] == "```\n이어서\n```"
    finally:
        second.stop()
        subprocess.run([TMUX, "-L", cfg.tmux_socket, "kill-server"], capture_output=True)


def test_test_engine_never_uses_production_tmux_server(tmp_path):
    """시험 엔진이 켤 때 셸 정리가 운영 셸을 죽이지 않게: 운영 data_dir만 `moonlet-cc`."""
    assert EngineConfig().tmux_socket == "moonlet-cc"
    assert EngineConfig(data_dir=tmp_path).tmux_socket.startswith("moonlet-cc-")
    assert EngineConfig(data_dir=tmp_path).tmux_socket != EngineConfig(data_dir=tmp_path / "x").tmux_socket
