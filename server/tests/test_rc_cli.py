"""CLI scripts/moonlet-rc를 가짜 로컬 창구(HTTP)에 대고 돌린다."""

import base64
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parents[2] / "scripts" / "moonlet-rc"
TOKEN = "cli-test-token-0123456789"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


class FakeLocal(BaseHTTPRequestHandler):
    calls: list[dict] = []
    reply: tuple[int, object] = (200, {"ok": True, "data": {}})

    def _send(self, status: int, body: object) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._send(401, {"error": "unauthorized"})
        if self.path == "/rc/devices":
            return self._send(200, [{"id": "desktop-0001", "host": "STELLA-PC", "online": True, "controllable": True,
                                     "reason": None, "until": None, "screen": {"w": 1568, "h": 882}}])
        return self._send(200, [{"at": "2026-10-29T13:00:00+00:00", "host": "STELLA-PC", "actor": "claude", "op": "type",
                                 "args": {"text": "(비밀 6자)"}, "ok": True, "ms": 40}])

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLocal.calls.append({"path": self.path, **body})
        self._send(*FakeLocal.reply)

    def log_message(self, *args):
        pass


@pytest.fixture
def local(tmp_path):
    FakeLocal.calls = []
    FakeLocal.reply = (200, {"ok": True, "data": {}})
    server = HTTPServer(("127.0.0.1", 0), FakeLocal)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token_file = tmp_path / "rc.token"
    token_file.write_text(TOKEN + "\n")
    env = {"MOONLET_RC_URL": f"http://127.0.0.1:{server.server_port}", "MOONLET_RC_TOKEN_FILE": str(token_file), "PATH": "/usr/bin:/bin"}
    yield env
    server.shutdown()


def run(env, *args, stdin=None):
    return subprocess.run([sys.executable, str(CLI), *args], env=env, input=stdin, capture_output=True, text=True, timeout=20)


def test_help():
    r = run({}, "--help")
    assert r.returncode == 0 and "shot" in r.stdout and "click" in r.stdout


def test_devices_and_log(local):
    r = run(local, "devices")
    assert r.returncode == 0 and "STELLA-PC" in r.stdout and "조종 가능" in r.stdout and "1568x882" in r.stdout
    assert "(비밀 6자)" in run(local, "log").stdout


def test_click_key_scroll_send_ops(local):
    assert run(local, "-d", "STELLA-PC", "click", "10", "20", "--right", "--double").returncode == 0
    assert run(local, "key", "ctrl+l").returncode == 0
    assert run(local, "scroll", "5", "6", "-3").returncode == 0
    click, key, scroll = FakeLocal.calls
    origin = click.pop("origin")
    assert click == {"path": "/rc/devices/STELLA-PC/do", "op": "click", "args": {"x": 10, "y": 20, "button": "right", "count": 2},
                     "secret": False, "actor": "claude"}
    assert origin["pid"] > 0 and "cc_session" not in origin  # 그리핀 턴 밖이면 세션 칸은 없다
    assert key["path"] == "/rc/devices/-/do" and key["args"] == {"combo": "ctrl+l"}
    assert scroll["args"] == {"x": 5, "y": 6, "dy": -3}


def test_origin_comes_from_env_not_actor(local):
    """#834: 기록의 출처는 --actor(고른 이름)와 따로, 부른 프로세스 env(그리핀 세션·턴)에서 온다."""
    r = run({**local, "MOONLET_CC_SESSION": "42", "MOONLET_CC_TURN": "7"}, "--actor", "누구든", "key", "enter")
    assert r.returncode == 0, r.stderr
    call = FakeLocal.calls[-1]
    assert call["actor"] == "누구든"
    assert (call["origin"]["cc_session"], call["origin"]["cc_turn"]) == ("42", "7") and call["origin"]["pid"] > 0


def test_new_input_options(local):
    assert run(local, "click", "1", "2", "--triple", "--mods", "ctrl,Shift").returncode == 0
    assert run(local, "drag", "1", "2", "300", "400").returncode == 0
    assert run(local, "scroll", "5", "6", "0", "--dx", "4").returncode == 0
    assert run(local, "key", "shift", "--hold", "800").returncode == 0
    assert run(local, "focus", "4000000000").returncode == 0
    click, drag, scroll, key, focus = (c["args"] for c in FakeLocal.calls)
    assert click == {"x": 1, "y": 2, "button": "left", "count": 3, "mods": ["ctrl", "shift"]}
    assert drag == {"x": 1, "y": 2, "x2": 300, "y2": 400, "button": "left"}
    assert scroll == {"x": 5, "y": 6, "dy": 0, "dx": 4}
    assert key == {"combo": "shift", "hold_ms": 800}
    assert focus == {"id": 4000000000}


def test_batch_parses_steps_and_reports_stop(local):
    FakeLocal.reply = (200, {"ok": True, "data": {"steps": [{"op": "key", "ok": True}, {"op": "wait", "ok": True},
                                                            {"op": "type", "ok": True}], "done": 3, "total": 3}})
    r = run(local, "batch", "key win+r", "wait 400", "type '메모장 notepad'")
    assert r.returncode == 0, r.stderr
    assert FakeLocal.calls[0]["op"] == "batch"
    assert FakeLocal.calls[0]["args"]["steps"] == [{"op": "key", "args": {"combo": "win+r"}}, {"op": "wait", "args": {"ms": 400}},
                                                    {"op": "type", "args": {"text": "메모장 notepad"}}]
    FakeLocal.reply = (200, {"ok": True, "data": {"steps": [{"op": "key", "ok": False, "error": "timeout", "detail": "모름"}],
                                                  "done": 0, "total": 2}})
    r = run(local, "batch", "key win+r", "key enter")
    assert r.returncode == 1 and "0/2단계에서 멈춤" in r.stderr and "shot으로 화면을 다시 확인" in r.stdout
    calls = len(FakeLocal.calls)
    for bad in (["shot"], ["wait x"], ["powershell dir"], ["focus 1"]):
        assert run(local, "batch", *bad).returncode == 1
    assert len(FakeLocal.calls) == calls  # 틀린 단계는 보내지 않는다


