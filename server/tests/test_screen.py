"""그리핀 화면 보기(screen.py · rc_local /screen/*, LEADER-1029): 가짜 집주인 기기(웹소켓) ↔ 로컬 창구."""

import base64
import time

import pytest
from fastapi.testclient import TestClient

from moonlet_server import screen as screen_mod
from moonlet_server.main import create_app

from test_api import OWNER, FakeGoogle, login
from test_rc import _settings, call, connect

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 2000).decode()
PHONE, PC = "android-0001", "desktop-0001"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(_settings(tmp_path), FakeGoogle())) as c:
        c.app.state.screen.live_timeout = 0.5
        yield c


def sync(conn):
    """프레임에는 답이 없다 — ping으로 서버가 앞 프레임을 처리했는지 맞춘다."""
    conn.send_json({"type": "ping"})
    assert conn.receive_json() == {"type": "pong"}


def send(conn, frame):
    conn.send_json(frame)
    sync(conn)


def get(client, **body):
    return call(client, "POST", "/screen/get", body).result(5)


def info(route="checklist", **extra):
    return {"platform": "android", "ui_version": 20, "menu": route.split("/")[0], "kind": "sdui", "route": route, "params": {},
            "title": "체크리스트", "stacks": {route.split("/")[0]: [{"kind": "sdui", "route": route, "params": {}}]}, **extra}


def test_snap_then_griffin_returns_snap_with_server_tree(client):
    """(A) 휴대폰이 그리핀으로 넘어가기 직전 화면을 올리고, 지금은 그리핀만 보인다 → 기본은 보관한 사진 + 서버가 다시 만든 트리."""
    owner = login(client, OWNER)
    ws, conn = connect(client, owner, PHONE, "android")
    try:
        send(conn, {"type": "screen_hello", "version": 1, "live": True})
        send(conn, {"type": "screen_snap", "reason": "griffin", "mime": "image/png", "w": 1080, "h": 2400, "image_b64": PNG,
                    "screen": info("checklist")})
        send(conn, {"type": "screen_state", "screen": {"platform": "android", "menu": "griffin", "kind": "sdui",
                                                        "route": "admin.cc", "griffin_full": True}})
        [device] = call(client, "GET", "/screen/devices").result(5).json()
        assert (device["id"], device["platform"], device["online"], device["live"]) == (PHONE, "android", True, True)
        assert device["screen"]["griffin_full"] is True and device["snap_at"]

        r = get(client)
        assert r.status_code == 200
        data = r.json()["data"]
        assert (data["source"], data["reason"], data["image_b64"], data["w"], data["h"]) == ("snap", "griffin", PNG, 1080, 2400)
        assert data["screen"]["route"] == "checklist" and data["tree_source"] == "server" and data["tree_error"] is None
        # 서버가 다시 만든 트리 = 같은 버전 앱이 /api/ui/screen으로 받는 것
        same = client.post("/api/ui/screen", json={"route": "checklist", "params": {}}, headers={**owner, "X-Moonlet-UI": "20"}).json()
        assert data["tree"] == same
    finally:
        ws.__exit__(None, None, None)


