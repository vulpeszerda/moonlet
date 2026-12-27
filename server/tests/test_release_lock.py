"""플랫폼별 앱 배포 잠금과 '지금 배포' 스크립트(집주인 지시 LEADER-617). 진짜 lockf·bash·git으로 돌리되,
빌드·게시는 가짜 배포 스크립트로, GitHub(gh)는 늘 실패하는 가짜로 바꾼다 — 아무것도 진짜로 내보내지 않는다."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from moonlet_server import release_lock
from moonlet_server.release_queue import PC_ONLY

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _wait(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def test_release_lock_is_per_platform_and_released_when_the_script_ends(tmp_path):
    """잠금을 쥔 동안 같은 플랫폼 두 번째 배포는 기다리지 않고 종료 5. 스크립트 종료 코드는 그대로 돌려준다.
    스크립트가 남긴 자식 프로세스(Gradle 데몬 흉내)는 잠금을 붙잡지 않는다 — 끝나면 바로 풀린다."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPTS / "release-lock.sh", tmp_path / "scripts")
    script = tmp_path / "scripts" / "t.sh"
    script.write_text(
        '#!/usr/bin/env bash\nset -euo pipefail\nROOT="$(cd "$(dirname "$0")/.." && pwd)"\n'
        '. "$ROOT/scripts/release-lock.sh"\nrelease_lock android "$0" "$@"\n'
        'echo "locked=$MOONLET_RELEASE_LOCKED"\n'
        '(sleep 3 >/dev/null 2>&1 &)\n'
        'if [ "${1:-}" = wait ]; then while [ ! -f "$2" ]; do sleep 0.05; done; fi\n'
        'exit 7\n')
    locks, go = tmp_path / "locks", tmp_path / "go"
    env = {**os.environ, "MOONLET_RELEASE_LOCK_DIR": str(locks)}
    env.pop("MOONLET_RELEASE_LOCKED", None)
    first = subprocess.Popen(["bash", str(script), "wait", str(go)], env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert _wait(lambda: release_lock.busy(str(locks), "android"))
        assert not release_lock.busy(str(locks), "desktop") and not release_lock.busy(str(locks), "windows")
        second = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)
        assert second.returncode == 5 and "다른 android 배포가 돌고 있어요" in second.stderr
        go.touch()
        assert first.wait(10) == 7 and "locked= android" in first.stdout.read()
    finally:
        first.kill()
    assert _wait(lambda: not release_lock.busy(str(locks), "android"), 1.0)  # sleep 3 자식이 남아 있어도 풀림
    assert subprocess.run(["bash", str(script)], env=env, capture_output=True).returncode == 7


def test_version_check_stops_when_number_is_already_published(tmp_path, monkeypatch):
    """잠금을 잡은 스크립트가 빌드 전에 부른다: 다음 번호가 이미 게시돼 있으면 종료 6(다른 배포가 먼저 냄)."""
    from moonlet_server import config, release_status
    from moonlet_server.releases import ReleaseStore
    monkeypatch.setenv("MOONLET_RELEASES_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    try:
        assert release_status.main(["android", "check", "--version-code", "5"]) == 0  # 아직 아무것도 없음
        apk = tmp_path / "a.apk"
        apk.write_bytes(b"x")
        ReleaseStore(tmp_path).publish("android", apk, version_code=5, version_name="0.1.5")
        assert release_status.main(["android", "check", "--version-code", "5"]) == release_status.BEHIND
        assert release_status.main(["android", "check", "--version-code", "6"]) == 0
        assert ReleaseStore(tmp_path).status("android") is None  # check는 기록하지 않는다
    finally:
        config.get_settings.cache_clear()


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def _commit(repo, path, subject, content=None):
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content if content is not None else (f.read_text() if f.exists() else "") + "x\n")
    _git(repo, "add", path)
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", subject)


FAKE_ANDROID = """#!/usr/bin/env bash
# 가짜 Android 배포 스크립트: 받은 인자·잠금 표시를 남기고 버전 파일만 올린다(빌드·게시 없음)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
. "$ROOT/scripts/release-lock.sh"
release_lock android "$0" "$@"
printf '%s\\n' "$@" "locked=$MOONLET_RELEASE_LOCKED" > "$HOME/called"
sed -i '' -e "s/^versionCode=.*/versionCode=6/" -e "s/^versionName=.*/versionName=$1/" "$ROOT/client/apps/android/version.properties"
"""


