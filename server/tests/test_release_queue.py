"""배포 대기 변경과 '지금 배포'(LEADER-533). 진짜 git 저장소 둘(원격 + 운영 배포 클론 흉내)로 시험한다."""

import subprocess

import pytest
from fastapi.testclient import TestClient

from moonlet_server import tf
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.push import NullPushSender
from moonlet_server.release_queue import ReleaseQueue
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


def _flush(client, headers):
    return client.post("/api/ui/action", json={"route": "home/deploy", "params": {}, "action": "flush"}, headers=headers)


def test_waiting_list_for_everyone_and_flush_button_only_for_owner(app_env):
    client, owner, family, sent = app_env
    for headers in (owner, family):
        nodes = list(_walk(_screen(client, headers)["body"]))
        assert "배포를 기다리는 변경" in [n.get("title") for n in nodes if n.get("type") == "section"]
        items = [n for n in nodes if n.get("type") == "list_item" and "머지" in (n.get("overline") or "")]
        assert [i["headline"] for i in items] == ["Android만 고침 (#5)", "공통 화면 고침 (#4)", "이미 배포된 것보다 앞선 변경"]
        assert items[1]["overline"].endswith("머지 · Android · 데스크톱(Mac) · 데스크톱(Windows)")
    buttons = lambda h: [n for n in _walk(_screen(client, h)["body"]) if n.get("type") == "button"]
    assert buttons(family) == []
    [btn] = buttons(owner)
    assert btn["label"] == "지금 배포" and btn["action"]["name"] == "flush" and "강제 업데이트는 아니에요" in btn["action"]["confirm"]

    # 가족은 버튼이 없고, 직접 불러도 거절
    assert _flush(client, family).status_code == 400 and sent == []

    # 집주인: moonlet tf 루트에 지시 한 번 — 대기 변경을 싣고, 강제 업데이트 아님을 밝힌다
    r = _flush(client, owner)
    assert r.status_code == 200 and r.json()["effects"][0]["message"] == "배포를 요청했어요(LEADER-901)"
    [(node, who, text, priority)] = sent
    assert (node, who, priority) == ("moonlet:/", OWNER, "P1")
    assert "release_app" in text and "--mandatory) 아님" in text and "공통 화면 고침 (#4)" in text

    # 두 번 누르면 다시 보내지 않고, 화면은 버튼 대신 요청했다고 보인다
    assert _flush(client, owner).status_code == 400 and len(sent) == 1
    nodes = list(_walk(_screen(client, owner)["body"]))
    assert not [n for n in nodes if n.get("type") == "button"]
    assert any("배포를 요청했어요(LEADER-901)" in (n.get("text") or "") for n in nodes)


def test_no_flush_when_nothing_waits(app_env, repos):
    client, owner, _, sent = app_env
    dev, _ = repos
    for app in ("android", "desktop"):
        commit(dev, f"client/apps/{app}/version.properties", f"{app} 게시")
    git(dev, "push", "-q", "origin", "main")
    client.app.state.release_queue._fetched_at = 0
    nodes = list(_walk(_screen(client, owner)["body"]))
    assert "배포를 기다리는 변경이 없어요" in [n.get("headline") for n in nodes]
    assert not [n for n in nodes if n.get("type") == "button"]
    assert _flush(client, owner).status_code == 400 and sent == []
