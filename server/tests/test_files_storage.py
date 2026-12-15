"""저장 공간 분석(파일 메뉴 개선 10번, 결정 UP-421 = A, 명세 UX-434): 사용량 · 큰 파일 · 중복(해시 확인) · 60초 한도(partial) ·
숨은·시스템·운영 폴더 건너뛰기 · 연결된 PC(fs_usage·fs_scan, 옛 앱 문구) · 노바 storage_scan이 같은 결과."""

import os
from pathlib import Path

from moonlet_server import files_nova, files_storage, rc
from moonlet_server.ccengine import files_mcp
from moonlet_server.nova_packs import FILES_TOOLS
from moonlet_server.rc_local import _owner_id

from test_api import OWNER, login
from test_files import FS_OPS, api, client, fs_state, logs  # noqa: F401 — client는 fixture
from test_rc import DEVICE, answer, connect

MB = 1024 * 1024


def _write(p: Path, size: int, fill: bytes = b"a", mtime: float | None = None) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(fill * size)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def test_large_orders_by_size_and_skips_hidden_system_and_protected(tmp_path):
    root = tmp_path / "home"
    for i in range(55):
        _write(root / "a" / f"f{i:02}.bin", 1000 + i)
    _write(root / ".hidden" / "huge.bin", 50_000)
    _write(root / "Library" / "Caches" / "huge.bin", 50_000)
    _write(root / "Android" / "data" / "app" / "huge.bin", 50_000)
    _write(root / "srv" / "moonlet.db", 50_000)
    _write(root / ".DS_Store", 50_000)
    os.symlink(root / "a" / "f54.bin", root / "link.bin")
    r = files_storage.scan(root, "large", skip=root / "srv")
    sizes = [e["size"] for e in r["entries"]]
    assert len(sizes) == 50 and sizes == sorted(sizes, reverse=True) and sizes[0] == 1054 and sizes[-1] == 1005
    assert not r["partial"] and r["files"] == 55
    assert set(r["entries"][0]) == {"name", "path", "kind", "size", "mtime", "atime"} and r["entries"][0]["name"] == "f54.bin"


def test_dup_groups_by_content_hash_oldest_first(tmp_path):
    root = tmp_path / "home"
    old = _write(root / "사진" / "가족.mp4", 2 * MB, b"x", mtime=1_600_000_000)
    _write(root / "다운로드" / "가족 (1).mp4", 2 * MB, b"x", mtime=1_700_000_000)
    _write(root / "문서" / "가족 사본.mp4", 2 * MB, b"x", mtime=1_650_000_000)
    # 크기는 같고 앞 64KB도 같지만 끝이 다르다 — 해시로 갈린다
    same_head = _write(root / "a" / "big1.bin", 3 * MB)
    with open(_write(root / "a" / "big2.bin", 3 * MB), "r+b") as f:
        f.seek(3 * MB - 1)
        f.write(b"z")
    _write(root / "작은" / "s1.txt", MB - 1)
    _write(root / "작은" / "s2.txt", MB - 1)  # 1MB 미만은 건너뛴다
    os.link(same_head, root / "a" / "hardlink.bin")  # 하드 링크는 같은 파일 — 묶지 않는다
    r = files_storage.scan(root, "dup")
    assert len(r["groups"]) == 1, r
    g = r["groups"][0]
    assert (g["size"], g["save"]) == (2 * MB, 4 * MB)
    assert [f["path"] for f in g["files"]][0] == str(old)  # 가장 오래된 것이 맨 앞(원본으로 보임)
    assert [f["name"] for f in g["files"]] == ["가족.mp4", "가족 사본.mp4", "가족 (1).mp4"]
    assert int(os.stat(old).st_atime) == 1_600_000_000  # 해시하며 읽어도 연 때(atime)는 그대로 — "3달 전 엶"이 남는다


def test_dup_orders_by_savings_and_caps(tmp_path):
    root = tmp_path / "home"
    for i in range(files_storage.DUP_MAX + 3):
        for j in range(2):
            _write(root / f"g{i}" / f"{j}.bin", MB + i, bytes([65 + i % 26]))
    r = files_storage.scan(root, "dup")
    saves = [g["save"] for g in r["groups"]]
    assert len(saves) == files_storage.DUP_MAX and saves == sorted(saves, reverse=True) and saves[0] == MB + files_storage.DUP_MAX + 2


def test_time_limit_returns_partial(tmp_path):
    root = tmp_path / "home"
    for i in range(5):
        _write(root / f"d{i}" / "f.bin", 10 + i)
    ticks = iter(range(1000))
    r = files_storage.scan(root, "large", seconds=3, clock=lambda: next(ticks))
    assert r["partial"] and len(r["entries"]) < 5
    r = files_storage.scan(root, "dup", seconds=0.0)
    assert r["partial"] and r["groups"] == []


