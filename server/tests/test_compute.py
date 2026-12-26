"""범용 작업 프로토콜(compute.py, LEADER-1480) — 가짜 데스크톱 기기가 웹소켓·파일 길로 작업을 처음부터 끝까지 돈다."""

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from moonlet_server.compute import LEASE_S, OFFER_S, JobError
from moonlet_server.config import Settings
from moonlet_server.main import create_app
from moonlet_server.rc_local import create_rc_local_app

from test_api import OWNER, FakeGoogle, login


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def client(tmp_path):
    settings = Settings(_env_file=None, owner_email=OWNER, jwt_secret="test-secret-0123456789abcdef0123456789",
                        database_url=f"sqlite:///{tmp_path / 'test.db'}", tf_nodes_file=str(tmp_path / "no-nodes.toml"),
                        tf_watch=False, releases_dir=str(tmp_path / "data" / "releases"))
    with TestClient(create_app(settings, FakeGoogle())) as c:
        c.clock = Clock()
        c.app.state.compute.clock = c.clock
        yield c


@pytest.fixture
def media(tmp_path):
    path = tmp_path / "talk.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"v" * 5000)
    return path


def q(client):
    return client.app.state.compute


def on_loop(client, fn, *args, **kw):
    """큐는 서버 이벤트 루프에서 돈다(웹소켓 큐에 넣기) — 시험도 그 루프에서 부른다."""
    return client.portal.call(lambda: fn(*args, **kw))


def submit(client, path, **kw):
    kw.setdefault("sfw", True)
    kw.setdefault("origin", "test")
    return on_loop(client, q(client).submit, kw.pop("kind", "ffmpeg"), kw.pop("params", {"preset": "audio_wav16k"}), path, **kw)


class Device:
    def __init__(self, client, headers, device_id="desktop-0001", platform="desktop"):
        self.client = client
        self.ws = client.websocket_connect("/ws")
        self.conn = self.ws.__enter__()
        self.conn.send_json({"type": "auth", "token": headers["Authorization"].removeprefix("Bearer "),
                             "device_id": device_id, "platform": platform})
        assert self.conn.receive_json() == {"type": "ready"}

    def send(self, frame):
        self.conn.send_json(frame)
        self.sync()

    def sync(self):
        """ping으로 서버가 앞 프레임을 처리했는지 맞춘다. 그 사이 온 job_* 프레임은 돌려준다."""
        self.conn.send_json({"type": "ping"})
        got = []
        while (frame := self.conn.receive_json()) != {"type": "pong"}:
            got.append(frame)
        return got

    def hello(self, enabled=True, paused=False, kinds=("ffmpeg",), **extra):
        """extra 없이 부르면 wipes를 모르는 옛 앱(1.0.126)이 보내는 그대로다."""
        return self.send_collect({"type": "job_hello", "version": 1, "enabled": enabled, "paused": paused,
                                  "kinds": list(kinds), "slots": 1, "host": "STELLA-PC", **extra})

    def send_collect(self, frame):
        self.conn.send_json(frame)
        return self.sync()

    def close(self):
        self.ws.__exit__(None, None, None)


def offers(frames):
    return [f for f in frames if f["type"] == "job_offer"]


def run_job(client, dev, offer, output=b"RIFF....WAVEfmt ", sha=None):
    """가짜 실행기: 받기 → 입력 받기 → 진행 → 결과 올리기 → 결과 알림."""
    headers = {"X-Job-Token": offer["token"]}
    dev.send({"type": "job_claim", "id": offer["id"]})
    data = client.get(offer["input"]["url"], headers=headers)
    assert data.status_code == 200 and hashlib.sha256(data.content).hexdigest() == offer["input"]["sha256"]
    dev.send({"type": "job_progress", "id": offer["id"], "pct": 50})
    assert client.put(offer["output"]["url"], content=output, headers=headers).json() == {"ok": True, "size": len(output)}
    return dev.send_collect({"type": "job_result", "id": offer["id"], "ok": True,
                             "output": {"size": len(output), "sha256": sha or hashlib.sha256(output).hexdigest()}})


