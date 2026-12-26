"""원격 조종(rc.py · rc_local.py): 가짜 Windows 기기(웹소켓) ↔ 로컬 창구 ↔ 기록."""

import base64
import logging
import os
import socket
import stat
import threading
import time
import urllib.error
import urllib.request

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.rc_local import LocalRcServer, create_rc_local_app

from test_api import OWNER, FakeGoogle, login

TOKEN = "test-rc-token-0123456789abcdef"
DEVICE = "desktop-0001"


def _settings(tmp_path, **extra) -> Settings:
    return Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        tf_nodes_file=str(tmp_path / "no-nodes.toml"),
        tf_watch=False,
        # 기기 답 제한 시간은 운영 기본값 그대로 — 짧게 줄이면 전체 시험이 바쁠 때 정상 답도 시간 초과가 된다(#1156).
        **extra,
    )


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(_settings(tmp_path), FakeGoogle())) as c:
        yield c


def call(client, method, path, json=None, token=TOKEN):
    """로컬 창구를 서버와 같은 이벤트 루프에서 부른다(실제로도 같은 프로세스·루프). 결과는 concurrent Future."""
    local = create_rc_local_app(client.app, TOKEN)

    async def go():
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=local), base_url="http://rc") as c:
            return await c.request(method, path, json=json, headers=headers)

    return client.portal.start_task_soon(go)


def do(client, op, device="-", **body):
    return call(client, "POST", f"/rc/devices/{device}/do", {"op": op, **body})


def connect(client, headers, device_id=DEVICE, platform="desktop"):
    token = headers["Authorization"].removeprefix("Bearer ")
    ws = client.websocket_connect("/ws")
    conn = ws.__enter__()
    conn.send_json({"type": "auth", "token": token, "device_id": device_id, "platform": platform})
    assert conn.receive_json() == {"type": "ready"}
    return ws, conn


V2_OPS = ["shot", "move", "click", "drag", "scroll", "type", "key", "info", "windows", "focus", "copy"]


def state(conn, enabled=True, until=None, host="STELLA-PC", ops=None):
    frame = {"type": "rc_state", "enabled": enabled, "until": until, "host": host,
             "screen": {"w": 1568, "h": 882, "logical_w": 2560, "logical_h": 1440, "scale": 1.5}, "rc_version": 2 if ops else 1}
    if ops:
        frame["ops"] = ops
    conn.send_json(frame)
    # rc_state에는 답이 없다. ping으로 서버가 앞 프레임을 처리했는지 맞춘다.
    conn.send_json({"type": "ping"})
    assert conn.receive_json() == {"type": "pong"}


def logs(client):
    return call(client, "GET", "/rc/log?n=50").result(5).json()


def test_round_trip(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        state(conn)
        [device] = call(client, "GET", "/rc/devices").result(5).json()
        assert device["id"] == DEVICE and device["host"] == "STELLA-PC" and device["controllable"] and device["online"]

        pending = do(client, "click", "stella-pc", args={"x": 100, "y": 50, "button": "right"}, actor="claude")
        frame = conn.receive_json()
        assert frame["type"] == "rc" and frame["op"] == "click" and frame["timeout_ms"] == 10_000
        assert frame["args"] == {"x": 100, "y": 50, "button": "right", "count": 1}
        conn.send_json({"type": "rc_result", "id": frame["id"], "ok": True, "data": {}})
        r = pending.result(5)
        assert r.status_code == 200 and r.json() == {"ok": True, "data": {}}

        png = base64.b64encode(b"\x89PNG" + b"0" * 3000).decode()
        pending = do(client, "shot", args={"region": {"x": 0, "y": 0, "w": 100, "h": 100}})
        frame = conn.receive_json()
        assert frame["args"] == {"region": {"x": 0, "y": 0, "w": 100, "h": 100}}
        conn.send_json({"type": "rc_result", "id": frame["id"], "ok": True, "data": {"format": "png", "image_b64": png, "w": 100, "h": 100}})
        assert pending.result(5).json()["data"]["image_b64"] == png
    finally:
        ws.__exit__(None, None, None)

    shot, click = logs(client)[:2]
    assert (shot["op"], shot["ok"], click["op"], click["actor"], click["host"]) == ("shot", True, "click", "claude", "STELLA-PC")
    assert shot["bytes"] > 3000 and "image_b64" not in str(shot)


def test_log_keeps_origin_apart_from_actor(client):
    """#834: actor는 부른 쪽이 고른 표시 이름일 뿐 — 출처(세션·PID)는 origin 칸에 따로, 정한 칸만 짧게 남는다."""
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn)
        origin = {"cc_session": "42", "cc_turn": "7", "pid": 1234, "ppid": 1, "cwd": "/x" * 300, "token": "몰래"}
        pending = do(client, "key", args={"combo": "enter"}, actor="집주인", origin=origin)
        frame = conn.receive_json()
        conn.send_json({"type": "rc_result", "id": frame["id"], "ok": True, "data": {}})
        assert pending.result(5).status_code == 200
        # batch 실패 기록에도 출처가 남는다
        assert do(client, "batch", args={"steps": []}, origin={"cc_session": "42"}).result(5).status_code != 200
    finally:
        ws.__exit__(None, None, None)
    bad_batch, key = logs(client)[:2]
    assert key["actor"] == "집주인"
    assert key["origin"] == {"cc_session": "42", "cc_turn": "7", "pid": "1234", "ppid": "1", "cwd": ("/x" * 300)[:200]}
    assert (bad_batch["op"], bad_batch["origin"]) == ("batch", {"cc_session": "42"})


