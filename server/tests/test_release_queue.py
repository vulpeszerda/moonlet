"""배포 대기 변경과 '지금 배포'(LEADER-533). 진짜 git 저장소 둘(원격 + 운영 배포 클론 흉내)로 시험한다."""

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from moonlet_server import tf
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.push import NullPushSender
from moonlet_server.release_queue import ReleaseQueue
from moonlet_server.releases import ReleaseStore
from moonlet_server.security import GoogleIdentity

OWNER = "owner@example.com"
FAMILY = "kid@example.com"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def commit(repo, path, subject):
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f.read_text() + "x\n" if f.exists() else "x\n")
    git(repo, "add", path)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", subject)


@pytest.fixture
def repos(tmp_path):
    """origin(원격) ← dev(머지하는 쪽), deploy(운영 배포 클론 — 서버 반영 때만 pull해 origin/main이 뒤처진다)."""
    origin, dev, deploy = tmp_path / "origin.git", tmp_path / "dev", tmp_path / "deploy"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(dev))
    git(dev, "checkout", "-q", "-b", "main")
    commit(dev, "client/apps/android/version.properties", "Android 0.1.1 게시 (#1)")
    commit(dev, "client/apps/desktop/version.properties", "데스크톱 1.0.1 게시 (#2)")
    commit(dev, "client/shared/ui/A.kt", "이미 배포된 것보다 앞선 변경")  # 아래에서 다시 게시해 빠진다
    commit(dev, "client/apps/android/version.properties", "Android 0.1.2 게시 (#3)")
    git(dev, "push", "-q", "origin", "main")
    git(tmp_path, "clone", "-q", str(origin), str(deploy))
    # 배포 클론을 뜬 뒤의 머지들 — fetch해야 보인다
    commit(dev, "client/shared/ui/B.kt", "공통 화면 고침 (#4)")
    commit(dev, "client/apps/android/src/main/C.kt", "Android만 고침 (#5)")
    commit(dev, "client/shared/ui/src/jvmTest/T.kt", "시험만 고침 (#6)")
    commit(dev, "server/S.py", "서버만 고침 (#7)")
    git(dev, "push", "-q", "origin", "main")
    return dev, deploy


def test_pending_fetches_and_counts_client_changes_since_last_release(repos):
    dev, deploy = repos
    q = ReleaseQueue(str(deploy))
    got = q.pending()
    assert got.fetched
    # Android: 0.1.2 게시 뒤 #4·#5, 데스크톱(Mac·Windows 모두 1.0.1): 1.0.1 게시 뒤 '앞선 변경'·#4. 시험·서버만 바꾼 것은 없다
    assert [(c.subject, c.apps) for c in got.changes] == [
        ("Android만 고침 (#5)", ("android",)),
        ("공통 화면 고침 (#4)", ("android", "desktop", "windows")),
        ("이미 배포된 것보다 앞선 변경", ("desktop", "windows")),
    ]
    # 배포 클론의 작업 트리·브랜치는 그대로(fetch만)
    assert git(deploy, "rev-parse", "HEAD") != git(deploy, "rev-parse", "origin/main")
    assert not git(deploy, "status", "--porcelain")

    # 데스크톱 게시 뒤에는 데스크톱 대기가 없다 — 60초 안이라 fetch는 다시 안 하지만, 다음 열기에서 맞는다
    commit(dev, "client/apps/desktop/version.properties", "데스크톱 1.0.2 게시 (#8)")
    git(dev, "push", "-q", "origin", "main")
    q._fetched_at = 0
    assert [c.apps for c in q.pending().changes] == [("android",), ("android",)]


