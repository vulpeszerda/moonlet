import hashlib
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.push import NullPushSender
from moonlet_server.releases import ReleaseStore
from moonlet_server.security import GoogleIdentity
from moonlet_server.ui.screens.releases import KST

OWNER = "owner@example.com"


class FakeGoogle:
    def verify(self, token: str) -> GoogleIdentity:
        return GoogleIdentity(email=token.removeprefix("valid:"), name=None, picture=None)


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        _env_file=None,
        owner_email=OWNER,
        jwt_secret="test-secret-0123456789abcdef0123456789",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        releases_dir=str(tmp_path / "releases"),
    )
    with TestClient(create_app(settings, FakeGoogle(), NullPushSender())) as client:
        yield client, ReleaseStore(settings.releases_dir), tmp_path


def login(client, email):
    r = client.post("/api/auth/google", json={"id_token": f"valid:{email}"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def fake_apk(tmp_path, content: bytes):
    path = tmp_path / "app.apk"
    path.write_bytes(content)
    return path


def test_no_release_yet(env):
    client, _, _ = env
    assert client.get("/api/app/android/latest", headers=login(client, OWNER)).status_code == 404


def test_publish_then_latest_and_download(env):
    client, store, tmp = env
    store.publish("android", fake_apk(tmp, b"apk-v2"), version_code=2, version_name="0.1.1", notes="fix")
    headers = login(client, OWNER)

    latest = client.get("/api/app/android/latest", headers=headers).json()
    assert latest["version_code"] == 2
    assert latest["sha256"] == hashlib.sha256(b"apk-v2").hexdigest()

    r = client.get(latest["download_path"], headers=headers)
    assert r.status_code == 200 and r.content == b"apk-v2"
    assert r.headers["content-type"] == "application/vnd.android.package-archive"


def test_download_requires_login(env):
    client, store, tmp = env
    store.publish("android", fake_apk(tmp, b"x"), version_code=2, version_name="0.1.1")
    assert client.get("/api/app/android/download/2").status_code == 401


def test_version_must_increase(env):
    _, store, tmp = env
    store.publish("android", fake_apk(tmp, b"a"), version_code=3, version_name="0.1.2")
    with pytest.raises(ValueError):
        store.publish("android", fake_apk(tmp, b"b"), version_code=3, version_name="0.1.2")


def test_announce_is_captain_only_and_sends_update_message(env):
    client, store, tmp = env
    store.publish("android", fake_apk(tmp, b"a"), version_code=2, version_name="0.1.1", notes="새 기능")
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = login(client, "kid@example.com")

    assert client.post("/api/app/android/announce", headers=kid).status_code == 403
    assert client.post("/api/app/android/announce", headers=owner).status_code == 202
    inbox = client.get("/api/messages", headers=kid).json()
    assert inbox[0]["kind"] == "app_update" and "0.1.1" in inbox[0]["body"]


def test_desktop_release_public_download(env):
    client, store, tmp = env
    dmg = tmp / "Moonlet.dmg"
    dmg.write_bytes(b"dmg-v2")
    assert client.get("/download/desktop").status_code == 404  # 아직 게시본 없음
    store.publish("desktop", dmg, version_code=2, version_name="1.0.1")

    # 첫 설치용 공개 다운로드는 로그인 없이 최신본을 준다(데스크톱만).
    r = client.get("/download/desktop")
    assert r.status_code == 200 and r.content == b"dmg-v2"
    assert r.headers["content-type"] == "application/x-apple-diskimage"
    assert "Moonlet-1.0.1.dmg" in r.headers["content-disposition"]
    assert client.get("/download/android").status_code == 404

    latest = client.get("/api/app/desktop/latest", headers=login(client, OWNER)).json()
    assert latest["download_path"] == "/api/app/desktop/download/2"
    assert client.get(latest["download_path"], headers=login(client, OWNER)).content == b"dmg-v2"


def test_announce_reaches_only_that_platforms_devices(env):
    from sqlalchemy import select

    from moonlet_server.models import Delivery

    client, store, tmp = env
    dmg = tmp / "Moonlet.dmg"
    dmg.write_bytes(b"d")
    store.publish("desktop", dmg, version_code=2, version_name="1.0.1")
    owner = login(client, OWNER)
    for device_id, platform in (("phone-0001", "android"), ("mac-00001", "desktop")):
        body = {"device_id": device_id, "platform": platform}
        assert client.put("/api/devices", json=body, headers=owner).status_code == 204

    assert client.post("/api/app/desktop/announce", headers=owner).status_code == 202
    with client.app.state.db.open() as session:
        targets = set(session.scalars(select(Delivery.device_id)))
    assert targets == {"mac-00001"}
    assert client.get("/api/messages", headers=owner).json()[0]["title"] == "Moonlet 데스크톱 업데이트"


def test_windows_release_public_download_and_desktop_devices_announce(env):
    from sqlalchemy import select

    from moonlet_server.models import Delivery

    client, store, tmp = env
    msi = tmp / "Moonlet.msi"
    msi.write_bytes(b"msi-v2")
    store.publish("windows", msi, version_code=2, version_name="1.0.2")

    r = client.get("/download/windows")
    assert r.status_code == 200 and r.content == b"msi-v2"
    assert r.headers["content-type"] == "application/x-msi"
    assert "Moonlet-1.0.2.msi" in r.headers["content-disposition"]

    # Windows 앱도 기기 플랫폼은 desktop이므로 desktop 기기에 알림이 간다.
    owner = login(client, OWNER)
    for device_id, platform in (("phone-0001", "android"), ("win-00001", "desktop")):
        client.put("/api/devices", json={"device_id": device_id, "platform": platform}, headers=owner)
    assert client.post("/api/app/windows/announce", headers=owner).status_code == 202
    with client.app.state.db.open() as session:
        assert set(session.scalars(select(Delivery.device_id))) == {"win-00001"}


def test_history_keeps_every_publish_and_older_latest(env):
    _, store, tmp = env
    # history.jsonl이 생기기 전 게시본: latest.json만 있다
    store.publish("desktop", fake_apk(tmp, b"d"), version_code=38, version_name="1.0.37", notes="옛 문구")
    (store.root / "desktop" / "history.jsonl").unlink()
    assert [r.version_name for r in store.history("desktop")] == ["1.0.37"]

    store.publish("android", fake_apk(tmp, b"a"), version_code=37, version_name="0.1.36", notes="하나")
    store.publish("android", fake_apk(tmp, b"b"), version_code=38, version_name="0.1.37", notes="둘")
    assert [(r.version_name, r.notes) for r in store.history("android")] == [("0.1.36", "하나"), ("0.1.37", "둘")]
    assert store.history("windows") == []


def test_release_notes_screen_lists_newest_first_and_joins_platforms(env):
    from moonlet_server.release_history import PAST_RELEASES

    client, store, tmp = env
    note = "화면을 벗어나 취소된 요청이 네트워크 오류로 잘못 표시되던 문제를 고쳤어요."
    for platform, code, name in (("android", 37, "0.1.36"), ("desktop", 38, "1.0.37"), ("windows", 38, "1.0.37")):
        store.publish(platform, fake_apk(tmp, platform.encode()), version_code=code, version_name=name, notes=note)
    store.publish("android", fake_apk(tmp, b"x"), version_code=39, version_name="0.1.38", notes="")  # 문구 없는 게시는 뺀다

    data = client.post("/api/ui/screen", json={"route": "home/releases", "params": {}},
                       headers=login(client, OWNER) | {"X-Moonlet-UI": "7"}).json()
    assert data["title"] == "업데이트 기록"
    rows = [n for n in _walk(data["body"]) if n.get("type") == "list_item"]
    # 같은 문구로 낸 Android·데스크톱(macOS·Windows)은 한 줄(옛 기록과 같은 버전은 한 번만), 그다음은 옛 기록(최신순)
    assert (rows[0]["headline"], rows[0]["supporting"]) == (note, "Android 0.1.36 · 데스크톱 1.0.37")
    assert rows[1]["headline"].startswith("Claude 사용량 화면") and rows[1]["supporting"] == "데스크톱 1.0.34"
    assert rows[-1]["supporting"] == "Android 0.1.6 · 데스크톱 1.0.5"
    assert len(rows) == len({(at[:10], notes) for _, _, at, notes in PAST_RELEASES})
    sections = [n["title"] for n in data["body"] if n.get("type") == "section"]
    today = datetime.now(KST)
    assert sections[0] == f"{today.month}월 {today.day}일" and sections[-1] == "10월 29일"


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
