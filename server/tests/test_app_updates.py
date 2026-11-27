import hashlib
import json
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


def test_latest_carries_signature_and_old_manifest_reads_empty(env):
    # 데스크톱 서명(issue #826): 게시 때 붙인 서명을 그대로 내려 준다. 서명 칸이 없는 옛 latest.json도 읽힌다.
    client, store, tmp = env
    headers = login(client, OWNER)
    store.publish("windows", fake_apk(tmp, b"w"), version_code=2, version_name="1.0.1", signer=lambda p, c, h: f"sig:{p}:{c}")
    assert client.get("/api/app/windows/latest", headers=headers).json()["signature"] == "sig:windows:2"
    manifest = store.root / "windows" / "latest.json"
    old = json.loads(manifest.read_text())
    del old["signature"]
    manifest.write_text(json.dumps(old))
    assert client.get("/api/app/windows/latest", headers=headers).json()["signature"] == ""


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


LONG = ("그리핀 대화창을 다듬었어요. " * 12).strip()  # 줄에서는 두 줄로 잘리는 길이


def _screen(client, route, **params):
    return client.post("/api/ui/screen", json={"route": route, "params": params},
                       headers=login(client, OWNER) | {"X-Moonlet-UI": "7"})


def test_release_rows_and_deploy_heads_open_version_detail(env):
    """LEADER-752: 업데이트 기록 줄·배포 상태 플랫폼 줄을 누르면 같은 버전 상세로 간다. 묶인 줄은 첫(최신순으로 먼저 온) 버전으로."""
    client, store, tmp = env
    for platform, code, name in (("android", 79, "0.1.78"), ("desktop", 80, "1.0.79"), ("windows", 80, "1.0.79")):
        store.publish(platform, fake_apk(tmp, platform.encode()), version_code=code, version_name=name, notes=LONG)

    rows = [n for n in _walk(_screen(client, "home/releases").json()["body"]) if n.get("type") == "list_item"]
    assert rows[0]["supporting"] == "Android 0.1.78 · 데스크톱 1.0.79"
    assert rows[0]["action"] == {"type": "navigate", "route": "home/releases/version",
                                 "params": {"platform": "android", "version": "0.1.78"}}
    assert all(r["action"]["route"] == "home/releases/version" for r in rows)  # 옛 기록 줄도
    old = rows[-1]["action"]["params"]  # 옛 기록(PAST_RELEASES) 10월 29일 Android 0.1.6 · 데스크톱 1.0.5
    assert old == {"platform": "android", "version": "0.1.6"}
    assert _screen(client, "home/releases/version", **old).status_code == 200

    heads = _deploy(client, {})[1:]
    assert [h["action"]["params"] for h in heads] == [{"platform": "android", "version": "0.1.78"},
                                                       {"platform": "desktop", "version": "1.0.79"},
                                                       {"platform": "windows", "version": "1.0.79"}]
    assert heads[0]["action"]["route"] == "home/releases/version"


def test_version_detail_shows_full_notes_and_versions_released_together(env):
    client, store, tmp = env
    for platform, code, name in (("android", 79, "0.1.78"), ("desktop", 80, "1.0.79")):
        store.publish(platform, fake_apk(tmp, platform.encode()), version_code=code, version_name=name, notes=LONG)

    data = _screen(client, "home/releases/version", platform="android", version="0.1.78").json()
    assert data["title"] == "Android 0.1.78"
    rows = [n for n in _walk(data["body"]) if n.get("type") == "list_item"]
    assert [r["headline"] for r in rows] == ["Android 0.1.78", "데스크톱 1.0.79"]  # 연 버전이 먼저
    assert all(r["supporting"].endswith(" 배포") and "월 " in r["supporting"] for r in rows)
    body = [n for n in _walk(data["body"]) if n.get("type") == "text"]
    # 자르지 않은 전문, 그 아래 들어간 변경(이 시험엔 저장소가 없어 기록 없음 — LEADER-970)
    assert [(t["text"], t.get("max_lines")) for t in body] == [(LONG, None), ("기록 없음 — 변경 목록을 남기기 전에 나온 버전이에요", None)]
    assert [n["title"] for n in data["body"] if n.get("type") == "section"] == ["바뀐 것", "들어간 변경"]
    # Windows 줄에서 들어와도 같은 데스크톱 기록(제목 '데스크톱 …')
    win = _screen(client, "home/releases/version", platform="windows", version="1.0.79").json()
    assert win["title"] == "데스크톱 1.0.79"
    assert [n["headline"] for n in _walk(win["body"]) if n.get("type") == "list_item"] == ["데스크톱 1.0.79", "Android 0.1.78"]

    for params in ({"platform": "android", "version": "9.9.9"}, {"platform": "ios", "version": "0.1.78"}, {}):
        r = _screen(client, "home/releases/version", **params)
        assert r.status_code == 400 and r.json()["detail"] == "이 버전의 기록을 찾지 못했어요"


