"""배포 대기 변경과 '지금 배포'(LEADER-533). 진짜 git 저장소 둘(원격 + 운영 배포 클론 흉내)로 시험한다."""

import json
import re
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from moonlet_server import release_lock, tf
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.push import NullPushSender
from moonlet_server.release_queue import PC_ONLY, ReleaseQueue
from moonlet_server.releases import ReleaseStore
from moonlet_server.security import GoogleIdentity
from moonlet_server.ui.screens.releases import DEFAULT_NOTES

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
    assert [c.apps for c in q.refresh().changes] == [("android",), ("android",)]


def test_pc_only_compute_changes_do_not_wait_for_android(repos):
    """PC 계산 작업 폴더만 바꾼 커밋은 데스크톱에만 나간다(Android 0.1.150이 이것만으로 나가 휴대폰에 알림이 갔다).
    다른 공용 파일을 함께 바꾼 커밋은 Android에도 나간다."""
    dev, deploy = repos
    commit(dev, f"{PC_ONLY}/ComputeWorker.kt", "계산 작업만 고침 (#8)")
    (dev / PC_ONLY / "ComputeWorker.kt").write_text("y\n")
    git(dev, "add", PC_ONLY)
    commit(dev, "client/shared/ui/Me.kt", "계산 작업과 '나' 화면을 함께 고침 (#9)")
    git(dev, "push", "-q", "origin", "main")
    apps = {c.subject: c.apps for c in ReleaseQueue(str(deploy)).pending().changes}
    assert apps["계산 작업만 고침 (#8)"] == ("desktop", "windows")
    assert apps["계산 작업과 '나' 화면을 함께 고침 (#9)"] == ("android", "desktop", "windows")


def test_android_does_not_use_pc_only_compute():
    """Android 앱이 계산 작업을 쓰기 시작하면 배포에서 빠지면 안 된다 — 이 시험이 실패하면 PC_ONLY 제외를
    release_queue.py·scripts/release-now.sh에서 지우고 moonlet tf의 dvops.py(APP_PATHS)도 고친다."""
    root = Path(__file__).resolve().parents[2]
    assert (root / PC_ONLY).is_dir()  # 폴더를 옮기면 제외도 함께 고친다
    assert f"{PC_ONLY}/**" in (root / "scripts" / "release-now.sh").read_text()
    android = [*(root / "client/apps/android/src").rglob("*.kt"), *(root / "client/shared").glob("*/src/androidMain/**/*.kt")]
    assert android
    users = [f.name for f in android if re.search(r"core\.compute|ComputeHost|\bcompute\s*=", f.read_text())]
    assert users == []


def test_screen_reads_cache_and_recounts_in_background(repos, monkeypatch):
    """issue #498: 화면은 캐시만 읽어 git을 돌리지 않고, FETCH_SECONDS가 지나면 뒤에서 새로 센다.
    origin/main이 그대로면 fetch·rev-parse만 하고 다시 세지 않는다."""
    dev, deploy = repos
    q = ReleaseQueue(str(deploy))
    first = q.pending()
    calls = []
    real = q._git
    monkeypatch.setattr(q, "_git", lambda *a: calls.append(a[0]) or real(*a))
    assert q.pending() is first and calls == []  # 60초 안: git 없이 캐시

    commit(dev, "client/apps/android/src/main/E.kt", "Android 또 고침 (#8)")
    git(dev, "push", "-q", "origin", "main")
    q._fetched_at = 0
    assert q.pending() is first  # 낡았어도 기다리지 않고 직전 목록
    for _ in range(100):
        if not q._refreshing:
            break
        time.sleep(0.05)
    assert calls[0] == "fetch" and "log" in calls
    assert q.pending().changes[0].subject == "Android 또 고침 (#8)"  # 다음 열기부터 새 목록

    calls.clear()
    q._fetched_at = 0
    q.refresh()
    assert calls == ["fetch", "rev-parse"]  # main이 그대로면 다시 세지 않는다
    assert q.pending(wait=True) is not first  # '지금 배포'는 그 자리에서 맞춘다


