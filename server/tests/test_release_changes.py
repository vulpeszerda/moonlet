"""버전마다 들어간 변경(머지 제목 원문) — 게시 때 기록 · 지난 버전 다시 계산 · 버전 상세 화면(집주인 지시 LEADER-970).
진짜 git 저장소(원격 + 배포 클론 흉내)로 시험한다."""

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.push import NullPushSender
from moonlet_server.release_cli import record_changes
from moonlet_server.release_queue import ReleaseQueue, past_versions
from moonlet_server.releases import ReleaseStore
from moonlet_server.security import GoogleIdentity

OWNER = "owner@example.com"
ANDROID = "client/apps/android/version.properties"
MAC = "client/apps/desktop/version.properties"
WIN = "client/apps/desktop/version-windows.properties"
# 360dp에서 세 줄이 넘는 실제 머지 제목(#748)
LONG = "새 메뉴 '파일'(파일 탐색기) 클라이언트 — 기기 파일 명령과 파일 화면(AR-51·안 B) (#748)"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def commit(repo, path, subject, content=None):
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content if content is not None else (f.read_text() + "x\n" if f.exists() else "x\n"))
    git(repo, "add", path)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", subject)


def bump(repo, path, name, subject):
    commit(repo, path, subject, f"versionCode=1\nversionName={name}\n")


@pytest.fixture
def repos(tmp_path):
    """dev(머지하는 쪽·배포 스크립트가 빌드하는 체크아웃) → origin → deploy(운영 배포 클론)."""
    origin, dev, deploy = tmp_path / "origin.git", tmp_path / "dev", tmp_path / "deploy"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(dev))
    git(dev, "checkout", "-q", "-b", "main")
    commit(dev, "client/shared/ui/Z.kt", "아주 옛 변경 (#1)")
    bump(dev, ANDROID, "0.1.1", "Android 0.1.1 게시 (#2)")  # 가장 오래된 게시: 앞 기준이 없어 맞출 수 없다
    bump(dev, MAC, "1.0.1", "데스크톱 1.0.1 게시 (#3)")
    commit(dev, "client/shared/ui/A.kt", "공통 화면 고침 (#4)")
    commit(dev, "client/shared/ui/src/jvmTest/T.kt", "시험만 고침 (#5)")  # 앱에 안 실림
    commit(dev, "server/S.py", "서버만 고침 (#6)")  # 앱에 안 실림
    commit(dev, "client/apps/android/src/main/B.kt", LONG)
    bump(dev, ANDROID, "0.1.2", "Android 0.1.2 게시 (#7)")
    bump(dev, ANDROID, "0.1.3", "Android 0.1.3 게시 (#8)")  # 같은 코드 다시 게시: 0개
    commit(dev, WIN, "Mac·Windows 배포 나누기 (#9)", "versionCode=1\nversionName=1.0.1\n")  # 만든 커밋은 게시 아님
    commit(dev, "client/apps/desktop/src/main/D.kt", "데스크톱 고침 (#10)")
    bump(dev, WIN, "1.0.2", "Windows 1.0.2 게시 (#11)")
    git(dev, "push", "-q", "origin", "main")
    git(tmp_path, "clone", "-q", str(origin), str(deploy))
    return dev, deploy


def _git(repo):
    return lambda *a: git(repo, *a)


def test_past_versions_from_version_file_commits(repos):
    _, deploy = repos
    g = _git(deploy)
    android = {k: [c.subject for c in v] for k, v in past_versions(g, "android").items()}
    assert android == {"0.1.2": [LONG, "공통 화면 고침 (#4)"], "0.1.3": []}  # 0.1.1은 앞 기준이 없어 빠진다
    # Windows: 나누기 전엔 Mac 버전 파일을 잇는다 — 1.0.2는 Mac 1.0.1 게시 뒤부터
    windows = {k: [c.subject for c in v] for k, v in past_versions(g, "windows").items()}
    assert windows == {"1.0.2": ["데스크톱 고침 (#10)", "공통 화면 고침 (#4)"]}
    assert past_versions(g, "desktop") == {}  # Mac 게시는 1.0.1 하나뿐(가장 오래된 것)


def test_same_version_name_twice_is_not_guessed(repos):
    dev, _ = repos
    bump(dev, ANDROID, "0.1.4", "Android 0.1.4 게시 (#12)")
    commit(dev, "client/shared/ui/C.kt", "또 고침 (#13)")
    commit(dev, ANDROID, "Android 0.1.4 다시 게시 (#14)", "versionCode=2\nversionName=0.1.4\n")
    commit(dev, ANDROID, "Android 0.1.5 게시 (#15)", "versionCode=3\nversionName=0.1.5\n")
    got = past_versions(_git(dev), "android", ref="HEAD")
    assert "0.1.4" not in got  # 두 번 게시한 이름은 어느 범위인지 짐작하지 않는다(기록 없음)
    assert [c.subject for c in got["0.1.5"]] == []  # 다음 버전은 두 번째 0.1.4 게시 뒤부터


