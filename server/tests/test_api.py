import pytest
from fastapi.testclient import TestClient

from moonlet_server.bootstrap import seed
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.models import Role, RolePermission
from moonlet_server.security import GoogleIdentity, InvalidToken

OWNER = "owner@example.com"


class FakeGoogle:
    """'valid:<email>' 형태의 토큰만 통과시키는 가짜 검증기."""

    def verify(self, token: str) -> GoogleIdentity:
        if not token.startswith("valid:"):
            raise InvalidToken("bad token")
        return GoogleIdentity(email=token.removeprefix("valid:"), name="Tester", picture=None)


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        # 이 맥의 실제 tf 노드 목록을 읽거나 watch를 띄우지 않게
        tf_nodes_file=str(tmp_path / "no-nodes.toml"),
        tf_watch=False,
    )
    with TestClient(create_app(settings, FakeGoogle())) as c:
        yield c


def login(client, email: str) -> dict:
    r = client.post("/api/auth/google", json={"id_token": f"valid:{email}"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_uninvited_account_is_rejected(client):
    r = client.post("/api/auth/google", json={"id_token": "valid:stranger@example.com"})
    assert r.status_code == 403


def test_invalid_google_token_is_rejected(client):
    assert client.post("/api/auth/google", json={"id_token": "forged"}).status_code == 401


def test_dev_login_disabled_by_default(client):
    assert client.post("/api/auth/dev", json={"email": OWNER}).status_code == 404


def test_owner_is_captain_with_all_menus(client):
    me = client.get("/api/me", headers=login(client, OWNER)).json()
    assert me["user"]["role"]["key"] == "captain"
    assert me["user"]["is_owner"] is True
    assert {m["key"] for m in me["menus"]} >= {"home", "vpn", "admin.members", "admin.roles"}


def test_invite_then_menus_follow_role_permissions(client):
    owner = login(client, OWNER)
    r = client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "visitor"}, headers=owner)
    assert r.status_code == 201
    assert r.json()["status"] == "invited"

    kid = login(client, "kid@example.com")
    me = client.get("/api/me", headers=kid).json()
    assert [m["key"] for m in me["menus"]] == ["home"]
    assert client.get("/api/features/checklist", headers=kid).status_code == 403
    assert client.get("/api/admin/members", headers=kid).status_code == 403

    # 관리자가 Visitor 역할에 checklist 권한을 주면 즉시 반영된다.
    r = client.patch("/api/admin/roles/visitor", json={"permissions": ["home", "checklist"]}, headers=owner)
    assert r.status_code == 200
    assert client.get("/api/features/checklist", headers=kid).status_code == 200


def test_dummy_menus_are_gone(client):
    owner = login(client, OWNER)
    dummies = {"alpha", "beta", "gamma"}
    keys = {p["key"] for p in client.get("/api/admin/permissions", headers=owner).json()}
    assert keys and not keys & dummies
    assert not {m["key"] for m in client.get("/api/me", headers=owner).json()["menus"]} & dummies
    roles = client.get("/api/admin/roles", headers=owner).json()
    crew = next(r for r in roles if r["key"] == "crew")
    assert set(crew["permissions"]) == {"home", "messages", "checklist", "studio"}


def test_stale_permissions_in_db_are_hidden_and_cleaned(client):
    """운영 DB에 지운 메뉴의 권한(alpha·beta)이 남아 있어도 깨지지 않고, 재시작 때 seed가 지운다."""
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "mom@example.com", "role_key": "crew"}, headers=owner)
    db = client.app.state.db
    with db.open() as session:
        crew = session.get(Role, "crew")
        crew.permissions += [RolePermission(permission_key=k) for k in ("alpha", "beta")]
        session.commit()

    mom = login(client, "mom@example.com")
    me = client.get("/api/me", headers=mom)
    assert me.status_code == 200
    assert not {m["key"] for m in me.json()["menus"]} & {"alpha", "beta"}
    home = client.post("/api/ui/screen", json={"route": "home", "params": {}}, headers=mom | {"X-Moonlet-UI": "1"})
    assert home.status_code == 200
    assert client.get("/api/admin/roles", headers=owner).status_code == 200

    with db.open() as session:
        seed(session, OWNER)
    with db.open() as session:
        assert session.get(Role, "crew").permission_keys == {"home", "messages", "checklist", "studio"}