def test_bad_op_and_args_are_rejected_before_sending(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn)
        assert do(client, "format", args={"drive": "c"}).result(5).status_code == 400
        assert do(client, "click", args={"x": "1", "y": 2}).result(5).status_code == 400
        assert do(client, "type", args={"text": "가" * 2001}).result(5).status_code == 400
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}  # 기기에는 아무것도 가지 않았다
    finally:
        ws.__exit__(None, None, None)


def test_offline_disabled_not_owner(client):
    owner = login(client, OWNER)
    assert do(client, "shot").result(5).json()["error"] == "no_device"

    ws, conn = connect(client, owner)
    try:
        assert do(client, "shot", DEVICE).result(5).json()["error"] == "unsupported"  # 옛 앱: rc_state 없음
        state(conn, enabled=False)
        r = do(client, "shot", DEVICE).result(5)
        assert (r.status_code, r.json()["error"]) == (409, "disabled")
        state(conn, enabled=True, until="2020-01-01T00:00:00Z")  # 기한 지남
        assert do(client, "shot", DEVICE).result(5).json()["error"] == "disabled"
    finally:
        ws.__exit__(None, None, None)
    # 연결이 끊긴 집주인 기기는 목록에 남고(이름도) 바로 실패한다 — 줄 세우지 않는다.
    [device] = call(client, "GET", "/rc/devices").result(5).json()
    assert (device["online"], device["reason"], device["host"]) == (False, "offline", "STELLA-PC")
    r = do(client, "click", DEVICE, args={"x": 1, "y": 1}).result(5)
    assert (r.status_code, r.json()["error"]) == (409, "offline")

    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    ws, conn = connect(client, login(client, "kid@example.com"), device_id="desktop-kid1")
    try:
        state(conn, enabled=True)  # 가족 계정 PC는 켜도 무시된다
        assert do(client, "shot", "desktop-kid1").result(5).json()["error"] == "not_owner"
    finally:
        ws.__exit__(None, None, None)


def test_timeout_disconnect_and_late_result(client, monkeypatch):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        state(conn)
        with monkeypatch.context() as m:  # 시간 초과를 보는 이 명령만 짧게
            m.setattr(client.app.state.settings, "rc_timeout_seconds", 0.5)
            pending = do(client, "click", args={"x": 1, "y": 1})
            late = conn.receive_json()  # 받기만 하고 답하지 않음
            r = pending.result(5)
        assert (r.status_code, r.json()["error"]) == (504, "timeout")
        assert "shot" in r.json()["detail"]
        conn.send_json({"type": "rc_result", "id": late["id"], "ok": True, "data": {}})  # 늦은 결과는 버린다

        pending = do(client, "key", args={"combo": "Ctrl+L"})
        frame = conn.receive_json()
        assert frame["args"] == {"combo": "ctrl+l"}
        conn.send_json({"type": "rc_result", "id": frame["id"], "ok": False, "error": {"code": "disabled", "message": "꺼짐"}})
        assert pending.result(5).json()["error"] == "disabled"
    finally:
        ws.__exit__(None, None, None)

    ws, conn = connect(client, owner)
    state(conn)
    pending = do(client, "click", args={"x": 1, "y": 1})
    conn.receive_json()
    ws.__exit__(None, None, None)  # 명령 도중 끊김
    r = pending.result(5)
    assert (r.status_code, r.json()["error"]) == (502, "disconnected")