def test_publish_records_changes_since_last_release_same_as_deploy_queue(repos, tmp_path):
    """게시 때 HEAD(빌드한 코드)까지 — '배포 상태'의 아직 안 나간 변경과 같은 목록이 기록된다."""
    dev, deploy = repos
    commit(dev, "client/shared/ui/E.kt", "공통 또 고침 (#12)")
    commit(dev, "client/apps/android/src/main/F.kt", "Android 고침 (#13)")
    git(dev, "push", "-q", "origin", "main")
    waiting = [c.subject for c in ReleaseQueue.of(ReleaseQueue(str(deploy)).refresh(), "android")]

    store = ReleaseStore(tmp_path / "releases")
    apk = tmp_path / "a.apk"
    apk.write_bytes(b"a")
    release = store.publish("android", apk, version_code=5, version_name="0.1.4", notes="한 줄 요약")
    record_changes(store, dev, release)
    got = store.changes("android")["0.1.4"]
    assert [c["subject"] for c in got] == waiting == ["Android 고침 (#13)", "공통 또 고침 (#12)"]
    row = json.loads((store.root / "android" / "changes.jsonl").read_text())
    assert row["head"] == git(dev, "rev-parse", "HEAD").strip() and row["version_code"] == 5
    assert (store.root / "android" / "history.jsonl").read_text().count("\n") == 1  # 옛 기록 파일은 그대로 한 줄

    record_changes(store, tmp_path / "없는-저장소", release)  # 못 세면 경고만(게시는 이미 끝남)
    assert len(store.changes("android")["0.1.4"]) == 2


class FakeGoogle:
    def verify(self, token: str) -> GoogleIdentity:
        return GoogleIdentity(email=token.removeprefix("valid:"), name=None, picture=None)


@pytest.fixture
def client(repos, tmp_path):
    _, deploy = repos
    settings = Settings(_env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", releases_dir=str(tmp_path / "releases"),
                        release_repo=str(deploy), tf_watch=False, release_lock_dir=str(tmp_path / "locks"))
    store = ReleaseStore(settings.releases_dir)
    apk = tmp_path / "x.apk"
    apk.write_bytes(b"x")
    for code, name in ((2, "0.1.1"), (3, "0.1.2"), (4, "0.1.3"), (5, "0.1.9")):
        store.publish("android", apk, version_code=code, version_name=name, notes=f"{name} 요약")
    # 0.1.9는 게시 때 기록이 있다(기록이 git 다시 계산보다 앞선다)
    store.record_changes("android", 5, "0.1.9", "abc", [
        {"sha": "1", "subject": "먼저 머지 (#20)", "merged_at": 100.0},
        {"sha": "2", "subject": LONG, "merged_at": 200.0},
        {"sha": "3", "subject": "제목에 번호 없는 머지", "merged_at": 150.0}])
    with TestClient(create_app(settings, FakeGoogle(), NullPushSender())) as c:
        r = c.post("/api/auth/google", json={"id_token": f"valid:{OWNER}"})
        c.headers.update({"Authorization": f"Bearer {r.json()['access_token']}", "X-Moonlet-UI": "13"})
        yield c


def _screen(client, route, **params):
    r = client.post("/api/ui/screen", json={"route": route, "params": params})
    assert r.status_code == 200, r.text
    return r.json()


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)


def _detail(client, version):
    body = _screen(client, "home/releases/version", platform="android", version=version)["body"]
    sections = [n["title"] for n in body if n.get("type") == "section"]
    texts = [(t["text"], t.get("max_lines"), t.get("color")) for t in _walk(body) if t.get("type") == "text"]
    return sections, texts[1:]  # 첫 text는 한 줄 요약


def test_version_detail_lists_recorded_changes_newest_first_uncut(client):
    sections, texts = _detail(client, "0.1.9")
    assert sections == ["바뀐 것", "들어간 변경 3개"]
    assert texts == [(LONG, None, None), ("제목에 번호 없는 머지", None, None), ("먼저 머지 (#20)", None, None)]


def test_version_detail_falls_back_to_git_and_says_when_none(client):
    assert _detail(client, "0.1.2") == (["바뀐 것", "들어간 변경 2개"], [(LONG, None, None), ("공통 화면 고침 (#4)", None, None)])
    assert _detail(client, "0.1.3") == (["바뀐 것", "들어간 변경"],
                                        [("이 버전에 새로 들어간 변경이 없어요", None, "text_muted")])
    assert _detail(client, "0.1.1") == (["바뀐 것", "들어간 변경"],
                                        [("기록 없음 — 변경 목록을 남기기 전에 나온 버전이에요", None, "text_muted")])


def test_release_rows_show_chevron(client):
    rows = [n for n in _walk(_screen(client, "home/releases")["body"]) if n.get("type") == "list_item"]
    assert rows and all((r["trailing"]["type"], r["trailing"]["name"], r["trailing"]["color"])
                        == ("icon", "chevron_right", "text_muted") for r in rows)