def test_default_additions_once(client):
    """crew 기본값에 새로 넣은 studio를 이미 있는 crew 역할에도 한 번만 붙인다(UP-85). 집주인이 끄면 다시 켜지 않는다."""
    from moonlet_server.bootstrap import ADDED_COLLECTION
    from moonlet_server.models import Record
    from sqlalchemy import select

    db = client.app.state.db
    with db.open() as session:
        # PR-2 전 운영 DB와 같게: crew에 studio가 없고, 붙였다는 표시도 없다
        session.delete(session.get(RolePermission, ("crew", "studio")))
        for r in session.scalars(select(Record).where(Record.collection == ADDED_COLLECTION)):
            session.delete(r)
        session.commit()
    for _ in range(2):  # 서버를 두 번 켜도 하나
        with db.open() as session:
            seed(session, OWNER)
    with db.open() as session:
        assert session.get(Role, "crew").permission_keys == {"home", "messages", "checklist", "studio"}
        assert session.get(Role, "visitor").permission_keys == {"home"}
        assert len(list(session.scalars(select(Record).where(Record.collection == ADDED_COLLECTION)))) == 1

    owner = login(client, OWNER)
    r = client.patch("/api/admin/roles/crew", json={"permissions": ["home", "messages", "checklist"]}, headers=owner)
    assert r.status_code == 200, r.text
    with db.open() as session:
        seed(session, OWNER)
    with db.open() as session:
        assert "studio" not in session.get(Role, "crew").permission_keys


def test_owner_cannot_be_changed(client):
    owner = login(client, OWNER)
    members = client.get("/api/admin/members", headers=owner).json()
    owner_id = next(m["id"] for m in members if m["is_owner"])
    r = client.patch(f"/api/admin/members/{owner_id}", json={"role_key": "crew"}, headers=owner)
    assert r.status_code == 403


def test_captain_role_is_locked(client):
    owner = login(client, OWNER)
    r = client.patch("/api/admin/roles/captain", json={"permissions": []}, headers=owner)
    assert r.status_code == 403


def test_disabled_member_loses_access_immediately(client):
    owner = login(client, OWNER)
    uid = client.post(
        "/api/admin/members", json={"email": "aunt@example.com", "role_key": "crew"}, headers=owner
    ).json()["id"]
    aunt = login(client, "aunt@example.com")
    assert client.get("/api/me", headers=aunt).status_code == 200

    client.patch(f"/api/admin/members/{uid}", json={"status": "disabled"}, headers=owner)
    assert client.get("/api/me", headers=aunt).status_code == 401
    assert client.post("/api/auth/google", json={"id_token": "valid:aunt@example.com"}).status_code == 403


def test_non_captain_admin_cannot_grant_captain(client):
    owner = login(client, OWNER)
    client.post(
        "/api/admin/roles",
        json={"key": "manager", "name": "Manager", "permissions": ["home", "admin.members"]},
        headers=owner,
    )
    client.post("/api/admin/members", json={"email": "mgr@example.com", "role_key": "manager"}, headers=owner)
    mgr = login(client, "mgr@example.com")
    r = client.post("/api/admin/members", json={"email": "x@example.com", "role_key": "captain"}, headers=mgr)
    assert r.status_code == 403
    r = client.post("/api/admin/members", json={"email": "x@example.com", "role_key": "crew"}, headers=mgr)
    assert r.status_code == 201


def test_role_in_use_cannot_be_deleted(client):
    owner = login(client, OWNER)
    client.post("/api/admin/roles", json={"key": "guest", "name": "Guest", "permissions": ["home"]}, headers=owner)
    client.post("/api/admin/members", json={"email": "g@example.com", "role_key": "guest"}, headers=owner)
    assert client.delete("/api/admin/roles/guest", headers=owner).status_code == 409
    assert client.delete("/api/admin/roles/crew", headers=owner).status_code == 403


def test_members_admin_can_read_roles_but_not_edit(client):
    owner = login(client, OWNER)
    client.post(
        "/api/admin/roles",
        json={"key": "manager", "name": "Manager", "permissions": ["home", "admin.members"]},
        headers=owner,
    )
    client.post("/api/admin/members", json={"email": "mgr@example.com", "role_key": "manager"}, headers=owner)
    mgr = login(client, "mgr@example.com")
    assert client.get("/api/admin/roles", headers=mgr).status_code == 200
    assert client.patch("/api/admin/roles/crew", json={"permissions": []}, headers=mgr).status_code == 403