def test_screen_does_not_wait_for_background_fetch(repos, monkeypatch):
    """LEADER-812: 뒤에서 git fetch(운영에서 약 5초)가 도는 동안 들어온 화면 열기도 캐시를 바로 돌려준다
    (fetch가 화면이 쓰는 잠금을 쥐어 배포 상태 열기 p95가 5.9초였다)."""
    dev, deploy = repos
    q = ReleaseQueue(str(deploy))
    first = q.pending()
    real = q._git
    monkeypatch.setattr(q, "_git", lambda *a: (time.sleep(1.0) if a[0] == "fetch" else None) or real(*a))
    q._fetched_at = 0
    assert q.pending() is first  # 뒤에서 fetch를 띄운다
    started = time.monotonic()
    assert q.pending() is first  # fetch가 도는 중에 다시 연다
    assert time.monotonic() - started < 0.5
    for _ in range(100):
        if not q._refreshing:
            break
        time.sleep(0.05)


def _wait_refreshed(q):
    for _ in range(100):
        if not q._refreshing:
            break
        time.sleep(0.05)


def test_warm_fills_cache_so_first_open_does_not_fetch(repos, monkeypatch):
    """issue #708: 서버가 켜질 때 뒤에서 캐시를 채워, 재시작 뒤 첫 열기가 git fetch를 기다리지 않는다."""
    _, deploy = repos
    q = ReleaseQueue(str(deploy))
    q.warm()
    _wait_refreshed(q)
    assert q._cache is not None
    calls = []
    real = q._git
    monkeypatch.setattr(q, "_git", lambda *a: calls.append(a[0]) or real(*a))
    assert [c.subject for c in q.pending().changes][0] == "Android만 고침 (#5)" and calls == []
    ReleaseQueue("").warm()  # 저장소가 없으면 아무 일도 하지 않는다


def test_server_start_warms_release_queue(app_env):
    client, *_ = app_env
    q = client.app.state.release_queue
    _wait_refreshed(q)
    assert q._cache is not None


def test_mac_and_windows_are_released_separately(repos):
    """LEADER-551: Windows 버전 파일을 만든 뒤로는 Mac 게시가 Windows 대기를 지우지 않고, 그 반대도 같다."""
    dev, deploy = repos
    q = ReleaseQueue(str(deploy))
    push = lambda: (git(dev, "push", "-q", "origin", "main"), setattr(q, "_fetched_at", 0))
    desktop = lambda: [c.subject for c in q.refresh().changes if "desktop" in c.apps]
    windows = lambda: [c.subject for c in q.refresh().changes if "windows" in c.apps]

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
    runner = tmp_path / "release-now.sh"
    runner.write_text("exit 0\n")
    settings = Settings(_env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", releases_dir=str(tmp_path / "releases"),
                        release_repo=str(deploy), tf_watch=False, release_runner=str(runner),
                        release_lock_dir=str(tmp_path / "locks"))
    sent = []  # 띄운 배포 (플랫폼, 강제 업데이트, 변경 내용) — 진짜 스크립트는 띄우지 않는다
    monkeypatch.setattr(release_lock, "start", lambda r, d, p, m, n: sent.append((p, m, n)) or Path(d) / "x.log")
    tf_sent = []
    with TestClient(create_app(settings, FakeGoogle(), NullPushSender())) as client:
        monkeypatch.setattr(client.app.state.tf, "send", lambda *a, **k: tf_sent.append(a))
        owner = login(client, OWNER)
        client.post("/api/admin/members", json={"email": FAMILY, "role_key": "crew"}, headers=owner)
        yield client, owner, login(client, FAMILY), sent
        assert tf_sent == [], "'지금 배포'가 tf 티켓을 보냈다(LEADER-617)"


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
    assert sorted(out) == sorted(["Android", "데스크톱(Mac)", "데스크톱(Windows)"])  # 순서는 test_busy_platforms_come_first
    return out


def _order(client, headers) -> list[str]:
    return list(_sections(client, headers))


