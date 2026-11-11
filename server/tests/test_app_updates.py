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
        release_lock_dir=str(tmp_path / "locks"),  # 운영 잠금 폴더를 읽지 않게(#442)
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


def _deploy(client, headers):
    data = client.post("/api/ui/screen", json={"route": "home/deploy", "params": {}},
                       headers=login(client, OWNER) | {"X-Moonlet-UI": "7"} | headers).json()
    assert data["title"] == "배포 상태"
    return [n for n in _walk(data["body"]) if n.get("type") == "list_item"]


def test_deploy_status_compares_this_device_with_latest(env):
    """배포 상태(LEADER-533): 플랫폼마다 latest.json의 버전·배포 시각·변경 내용, 이 기기와 비교해 최신/업데이트 있음."""
    client, store, tmp = env
    store.publish("android", fake_apk(tmp, b"a52"), version_code=52, version_name="0.1.51", notes="옛것")
    store.publish("android", fake_apk(tmp, b"a53"), version_code=53, version_name="0.1.52", notes="그리핀 대화창을 다듬었어요.")
    store.publish("desktop", fake_apk(tmp, b"d45"), version_code=45, version_name="1.0.44", notes="Mac 창을 다듬었어요.")
    # 운영처럼 Windows는 Mac보다 한 버전 뒤(2026-11-06 운영 latest.json: desktop 45 · windows 44)
    store.publish("windows", fake_apk(tmp, b"w44"), version_code=44, version_name="1.0.43", notes="알림을 고쳤어요")

    rows = _deploy(client, {"X-Moonlet-Client": "android/52/dev-1"})
    device, platforms = rows[0], [r for r in rows[1:] if r["headline"] != "지난 버전"]
    assert device["headline"] == "Android 0.1.51"
    assert device["trailing"]["label"] == "업데이트 있음" and "0.1.52" in device["supporting"]
    assert [p["headline"] for p in platforms] == ["Android 0.1.52", "데스크톱(Mac) 1.0.44", "데스크톱(Windows) 1.0.43"]
    assert platforms[0]["supporting"] == "그리핀 대화창을 다듬었어요." and platforms[0]["overline"].endswith(" 배포")
    assert platforms[0]["trailing"]["label"] == "이 기기" and "trailing" not in platforms[1]

    assert _deploy(client, {"X-Moonlet-Client": "android/53/dev-1"})[0]["trailing"]["label"] == "최신"
    # Windows 앱 1.0.43은 Windows 최신이다 — Mac 1.0.44와 비교하지 않는다
    win = _deploy(client, {"X-Moonlet-Client": "desktop/44/dev-2", "X-Moonlet-Release": "windows"})
    assert (win[0]["headline"], win[0]["trailing"]["label"]) == ("데스크톱(Windows) 1.0.43", "최신")
    assert [r for r in win[1:] if r["headline"] != "지난 버전"][2]["trailing"]["label"] == "이 기기"
    mac = _deploy(client, {"X-Moonlet-Client": "desktop/44/dev-3", "X-Moonlet-Release": "desktop"})
    assert mac[0]["trailing"]["label"] == "업데이트 있음"
    # X-Moonlet-Release 전 데스크톱 앱: 어느 쪽인지 몰라 둘 다 이상일 때만 최신
    assert _deploy(client, {"X-Moonlet-Client": "desktop/44/dev-3"})[0]["trailing"]["label"] == "확인 못 함"
    assert _deploy(client, {"X-Moonlet-Client": "desktop/45/dev-3"})[0]["trailing"]["label"] == "최신"
    # 앱 안 업데이트가 없는 기기(웹·iOS)·헤더 없음은 비교하지 않고 플랫폼 줄만
    for h in ({"X-Moonlet-Client": "web//dev-4"}, {}):
        rows = _deploy(client, h)
        assert rows[0]["headline"] == "이 기기는 앱 안 업데이트를 쓰지 않아요" and len(rows) == 7  # 플랫폼마다 머리 줄 · 지난 버전