def answer(conn, data=None, ok=True, error=None):
    """기기 흉내: 명령 하나를 받아 답하고 그 프레임을 돌려준다."""
    frame = conn.receive_json()
    reply = {"type": "rc_result", "id": frame["id"], "ok": ok}
    reply.update({"data": data or {}} if ok else {"error": error})
    conn.send_json(reply)
    return frame


def test_new_ops_need_updated_app(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn)  # rc_version 1 앱(ops 없음)
        r = do(client, "drag", args={"x": 1, "y": 1, "x2": 50, "y2": 50}).result(5)
        assert (r.status_code, r.json()["error"]) == (409, "needs_update")
        r = do(client, "info").result(5)
        assert r.json()["error"] == "needs_update"
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}  # 기기에는 아무것도 가지 않았다

        state(conn, ops=V2_OPS)
        [device] = call(client, "GET", "/rc/devices").result(5).json()
        assert device["rc_version"] == 2
        cases = [
            ("drag", {"x": 1, "y": 2, "x2": 300, "y2": 400}, {"x": 1, "y": 2, "x2": 300, "y2": 400, "button": "left"}),
            ("click", {"x": 5, "y": 6, "count": 3, "mods": ["ctrl", "shift"]},
             {"x": 5, "y": 6, "button": "left", "count": 3, "mods": ["ctrl", "shift"]}),
            ("scroll", {"x": 5, "y": 6, "dx": -3}, {"x": 5, "y": 6, "dy": 0, "dx": -3}),
            ("key", {"combo": "Shift", "hold_ms": 800}, {"combo": "shift", "hold_ms": 800}),
            ("focus", {"id": 4_000_000_000}, {"id": 4_000_000_000}),
            ("windows", {}, {}),
        ]
        for op, args, sent in cases:
            pending = do(client, op, args=args)
            frame = answer(conn, {"windows": []} if op == "windows" else {})
            assert (frame["op"], frame["args"]) == (op, sent)
            assert pending.result(5).status_code == 200
        for op, args in [("click", {"x": 1, "y": 1, "mods": ["hyper"]}), ("click", {"x": 1, "y": 1, "count": 4}),
                         ("key", {"combo": "a", "hold_ms": 9000}), ("focus", {"id": 0})]:
            assert do(client, op, args=args).result(5).status_code == 400
    finally:
        ws.__exit__(None, None, None)


def test_batch_runs_steps_in_order_and_stops_on_failure(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn, ops=V2_OPS)
        steps = [{"op": "key", "args": {"combo": "win+r"}}, {"op": "wait", "args": {"ms": 10}},
                 {"op": "type", "args": {"text": "notepad"}}, {"op": "key", "args": {"combo": "enter"}}]
        pending = do(client, "batch", args={"steps": steps})
        assert [answer(conn)["op"] for _ in range(3)] == ["key", "type", "key"]
        result = pending.result(5).json()["data"]
        assert (result["done"], result["total"]) == (4, 4)
        assert [s["op"] for s in result["steps"]] == ["key", "wait", "type", "key"]

        pending = do(client, "batch", args={"steps": steps})
        answer(conn)
        answer(conn, ok=False, error={"code": "failed", "message": "붙여넣기 실패"})
        result = pending.result(5).json()["data"]
        assert (result["done"], result["total"]) == (2, 4)  # key·wait만 됐다
        assert result["steps"][-1] == {"op": "type", "ok": False, "error": "failed", "detail": "붙여넣기 실패"}
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}  # 실패 뒤 단계(enter)는 보내지 않았다

        # 틀린 단계가 하나라도 있으면 아무것도 보내지 않는다.
        for bad in ([*steps, {"op": "shot"}], [{"op": "wait", "args": {"ms": 20_000}}], [], [{"op": "format"}]):
            assert do(client, "batch", args={"steps": bad}).result(5).status_code == 400
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
    finally:
        ws.__exit__(None, None, None)
    ops = [e["op"] for e in logs(client)]
    assert ops.count("key") == 3 and ops.count("type") == 2 and "wait" not in ops  # 단계마다 기록, wait는 기록 안 함


def test_batch_masks_secret_text(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn, ops=V2_OPS)
        pending = do(client, "batch", args={"steps": [{"op": "type", "args": {"text": "hunter2"}}]}, secret=True)
        answer(conn, {"chars": 7})
        assert pending.result(5).status_code == 200
    finally:
        ws.__exit__(None, None, None)
    assert "hunter2" not in str(logs(client))