def test_mac_and_windows_are_released_separately(repos):
    """LEADER-551: Windows 버전 파일을 만든 뒤로는 Mac 게시가 Windows 대기를 지우지 않고, 그 반대도 같다."""
    dev, deploy = repos
    q = ReleaseQueue(str(deploy))
    push = lambda: (git(dev, "push", "-q", "origin", "main"), setattr(q, "_fetched_at", 0))
    desktop = lambda: [c.subject for c in q.pending().changes if "desktop" in c.apps]
    windows = lambda: [c.subject for c in q.pending().changes if "windows" in c.apps]

    # 나누는 커밋(Windows 파일을 만듦)은 게시가 아니다 — Windows는 나누기 전 함께 쓰던 1.0.1 게시부터 센다
    commit(dev, "client/apps/desktop/version-windows.properties", "Mac·Windows 배포 나누기 (#8)")
    push()
    assert windows() == desktop() == ["공통 화면 고침 (#4)", "이미 배포된 것보다 앞선 변경"]

    # Mac만 게시(Windows 빌드 실패) — Windows 대기는 남는다
    commit(dev, "client/apps/desktop/version.properties", "데스크톱 Mac 1.0.2 게시 (#9)")
    push()
    assert desktop() == [] and windows() == ["공통 화면 고침 (#4)", "이미 배포된 것보다 앞선 변경"]

    # 새 데스크톱 변경 뒤 Windows만 게시 — 이번엔 Mac 대기만 남는다
    commit(dev, "client/apps/desktop/src/main/D.kt", "데스크톱 고침 (#10)")
    commit(dev, "client/apps/desktop/version-windows.properties", "데스크톱 Windows 1.0.2 게시 (#11)")
    push()
    assert desktop() == ["데스크톱 고침 (#10)"] and windows() == []


def test_pending_without_network_uses_last_known_main(repos, tmp_path):
    _, deploy = repos
    git(deploy, "remote", "set-url", "origin", str(tmp_path / "없는곳.git"))
    got = ReleaseQueue(str(deploy)).pending()
    # 배포 클론이 아는 main은 0.1.2 게시까지 — 그 뒤 머지(#4·#5)는 모르고 데스크톱 대기 하나만
    assert not got.fetched and [c.subject for c in got.changes] == ["이미 배포된 것보다 앞선 변경"]
    assert ReleaseQueue("").pending() is None
    assert ReleaseQueue(str(tmp_path / "없는-저장소")).pending() is None


class FakeGoogle:
    def verify(self, token: str) -> GoogleIdentity:
        return GoogleIdentity(email=token.removeprefix("valid:"), name=None, picture=None)


def login(client, email):
    r = client.post("/api/auth/google", json={"id_token": f"valid:{email}"})
    return {"Authorization": f"Bearer {r.json()['access_token']}", "X-Moonlet-UI": "13"}


@pytest.fixture
def app_env(repos, tmp_path, monkeypatch):
    _, deploy = repos
    settings = Settings(_env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", releases_dir=str(tmp_path / "releases"),
                        release_repo=str(deploy), tf_watch=False)
    node = tf.Node(id=settings.cc_tf_node, path=str(tmp_path), parent="", cli="tf", pid=0, state="", alive_at=0, beat=30)
    monkeypatch.setattr(tf, "load_nodes", lambda s: [node])
    sent = []
    with TestClient(create_app(settings, FakeGoogle(), NullPushSender())) as client:
        def fake_send(n, user, text, priority, refs, attach=()):
            sent.append((n.id, user.email, text, priority))
            return {"id": f"LEADER-{900 + len(sent)}"}
        monkeypatch.setattr(client.app.state.tf, "send", fake_send)
        owner = login(client, OWNER)
        client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
        yield client, owner, login(client, FAMILY), sent


def _screen(client, headers):
    return client.post("/api/ui/screen", json={"route": "home/deploy", "params": {}}, headers=headers).json()


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)


def _action(client, headers, name, platform, **form):
    return client.post("/api/ui/action", json={"route": "home/deploy", "params": {}, "action": name,
                                               "args": {"platform": platform}, "form": form}, headers=headers)


def _flush(client, headers, platform="android"):
    return _action(client, headers, "flush", platform)


def _sections(client, headers) -> dict[str, list]:
    """화면을 플랫폼 묶음(section 제목)별로 — 묶음 안 노드 전부(카드 안까지). '이 기기' 묶음은 뺀다."""
    out, cur = {}, None
    for n in _screen(client, headers)["body"]:
        if n.get("type") == "section":
            cur = out.setdefault(n["title"], [])
        elif cur is not None:
            cur.extend(_walk(n))
    out.pop("이 기기", None)
    assert list(out) == ["Android", "데스크톱(Mac)", "데스크톱(Windows)"]
    return out