def test_round_trip(client, media):
    dev = Device(client, login(client, OWNER))
    try:
        assert offers(dev.hello()) == []  # 줄이 비었다
        job_id = submit(client, media)
        [offer] = offers(dev.sync())
        assert (offer["id"], offer["kind"], offer["params"], offer["lease_s"]) == (job_id, "ffmpeg", {"preset": "audio_wav16k"}, int(LEASE_S))
        assert offer["input"]["size"] == media.stat().st_size and offer["input"]["name"] == "talk.mp4"
        assert q(client).get(job_id)["state"] == "offered"
        run_job(client, dev, offer)
        job = q(client).get(job_id)
        assert (job["state"], job["progress"], job["device_id"], job["attempts"]) == ("done", 100, "desktop-0001", 0)
        assert q(client).output_path(job_id).read_bytes() == b"RIFF....WAVEfmt "
        # 끝난 작업의 토큰은 더는 안 맞는다
        assert client.get(offer["input"]["url"], headers={"X-Job-Token": offer["token"]}).status_code == 403
        assert client.put(offer["output"]["url"], content=b"x", headers={"X-Job-Token": offer["token"]}).status_code == 403
        assert on_loop(client, q(client).workers)[0] | {"seen": 0} == {
            "device_id": "desktop-0001", "host": "STELLA-PC", "enabled": True, "paused": False, "kinds": ["ffmpeg"],
            "wipes": False, "slots": 1, "running": 0, "eligible": True, "seen": 0}
    finally:
        dev.close()


def test_local_window_reads_workers(client):
    """맥미니 로컬 창구 `GET /compute/workers`(LEADER-1490) — 토큰이 있어야 하고, 읽기만, 공개 앱에는 없다."""
    token = "t" * 20
    local = TestClient(create_rc_local_app(client.app, token))
    auth = {"Authorization": f"Bearer {token}"}
    assert local.get("/compute/workers").status_code == 401
    assert local.get("/compute/workers", headers=auth).json() == []
    assert local.post("/compute/workers", headers=auth, json={}).status_code == 405
    headers = login(client, OWNER)
    assert client.get("/compute/workers", headers=headers | auth).status_code == 404
    dev = Device(client, headers)
    try:
        for enabled, paused, kinds in ((False, True, ()), (False, False, ("ffmpeg",)), (True, True, ("ffmpeg",))):
            dev.hello(enabled=enabled, paused=paused, kinds=kinds)
            [worker] = local.get("/compute/workers", headers=auth).json()
            assert (worker["device_id"], worker["enabled"], worker["paused"], worker["kinds"]) == \
                ("desktop-0001", enabled, paused, list(kinds))
    finally:
        dev.close()


def test_only_owner_desktop_with_switch_on_gets_jobs(client, media):
    owner = login(client, OWNER)
    client.post("/api/admin/members", json={"email": "kid@example.com", "role_key": "crew"}, headers=owner)
    kid = Device(client, login(client, "kid@example.com"), device_id="desktop-kid1")
    phone = Device(client, owner, device_id="android-0001", platform="android")
    pc = Device(client, owner)
    try:
        kid.hello()
        phone.hello()
        pc.hello(enabled=False)  # 스위치 기본 꺼짐
        job_id = submit(client, media)
        assert offers(kid.sync() + phone.sync() + pc.sync()) == []
        assert offers(pc.hello(kinds=("whisper",))) == []  # 그 종류를 모름
        assert offers(pc.hello(paused=True)) == []        # 사람이 PC를 쓰는 중
        [offer] = offers(pc.hello())
        assert offer["id"] == job_id
    finally:
        for d in (kid, phone, pc):
            d.close()