def test_powershell_needs_app_that_knows_it_and_is_logged(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        # 2차 앱(1.0.16~)은 powershell을 모른다 — 보내지 않고 "앱 업데이트 필요".
        state(conn, ops=V2_OPS)
        r = do(client, "powershell", args={"command": "Get-Date"}).result(5)
        assert (r.status_code, r.json()["error"]) == (409, "needs_update")
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}

        state(conn, ops=[*V2_OPS, "powershell"])
        pending = do(client, "powershell", args={"command": "$PSVersionTable.PSVersion"})
        frame = answer(conn, {"exit_code": 0, "stdout": "5.1.19041.4648\r\n" + "x" * 1000, "stderr": "", "timed_out": False})
        assert frame["args"] == {"command": "$PSVersionTable.PSVersion", "timeout_s": 60}
        assert frame["timeout_ms"] == 70_000  # 명령 제한 시간 + 결과를 보낼 여유(rc_timeout_seconds)
        assert pending.result(5).json()["data"]["stdout"].startswith("5.1.")

        pending = do(client, "powershell", args={"command": "Get-Item nope", "timeout_s": 5})
        frame = answer(conn, {"exit_code": 1, "stdout": "", "stderr": "Get-Item : 경로를 찾을 수 없습니다", "timed_out": False})
        assert frame["args"]["timeout_s"] == 5
        assert pending.result(5).json()["data"]["exit_code"] == 1

        for args in ({}, {"command": "  "}, {"command": "a" * 8001}, {"command": "dir", "timeout_s": 0},
                     {"command": "dir", "timeout_s": 601}, {"command": 1}):
            assert do(client, "powershell", args=args).result(5).status_code == 400
        conn.send_json({"type": "ping"})
        assert conn.receive_json() == {"type": "pong"}
    finally:
        ws.__exit__(None, None, None)
    failed, ok, refused = [e for e in logs(client) if e["op"] == "powershell" and e["error"] != "bad_args"]
    # 기록: 명령 원문과 종료 코드, 출력은 앞부분만.
    assert (failed["args"]["command"], failed["exit_code"], failed["stderr"]) == ("Get-Item nope", 1, "Get-Item : 경로를 찾을 수 없습니다")
    assert ok["args"]["command"] == "$PSVersionTable.PSVersion" and ok["exit_code"] == 0
    assert len(ok["stdout"]) == 301 and ok["stdout"].endswith("…")
    assert (refused["ok"], refused["error"]) == (False, "needs_update")


def test_too_large_result(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn)
        pending = do(client, "shot")
        frame = conn.receive_json()
        conn.send_json({"type": "rc_result", "id": frame["id"], "ok": True, "data": {"image_b64": "A" * (4 * 1024 * 1024 + 10)}})
        assert pending.result(5).json()["error"] == "too_large"
    finally:
        ws.__exit__(None, None, None)


def test_token_required_and_public_app_has_no_rc(client):
    assert call(client, "GET", "/rc/devices", token=None).result(5).status_code == 401
    assert call(client, "GET", "/rc/devices", token="wrong-token-0123456789").result(5).status_code == 401
    owner = login(client, OWNER)
    for path in ("/rc/devices", "/rc/log"):
        assert client.get(path, headers=owner).status_code == 404
    assert client.post("/rc/devices/-/do", json={"op": "shot"}, headers=owner).status_code == 404


def test_log_masks_secret(client):
    ws, conn = connect(client, login(client, OWNER))
    try:
        state(conn)
        for body in ({"args": {"text": "hunter2-비밀"}, "secret": True}, {"args": {"text": "가" * 300}}):
            pending = do(client, "type", **body)
            frame = conn.receive_json()
            conn.send_json({"type": "rc_result", "id": frame["id"], "ok": True, "data": {"chars": 1}})
            assert pending.result(5).status_code == 200
    finally:
        ws.__exit__(None, None, None)
    long, secret = logs(client)[:2]
    assert secret["args"] == {"text": "(비밀 10자)"} and "hunter2" not in str(logs(client))
    assert long["args"]["text"] == "가" * 200 + "…"


