"""꺼진 기기(LEADER-1361 2번): 마지막으로 본 목록(file_dir_cache)·Wake-on-LAN 켜기(file_device_wake)."""

import pytest

from moonlet_server import wake
from moonlet_server.models import FileDirCache
from moonlet_server.routers import files as files_router

from test_api import OWNER, login
from test_files import FS_OPS, api, client, logs  # noqa: F401 — client는 fixture
from test_rc import DEVICE, answer, connect


def _state(conn, **extra):
    conn.send_json({"type": "rc_state", "enabled": True, "until": None, "host": "STELLA-PC", "rc_version": 4,
                    "ops": ["shot", "info", *FS_OPS], "os": "windows", **extra})
    conn.send_json({"type": "ping"})
    assert conn.receive_json() == {"type": "pong"}


ROOTS = {"home": "C:\\Users\\s", "roots": [{"name": "C:", "path": "C:\\"}], "sep": "\\", "os": "windows"}
DOCS = {"path": "C:\\Users\\s\\Documents", "parent": "C:\\Users\\s",
        "entries": [{"name": "보고서.hwp", "path": "C:\\Users\\s\\Documents\\보고서.hwp", "kind": "file", "size": 3}],
        "total": 1, "truncated": False}


def test_offline_device_returns_last_seen_list(client):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        _state(conn)
        pending = api(client, "GET", f"/api/files/{DEVICE}/list", owner)
        answer(conn, ROOTS)
        assert pending.result(5).json() == ROOTS  # 켜져 있으면 그대로(stale 없음)
        pending = api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": DOCS["path"]})
        answer(conn, DOCS)
        assert "stale" not in pending.result(5).json()
    finally:
        ws.__exit__(None, None, None)

    seen = api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": DOCS["path"]}).result(5).json()
    assert seen["stale"] is True and seen["seen_at"].endswith("+00:00")
    assert seen["entries"] == DOCS["entries"] and seen["path"] == DOCS["path"]
    roots = api(client, "GET", f"/api/files/{DEVICE}/list", owner).result(5).json()
    assert roots["stale"] and roots["home"] == "C:\\Users\\s"
    # 본 적 없는 폴더는 지금처럼 꺼짐 오류
    r = api(client, "GET", f"/api/files/{DEVICE}/list", owner, params={"path": "C:\\Other"}).result(5)
    assert (r.status_code, r.json()["error"]) == (409, "offline")
    # 집주인만
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    assert api(client, "GET", f"/api/files/{DEVICE}/list", kid, params={"path": DOCS["path"]}).result(5).json()["error"] == "not_owner"


def test_dir_cache_keeps_latest_50(client, monkeypatch):
    monkeypatch.setattr(files_router, "DIR_CACHE_MAX", 3)
    db = client.app.state.db
    for i in range(5):
        files_router._remember(db, DEVICE, f"C:\\d{i}", {"path": f"C:\\d{i}", "entries": []})
    files_router._remember(db, DEVICE, "C:\\d1", {"path": "C:\\d1", "entries": []})  # 다시 보면 최근으로
    files_router._remember(db, "other-device", "C:\\x", {"path": "C:\\x", "entries": []})
    with db.open() as s:
        mine = sorted(r.path for r in s.query(FileDirCache).filter_by(device_id=DEVICE))
        assert mine == ["C:\\d1", "C:\\d3", "C:\\d4"]
        assert s.query(FileDirCache).filter_by(device_id="other-device").count() == 1
    assert files_router._cached(db, "server", "/") is None


def test_wake_helpers():
    assert wake.normal_mac("AA-BB-CC-DD-EE-0F") == "aa:bb:cc:dd:ee:0f"
    assert wake.normal_mac("aabbccddee0f") == "aa:bb:cc:dd:ee:0f"
    assert wake.normal_mac("00:00:00:00:00:00") is None and wake.normal_mac("zz") is None and wake.normal_mac(None) is None
    assert wake.private_ip("192.168.0.12") == "192.168.0.12"
    assert wake.private_ip("8.8.8.8") is None and wake.private_ip("127.0.0.1") is None and wake.private_ip("x") is None
    assert wake.same_subnet("192.168.0.12", "192.168.0.3") and not wake.same_subnet("192.168.1.12", "192.168.0.3")
    assert not wake.wakeable(None, "192.168.0.12", "192.168.0.3") and not wake.wakeable("aa:bb:cc:dd:ee:ff", "192.168.0.12", None)
    p = wake.packet("aa:bb:cc:dd:ee:0f")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("aabbccddee0f")


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(wake, "server_ip", lambda: "192.168.0.3")
    monkeypatch.setattr(wake, "send", lambda mac, ip: out.append((mac, ip)))
    return out


def test_wake_offline_desktop(client, sent):
    owner = login(client, OWNER)
    target = lambda: client.get("/api/files/targets", headers=owner).json()[1]
    ws, conn = connect(client, owner)
    try:
        _state(conn)  # MAC을 모르는 옛 앱
        assert target()["wakeable"] is False
        _state(conn, mac="AA-BB-CC-DD-EE-0F", ip="192.168.0.12")
        assert target()["wakeable"] is False  # 켜져 있으면 [켜기] 없음
    finally:
        ws.__exit__(None, None, None)
    assert client.get("/api/files/targets", headers=owner).json()[0]["wakeable"] is False  # 맥미니
    assert (target()["online"], target()["wakeable"]) == (False, True)

    r = client.post(f"/api/files/targets/{DEVICE}/wake", headers=owner)
    assert (r.status_code, r.json()) == (200, {"ok": True})
    assert sent == [("aa:bb:cc:dd:ee:0f", "192.168.0.12")]
    assert [(l["op"], l["target"], l["ok"]) for l in logs(client) if l["op"] == "wake"] == [("wake", DEVICE, True)]

    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    assert client.post(f"/api/files/targets/{DEVICE}/wake", headers=kid).json()["error"] == "not_owner"
    assert client.post("/api/files/targets/nope/wake", headers=owner).json()["error"] == "not_found"


def test_wake_other_subnet_is_not_wakeable(client, sent):
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        _state(conn, mac="aa:bb:cc:dd:ee:0f", ip="10.0.5.7")
    finally:
        ws.__exit__(None, None, None)
    assert client.get("/api/files/targets", headers=owner).json()[1]["wakeable"] is False
    r = client.post(f"/api/files/targets/{DEVICE}/wake", headers=owner)
    assert (r.status_code, r.json()["error"]) == (409, "unsupported") and sent == []
    assert [l["ok"] for l in logs(client) if l["op"] == "wake"] == [False]