def test_live_request_and_device_choice(client):
    """(B) 데스크톱이 다른 화면을 보고 있으면 지금 찍는다. 기본 기기 = 가장 최근에 화면을 알린 기기, -d로 고른다."""
    owner = login(client, OWNER)
    ws1, phone = connect(client, owner, PHONE, "android")
    ws2, pc = connect(client, owner, PC, "desktop")
    try:
        send(phone, {"type": "screen_hello", "version": 1, "live": True})
        send(pc, {"type": "screen_hello", "version": 1, "live": True})
        send(phone, {"type": "screen_state", "screen": info("checklist")})
        time.sleep(0.01)
        send(pc, {"type": "screen_state", "screen": info("admin.remote", platform="desktop")})
        assert [d["id"] for d in call(client, "GET", "/screen/devices").result(5).json()] == [PC, PHONE]

        pending = call(client, "POST", "/screen/get", {})
        req = pc.receive_json()
        assert req["type"] == "screen_req" and req["timeout_ms"] == 500
        pc.send_json({"type": "screen_result", "id": req["id"], "ok": True,
                      "data": {"mime": "image/png", "w": 1600, "h": 900, "image_b64": PNG, "screen": info("admin.remote", platform="desktop")}})
        data = pending.result(5).json()["data"]
        assert (data["device"]["id"], data["source"], data["screen"]["route"]) == (PC, "live", "admin.remote")
        assert data["tree"]["route"] == "admin.remote"

        # 휴대폰을 고르면 휴대폰에 묻는다(보관한 사진이 없고 그리핀만 보이지도 않으니 지금 찍기)
        pending = call(client, "POST", "/screen/get", {"device": "android"})
        req = phone.receive_json()
        phone.send_json({"type": "screen_result", "id": req["id"], "ok": False, "error": {"code": "busy", "message": "찍는 중"}})
        r = pending.result(5)
        assert (r.status_code, r.json()["error"]) == (409, "busy")

        r = get(client, device=PC, mode="last")
        assert (r.status_code, r.json()["error"]) == (409, "no_snap")
        r = get(client, device=PC, mode="soon")
        assert (r.status_code, r.json()["error"]) == (400, "bad_args")
    finally:
        ws1.__exit__(None, None, None)
        ws2.__exit__(None, None, None)


def test_timeout_native_tree_and_bad_route(client):
    ws, conn = connect(client, login(client, OWNER), PC, "desktop")
    try:
        send(conn, {"type": "screen_hello", "version": 1, "live": True})
        pending = call(client, "POST", "/screen/get", {})
        conn.receive_json()  # 받기만 하고 답하지 않는다
        r = pending.result(5)
        assert (r.status_code, r.json()["error"]) == (504, "timeout")

        # 네이티브 화면: 앱이 보낸 트리를 그대로, 서버는 만들지 않는다
        native = {"platform": "desktop", "menu": "files", "kind": "native", "title": "파일", "tree": {"role": "list", "children": []}}
        send(conn, {"type": "screen_snap", "image_b64": PNG, "screen": native})
        data = get(client, mode="last").json()["data"]
        assert (data["tree"], data["tree_source"]) == ({"role": "list", "children": []}, "app") and "tree" not in data["screen"]

        # 없는 SDUI 화면이면 사진·정보는 주고 트리만 이유와 함께 비운다
        send(conn, {"type": "screen_snap", "image_b64": PNG, "screen": info("nope.screen")})
        data = get(client, mode="last").json()["data"]
        assert data["tree"] is None and data["tree_error"] and data["image_b64"] == PNG
    finally:
        ws.__exit__(None, None, None)


def test_family_devices_ignored_and_snap_expires(client, monkeypatch):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    ws, kid = connect(client, login(client, "kid@example.com"), "android-kid1", "android")
    try:
        send(kid, {"type": "screen_hello", "version": 1, "live": True})
        send(kid, {"type": "screen_snap", "image_b64": PNG, "screen": info()})
        assert call(client, "GET", "/screen/devices").result(5).json() == []  # 가족 계정 기기는 버린다
        assert get(client).json()["error"] == "no_device"
    finally:
        ws.__exit__(None, None, None)

    ws, conn = connect(client, owner, PHONE, "android")
    try:
        send(conn, {"type": "screen_snap", "image_b64": PNG, "screen": info()})
        send(conn, {"type": "screen_snap", "image_b64": "A" * (screen_mod.SNAP_MAX_BYTES + 1), "screen": info()})  # 너무 큰 것은 버린다
        assert get(client, mode="last").json()["data"]["image_b64"] == PNG
        later = time.time() + screen_mod.SNAP_TTL + 1
        monkeypatch.setattr(screen_mod.time, "time", lambda: later)
        assert get(client, mode="last").json()["error"] == "no_snap"  # 10분 지나면 메모리에서도 사라진다
    finally:
        ws.__exit__(None, None, None)
    r = get(client, device=PHONE, mode="live")
    assert r.json()["error"] in ("offline", "not_found")


def test_token_required(client):
    r = call(client, "GET", "/screen/devices", token="wrong").result(5)
    assert r.status_code == 401
    assert client.get("/screen/devices").status_code == 404  # 공개 앱에는 없다