def test_deploy_head_without_notes_has_no_action(env):
    client, store, tmp = env
    store.publish("android", fake_apk(tmp, b"a"), version_code=39, version_name="0.1.38", notes="")
    heads = _deploy(client, {})[1:]
    assert all("action" not in h for h in heads)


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
    device, platforms = rows[0], rows[1:]
    assert device["headline"] == "Android 0.1.51"
    assert device["trailing"]["label"] == "업데이트 있음" and "0.1.52" in device["supporting"]
    assert [p["headline"] for p in platforms] == ["Android 0.1.52", "데스크톱(Mac) 1.0.44", "데스크톱(Windows) 1.0.43"]
    assert platforms[0]["supporting"] == "그리핀 대화창을 다듬었어요." and platforms[0]["overline"].endswith(" 배포")
    assert platforms[0]["trailing"]["label"] == "이 기기" and "trailing" not in platforms[1]

    assert _deploy(client, {"X-Moonlet-Client": "android/53/dev-1"})[0]["trailing"]["label"] == "최신"
    # Windows 앱 1.0.43은 Windows 최신이다 — Mac 1.0.44와 비교하지 않는다
    win = _deploy(client, {"X-Moonlet-Client": "desktop/44/dev-2", "X-Moonlet-Release": "windows"})
    assert (win[0]["headline"], win[0]["trailing"]["label"]) == ("데스크톱(Windows) 1.0.43", "최신")
    assert win[3]["trailing"]["label"] == "이 기기"
    mac = _deploy(client, {"X-Moonlet-Client": "desktop/44/dev-3", "X-Moonlet-Release": "desktop"})
    assert mac[0]["trailing"]["label"] == "업데이트 있음"
    # X-Moonlet-Release 전 데스크톱 앱: 어느 쪽인지 몰라 둘 다 이상일 때만 최신
    assert _deploy(client, {"X-Moonlet-Client": "desktop/44/dev-3"})[0]["trailing"]["label"] == "확인 못 함"
    assert _deploy(client, {"X-Moonlet-Client": "desktop/45/dev-3"})[0]["trailing"]["label"] == "최신"
    # 앱 안 업데이트가 없는 기기(웹·iOS)·헤더 없음은 비교하지 않고 플랫폼 줄만
    for h in ({"X-Moonlet-Client": "web//dev-4"}, {}):
        rows = _deploy(client, h)
        assert rows[0]["headline"] == "이 기기는 앱 안 업데이트를 쓰지 않아요" and len(rows) == 4


def test_deploy_status_without_any_release(env):
    client, _, _ = env
    rows = _deploy(client, {"X-Moonlet-Client": "android/3/dev-1"})
    assert rows[0]["trailing"]["label"] == "확인 못 함"
    assert [r["supporting"] for r in rows[1:]] == ["아직 배포된 버전이 없어요"] * 3


@pytest.mark.parametrize("platform", ["android", "desktop", "windows"])
def test_release_notes_range_newest_first_without_blank(env, platform):
    # 업데이트 뒤 첫 실행 팝업(LEADER-1159): after < code <= upto, 최신순, 빈 노트 뺌, after 버전 이름도 함께.
    client, store, tmp = env
    headers = login(client, OWNER)
    for code, notes in [(118, "옛 변경"), (119, "사진 첫 화면이 빨라졌어요"), (120, "  "), (121, "알림이 두 번 오던 것을 고쳤어요"),
                        (122, "업데이트 뒤 바뀐 점을 보여 줘요"), (123, "아직 안 받은 버전")]:
        store.publish(platform, fake_apk(tmp, str(code).encode()), version_code=code, version_name=f"0.1.{code}", notes=notes)
    data = client.get(f"/api/app/{platform}/notes", params={"after": 118, "upto": 122}, headers=headers).json()
    assert data["from_version_name"] == "0.1.118"
    assert [(i["version_code"], i["notes"]) for i in data["items"]] == [
        (122, "업데이트 뒤 바뀐 점을 보여 줘요"), (121, "알림이 두 번 오던 것을 고쳤어요"), (119, "사진 첫 화면이 빨라졌어요")]
    item = data["items"][0]
    at = datetime.fromisoformat(store.latest(platform).published_at).astimezone(KST)
    assert item["version_name"] == "0.1.122" and item["date"] == f"{at.month}월 {at.day}일"
    # 처음 들어간 기기(기록 없음): 지금 버전 하나만, after 버전은 기록에 없어 이름 없음
    one = client.get(f"/api/app/{platform}/notes", params={"after": 121, "upto": 122}, headers=headers).json()
    assert [i["version_code"] for i in one["items"]] == [122]
    none = client.get(f"/api/app/{platform}/notes", params={"after": 1, "upto": 1}, headers=headers).json()
    assert none == {"from_version_name": None, "items": []}


def test_release_notes_needs_login_and_known_platform(env):
    client, _, _ = env
    assert client.get("/api/app/android/notes", params={"after": 1, "upto": 2}).status_code == 401
    assert client.get("/api/app/ios/notes", params={"after": 1, "upto": 2}, headers=login(client, OWNER)).status_code == 404


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