@pytest.fixture
def release_env(tmp_path):
    """origin(원격) · deploy(운영 배포 클론 흉내 — release-now.sh를 여기서 띄운다) · 가짜 gh(늘 실패) · 임시 HOME."""
    origin, dev, deploy, home, fakebin = (tmp_path / n for n in ("origin.git", "dev", "deploy", "home", "bin"))
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(dev))
    _git(dev, "checkout", "-q", "-b", "main")
    _commit(dev, "scripts/release-lock.sh", "배포 잠금", (SCRIPTS / "release-lock.sh").read_text())
    _commit(dev, "scripts/release-android.sh", "가짜 배포 스크립트", FAKE_ANDROID)
    _commit(dev, "server/pyproject.toml", "서버")
    _commit(dev, "client/apps/android/version.properties", "Android 0.1.5 게시 (#1)", "versionCode=5\nversionName=0.1.5\n")
    _commit(dev, "client/shared/ui/A.kt", "그리핀 화면 고침(집주인 지시 LEADER-1) (#2)")
    _commit(dev, "client/apps/android/src/main/B.kt", "알림 소리 고침 (#3)")
    _commit(dev, "client/shared/ui/src/jvmTest/T.kt", "시험만 고침 (#4)")  # release_queue와 같은 기준으로 뺀다
    _git(dev, "push", "-q", "origin", "main")
    _git(tmp_path, "clone", "-q", str(origin), str(deploy))
    (deploy / "scripts").mkdir(exist_ok=True)
    for name in ("release-now.sh", "release-lock.sh"):
        shutil.copy(SCRIPTS / name, deploy / "scripts")
    fakebin.mkdir()
    (fakebin / "gh").write_text("#!/bin/sh\necho 'gh: 시험이라 실패' >&2\nexit 1\n")
    (fakebin / "gh").chmod(0o755)
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "PATH": f"{fakebin}:{os.environ['PATH']}", "GIT_TERMINAL_PROMPT": "0",
           "MOONLET_RELEASE_LOCK_DIR": str(tmp_path / "locks"), "MOONLET_RELEASE_CHECKOUT": str(home / "work"), "MOONLET_RELEASE_MERGE_WAIT": "0"}
    env.pop("MOONLET_RELEASE_LOCKED", None)

    def run(*args):
        return subprocess.run(["bash", str(deploy / "scripts" / "release-now.sh"), *args], env=env,
                              capture_output=True, text=True, errors="replace", timeout=60)
    return run, home, origin, dev, deploy


def test_release_now_builds_in_its_own_checkout_under_the_lock(release_env):
    """'지금 배포'가 띄우는 스크립트: 배포 전용 클론을 origin/main으로 맞추고, 잠금을 쥔 채 그 클론의 배포 스크립트를
    다음 버전·머지 제목으로 만든 변경 내용으로 돌리고, 올라간 버전 파일을 브랜치로 push한다(PR은 gh가 없어 못 만듦 — 게시는 그대로).
    배포 클론(deploy)은 건드리지 않는다. 버전 파일이 main에 들어간 뒤 다시 누르면 나갈 변경이 없어 아무것도 하지 않는다."""
    run, home, origin, dev, deploy = release_env
    r = run("android")
    assert r.returncode == 0, r.stdout + r.stderr
    called = (home / "called").read_text().splitlines()
    assert called == ["0.1.6", "알림 소리 고침 외 1건", "locked= android"]  # 시험만 고친 커밋은 세지 않는다
    work = home / "work"
    assert (work / "server" / ".env").is_symlink() and os.readlink(work / ".secrets") == str(home / "srv" / "moonlet" / "secrets")
    assert "버전 파일 PR을 넣지 못함(게시는 됐음): PR 만들기 실패" in r.stderr
    branches = _git(origin, "branch", "--list", "release/*")
    assert "-android-0.1.6-now" in branches
    assert _git(deploy, "status", "--porcelain", "--untracked-files=no") == ""  # 배포 클론은 그대로

    # 버전 PR이 머지됐다고 치면(main에 0.1.6) 다시 눌러도 나갈 변경이 없다
    (home / "called").unlink()
    _git(dev, "pull", "-q", "--ff-only")
    _commit(dev, "client/apps/android/version.properties", "Android 0.1.6 게시 (#5)", "versionCode=6\nversionName=0.1.6\n")
    _commit(dev, f"{PC_ONLY}/ComputeWorker.kt", "PC 계산 작업만 고침 (#6)")  # 데스크톱에만 나갈 변경
    _git(dev, "push", "-q", "origin", "main")
    r = run("android", "--notes", "직접 쓴 문구")
    assert r.returncode == 0 and "아직 안 나간 변경이 없어요" in r.stdout and not (home / "called").exists()