def _waiting(nodes):
    return [n["headline"] for n in nodes if n.get("type") == "list_item" and "머지" in (n.get("overline") or "")]


def _store(client):
    return ReleaseStore(client.app.state.settings.releases_dir)


def test_waiting_is_split_by_platform_and_buttons_only_for_owner(app_env):
    """LEADER-551: 줄마다 아직 안 나간 플랫폼 묶음에만 나온다. Android에 나간 '앞선 변경'은 Android 묶음에 없다."""
    client, owner, family, sent = app_env
    for headers in (owner, family):
        s = _sections(client, headers)
        assert _waiting(s["Android"]) == ["Android만 고침 (#5)", "공통 화면 고침 (#4)"]
        assert _waiting(s["데스크톱(Mac)"]) == _waiting(s["데스크톱(Windows)"]) == ["공통 화면 고침 (#4)", "이미 배포된 것보다 앞선 변경"]
    controls = lambda h: [n for g in _sections(client, h).values() for n in g if n.get("type") in ("button", "switch")]
    assert controls(family) == []
    owner_controls = controls(owner)
    assert [(n["type"], n.get("label")) for n in owner_controls] == [
        ("switch", "강제 업데이트(--mandatory)로 배포"), ("button", "지금 배포")] * 3
    buttons = [n for n in owner_controls if n["type"] == "button"]
    assert [b["action"]["args"]["platform"] for b in buttons] == ["android", "desktop", "windows"]
    assert all("강제 업데이트는 아니에요" in b["action"]["confirm"] for b in buttons)
    assert all(n["value"] is False for n in owner_controls if n["type"] == "switch")  # 기본은 꺼짐

    # 가족은 버튼이 없고, 직접 불러도 거절
    assert _flush(client, family).status_code == 400 and sent == []
    assert _action(client, family, "force", "android", force_android=True).status_code == 400


def test_flush_is_per_platform(app_env):
    client, owner, _, sent = app_env
    r = _flush(client, owner, "android")
    assert r.status_code == 200 and r.json()["effects"][0]["message"] == "Android 배포를 요청했어요(LEADER-901)"
    [(node, who, text, priority)] = sent
    assert (node, who, priority) == ("moonlet:/", OWNER, "P1")
    # 그 플랫폼만, 그 플랫폼 대기 변경만, 강제 업데이트 아님
    assert 'release_app, target "android"' in text and "강제 업데이트(--mandatory): 아니요" in text
    assert "Android만 고침 (#5)" in text and "앞선 변경" not in text

    # 같은 플랫폼은 다시 안 보내지만 다른 플랫폼은 따로 보낼 수 있다
    assert _flush(client, owner, "android").status_code == 400 and len(sent) == 1
    s = _sections(client, owner)
    assert not [n for n in s["Android"] if n.get("type") == "button"]
    assert "배포를 요청했어요" in [n.get("headline") for n in s["Android"]]
    assert [n["label"] for n in s["데스크톱(Windows)"] if n.get("type") == "button"] == ["지금 배포"]
    assert _flush(client, owner, "windows").status_code == 200 and 'target "windows"' in sent[1][2]

    # 배포가 시작되면(스크립트가 status를 남김) '요청함' 대신 '배포 중'
    _store(client).set_status("android", "building", "0.1.3")
    s = _sections(client, owner)
    assert "0.1.3 배포 중" in [n.get("headline") for n in s["Android"]]
    assert "배포를 요청했어요" not in [n.get("headline") for n in s["Android"]]
    assert _flush(client, owner, "android").status_code == 400 and len(sent) == 2
    assert _flush(client, owner, "linux").status_code == 400