def test_not_sfw_never_goes_to_old_app_and_expires(client, media):
    """남은 임시 폴더를 지우지 못하는 옛 앱에는 nsfw 작업을 주지 않는다(UP-449 A). 뒤에 선 sfw 작업은 막지 않는다."""
    dev = Device(client, login(client, OWNER))
    try:
        dev.hello()
        job_id = submit(client, media, sfw=False, wait_s=60)
        assert offers(dev.sync()) == []
        assert offers(dev.hello(wipes="yes")) == []  # true만 받는다
        ok = submit(client, media)
        assert [o["id"] for o in offers(dev.sync())] == [ok]
        client.clock.now += 61
        on_loop(client, q(client).tick)
        job = q(client).get(job_id)
        assert (job["state"], job["error_code"]) == ("expired", "no_worker")
    finally:
        dev.close()


def test_not_sfw_goes_to_wiping_app_without_file_name(client, media):
    owner = login(client, OWNER)
    old, new = Device(client, owner, device_id="desktop-0old"), Device(client, owner, device_id="desktop-0new")
    try:
        new.hello(wipes=True)
        old.hello()  # 더 최근에 알린 쪽이지만 옛 앱
        job_id = submit(client, media, sfw=False)
        assert offers(old.sync()) == []
        [offer] = offers(new.sync())
        assert offer["id"] == job_id and offer["input"]["name"] == ""
        assert "talk" not in str(offer)
        run_job(client, new, offer)
        assert q(client).get(job_id)["state"] == "done"
    finally:
        old.close()
        new.close()


def test_whisper_round_trip(client, media):
    dev = Device(client, login(client, OWNER))
    try:
        dev.hello()  # ffmpeg만 아는 PC
        job_id = submit(client, media, kind="whisper", params={"format": "srt"})
        assert offers(dev.sync()) == []
        [offer] = offers(dev.hello(kinds=("ffmpeg", "whisper")))
        assert (offer["kind"], offer["params"]) == ("whisper", {"language": "ko", "format": "srt"})
        text = "1\n00:00:00,000 --> 00:00:01,000\n안녕하세요\n".encode()
        run_job(client, dev, offer, output=text)
        assert q(client).output_path(job_id).name == "output.srt"
        assert q(client).output_path(job_id).read_bytes() == text
    finally:
        dev.close()


@pytest.fixture
def prompt(tmp_path):
    path = tmp_path / "prompt.json"
    path.write_text(json.dumps({"prompt": "비밀 고양이, watercolor", "negative": "text"}, ensure_ascii=False))
    return path


def test_comfy_round_trip_keeps_prompt_out_of_records(client, prompt):
    dev = Device(client, login(client, OWNER))
    try:
        dev.hello(kinds=("ffmpeg", "whisper"), wipes=True)  # ComfyUI를 안 깐 PC
        job_id = submit(client, prompt, kind="comfy_sdxl", params={"width": 832, "height": 1216, "count": 2}, sfw=False)
        assert offers(dev.sync()) == []
        [offer] = offers(dev.hello(kinds=("comfy_sdxl",), wipes=True))
        assert offer["kind"] == "comfy_sdxl"
        seed = offer["params"].pop("seed")
        assert offer["params"] == {"width": 832, "height": 1216, "count": 2} and 0 <= seed < 2 ** 31
        assert "비밀" not in str(offer) and "비밀" not in str(q(client).recent())  # 프롬프트는 입력 파일로만
        run_job(client, dev, offer, output=b"PK....zip")
        assert q(client).output_path(job_id).name == "output.zip"
        assert q(client).get(job_id)["params"]["seed"] == seed  # 같은 그림을 다시 만들 수 있게
    finally:
        dev.close()


def test_comfy_without_pc_expires_so_caller_can_use_runpod(client, prompt):
    job_id = submit(client, prompt, kind="comfy_sdxl", params={}, wait_s=30)
    client.clock.now += 31
    on_loop(client, q(client).tick)
    job = client.portal.call(q(client).wait, job_id, 1)
    assert (job["state"], job["error_code"]) == ("expired", "no_worker")