def test_release_now_respects_release_holds(release_env, tmp_path):
    """배포 보류(AR-37)된 PR이 실려 있으면 '지금 배포'도 내보내지 않는다(배포 스크립트를 부르지 않고 실패로 끝)."""
    run, home, *_ = release_env
    (tmp_path / "locks").mkdir(exist_ok=True)
    holds = tmp_path / "locks" / "release-holds.json"
    holds.write_text(json.dumps({"3": {"by": "DV-1", "reason": "알림 소리 다시 고치기 전 배포 금지", "at": "2026-11-10T00:00:00"}},
                                ensure_ascii=False))
    r = run("android")
    assert r.returncode == 1 and "배포 보류: PR #3 — 알림 소리 다시 고치기 전 배포 금지" in r.stderr
    assert not (home / "called").exists()
    holds.write_text(json.dumps({"99": {"by": "DV-1", "reason": "다른 앱", "at": ""}}))  # 실리지 않은 PR의 보류는 상관없다
    assert run("android").returncode == 0 and (home / "called").exists()


def test_release_now_passes_mandatory_and_owner_notes(release_env):
    run, home, *_ = release_env
    r = run("android", "--mandatory", "--notes", "알림이 두 번 울리던 것을 고쳤어요")
    assert r.returncode == 0, r.stderr
    assert (home / "called").read_text().splitlines()[:3] == ["0.1.6", "알림이 두 번 울리던 것을 고쳤어요", "--mandatory"]
    assert run("linux").returncode == 1


FLAKY_GH = """#!/bin/sh
# 가짜 gh: PR 만들기는 늘 되고, 머지는 앞 {fails}번 "Base branch was modified"로 실패한다(#753)
echo "$*" >> "$HOME/gh-calls"
case "$1 $2" in
  "pr create") echo "https://github.com/o/r/pull/9" ;;
  "pr merge")
    n=$(grep -c '^pr merge' "$HOME/gh-calls")
    [ "$n" -gt {fails} ] || {{ echo 'GraphQL: Base branch was modified. Review and try the merge again.' >&2; exit 1; }} ;;
esac
"""


@pytest.mark.parametrize("fails, ok", [(2, True), (3, False)])
def test_release_now_retries_version_pr_merge(release_env, tmp_path, fails, ok):
    """버전 파일 PR 머지가 main이 움직여 거절돼도 몇 번 다시 시도한다(#753). 3번 다 안 되면 게시는 그대로 두고 경고만 남긴다."""
    run, home, *_ = release_env
    (tmp_path / "bin" / "gh").write_text(FLAKY_GH.format(fails=fails))
    r = run("android")
    assert r.returncode == 0, r.stdout + r.stderr
    merges = [c for c in (home / "gh-calls").read_text().splitlines() if c.startswith("pr merge")]
    assert len(merges) == 3
    if ok:
        assert "✔ 끝. 버전 파일 PR https://github.com/o/r/pull/9 머지" in r.stdout
    else:
        assert "PR 머지 실패(3번 시도)" in r.stderr


@pytest.mark.parametrize("script", ["release-now.sh", "release-lock.sh"])
def test_new_release_scripts_parse(script):
    assert subprocess.run(["bash", "-n", str(SCRIPTS / script)], capture_output=True).returncode == 0


def test_tests_never_read_the_real_lock_dir(tmp_path):
    # 운영 배포가 잠금을 쥔 동안에도 시험이 '배포 중'을 읽지 않게, Settings 기본 잠금 폴더는 시험마다 임시 폴더다(#446, conftest.py).
    from moonlet_server.config import Settings

    lock_dir = Path(Settings(_env_file=None).release_lock_dir)
    assert lock_dir == tmp_path / "locks"
    assert not lock_dir.is_relative_to(Path.home() / "srv")