def test_version_rows_open_full_notes_sheet_and_past_versions(env):
    """버전 줄을 누르면 그 버전 변경 내용 전문 시트, '지난 버전'은 그 플랫폼 업데이트 기록(집주인 지시 LEADER-751)."""
    client, store, tmp = env
    long_note = "그리핀 대화창을 다듬었어요. " * 30  # 목록 줄(2줄)에서 잘리는 길이
    store.publish("android", fake_apk(tmp, b"a1"), version_code=78, version_name="0.1.77", notes="옛 안드로이드")
    store.publish("android", fake_apk(tmp, b"a2"), version_code=79, version_name="0.1.78", notes=long_note)
    store.publish("windows", fake_apk(tmp, b"w"), version_code=50, version_name="1.0.49", notes="윈도우 창을 고쳤어요.")

    rows = _deploy(client, {"X-Moonlet-Client": "android/78/dev-1"})
    by = {r["headline"]: r for r in rows}
    head = rows[1]
    assert head["headline"] == "Android 0.1.78" and head["action"]["type"] == "sheet"
    assert head["action"]["title"] == "Android 0.1.78"
    body = head["action"]["body"]
    assert body[-1]["text"] == long_note.strip() and "max_lines" not in body[-1]  # 자르지 않은 전문
    assert body[0]["text"].endswith(" 배포")
    # '지난 버전': android는 android, windows는 desktop(업데이트 기록이 Mac·Windows를 '데스크톱' 하나로 합친다)
    past = [r["action"] for r in rows if r["headline"] == "지난 버전"]
    assert past == [{"type": "navigate", "route": "home/releases", "params": {"platform": "android"}},
                    {"type": "navigate", "route": "home/releases", "params": {"platform": "desktop"}}]
    assert "action" not in by["데스크톱(Mac)"]  # 게시된 버전이 없으면 시트·'지난 버전' 없음
    # '이 기기'(0.1.77) 줄도 그 버전 노트
    assert rows[0]["headline"] == "Android 0.1.77" and rows[0]["action"]["body"][-1]["text"] == "옛 안드로이드"
    # 기록에 없는 버전이면 누를 곳 없음
    assert "action" not in _deploy(client, {"X-Moonlet-Client": "android/3/dev-1"})[0]

    def releases(params):
        data = client.post("/api/ui/screen", json={"route": "home/releases", "params": params},
                           headers=login(client, OWNER) | {"X-Moonlet-UI": "12"}).json()
        return data["title"], [n for n in _walk(data["body"]) if n.get("type") == "list_item"]

    title, items = releases({"platform": "android"})
    assert title == "Android 업데이트 기록"
    assert items and all(i["supporting"].startswith("Android ") and "데스크톱" not in i["supporting"] for i in items)
    newest = next(i for i in items if i["supporting"] == "Android 0.1.78")
    today = datetime.now(KST)
    assert newest["action"]["type"] == "sheet" and newest["action"]["title"] == f"{today.month}월 {today.day}일 업데이트"
    assert newest["action"]["body"][-1]["text"] == long_note.strip()
    assert newest["action"]["body"][0]["text"] == "Android 0.1.78"
    assert all(i["action"]["type"] == "sheet" for i in items)
    title, items = releases({"platform": "desktop"})
    assert title == "데스크톱 업데이트 기록" and items[0]["supporting"] == "데스크톱 1.0.49"
    assert all("Android" not in i["supporting"] for i in items)
    title, items = releases({"platform": "ios"})  # 모르는 값은 전체
    assert title == "업데이트 기록" and {"Android", "데스크톱"} <= {i["supporting"].split()[0] for i in items}


def test_deploy_status_without_any_release(env):
    client, _, _ = env
    rows = _deploy(client, {"X-Moonlet-Client": "android/3/dev-1"})
    assert rows[0]["trailing"]["label"] == "확인 못 함"
    assert [r["supporting"] for r in rows[1:]] == ["아직 배포된 버전이 없어요"] * 3


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