def test_focus_by_title_and_info_judgement(local):
    windows = [{"id": 11, "title": "제목 없음 - 메모장", "exe": "Notepad.exe", "minimized": False, "foreground": False,
                "rect": {"x": 1, "y": 2, "w": 3, "h": 4}},
               {"id": 22, "title": "Discord", "exe": "Discord.exe", "minimized": True, "foreground": True}]
    FakeLocal.reply = (200, {"ok": True, "data": {"windows": windows, "foreground": True}})
    assert run(local, "focus", "메모장").returncode == 0
    assert [c["op"] for c in FakeLocal.calls] == ["windows", "focus"] and FakeLocal.calls[1]["args"] == {"id": 11}
    r = run(local, "windows")
    assert "* 22\tDiscord.exe\t최소화" in r.stdout and "11\tNotepad.exe\t1,2 3x4" in r.stdout
    FakeLocal.reply = (200, {"ok": True, "data": {"idle_ms": 3000, "since_rc_input_ms": 60000, "cursor": {"x": 1, "y": 2}}})
    assert "사람이 3초 전에 입력함" in run(local, "info").stdout
    FakeLocal.reply = (200, {"ok": True, "data": {"idle_ms": 60500, "since_rc_input_ms": 60000, "secure_desktop": True}})
    out = run(local, "info").stdout
    assert "사람 입력 없음" in out and "보안 화면" in out


def test_ps_prints_output_and_exits_with_result(local):
    FakeLocal.reply = (200, {"ok": True, "data": {"exit_code": 0, "stdout": "5.1.19041\n", "stderr": "", "timed_out": False}})
    r = run(local, "ps", "$PSVersionTable.PSVersion")
    assert (r.returncode, r.stdout) == (0, "5.1.19041\n")
    assert FakeLocal.calls[0]["op"] == "powershell"
    assert FakeLocal.calls[0]["args"] == {"command": "$PSVersionTable.PSVersion", "timeout_s": 60}

    FakeLocal.reply = (200, {"ok": True, "data": {"exit_code": 1, "stdout": "", "stderr": "Get-Item : 경로 없음\n", "timed_out": False}})
    r = run(local, "ps", "--stdin", "--timeout", "5", stdin="Get-Item nope\nGet-Date\n")
    assert r.returncode == 1 and "경로 없음" in r.stderr and "종료 코드 1" in r.stderr
    assert FakeLocal.calls[1]["args"] == {"command": "Get-Item nope\nGet-Date\n", "timeout_s": 5}

    FakeLocal.reply = (200, {"ok": True, "data": {"exit_code": None, "stdout": "반쯤", "stderr": "", "timed_out": True}})
    r = run(local, "ps", "Start-Sleep 999", "--timeout", "1")
    assert r.returncode == 1 and r.stdout == "반쯤" and "1초 안에 끝나지 않아" in r.stderr

    FakeLocal.reply = (409, {"error": "needs_update", "detail": "모름"})
    r = run(local, "ps", "Get-Date")
    assert r.returncode == 1 and "업데이트해야 함" in r.stderr
    assert run(local, "ps").returncode == 1  # 명령도 --stdin도 없음


def test_shot_saves_png_and_region_hint(local, tmp_path):
    FakeLocal.reply = (200, {"ok": True, "data": {"format": "png", "image_b64": base64.b64encode(PNG).decode(), "w": 800, "h": 400,
                                                  "region": {"x": 100, "y": 50, "w": 400, "h": 200}}})
    out = tmp_path / "shot.png"
    r = run(local, "shot", "--region", "100,50,400,200", "-o", str(out))
    assert r.returncode == 0, r.stderr
    assert out.read_bytes() == PNG and str(out) in r.stdout
    assert "(100 + u*0.5, 50 + v*0.5)" in r.stdout
    assert FakeLocal.calls[0]["args"] == {"region": {"x": 100, "y": 50, "w": 400, "h": 200}}


def test_secret_type_reads_stdin_only(local):
    r = run(local, "type", "--stdin", "--secret", stdin="hunter2\n")
    assert r.returncode == 0
    assert FakeLocal.calls[-1]["args"] == {"text": "hunter2"} and FakeLocal.calls[-1]["secret"] is True
    assert run(local, "type", "--secret", "hunter2").returncode == 1  # 인자로는 비밀을 받지 않는다
    assert run(local, "type", "안녕하세요 ABC").returncode == 0
    assert FakeLocal.calls[-1]["args"] == {"text": "안녕하세요 ABC"} and FakeLocal.calls[-1]["secret"] is False


def test_errors_are_one_korean_line_and_nonzero(local, tmp_path):
    FakeLocal.reply = (504, {"error": "timeout", "detail": "결과를 모름"})
    r = run(local, "click", "1", "1")
    assert r.returncode == 1 and "shot으로 화면을 다시 확인" in r.stderr
    FakeLocal.reply = (409, {"error": "disabled", "detail": "꺼짐"})
    assert "허용이 꺼져 있음" in run(local, "shot").stderr
    assert "토큰 파일을 못 읽음" in run({**local, "MOONLET_RC_TOKEN_FILE": str(tmp_path / "none")}, "devices").stderr
    assert "연결 못 함" in run({**local, "MOONLET_RC_URL": "http://127.0.0.1:1"}, "devices").stderr