def test_usage_and_scan_api_for_mac_mini(client, tmp_path):
    owner = login(client, OWNER)
    u = client.get("/api/files/server/usage", headers=owner).json()
    assert u["total"] > 0 and u["used"] + u["free"] == u["total"]
    _write(tmp_path / "문서" / "가족" / "a.mov", 2 * MB, b"q")
    _write(tmp_path / "문서" / "b.mov", 2 * MB, b"q")
    _write(tmp_path / "srv" / "moonlet.db", 5 * MB)  # 운영 폴더(protected)는 훑지 않는다
    r = client.post("/api/files/server/scan", json={"kind": "large"}, headers=owner).json()
    names = [e["name"] for e in r["entries"]]
    assert "moonlet.db" not in names and {"a.mov", "b.mov"} <= set(names) and r["path"] == str(tmp_path)
    r = client.post("/api/files/server/scan", json={"kind": "dup", "path": str(tmp_path / "문서")}, headers=owner).json()
    assert [len(g["files"]) for g in r["groups"]] == [2] and r["groups"][0]["save"] == 2 * MB
    row = [x for x in logs(client) if x["op"] == "scan"][0]
    assert row["ok"] and row["kind"] == "dup" and row["count"] == 1
    bad = client.post("/api/files/server/scan", json={"kind": "dup", "path": str(tmp_path / "없음")}, headers=owner)
    assert bad.status_code == 404
    assert client.post("/api/files/server/scan", json={"kind": "all"}, headers=owner).status_code == 422


def test_remote_usage_and_scan(client, monkeypatch):
    # 시험 설정(rc_timeout_seconds 0.5)이면 fs_usage는 0.5초만 기다린다 — 전체 시험이 바쁠 때 답이 늦어 흔들렸다(DV-14321)
    monkeypatch.setitem(rc.FS_TIMEOUTS, "fs_usage", 200.0)
    monkeypatch.setitem(rc.FS_TIMEOUTS, "fs_scan", 200.0)
    owner = login(client, OWNER)
    ws, conn = connect(client, owner)
    try:
        fs_state(conn)  # fs_usage·fs_scan을 모르는 옛 앱
        r = api(client, "GET", f"/api/files/{DEVICE}/usage", owner).result(15)
        assert (r.status_code, r.json()["error"], r.json()["detail"]) == (409, "needs_update", "그 PC의 Moonlet을 업데이트해야 해요")
        r = api(client, "POST", f"/api/files/{DEVICE}/scan", owner, json={"kind": "large"}).result(15)
        assert r.json()["detail"] == "그 PC의 Moonlet을 업데이트해야 해요"
        fs_state(conn, ops=["shot", "info", *FS_OPS, "fs_usage", "fs_scan"])
        pending = api(client, "GET", f"/api/files/{DEVICE}/usage", owner)
        frame = answer(conn, {"total": 500, "used": 450, "free": 50})
        assert (frame["op"], frame["args"]) == ("fs_usage", {})
        assert pending.result(15).json() == {"total": 500, "used": 450, "free": 50}
        pending = api(client, "POST", f"/api/files/{DEVICE}/scan", owner, json={"kind": "dup", "path": "C:\\Users\\s"})
        group = {"size": 2 * MB, "save": 2 * MB, "files": [{"name": "a", "path": "C:\\Users\\s\\a"}, {"name": "b", "path": "C:\\Users\\s\\b"}]}
        frame = answer(conn, {"path": "C:\\Users\\s", "groups": [group] * 40, "partial": True, "files": 9})
        assert (frame["op"], frame["args"]) == ("fs_scan", {"kind": "dup", "path": "C:\\Users\\s", "timeout_ms": 60000})
        r = pending.result(15).json()
        assert len(r["groups"]) == files_storage.DUP_MAX and r["partial"] and r["kind"] == "dup"
    finally:
        ws.__exit__(None, None, None)


def test_nova_storage_scan_same_result_as_screen(client, tmp_path):
    owner = login(client, OWNER)
    uid = _owner_id(client.app)
    run = lambda args: client.portal.start_task_soon(files_nova.run, client.app, uid, "storage_scan", args).result(10)
    _write(tmp_path / "x" / "a.bin", 2 * MB, b"k")
    _write(tmp_path / "y" / "b.bin", 2 * MB, b"k")
    screen = client.post("/api/files/server/scan", json={"kind": "dup"}, headers=owner).json()
    nova = run({"target": "server", "kind": "dup"})

    def paths(r):  # atime은 해시하며 읽어 바뀐다 — 묶음·경로·크기로 맞댄다
        return [(g["size"], g["save"], [f["path"] for f in g["files"]]) for g in r["groups"]]
    assert nova["ok"] and paths(nova) == paths(screen) and len(nova["groups"]) == 1
    assert [x for x in logs(client) if x["op"] == "scan"][0]["by"] == "nova"
    large = client.post("/api/files/server/scan", json={"kind": "large", "path": str(tmp_path / "x")}, headers=owner).json()
    assert [e["path"] for e in run({"target": "server", "kind": "large", "path": str(tmp_path / "x")})["entries"]] == \
        [e["path"] for e in large["entries"]]
    assert run({"target": "server", "kind": "x"})["ok"] is False
    assert run({"target": "local", "kind": "large"})["ok"] is False


def test_nova_tool_is_listed_everywhere():
    assert "storage_scan" in files_nova.READ_OPS and "storage_scan" in files_mcp.READ_OPS
    assert "mcp__moonlet_files__storage_scan" in FILES_TOOLS and "mcp__moonlet_files__storage_scan" in files_mcp.TOOLS