def _waiting(nodes):
    return [n["headline"] for n in nodes if n.get("type") == "list_item" and "머지" in (n.get("overline") or "")]


def _store(client):
    return ReleaseStore(client.app.state.settings.releases_dir)


def test_waiting_is_split_by_platform_and_buttons_only_for_owner(app_env):
    """LEADER-551: 줄마다 아직 안 나간 플랫폼 묶음에만 나온다. Android에 나간 '앞선 변경'은 Android 묶음에 없다."""
    client, owner, family, sent = app_env
    s = _sections(client, owner)
    assert _waiting(s["Android"]) == ["Android만 고침 (#5)", "공통 화면 고침 (#4)"]
    assert _waiting(s["데스크톱(Mac)"]) == _waiting(s["데스크톱(Windows)"]) == ["공통 화면 고침 (#4)", "이미 배포된 것보다 앞선 변경"]
    # 가족은 개수 줄만 — 머지 제목은 응답 어디에도 없다(UX-494)
    s = _sections(client, family)
    assert all(_waiting(g) == [] and f"{p}에 아직 안 나간 변경 2개" in [n.get("text") for n in g] for p, g in s.items())
    raw = json.dumps(_screen(client, family), ensure_ascii=False)
    subjects = [c.subject for c in client.app.state.release_queue.pending().changes]
    assert len(subjects) == 3 and not [t for t in subjects if t in raw]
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
    """LEADER-617: 버튼은 tf 티켓 없이 그 플랫폼 배포 스크립트(release-now.sh)를 바로 띄운다(app_env가 tf.send를 막아 둠)."""
    client, owner, _, sent = app_env
    r = _flush(client, owner, "android")
    assert r.status_code == 200 and r.json()["effects"][0]["message"] == "Android 배포를 시작했어요"
    assert sent == [("android", False, DEFAULT_NOTES)]  # 그 플랫폼만, 강제 업데이트 아님, 비운 변경 내용은 정해진 문구(UX-494)

    # 같은 플랫폼은 다시 안 띄우지만 다른 플랫폼은 따로 띄울 수 있다. 적은 변경 내용은 한 줄로 넘긴다.
    assert _flush(client, owner, "android").status_code == 400 and len(sent) == 1
    s = _sections(client, owner)
    assert not [n for n in s["Android"] if n.get("type") == "button"]
    assert "배포를 시작했어요" in [n.get("headline") for n in s["Android"]]
    assert [n["label"] for n in s["데스크톱(Windows)"] if n.get("type") == "button"] == ["지금 배포"]
    assert [n["id"] for n in s["데스크톱(Windows)"] if n.get("type") == "text_field"] == ["notes_windows"]
    assert _action(client, owner, "flush", "windows", notes_windows=" 창 크기를\n기억해요 ").status_code == 200
    assert sent[1] == ("windows", False, "창 크기를 기억해요")
    assert _action(client, owner, "flush", "desktop", notes_desktop=" \n ").status_code == 200  # 공백만 넣어도 정해진 문구
    assert sent.pop() == ("desktop", False, DEFAULT_NOTES)

    # 배포가 시작되면(스크립트가 status를 남김) '시작함' 대신 '배포 중'
    _store(client).set_status("android", "building", "0.1.3")
    s = _sections(client, owner)
    assert "0.1.3 배포 중" in [n.get("headline") for n in s["Android"]]
    assert "배포를 시작했어요" not in [n.get("headline") for n in s["Android"]]
    assert _flush(client, owner, "android").status_code == 400 and len(sent) == 2
    assert _flush(client, owner, "linux").status_code == 400


