import base64
import os

import pytest
from fastapi.testclient import TestClient

from moonlet_server import vpn
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.models import VpnNode
from moonlet_server.push import NullPushSender
from moonlet_server.security import GoogleIdentity

OWNER = "owner@example.com"
DEVICE = "device-vpn-0001"


class FakeGoogle:
    def verify(self, token: str) -> GoogleIdentity:
        return GoogleIdentity(email=token.removeprefix("valid:"), name=None, picture=None)


def key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
    )
    app = create_app(settings, FakeGoogle(), NullPushSender())
    with TestClient(app) as client:
        token = vpn.new_node_token()
        with app.state.db.open() as session:
            session.add(VpnNode(id="tokyo-1", name="도쿄", country="JP", token_hash=vpn.hash_token(token)))
            session.commit()
        yield client, {"Authorization": f"Bearer {token}"}


def login(client, email):
    r = client.post("/api/auth/google", json={"id_token": f"valid:{email}"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def register(client, headers, device=DEVICE, public_key=None):
    return client.put(
        "/api/vpn/peer",
        json={"device_id": device, "platform": "android", "public_key": public_key or key()},
        headers=headers,
    )


def test_node_is_offline_until_agent_says_hello(env):
    client, agent = env
    owner = login(client, OWNER)
    assert client.get("/api/vpn/locations", headers=owner).json() == [
        {"id": "tokyo-1", "name": "도쿄", "country": "JP", "online": False}
    ]

    node_key = key()
    r = client.post("/api/vpn/agent/hello", json={"public_key": node_key, "endpoint_host": "203.0.113.7"}, headers=agent)
    assert r.status_code == 204
    profile = register(client, owner).json()
    node = profile["nodes"][0]
    assert node["online"] is True
    assert node["endpoint"] == "203.0.113.7:51820"
    assert node["public_key"] == node_key


def test_agent_requires_valid_token(env):
    client, _ = env
    assert client.get("/api/vpn/agent/peers").status_code == 401
    assert client.get("/api/vpn/agent/peers", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_register_assigns_stable_address_and_agent_sees_peer(env):
    client, agent = env
    owner = login(client, OWNER)
    first_key = key()
    profile = register(client, owner, public_key=first_key).json()
    assert profile["address_v4"] == "10.66.0.2/32"
    assert profile["address_v6"] == "fd66:6d6f:6f6e::2/128"
    assert profile["dns"] == ["1.1.1.1", "1.0.0.1"]

    peers = client.get("/api/vpn/agent/peers", headers=agent).json()
    assert peers["peers"] == [{"public_key": first_key, "allowed_ips": ["10.66.0.2/32", "fd66:6d6f:6f6e::2/128"]}]

    # 키를 바꿔도 주소는 그대로이고, 노드가 보는 목록의 revision이 바뀐다.
    second_key = key()
    again = register(client, owner, public_key=second_key).json()
    assert again["address_v4"] == "10.66.0.2/32"
    updated = client.get("/api/vpn/agent/peers", headers=agent).json()
    assert updated["peers"][0]["public_key"] == second_key
    assert updated["revision"] != peers["revision"]


def test_vpn_requires_permission_and_revocation_removes_peer(env):
    client, agent = env
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")

    # Crew는 기본으로 VPN 권한이 없다.
    assert register(client, kid, device="device-kid-0001").status_code == 403
    assert "vpn" not in {m["key"] for m in client.get("/api/me", headers=kid).json()["menus"]}

    crew_perms = next(r for r in client.get("/api/admin/roles", headers=owner).json() if r["key"] == "crew")["permissions"]
    client.patch("/api/admin/roles/crew", json={"permissions": crew_perms + ["vpn"]}, headers=owner)
    kid_key = key()
    assert register(client, kid, device="device-kid-0001", public_key=kid_key).status_code == 200
    assert [p["public_key"] for p in client.get("/api/vpn/agent/peers", headers=agent).json()["peers"]] == [kid_key]

    # 권한을 다시 빼면 노드의 peer 목록에서 바로 빠진다.
    client.patch("/api/admin/roles/crew", json={"permissions": crew_perms}, headers=owner)
    assert client.get("/api/vpn/agent/peers", headers=agent).json()["peers"] == []


def test_disabled_member_is_removed_from_nodes(env):
    client, agent = env
    owner = login(client, OWNER)
    member = client.post("/api/admin/members", json={"email": "aunt@example.com", "role_key": "captain"}, headers=owner).json()
    aunt = login(client, "aunt@example.com")
    register(client, aunt, device="device-aunt-001")
    assert len(client.get("/api/vpn/agent/peers", headers=agent).json()["peers"]) == 1

    client.patch(f"/api/admin/members/{member['id']}", json={"status": "disabled"}, headers=owner)
    assert client.get("/api/vpn/agent/peers", headers=agent).json()["peers"] == []


def test_key_and_device_ownership_checks(env):
    client, _ = env
    owner = login(client, OWNER)
    assert register(client, owner, public_key="not-a-key").status_code == 400

    shared = key()
    assert register(client, owner, device="device-a-000001", public_key=shared).status_code == 200
    assert register(client, owner, device="device-b-000001", public_key=shared).status_code == 409


def test_logout_removes_peer(env):
    client, agent = env
    owner = login(client, OWNER)
    register(client, owner)
    client.delete(f"/api/devices/{DEVICE}", headers=owner)
    assert client.get("/api/vpn/agent/peers", headers=agent).json()["peers"] == []