def test_comfy_checks_params_and_prompt_file(client, prompt, media, tmp_path):
    for bad in ({"width": 1000}, {"width": 1001}, {"width": 256}, {"width": 1536, "height": 1536}, {"count": 5}, {"count": True},
                {"seed": -1}, {"seed": "1"}, {"workflow": {}}, {"model": "x.safetensors"}):
        if bad == {"width": 1000}:
            assert submit(client, prompt, kind="comfy_sdxl", params=bad)  # 8의 배수면 된다
            continue
        with pytest.raises(JobError) as e:
            submit(client, prompt, kind="comfy_sdxl", params=bad)
        assert e.value.code == "bad_params", bad
    files = [b"[]", b"{}", b'{"prompt": " "}', b'{"prompt": 1}', b'{"prompt": "a", "workflow": {}}', json.dumps({"prompt": "x" * 4001}).encode()]
    for i, body in enumerate([*files, media.read_bytes()]):
        path = tmp_path / f"bad{i}.json"
        path.write_bytes(body)
        with pytest.raises(JobError) as e:
            submit(client, path, kind="comfy_sdxl", params={})
        assert e.value.code == "bad_input", body[:40]


def test_submit_checks_kind_and_params(client, media, tmp_path):
    for kind, params, code in (("python", {}, "bad_kind"), ("ffmpeg", {"preset": "rm -rf"}, "bad_params"),
                               ("ffmpeg", {"preset": "audio_m4a", "args": ["-i"]}, "bad_params"),
                               ("ffmpeg", {"preset": "thumb_jpg", "at": -1}, "bad_params"),
                               ("whisper", {"language": "--help"}, "bad_params"), ("whisper", {"format": "json"}, "bad_params"),
                               ("whisper", {"model": "C:/x.bin"}, "bad_params")):
        with pytest.raises(JobError) as e:
            on_loop(client, q(client).submit, kind, params, media, sfw=True, origin="t")
        assert e.value.code == code
    with pytest.raises(JobError):
        submit(client, tmp_path / "none.mp4")
    assert submit(client, media, params={"preset": "thumb_jpg", "at": 12})
    assert q(client).recent()[0]["params"] == {"preset": "thumb_jpg", "at": 12.0}


def test_offer_not_claimed_goes_back(client, media):
    dev = Device(client, login(client, OWNER))
    try:
        dev.hello()
        job_id = submit(client, media)
        [first] = offers(dev.sync())
        client.clock.now += OFFER_S + 1
        on_loop(client, q(client).tick)
        [second] = offers(dev.sync())  # 다시 줄로 → 같은 기기에 새 토큰으로
        assert second["id"] == job_id and second["token"] != first["token"]
        assert client.get(first["input"]["url"], headers={"X-Job-Token": first["token"]}).status_code == 403
        dev.send({"type": "job_reject", "id": job_id, "reason": "busy"})
        assert q(client).get(job_id)["attempts"] == 0
    finally:
        dev.close()


def test_lease_expiry_and_disconnect_reassign_until_failed(client, media):
    owner = login(client, OWNER)
    a = Device(client, owner, device_id="desktop-000a")
    a.hello()
    job_id = submit(client, media, max_attempts=2)
    [offer] = offers(a.sync())
    a.send({"type": "job_claim", "id": job_id})
    client.clock.now += LEASE_S + 1  # heartbeat(job_progress)가 끊김
    on_loop(client, q(client).tick)
    frames = a.sync()
    assert {"type": "job_cancel", "id": job_id, "reason": "lease"} in frames
    assert q(client).get(job_id)["attempts"] == 1
    [again] = offers(frames)
    a.send({"type": "job_claim", "id": job_id})
    a.send({"type": "job_progress", "id": job_id, "pct": 10})  # 늦은 옛 토큰으로는 못 올린다
    assert client.put(offer["output"]["url"], content=b"x", headers={"X-Job-Token": offer["token"]}).status_code == 403
    a.close()  # 도는 중에 끊김 → 시도 2번째 → max_attempts라 failed
    job = q(client).get(job_id)
    assert (job["state"], job["error_code"], job["attempts"]) == ("failed", "lost", 2)


