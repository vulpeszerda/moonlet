"""moonlet-screen 스킬(엔진 몫, ccengine/screen.py · LEADER-1029): CLI → 엔진 훅 → 가짜 서버 로컬 창구 → 파일."""

import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from moonlet_server.ccengine import screen as screenlink
from test_ccengine import EngineRunner, _cc, cfg, eng, fake_calls, git_repo, repo  # noqa: F401  (fixture 재사용)

TOKEN = "screen-test-token-0123456789"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 500


@pytest.fixture
def server(tmp_path):
    """서버 로컬 창구 흉내: 토큰을 보고, 받은 요청을 기록한다."""
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code: int, body: object) -> None:
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                return self._reply(401, {"error": "unauthorized", "detail": "토큰"})
            self._reply(200, [{"id": "android-0001", "platform": "android", "online": True}])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            if body["device"] == "nope":
                return self._reply(404, {"error": "not_found", "detail": "'nope' 기기가 없습니다"})
            self._reply(200, {"ok": True, "data": {
                "device": {"id": "android-0001", "platform": "android", "host": ""}, "source": "snap", "reason": "griffin",
                "at": "2026-11-24T10:00:00+00:00", "age_s": 3, "mime": "image/png", "w": 1080, "h": 2400,
                "image_b64": base64.b64encode(PNG).decode(),
                "screen": {"menu": "checklist", "kind": "sdui", "route": "checklist", "params": {}, "griffin_full": False},
                "tree": {"route": "checklist", "body": []}, "tree_source": "server", "tree_error": None}})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    token = tmp_path / "rc-local.token"
    token.write_text(TOKEN + "\n")
    yield f"http://127.0.0.1:{httpd.server_address[1]}", token, seen
    httpd.shutdown()


def test_screen_skill_saves_image_and_info(eng, repo, server):
    url, token, seen = server
    eng.engine.cfg.rc_url, eng.engine.cfg.rc_token_file = url, token
    sid = eng.post("/v1/sessions", {"repo_id": repo["id"], "text": "#text 시작"})["session"]["id"]
    eng.wait_idle(sid)

    code, out = _cc(eng, sid, "screen")
    assert code == 0 and out["ok"] and out["source"] == "snap" and seen[-1] == {"device": "", "mode": "auto"}
    image, info = Path(out["image"]), Path(out["info"])
    assert image.read_bytes() == PNG and image.suffix == ".png"
    assert image.parent == screenlink.screens_dir(eng.engine.cfg.data_dir) / str(sid)
    saved = json.loads(info.read_text())
    assert saved["tree"] == {"route": "checklist", "body": []} and "image_b64" not in saved
    assert out["screen"]["route"] == "checklist" and out["tree"] and out["keep_s"] == screenlink.KEEP
    assert screenlink.own_shot(screenlink.screens_dir(eng.engine.cfg.data_dir), sid, str(image))  # Read를 묻지 않고 허용
    assert not screenlink.own_shot(screenlink.screens_dir(eng.engine.cfg.data_dir), sid + 1, str(image))  # 다른 세션 것은 아님

    code, out = _cc(eng, sid, "screen --live -d android")
    assert code == 0 and seen[-1] == {"device": "android", "mode": "live"}
    code, out = _cc(eng, sid, "screen -d nope")
    assert code == 1 and (out["error"], out["detail"]) == ("not_found", "'nope' 기기가 없습니다")
    code, out = _cc(eng, sid, "screen devices")
    assert code == 0 and out["devices"][0]["id"] == "android-0001"

    eng.engine.cfg.rc_token_file = token.parent / "없음.token"
    assert _cc(eng, sid, "screen")[1]["error"] == "no_token"
    eng.engine.cfg.rc_url, eng.engine.cfg.rc_token_file = "http://127.0.0.1:9", token
    assert _cc(eng, sid, "screen")[1]["error"] == "server_down"
    # 서버 토큰으로는 못 부른다
    assert eng.http.post("/v1/hook/screen", json={"session": sid, "turn": 1}).status_code == 403


def test_prune_removes_old_files(tmp_path):
    root = tmp_path / "screens"
    (root / "7").mkdir(parents=True)
    old, new = root / "7" / "a.png", root / "7" / "b.png"
    old.write_bytes(b"x")
    new.write_bytes(b"y")
    past = time.time() - screenlink.KEEP - 5
    import os

    os.utime(old, (past, past))
    screenlink.prune(root)
    assert not old.exists() and new.exists()
    screenlink.prune(root, now=time.time() + screenlink.KEEP + 5)
    assert not (root / "7").exists()  # 빈 세션 폴더도 지운다