def test_flush_refuses_while_release_lock_is_held(app_env, tmp_path):
    """다른 배포(moonlet tf 묶음 배포 등)가 그 플랫폼 잠금을 쥐고 있으면 기록이 없어도 '배포 중'이고 띄우지 않는다.
    Mac·Windows는 잠금 하나를 같이 쓴다(한 스크립트가 함께 낸다)."""
    client, owner, _, sent = app_env
    lock_dir = Path(client.app.state.settings.release_lock_dir)
    lock_dir.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen(["lockf", "-k", str(lock_dir / "release-desktop.lock"), "sleep", "30"])
    try:
        for _ in range(50):
            if release_lock.busy(str(lock_dir), "windows"):
                break
            subprocess.run(["sleep", "0.1"])
        s = _sections(client, owner)
        for p in ("데스크톱(Mac)", "데스크톱(Windows)"):
            assert "배포 중" in [n.get("headline") for n in s[p]] and not [n for n in s[p] if n.get("type") == "button"]
        assert [n["label"] for n in s["Android"] if n.get("type") == "button"] == ["지금 배포"]
        r = _flush(client, owner, "windows")
        assert r.status_code == 400 and "Mac·Windows는 한 번에 하나씩" in r.json()["detail"] and sent == []
    finally:
        holder.kill()
        holder.wait()
    assert not release_lock.busy(str(lock_dir), "windows")  # 쥔 프로세스가 죽으면 저절로 풀린다
    assert _flush(client, owner, "windows").status_code == 200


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
    assert sent == [("desktop", True, DEFAULT_NOTES)]  # 스위치를 켜고 확인 창까지 누른 배포만 --mandatory
    assert client.app.state.release_queue.forced == set()  # 한 번 쓰면 다시 꺼진다
    assert any("강제 업데이트" in (n.get("supporting") or "") for n in _sections(client, owner)["데스크톱(Mac)"])

    # 껐다 켜기: 끄면 보통 배포
    _action(client, owner, "force", "android", force_android=True)
    _action(client, owner, "force", "android", force_android=False)
    assert _flush(client, owner, "android").status_code == 200 and sent[1] == ("android", False, DEFAULT_NOTES)


def test_failed_and_stale_show_reason_and_retry(app_env):
    client, owner, family, sent = app_env
    store = _store(client)
    store.set_status("windows", "failed", "1.0.2", "Windows 빌드 실패: https://github.com/x/actions/runs/1")
    s = _sections(client, family)
    [row] = [n for n in s["데스크톱(Windows)"] if n.get("headline") == "1.0.2 배포 실패"]
    assert row["supporting"].startswith("Windows 빌드 실패") and row["trailing"]["label"] == "실패"
    assert [n["label"] for n in _sections(client, owner)["데스크톱(Windows)"] if n.get("type") == "button"] == ["다시 시도"]
    assert _flush(client, owner, "windows").status_code == 200 and sent == [("windows", False, DEFAULT_NOTES)]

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


def test_busy_platforms_come_first(app_env):
    """issue #742: 실패·멈춤·배포 중인 플랫폼 묶음이 먼저, 그 뒤 평소(idle). 같은 무리 안은 Android → Mac → Windows."""
    client, owner, family, _ = app_env
    store = _store(client)
    normal = ["Android", "데스크톱(Mac)", "데스크톱(Windows)"]
    assert _order(client, owner) == normal  # 모두 평소면 지금 순서 그대로

    store.set_status("windows", "failed", "1.0.38", "Windows 빌드 실패")
    assert _order(client, owner) == ["데스크톱(Windows)", "Android", "데스크톱(Mac)"]
    assert _order(client, family) == ["데스크톱(Windows)", "Android", "데스크톱(Mac)"]

    store.set_status("desktop", "building", "1.0.39")  # 둘 이상이면 그 둘이 DEPLOY_LABELS 순서로 먼저
    assert _order(client, owner) == ["데스크톱(Mac)", "데스크톱(Windows)", "Android"]

    assert _flush(client, owner, "android").status_code == 200  # 눌러서 '시작함'(requested)도 먼저 무리
    assert _order(client, owner) == normal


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
    client.app.state.release_queue.refresh()
    s = _sections(client, owner)
    assert all(f"{p}에 배포를 기다리는 변경이 없어요" in [n.get("text") for n in s[p]] for p in s)
    assert not [n for g in s.values() for n in g if n.get("type") in ("button", "switch")]
    assert _flush(client, owner).status_code == 400 and sent == []