def test_disconnect_moves_job_to_other_pc(client, media):
    owner = login(client, OWNER)
    a, b = Device(client, owner, device_id="desktop-000a"), Device(client, owner, device_id="desktop-000b")
    try:
        a.hello()
        job_id = submit(client, media)
        [offer] = offers(a.sync())
        a.send({"type": "job_claim", "id": job_id})
        a.close()
        [moved] = offers(b.hello())
        assert moved["id"] == job_id
        run_job(client, b, moved)
        assert q(client).get(job_id)["state"] == "done"
        assert q(client).get(job_id)["device_id"] == "desktop-000b"
    finally:
        b.close()


def test_paused_return_does_not_count_and_bad_output_retries(client, media):
    dev = Device(client, login(client, OWNER))
    try:
        dev.hello()
        job_id = submit(client, media)
        [offer] = offers(dev.sync())
        dev.send({"type": "job_claim", "id": job_id})
        # 사람이 마우스를 움직임 → 실행기가 멈추고 돌려준다
        frames = dev.send_collect({"type": "job_result", "id": job_id, "ok": False, "error": {"code": "paused", "message": "사람이 씀"}})
        assert q(client).get(job_id)["attempts"] == 0
        [offer] = offers(frames)  # 아직 paused를 안 알렸으니 다시 온다
        assert offers(dev.hello(paused=True)) == []
        assert q(client).get(job_id)["state"] == "queued"  # 제안은 바로 거둔다
        [offer] = offers(dev.hello())
        frames = run_job(client, dev, offer, sha="0" * 64)  # 올린 파일과 알린 해시가 다르다
        job = q(client).get(job_id)
        assert (job["attempts"], job["error_code"]) == (1, "bad_output")
        [offer] = offers(frames)
        run_job(client, dev, offer)
        assert q(client).get(job_id)["state"] == "done"
    finally:
        dev.close()


def test_failure_from_device_and_cancel(client, media):
    dev = Device(client, login(client, OWNER))
    try:
        dev.hello()
        job_id = submit(client, media, max_attempts=1)
        [offer] = offers(dev.sync())
        dev.send({"type": "job_claim", "id": job_id})
        dev.send({"type": "job_result", "id": job_id, "ok": False, "error": {"code": "tool_missing", "message": "ffmpeg 없음"}})
        job = q(client).get(job_id)
        assert (job["state"], job["error_code"], job["error_message"]) == ("failed", "tool_missing", "ffmpeg 없음")

        other = submit(client, media)
        [offer] = offers(dev.sync())
        dev.send({"type": "job_claim", "id": other})
        assert on_loop(client, q(client).cancel, other, "집주인이 취소")
        assert {"type": "job_cancel", "id": other, "reason": "집주인이 취소"} in dev.sync()
        assert q(client).get(other)["state"] == "cancelled"
        dev.send({"type": "job_result", "id": other, "ok": True, "output": {}})  # 늦은 결과는 버린다
        assert q(client).get(other)["state"] == "cancelled"
    finally:
        dev.close()


def test_restart_returns_active_jobs_to_queue(client, media):
    dev = Device(client, login(client, OWNER))
    dev.hello()
    job_id = submit(client, media)
    [offer] = offers(dev.sync())
    dev.send({"type": "job_claim", "id": job_id})
    assert q(client).get(job_id)["state"] == "running"
    q(client)._workers.clear()  # 서버가 다시 켜진 것처럼 — 메모리(기기·토큰)는 사라진다
    q(client)._tokens.clear()
    assert q(client).recover() == 1
    assert (q(client).get(job_id)["state"], q(client).get(job_id)["attempts"]) == ("queued", 0)
    dev.close()


def test_old_files_are_cleaned(client, media):
    job_id = submit(client, media)
    on_loop(client, q(client).cancel, job_id)
    assert q(client).clean() == 0
    client.clock.now += 24 * 3600 + 1
    assert q(client).clean() == 1
    assert not (q(client).dir / job_id).exists()