def test_rc_off_from_owner_screen(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        state(conn)
        screen = client.post("/api/ui/screen", json={"route": "admin.remote", "params": {}}, headers=owner).json()
        assert "STELLA-PC" in str(screen) and "조종 가능" in str(screen)
        # 파일 기록이 없으면 접힌 줄 '파일 기록 0건', 펼치면 빈 상태(#767)
        screen = client.post("/api/ui/screen", json={"route": "admin.remote", "params": {}},
                             headers={**owner, "X-Moonlet-UI": "31"}).json()
        files_row = next(n for n in screen["body"] if n.get("type") == "disclosure")
        assert files_row["title"] == "파일 기록 0건" and files_row["children"][0]["type"] == "empty_state"
        # 기기 상태·기록은 갱신 알림 없이 바뀌니 앱이 스스로 다시 받는다(새로고침 버튼 없음, LEADER-600).
        assert screen["refresh"] > 0
        r = client.post("/api/ui/action", json={"route": "admin.remote", "params": {}, "action": "off"}, headers=owner)
        assert r.status_code == 200
        assert conn.receive_json() == {"type": "rc_off", "reason": "owner"}
        # 기기가 rc_state를 다시 보내기 전에 온 명령도 막힌다.
        assert do(client, "shot").result(5).json()["error"] in ("no_device", "disabled")
    finally:
        ws.__exit__(None, None, None)
    assert logs(client)[1]["op"] == "off"


def test_owner_screen_unsupported_device_says_windows_only(client):
    # 조종 상태를 안 보내는 기기(Mac 앱·옛 Windows 앱)는 '앱 업데이트 필요'가 아니라 '조종 안 됨' + Windows 안내(#745).
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        screen = str(client.post("/api/ui/screen", json={"route": "admin.remote", "params": {}}, headers=owner).json())
        assert "조종 안 됨" in screen and "Windows 앱 최신 버전에서만 조종돼요" in screen
        assert "앱 업데이트 필요" not in screen and f"기기 {DEVICE[:8]}" in screen  # host가 없으니 기기 번호로
        state(conn, enabled=False)  # 다른 상태에는 안내 줄이 없다
        screen = str(client.post("/api/ui/screen", json={"route": "admin.remote", "params": {}}, headers=owner).json())
        assert "허용 꺼짐" in screen and "Windows 앱 최신 버전에서만" not in screen
    finally:
        ws.__exit__(None, None, None)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_local_port_is_loopback_only_and_off_by_default(tmp_path):
    with TestClient(create_app(_settings(tmp_path), FakeGoogle())):
        pass  # 설정이 없으면 포트를 열지 않고 토큰 파일도 만들지 않는다
    token_file = tmp_path / "secrets" / "rc.token"
    assert not token_file.exists()

    port = _free_port()
    with TestClient(create_app(_settings(tmp_path, rc_local_port=port, rc_token_file=str(token_file)), FakeGoogle())) as c:
        assert stat.S_IMODE(os.stat(token_file).st_mode) == 0o600
        token = token_file.read_text().strip()
        request = urllib.request.Request(f"http://127.0.0.1:{port}/rc/devices", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=5) as r:
            assert r.status == 200
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/rc/devices", timeout=5)
        assert e.value.code == 401
        assert c.get("/rc/devices").status_code == 404
        assert c.app.state.settings.rc_local_port == port
    with pytest.raises(OSError):  # 서버가 멈추면 로컬 창구도 닫힌다
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


def test_local_server_keeps_outer_access_log(monkeypatch):
    # #886: 로컬 창구를 만들어도 바깥 서버(진짜 uvicorn)의 요청 줄이 남고, 쿼리는 그대로 지워진다(#832).
    class Lines(logging.Handler):
        def __init__(self):
            super().__init__()
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    seen = Lines()
    access = logging.getLogger("uvicorn.access")  # 운영의 uvicorn 기본 설정과 같은 모양: 자기 handler, propagate 없음
    monkeypatch.setattr(access, "handlers", [seen])
    monkeypatch.setattr(access, "propagate", False)
    monkeypatch.setattr(access, "disabled", False)
    level = access.level
    access.setLevel(logging.INFO)

    LocalRcServer(FastAPI(), _free_port(), "t" * 32)

    outer_app = FastAPI()
    outer_app.get("/api/tf/attachment")(lambda: {})
    port = _free_port()
    outer = uvicorn.Server(uvicorn.Config(outer_app, host="127.0.0.1", port=port, lifespan="off", log_config=None))
    thread = threading.Thread(target=outer.run, daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 10
        while not outer.started and time.monotonic() < until:
            time.sleep(0.02)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/tf/attachment?u=abc&sig=testsig886", timeout=5) as r:
            assert r.status == 200
    finally:
        outer.should_exit = True
        thread.join(10)
        access.setLevel(level)

    lines = [line for line in seen.lines if "/api/tf/attachment" in line]
    assert len(lines) == 1
    assert "?" not in lines[0] and "testsig886" not in lines[0]
