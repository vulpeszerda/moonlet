"""'파일' 첫 화면 즐겨찾기·최근 연 파일(LEADER-1361 5번, UX-434): /api/files/home · favorites · recent."""

import pytest
from fastapi.testclient import TestClient

from moonlet_server.main import create_app
from moonlet_server.routers import files as files_router

from test_api import OWNER, FakeGoogle, login
from test_rc import _settings


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(_settings(tmp_path, releases_dir=str(tmp_path / "data" / "releases")), FakeGoogle())) as c:
        yield c


def test_favorites_add_remove_idempotent(client):
    owner = login(client, OWNER)
    assert client.get("/api/files/home", headers=owner).json() == {"favorites": [], "recent": []}
    client.post("/api/files/favorites", json={"target": "server", "path": "/Users/s/Documents"}, headers=owner)
    client.post("/api/files/favorites", json={"target": "pc-1", "path": "C:\\Users\\s\\사진"}, headers=owner)
    again = client.post("/api/files/favorites", json={"target": "server", "path": "/Users/s/Documents"}, headers=owner).json()
    assert [(f["target"], f["path"]) for f in again["favorites"]] == [("server", "/Users/s/Documents"), ("pc-1", "C:\\Users\\s\\사진")]
    assert again["favorites"][0]["added_at"].endswith("Z")
    left = client.request("DELETE", "/api/files/favorites", params={"target": "server", "path": "/Users/s/Documents"}, headers=owner).json()
    assert [f["target"] for f in left["favorites"]] == ["pc-1"]
    # 다른 기기(다른 로그인)에서 열어도 같은 목록
    assert client.get("/api/files/home", headers=login(client, OWNER)).json()["favorites"] == left["favorites"]


def test_recent_moves_to_top_and_keeps_20(client):
    owner = login(client, OWNER)
    for i in range(23):
        client.post("/api/files/recent", json={"target": "server", "path": f"/a/{i}.txt", "name": f"{i}.txt"}, headers=owner)
    data = client.post("/api/files/recent", json={"target": "server", "path": "/a/5.txt", "name": "5.txt"}, headers=owner).json()
    names = [r["name"] for r in data["recent"]]
    assert len(names) == files_router.RECENT_MAX == 20
    assert names[0] == "5.txt" and names.count("5.txt") == 1
    assert "0.txt" not in names and "22.txt" in names
    gone = client.request("DELETE", "/api/files/recent", params={"target": "server", "path": "/a/22.txt"}, headers=owner).json()
    assert "22.txt" not in [r["name"] for r in gone["recent"]]
    with client.app.state.db.open() as s:  # 표에도 20개를 넘게 남기지 않는다
        from moonlet_server.models import FileRecent
        assert s.query(FileRecent).count() == 19


def test_owner_only(client):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")
    assert client.get("/api/files/home", headers=kid).json()["error"] == "not_owner"
    assert client.post("/api/files/favorites", json={"target": "server", "path": "/x"}, headers=kid).json()["error"] == "not_owner"
    assert client.post("/api/files/recent", json={"target": "server", "path": "/x", "name": "x"}, headers=kid).json()["error"] == "not_owner"
    assert client.get("/api/files/home").status_code == 401