def test_mandatory_switch_changes_confirm_and_ticket(app_env):
    client, owner, _, sent = app_env
    assert _action(client, owner, "force", "desktop", force_desktop=True).status_code == 200
    s = _sections(client, owner)
    [sw] = [n for n in s["데스크톱(Mac)"] if n.get("type") == "switch"]
    [btn] = [n for n in s["데스크톱(Mac)"] if n.get("type") == "button"]
    assert sw["value"] is True and "강제 업데이트가 걸려요" in btn["action"]["confirm"]
    # 다른 플랫폼은 그대로 꺼짐
    assert [n["value"] for n in s["Android"] if n.get("type") == "switch"] == [False]

    assert _flush(client, owner, "desktop").status_code == 200
    assert "강제 업데이트(--mandatory): 예" in sent[0][2] and "사람 승인" in sent[0][2]
    assert client.app.state.release_queue.forced == set()  # 한 번 쓰면 다시 꺼진다
    assert any("강제 업데이트" in (n.get("supporting") or "") for n in _sections(client, owner)["데스크톱(Mac)"])

    # 껐다 켜기: 끄면 보통 배포
    _action(client, owner, "force", "windows", force_windows=True)
    _action(client, owner, "force", "windows", force_windows=False)
    assert _flush(client, owner, "windows").status_code == 200 and "아니요" in sent[1][2]


def test_failed_and_stale_show_reason_and_retry(app_env):
    client, owner, family, sent = app_env
    store = _store(client)
    store.set_status("windows", "failed", "1.0.2", "Windows 빌드 실패: https://github.com/x/actions/runs/1")
    s = _sections(client, family)
    [row] = [n for n in s["데스크톱(Windows)"] if n.get("headline") == "1.0.2 배포 실패"]
    assert row["supporting"].startswith("Windows 빌드 실패") and row["trailing"]["label"] == "실패"
    assert [n["label"] for n in _sections(client, owner)["데스크톱(Windows)"] if n.get("type") == "button"] == ["다시 시도"]
    assert _flush(client, owner, "windows").status_code == 200
    assert "다시 시도예요. 지난 배포 1.0.2 실패: Windows 빌드 실패" in sent[0][2]

    # '배포 중'이 오래 그대로면 끊긴 것으로 보고 다시 시도할 수 있다
    st = store.set_status("android", "building", "0.1.3")
    path = Path(client.app.state.settings.releases_dir) / "android" / "status.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "at": "2020-01-01T00:00:00+00:00"}))
    assert st.state == "building"
    s = _sections(client, owner)
    assert "0.1.3 배포가 끊긴 것 같아요" in [n.get("headline") for n in s["Android"]]
    assert [n["label"] for n in s["Android"] if n.get("type") == "button"] == ["다시 시도"]

    # 게시에 성공하면 상태 기록이 지워진다
    apk = Path(client.app.state.settings.releases_dir).parent / "a.apk"
    apk.write_bytes(b"x")
    store.publish("android", apk, version_code=3, version_name="0.1.3")
    assert store.status("android") is None


def test_status_cli_writes_what_the_screen_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("MOONLET_RELEASES_DIR", str(tmp_path))
    from moonlet_server import config, release_status
    config.get_settings.cache_clear()
    try:
        assert release_status.main(["desktop", "failed", "--version-name", "1.0.46", "--reason", "macOS DMG 빌드 실패"]) == 0
    finally:
        config.get_settings.cache_clear()
    st = ReleaseStore(tmp_path).status("desktop")
    assert (st.state, st.version_name, st.reason) == ("failed", "1.0.46", "macOS DMG 빌드 실패")


@pytest.mark.parametrize("script", ["release-android.sh", "release-desktop.sh"])
def test_release_scripts_parse(script):
    """배포 스크립트는 운영 배포 때만 돌아 문법 오류를 늦게 안다 — 상태 기록을 더한 뒤 bash가 읽히는지만 본다."""
    path = Path(__file__).resolve().parents[2] / "scripts" / script
    assert subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True).returncode == 0


def test_no_flush_when_nothing_waits(app_env, repos):
    client, owner, _, sent = app_env
    dev, _ = repos
    for f in ("android/version.properties", "desktop/version.properties", "desktop/version-windows.properties"):
        commit(dev, f"client/apps/{f}", f"{f} 게시")
    git(dev, "push", "-q", "origin", "main")
    client.app.state.release_queue._fetched_at = 0
    s = _sections(client, owner)
    assert all(f"{p}에 배포를 기다리는 변경이 없어요" in [n.get("text") for n in s[p]] for p in s)
    assert not [n for g in s.values() for n in g if n.get("type") in ("button", "switch")]
    assert _flush(client, owner).status_code == 400 and sent == []
