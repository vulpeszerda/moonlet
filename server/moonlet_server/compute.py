"""범용 작업 프로토콜: 맥미니에 계산이 모자랄 때 Moonlet 데스크톱 앱이 깔린 PC에 작업을 빌려 맡긴다(집주인 지시 LEADER-1480).

설계와 이유는 docs/compute-jobs.md. 원격 조종(rc.py)과 같은 웹소켓 /ws를 쓰지만 rc와 섞지 않는다 — rc는 줄을 세우지 않고
결과가 안 오면 "모름"으로 끝나지만, 작업은 줄을 서고 기기가 사라지면 회수해 다시 맡긴다.

웹소켓 프레임(routers/ws.py):
  기기 → 서버
    {"type":"job_hello","version":1,"enabled":bool,"paused":bool,"kinds":["ffmpeg"],"slots":1,"host":"…","wipes":true}
        맡을 수 있는지(연결마다, 바뀔 때마다). enabled = "계산 나눠 주기" 스위치(기본 꺼짐). paused = 사람이 PC를 쓰는 중.
        wipes = 앱이 죽어도 남은 임시 폴더를 지우는 버전(없으면 옛 앱 — sfw 작업만 준다).
    {"type":"job_claim","id"}                       제안을 받음 → running, 임대 시작
    {"type":"job_reject","id","reason"}             제안을 안 받음 → 다시 줄로(시도 수 안 셈)
    {"type":"job_progress","id","pct":0..100}       heartbeat — 임대를 늘린다(LEASE_S 안에 한 번은 와야 함)
    {"type":"job_result","id","ok":true,"output":{"size","sha256"}}   결과 파일은 먼저 PUT으로 올린다
    {"type":"job_result","id","ok":false,"error":{"code","message"}}  code가 RETURN_CODES면 돌려준 것(시도 수 안 셈)
  서버 → 기기
    {"type":"job_offer","id","kind","params","input":{"url","size","sha256","name"},"output":{"url"},"token","lease_s"}
    {"type":"job_cancel","id","reason"}
파일은 웹소켓에 싣지 않는다. 기기가 `GET <url>`로 입력을 받고 `PUT <url>`로 결과를 올린다(헤더 X-Job-Token, routers/compute.py).
url은 상대 경로라 기기가 지금 쓰는 서버 주소(집 Wi-Fi면 집 안 주소, AR-36)로 붙는다.

지키는 것
- kind는 화이트리스트(KINDS)이고 params는 kind마다 정한 값만 받는다. 명령줄·코드는 보내지 않는다 — 기기가 자기 표로 명령을 만든다.
- 맡는 기기 = 연결 중 · 집주인 계정 · desktop · job_hello가 켜짐이고 멈춤 아님 · 그 kind를 앎 · 빈 자리 있음.
- sfw가 아닌 작업은 남은 임시 폴더까지 지우는 앱(job_hello의 wipes)에만 준다(집주인 결정 UP-449 A, 설계 7절).
  원래 파일 이름은 기기에 보내지 않는다. 그런 기기가 없으면 줄에서 기다리다 expired.
- 작업 하나에 기기 하나. 임대가 끝나거나 끊기면 회수해 다시 줄로(max_attempts까지). 서버가 다시 켜지면 도는 작업은 줄로 돌아간다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select

from .db import Database
from .models import ComputeJob, User
from .realtime import Connection, ConnectionHub

log = logging.getLogger(__name__)

VERSION = 1
OFFER_S = 15.0       # 제안 뒤 이 안에 claim이 없으면 다시 줄로
LEASE_S = 60.0       # 임대 — job_progress마다 늘어난다
TICK_S = 2.0
KEEP_S = 24 * 3600   # 끝난 작업의 파일을 지우기까지
WAIT_S_DEFAULT = 30 * 60
WAIT_S_MAX = 24 * 3600
OUTPUT_MAX = 4 * 1024 ** 3
RETURN_CODES = ("paused", "disabled", "shutdown")  # 사람이 PC를 씀·스위치를 끔·앱 종료 — 기기 탓이 아니라 시도로 세지 않는다
FINAL = ("done", "failed", "expired", "cancelled")
ACTIVE = ("offered", "running")


class JobError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


# ---- 작업 종류(화이트리스트) ----

@dataclass(frozen=True)
class Kind:
    name: str
    check: Callable[[dict[str, Any]], dict[str, Any]]  # params → 기기에 보낼 params(틀리면 JobError)
    timeout_s: float                                   # 한 번 맡겨 끝날 때까지 최대
    output_ext: Callable[[dict[str, Any]], str]
    check_input: Callable[[Path], None] | None = None  # 줄에 넣기 전 입력 파일 검사(틀리면 JobError)


# 기기(데스크톱 FfmpegRunner)가 같은 이름으로 명령줄을 만든다. 서버는 이름과 숫자만 보낸다.
FFMPEG_PRESETS = {
    "audio_wav16k": "wav",   # 음성 인식 앞 단계: 모노 16kHz WAV
    "audio_m4a": "m4a",      # 소리만 AAC 128k
    "video_720p": "mp4",     # 720p H.264 + AAC
    "thumb_jpg": "jpg",      # at초의 한 장면
}


def _ffmpeg_check(params: dict[str, Any]) -> dict[str, Any]:
    preset = params.get("preset")
    if preset not in FFMPEG_PRESETS:
        raise JobError("bad_params", f"preset은 {'·'.join(FFMPEG_PRESETS)} 중 하나입니다")
    out: dict[str, Any] = {"preset": preset}
    if preset == "thumb_jpg":
        at = params.get("at", 0)
        if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at <= 86_400:
            raise JobError("bad_params", "at은 0~86400초입니다")
        out["at"] = float(at)
    extra = set(params) - set(out) - {"preset"}
    if extra:
        raise JobError("bad_params", f"모르는 params: {', '.join(sorted(extra))}")
    return out


# 음성 → 글(집주인 결정 UP-450 B3). 기기의 WhisperArgs와 같은 값. 입력은 wav·mp3·flac·ogg(영상은 먼저 ffmpeg audio_wav16k로).
WHISPER_LANGUAGES = ("ko", "en", "ja", "auto")
WHISPER_FORMATS = ("txt", "srt")  # 글만 · 시각이 붙은 자막


def _whisper_check(params: dict[str, Any]) -> dict[str, Any]:
    out = {"language": params.get("language", "ko"), "format": params.get("format", "txt")}
    if out["language"] not in WHISPER_LANGUAGES:
        raise JobError("bad_params", f"language는 {'·'.join(WHISPER_LANGUAGES)} 중 하나입니다")
    if out["format"] not in WHISPER_FORMATS:
        raise JobError("bad_params", f"format은 {'·'.join(WHISPER_FORMATS)} 중 하나입니다")
    if extra := set(params) - set(out):
        raise JobError("bad_params", f"모르는 params: {', '.join(sorted(extra))}")
    return out


# 그림 생성(집주인 결정 UP-450 B3). 기기의 ComfyArgs와 같은 값. ComfyUI에 넣을 작업 흐름·모델·스텝은 앱 안의 것만 쓴다.
# 프롬프트는 params가 아니라 입력 파일(JSON)로 받는다 — params는 표에 기록으로 남고, 입력 파일은 지워진다(nsfw, UP-449 A).
COMFY_SIDE = (512, 1536)
COMFY_PIXELS_MAX = 1_500_000   # VRAM 8GB 기준. SDXL이 잘 그리는 크기는 약 100만 픽셀
COMFY_COUNT_MAX = 4
COMFY_SEED_MAX = 2 ** 32 - 1
COMFY_PROMPT_MAX = 4000


def _comfy_check(params: dict[str, Any]) -> dict[str, Any]:
    """seed를 안 주면 여기서 골라 기록한다 — 같은 seed로 다시 만들 수 있게. 장마다 seed+0, +1, …"""
    out = {"width": params.get("width", 1024), "height": params.get("height", 1024), "count": params.get("count", 1),
           "seed": params.get("seed", secrets.randbelow(2 ** 31))}
    if any(isinstance(v, bool) or not isinstance(v, int) for v in out.values()):
        raise JobError("bad_params", "width·height·count·seed는 정수입니다")
    low, high = COMFY_SIDE
    if any(not low <= out[k] <= high or out[k] % 8 for k in ("width", "height")) or out["width"] * out["height"] > COMFY_PIXELS_MAX:
        raise JobError("bad_params", f"width·height는 {low}~{high}의 8의 배수이고 곱이 {COMFY_PIXELS_MAX} 이하입니다")
    if not 1 <= out["count"] <= COMFY_COUNT_MAX:
        raise JobError("bad_params", f"count는 1~{COMFY_COUNT_MAX}입니다")
    if not 0 <= out["seed"] <= COMFY_SEED_MAX:
        raise JobError("bad_params", f"seed는 0~{COMFY_SEED_MAX}입니다")
    if extra := set(params) - set(out):
        raise JobError("bad_params", f"모르는 params: {', '.join(sorted(extra))}")
    return out


def _comfy_input(path: Path) -> None:
    """입력 파일: {"prompt": "…", "negative": "…"(없어도 됨)}. 오류 글에 프롬프트를 싣지 않는다."""
    try:
        data = json.loads(path.read_bytes()) if path.stat().st_size <= 64 * 1024 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or set(data) - {"prompt", "negative"}:
        raise JobError("bad_input", "입력은 prompt·negative만 든 JSON입니다")
    prompt, negative = data.get("prompt"), data.get("negative", "")
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(negative, str) \
            or max(len(prompt), len(negative)) > COMFY_PROMPT_MAX:
        raise JobError("bad_input", f"prompt는 빈 글이 아니고, prompt·negative는 {COMFY_PROMPT_MAX}자까지입니다")


KINDS: dict[str, Kind] = {
    "ffmpeg": Kind("ffmpeg", _ffmpeg_check, 2 * 3600, lambda p: FFMPEG_PRESETS[p["preset"]]),
    "whisper": Kind("whisper", _whisper_check, 2 * 3600, lambda p: p["format"]),
    "comfy_sdxl": Kind("comfy_sdxl", _comfy_check, 3600, lambda p: "zip", _comfy_input),  # zip 안에 01.png, 02.png, …
}


# ---- 기기 상태(메모리) ----

@dataclass
class Worker:
    connection: Connection
    owner: bool
    enabled: bool = False
    paused: bool = False
    kinds: frozenset[str] = frozenset()
    slots: int = 1
    host: str = ""
    wipes: bool = False  # 앱이 죽어도 남은 임시 폴더를 지우는 버전인가(옛 앱은 이 칸을 안 보낸다)
    seen: float = field(default_factory=time.monotonic)

    def can_take(self, kind: str, sfw: bool, running: int) -> bool:
        return (self.owner and self.connection.platform == "desktop" and not self.connection.closed
                and self.enabled and not self.paused and kind in self.kinds and running < self.slots
                and (sfw or self.wipes))


def _hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


class ComputeQueue:
    def __init__(self, db: Database, hub: ConnectionHub, jobs_dir: Path, clock: Callable[[], float] = time.time):
        self.db = db
        self.hub = hub
        self.dir = jobs_dir
        self.clock = clock
        self._workers: dict[str, Worker] = {}
        self._tokens: dict[str, str] = {}          # 작업 → 지금 임대의 파일 토큰(메모리만 — 재시작하면 작업은 줄로 돌아간다)
        self._changed: dict[str, asyncio.Event] = {}
        self._task: asyncio.Task | None = None

    # ---- 수명 ----

    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.recover()
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def recover(self) -> int:
        """서버가 다시 켜졌다 — 맡겨 둔 작업은 기기가 무엇을 했는지 모르므로 줄로 돌린다(시도 수 안 셈)."""
        now = self.clock()
        with self.db.open() as s:
            jobs = s.scalars(select(ComputeJob).where(ComputeJob.state.in_(ACTIVE))).all()
            for job in jobs:
                self._requeue(job, now, count=False)
            s.commit()
            return len(jobs)

    async def _loop(self) -> None:
        last_clean = 0.0
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self.tick()
                if self.clock() - last_clean > 600:
                    last_clean = self.clock()
                    self.clean()
            except Exception:
                log.exception("작업 큐 점검 실패")

    # ---- 부르는 쪽(서버 코드) ----

    def submit(self, kind: str, params: dict[str, Any], input_path: Path, *, sfw: bool, origin: str,
               wait_s: float = WAIT_S_DEFAULT, max_attempts: int = 3) -> str:
        """작업을 줄에 넣고 id를 돌려준다. 입력 파일은 작업 폴더로 복사한다. sfw는 꼭 밝힌다(설계 7절)."""
        spec = KINDS.get(kind)
        if spec is None:
            raise JobError("bad_kind", f"kind는 {'·'.join(KINDS)} 중 하나입니다")
        if not isinstance(sfw, bool):
            raise JobError("bad_params", "sfw는 True/False로 밝힙니다")
        clean = spec.check(params if isinstance(params, dict) else {})
        if not input_path.is_file():
            raise JobError("no_input", "입력 파일이 없습니다")
        if spec.check_input:
            spec.check_input(input_path)
        if not 0 < wait_s <= WAIT_S_MAX or not 1 <= max_attempts <= 5:
            raise JobError("bad_params", "wait_s는 0~86400초, max_attempts는 1~5입니다")
        job_id = uuid.uuid4().hex
        folder = self.dir / job_id
        folder.mkdir(parents=True)
        shutil.copyfile(input_path, folder / "input")
        now = self.clock()
        with self.db.open() as s:
            s.add(ComputeJob(id=job_id, kind=kind, params=clean, sfw=sfw, origin=origin[:64], state="queued",
                             created_at=now, updated_at=now, wait_until=now + wait_s, max_attempts=max_attempts,
                             input_name=input_path.name[:255], input_size=(folder / "input").stat().st_size,
                             input_sha256=_hash(folder / "input")))
            s.commit()
        log.info("작업 줄에 넣음 id=%s kind=%s origin=%s", job_id, kind, origin)
        self.dispatch()
        return job_id

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.db.open() as s:
            job = s.get(ComputeJob, job_id)
            return self._view(job) if job else None

    def output_path(self, job_id: str) -> Path | None:
        job = self.get(job_id)
        if not job or job["state"] != "done":
            return None
        path = self.dir / job_id / f"output.{KINDS[job['kind']].output_ext(job['params'])}"
        return path if path.is_file() else None

    async def wait(self, job_id: str, timeout: float) -> dict[str, Any] | None:
        """끝날(FINAL) 때까지 기다린다. timeout이면 그때 상태."""
        deadline = time.monotonic() + timeout
        while True:
            job = self.get(job_id)
            if job is None or job["state"] in FINAL:
                return job
            left = deadline - time.monotonic()
            if left <= 0:
                return job
            event = self._changed.setdefault(job_id, asyncio.Event())
            try:
                await asyncio.wait_for(event.wait(), min(left, TICK_S))
            except asyncio.TimeoutError:
                pass
            event.clear()

    def cancel(self, job_id: str, reason: str = "cancelled") -> bool:
        with self.db.open() as s:
            job = s.get(ComputeJob, job_id)
            if job is None or job.state in FINAL:
                return False
            holder = job.device_id if job.state in ACTIVE else None
            self._finish(job, "cancelled", self.clock(), code="cancelled", message=reason)
            s.commit()
        if holder:
            self._send(holder, {"type": "job_cancel", "id": job_id, "reason": reason[:100]})
        return True

    def recent(self, n: int = 50) -> list[dict[str, Any]]:
        with self.db.open() as s:
            rows = s.scalars(select(ComputeJob).order_by(ComputeJob.created_at.desc()).limit(n)).all()
            return [self._view(j) for j in rows]

    def workers(self) -> list[dict[str, Any]]:
        """/UX 화면·관측용 — 기기마다 스위치·멈춤·아는 종류·맡은 수."""
        running = self._running_counts()
        return [{"device_id": d, "host": w.host, "enabled": w.enabled, "paused": w.paused, "kinds": sorted(w.kinds),
                 "wipes": w.wipes, "slots": w.slots, "running": running.get(d, 0), "eligible": w.owner and w.connection.platform == "desktop"}
                for d, w in self._workers.items()]

    # ---- 웹소켓 쪽 ----

    def on_frame(self, connection: Connection, frame: dict[str, Any]) -> None:
        kind = frame.get("type")
        if kind == "job_hello":
            self._hello(connection, frame)
            return
        worker = self._workers.get(connection.device_id)
        job_id = str(frame.get("id") or "")
        if worker is None or worker.connection is not connection or not job_id:
            return
        now = self.clock()
        with self.db.open() as s:
            job = s.get(ComputeJob, job_id)
            if job is None or job.device_id != connection.device_id or job.state not in ACTIVE:
                return  # 늦게 온 프레임·남의 작업은 버린다
            match kind:
                case "job_claim" if job.state == "offered":
                    job.state, job.lease_until, job.started_at, job.updated_at = "running", now + LEASE_S, now, now
                case "job_reject":
                    self._requeue(job, now, count=False)
                case "job_progress" if job.state == "running":
                    pct = frame.get("pct")
                    if isinstance(pct, int) and not isinstance(pct, bool) and 0 <= pct <= 100:
                        job.progress = pct
                    job.lease_until, job.updated_at = now + LEASE_S, now
                case "job_result" if job.state == "running":
                    self._result(job, frame, now)
                case _:
                    return
            s.commit()
        self._notify(job_id)
        self.dispatch()

    def on_disconnect(self, connection: Connection) -> None:
        worker = self._workers.get(connection.device_id)
        if worker is None or worker.connection is not connection:
            return
        del self._workers[connection.device_id]
        now = self.clock()
        with self.db.open() as s:
            for job in s.scalars(select(ComputeJob).where(ComputeJob.state.in_(ACTIVE),
                                                          ComputeJob.device_id == connection.device_id)).all():
                log.info("기기가 끊겨 작업을 회수 id=%s device=%s", job.id, connection.device_id)
                self._requeue(job, now, count=job.state == "running")
            s.commit()
        self.dispatch()

    def _hello(self, connection: Connection, frame: dict[str, Any]) -> None:
        raw_kinds = frame.get("kinds")
        kinds = frozenset(k for k in raw_kinds if isinstance(k, str) and k in KINDS) if isinstance(raw_kinds, list) else frozenset()
        slots = frame.get("slots")
        worker = self._workers.get(connection.device_id)
        if worker is None or worker.connection is not connection:
            with self.db.open() as s:
                user = s.get(User, connection.user_id)
                owner = bool(user and user.is_owner)
            worker = self._workers[connection.device_id] = Worker(connection, owner)
        worker.enabled = frame.get("enabled") is True
        worker.paused = frame.get("paused") is True
        worker.kinds = kinds
        worker.slots = slots if isinstance(slots, int) and not isinstance(slots, bool) and 1 <= slots <= 4 else 1
        worker.host = str(frame.get("host") or "")[:64]
        worker.wipes = frame.get("wipes") is True
        worker.seen = time.monotonic()
        if not worker.enabled or worker.paused:
            # 끄거나 멈추면 아직 claim 안 한 제안은 바로 거둔다. 도는 작업은 기기가 job_result(paused)로 돌려준다.
            with self.db.open() as s:
                for job in s.scalars(select(ComputeJob).where(ComputeJob.state == "offered",
                                                              ComputeJob.device_id == connection.device_id)).all():
                    self._requeue(job, self.clock(), count=False)
                s.commit()
        self.dispatch()

    def _result(self, job: ComputeJob, frame: dict[str, Any], now: float) -> None:
        self._tokens.pop(job.id, None)
        if frame.get("ok") is True:
            out = frame.get("output") if isinstance(frame.get("output"), dict) else {}
            path = self.dir / job.id / f"output.{KINDS[job.kind].output_ext(job.params)}"
            if not path.is_file():
                self._fail_or_retry(job, now, "no_output", "결과 파일이 올라오지 않았어요")
            elif out.get("sha256") != _hash(path) or out.get("size") != path.stat().st_size:
                path.unlink(missing_ok=True)
                self._fail_or_retry(job, now, "bad_output", "결과 파일이 기기가 알린 것과 달라요")
            else:
                job.output_size, job.output_sha256, job.progress = path.stat().st_size, out["sha256"], 100
                self._finish(job, "done", now)
            return
        error = frame.get("error") if isinstance(frame.get("error"), dict) else {}
        code = str(error.get("code") or "failed")[:32]
        message = str(error.get("message") or "")[:300]
        if code in RETURN_CODES:
            self._requeue(job, now, count=False)
        else:
            self._fail_or_retry(job, now, code, message)

    # ---- 상태 바꾸기 ----

    def _requeue(self, job: ComputeJob, now: float, count: bool) -> None:
        self._tokens.pop(job.id, None)
        (self.dir / job.id / "output.part").unlink(missing_ok=True)
        if count:
            job.attempts += 1
            if job.attempts >= job.max_attempts:
                self._finish(job, "failed", now, code="lost", message=f"{job.attempts}번 맡겼지만 끝나지 않았어요")
                return
        job.state, job.device_id, job.lease_until, job.progress, job.updated_at = "queued", None, None, 0, now

    def _fail_or_retry(self, job: ComputeJob, now: float, code: str, message: str) -> None:
        job.attempts += 1
        if job.attempts >= job.max_attempts:
            self._finish(job, "failed", now, code=code, message=message)
        else:
            job.error_code, job.error_message = code, message
            job.state, job.device_id, job.lease_until, job.progress, job.updated_at = "queued", None, None, 0, now

    def _finish(self, job: ComputeJob, state: str, now: float, code: str | None = None, message: str | None = None) -> None:
        self._tokens.pop(job.id, None)
        job.state, job.lease_until, job.updated_at = state, None, now
        if code is not None:
            job.error_code, job.error_message = code, message
        self._notify(job.id)

    def _notify(self, job_id: str) -> None:
        if event := self._changed.get(job_id):
            event.set()

    # ---- 점검·배정 ----

    def tick(self) -> None:
        """임대·제안·기다림 기한을 보고, 기한이 지난 작업을 회수한다. 그 뒤 배정."""
        now = self.clock()
        cancels: list[tuple[str, str]] = []
        with self.db.open() as s:
            for job in s.scalars(select(ComputeJob).where(ComputeJob.state.in_(("queued", *ACTIVE)))).all():
                if job.state == "queued" and now >= job.wait_until:
                    self._finish(job, "expired", now, code="no_worker", message="맡을 PC가 없었어요")
                elif job.state == "offered" and now >= job.updated_at + OFFER_S:
                    self._requeue(job, now, count=False)
                elif job.state == "running" and job.lease_until is not None and now >= job.lease_until:
                    log.info("임대가 끝나 작업을 회수 id=%s device=%s", job.id, job.device_id)
                    cancels.append((job.device_id or "", job.id))
                    self._requeue(job, now, count=True)
                elif job.state == "running" and job.started_at is not None and now >= job.started_at + KINDS[job.kind].timeout_s:
                    cancels.append((job.device_id or "", job.id))
                    self._finish(job, "failed", now, code="timeout", message="너무 오래 걸렸어요")
            s.commit()
        for device_id, job_id in cancels:
            self._send(device_id, {"type": "job_cancel", "id": job_id, "reason": "lease"})
        self.dispatch()

    def _running_counts(self) -> dict[str, int]:
        with self.db.open() as s:
            counts: dict[str, int] = {}
            for device_id in s.scalars(select(ComputeJob.device_id).where(ComputeJob.state.in_(ACTIVE))).all():
                if device_id:
                    counts[device_id] = counts.get(device_id, 0) + 1
            return counts

    def dispatch(self) -> int:
        """줄 선 작업을 맡을 수 있는 기기에 제안한다. 오래된 작업부터, 기기는 맡은 수가 적고 최근에 알린 쪽부터."""
        if not self._workers:
            return 0
        now = self.clock()
        running = self._running_counts()
        offers: list[tuple[Worker, dict[str, Any]]] = []
        with self.db.open() as s:
            for job in s.scalars(select(ComputeJob).where(ComputeJob.state == "queued")
                                 .order_by(ComputeJob.created_at)).all():
                able = [(d, w) for d, w in self._workers.items()
                        if w.can_take(job.kind, job.sfw, running.get(d, 0)) and self.hub.get(d) is w.connection]
                if not able:
                    continue
                device_id, worker = min(able, key=lambda dw: (running.get(dw[0], 0), -dw[1].seen))
                token = secrets.token_urlsafe(24)
                self._tokens[job.id] = token
                job.state, job.device_id, job.updated_at, job.lease_until = "offered", device_id, now, None
                running[device_id] = running.get(device_id, 0) + 1
                offers.append((worker, {
                    "type": "job_offer", "id": job.id, "kind": job.kind, "params": job.params,
                    "input": {"url": f"/api/compute/jobs/{job.id}/input", "size": job.input_size,
                              "sha256": job.input_sha256, "name": job.input_name if job.sfw else ""},
                    "output": {"url": f"/api/compute/jobs/{job.id}/output"},
                    "token": token, "lease_s": int(LEASE_S)}))
            s.commit()
        for worker, frame in offers:
            try:
                worker.connection.enqueue(frame)
            except ConnectionError:
                pass  # 끊김 — on_disconnect가 회수한다
        return len(offers)

    def _send(self, device_id: str, frame: dict[str, Any]) -> None:
        connection = self.hub.get(device_id)
        if connection is not None:
            try:
                connection.enqueue(frame)
            except ConnectionError:
                pass

    # ---- 파일(routers/compute.py) ----

    def check_token(self, job_id: str, token: str) -> ComputeJob:
        """지금 임대를 쥔 기기의 토큰인가. 아니면 JobError."""
        expected = self._tokens.get(job_id)
        if not expected or not token or not secrets.compare_digest(expected, token):
            raise JobError("forbidden", "이 작업의 파일을 다룰 수 없어요")
        with self.db.open() as s:
            job = s.get(ComputeJob, job_id)
            if job is None or job.state not in ACTIVE:
                raise JobError("forbidden", "이 작업의 파일을 다룰 수 없어요")
            s.expunge(job)
            return job

    def input_file(self, job_id: str, token: str) -> Path:
        self.check_token(job_id, token)
        return self.dir / job_id / "input"

    async def save_output(self, job_id: str, token: str, chunks) -> int:
        job = self.check_token(job_id, token)
        if job.state != "running":
            raise JobError("forbidden", "작업을 받은(claim) 뒤에 올립니다")
        part = self.dir / job_id / "output.part"
        size = 0
        with part.open("wb") as f:
            async for chunk in chunks:
                size += len(chunk)
                if size > OUTPUT_MAX:
                    f.close()
                    part.unlink(missing_ok=True)
                    raise JobError("too_large", "결과 파일이 너무 커요")
                f.write(chunk)
        self.check_token(job_id, token)  # 올리는 사이 회수됐으면 버린다
        part.replace(self.dir / job_id / f"output.{KINDS[job.kind].output_ext(job.params)}")
        return size

    def clean(self) -> int:
        """끝난 지 KEEP_S가 지난 작업 폴더를 지운다(줄은 기록으로 남긴다)."""
        now = self.clock()
        removed = 0
        with self.db.open() as s:
            for job_id in s.scalars(select(ComputeJob.id).where(ComputeJob.state.in_(FINAL),
                                                                ComputeJob.updated_at < now - KEEP_S)).all():
                folder = self.dir / job_id
                if folder.exists():
                    shutil.rmtree(folder, ignore_errors=True)
                    removed += 1
        return removed

    @staticmethod
    def _view(job: ComputeJob) -> dict[str, Any]:
        return {"id": job.id, "kind": job.kind, "params": job.params, "sfw": job.sfw, "origin": job.origin,
                "state": job.state, "device_id": job.device_id, "progress": job.progress, "attempts": job.attempts,
                "created_at": job.created_at, "updated_at": job.updated_at, "error_code": job.error_code,
                "error_message": job.error_message, "output_size": job.output_size, "output_sha256": job.output_sha256}
