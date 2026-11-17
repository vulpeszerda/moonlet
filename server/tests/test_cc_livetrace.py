"""그리핀 답 흘림 디버그 기록(LEADER-878): 엔진이 보낸 live·서버가 받아 간 화면·턴 끝이 같은 세션·턴 번호로 남고,
보기 명령이 엔진 DB의 완성본 줄과 나란히 보여 준다. 파일은 크기를 넘으면 두 개만 남는다."""

from moonlet_server.ccengine import livetrace

from test_ccengine import EngineRunner, cfg, eng, git_repo, repo  # noqa: F401 — 픽스처를 이 파일에서도 쓴다


def test_trace_lines_up_engine_live_and_served_screen(eng, repo, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setenv("MOONLET_FAKE_CC_SLOW", "1.5")
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#slow"})["session"]["id"]
    eng.wait(lambda: len((eng.session(sid)["live"] or {}).get("text") or "") >= 5, what="흘리는 글")
    eng.wait_idle(sid)
    eng.session(sid)  # 턴 끝 뒤 화면 — 완성본으로 그린다
    path = eng.cfg.data_dir / livetrace.FILE
    rows = livetrace.read(path, sid, None)
    evs = [r["ev"] for r in rows]
    assert evs[0] == "start" and evs.count("end") == 1 and "live" in evs and "get" in evs
    assert len({r["t"] for r in rows}) == 1
    lives = [r["n"] for r in rows if r["ev"] == "live"]
    assert lives == sorted(lives) and lives[-1] >= 5  # 쌓인 글자 수
    end = evs.index("end")
    assert rows[end]["n"] >= 5 and rows[-1]["ev"] == "get"
    assert all(r["ev"] == "get" and r["n"] is None for r in rows[end + 1:])  # 끝 뒤 get은 완성본
    gets = [r for r in rows if r["ev"] == "get" and r["n"]]
    assert gets and all(r["el"] >= 0 for r in rows)
    # 보기 명령 — 엔진 DB의 완성본(text)·turn_end를 함께
    monkeypatch.setenv("MOONLET_CC_DATA", str(eng.cfg.data_dir))
    assert livetrace.main([str(sid)]) == 0
    out = capsys.readouterr().out
    assert f"세션 {sid} · 턴 {rows[0]['t']}" in out
    for word in ("start", "live", "get", "end", "db:text", "db:turn_end", "완성본"):
        assert word in out


def test_trace_file_stays_small(tmp_path, monkeypatch):
    monkeypatch.setattr(livetrace, "MAX_BYTES", 300)

    class T:
        id, started, text = 7, 0.0, "x" * 10

    tr = livetrace.LiveTrace(tmp_path)
    for i in range(50):
        tr.live(1, T, i)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == [livetrace.FILE, livetrace.FILE + ".1"]
    assert all(p.stat().st_size < 600 for p in tmp_path.iterdir())
    assert livetrace.read(tmp_path / livetrace.FILE, 1, None)[-1]["rev"] == 49
