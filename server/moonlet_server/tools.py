"""미디어 스튜디오의 생성 도구 연동 — 계약 `moonlet-media/1`(docs/media-tool-contract.md, 설계 AR-18·AR-19).

도구(image-gen, shorts-factory)를 import하지 않는다. 설정에 적힌 실행 파일을 subprocess로 불러 JSON을 받는다.
  - 읽기: `capabilities`(1분 캐시, 계약 버전이 다르면 그 도구를 안 씀) · `sets` · `set` · `file`
  - 실시간: 도구마다 `watch --since <seq>`를 띄워 두고 seq를 DB에 남긴다. 사건은 SDUI 주제 갱신으로 넘긴다.
  - 맞추기: 서버가 켜질 때와 `reset`을 받을 때 `sets`를 읽어, 모르는 세트(앱 밖 Claude 세션·옛 기록)를 집주인 비공개로 들인다.

누가 무엇을 볼 수 있나는 도구가 아니라 Moonlet DB(`studio_sets`)가 정한다. 트랙은 메뉴 키로만 정한다(`track_of`).
"""

import asyncio
import hashlib
import hmac
import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Device, Record, StudioSet, User, utcnow
from .push import PushLane, PushSender

log = logging.getLogger(__name__)

CONTRACT = "moonlet-media/1"
# 메뉴 키 → 트랙. 앱이 보낸 트랙 값은 받지 않는다(사람이 정한 대로 메뉴가 정한다).
TRACKS = {"studio": "sfw", "studio.private": "nsfw"}
MENU_OF_TRACK = {v: k for k, v in TRACKS.items()}
WATCH_COLLECTION = "studio_watch"  # 도구마다 마지막으로 받은 사건 seq
NOTIFIED_COLLECTION = "studio_notified"  # 완료 알림을 보낸 작업
SET_ID = re.compile(r"^[0-9A-Za-z가-힣._-]{1,128}$")
IMAGE_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
JOB_ID = re.compile(r"^j_[0-9A-Za-z]{6,32}$")
VARIANTS = ("thumb", "preview", "original")
CAPS_SECONDS = 60.0
# 서명 링크 유효 시간. 끊는 단위로 맞춰 같은 화면이면 같은 주소가 나온다(이미지 캐시가 맞게).
LINK_STEP = {"sfw": 3600, "nsfw": 300}  # sfw 2시간(시 단위), nsfw 10분(5분 단위)
JOB_STATUS = {"job.queued": "queued", "job.started": "running", "job.progress": "running",
              "job.done": "done", "job.failed": "failed", "job.canceled": "canceled"}
# 3단계(AR-23): 쇼츠 프로젝트·캐릭터도 세트다. 장 수·표지는 `images[]`로 세지 않고 도구 값(count·cover)을 쓴다.
TOOL_COUNTED = ("shorts", "character")


def track_of(feature: str) -> str:
    """화면·동작·파일 링크·푸시가 모두 이것만 쓴다."""
    return TRACKS[feature]


class ToolError(Exception):
    """도구 명령 실패. message는 가족에게 그대로 보여 줄 문장, code·exit_code는 계약 1절."""

    def __init__(self, message: str, code: str = "internal", exit_code: int = 1):
        super().__init__(message)
        self.message = message
        self.code = code
        self.exit_code = exit_code


@dataclass(frozen=True)
class Tool:
    name: str  # capabilities.tool
    cli: str
    caps: dict

    @property
    def data_root(self) -> Path:
        return Path(self.caps.get("data_root") or "/nonexistent").expanduser()

    @property
    def data_roots(self) -> list[Path]:
        """파일을 둘 수 있는 폴더 전부(계약 2단계 — 영상은 트랙마다 다른 폴더). 없으면 data_root 하나."""
        roots = [Path(str(p)).expanduser() for p in self.caps.get("data_roots") or [] if p]
        return roots or [self.data_root]

    def accepts(self, track: str) -> bool:
        return track in self.caps.get("tracks", [])

    def video_models(self, track: str) -> list[dict]:
        """그 트랙의 영상 모델. 이미지 `models[]`와 따로 둔다 — 이미지 폼에 영상 모델이 끼지 않게(계약 2단계 1절)."""
        if not self.accepts(track) or "video" not in self.caps.get("kinds", []):
            return []
        return [m for m in self.caps.get("video_models") or [] if track in m.get("tracks", []) and m.get("name")]


def _error(stderr: str, code: int) -> ToolError:
    for line in reversed(stderr.strip().splitlines()):
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("error"):
            return ToolError(str(data["error"]), str(data.get("code") or "internal"), code)
    return ToolError("도구가 실패했어요", "internal", code)


class ToolCli:
    def __init__(self, settings):
        self.settings = settings
        self._caps: dict[str, tuple[float, Tool | None]] = {}

    def paths(self) -> list[str]:
        return [str(Path(p.strip()).expanduser()) for p in self.settings.studio_tools.split(",") if p.strip()]

    def run(self, cli: str, *args: str, stdin: dict | None = None, timeout: float | None = None) -> Any:
        """위치 인자는 부르는 쪽이 정규식으로 검사한 값만 넘긴다(계약 1절 ID 형식)."""
        try:
            p = subprocess.run(
                [cli, *args, "--json"] + (["-"] if stdin is not None else []),
                input=json.dumps(stdin, ensure_ascii=False) if stdin is not None else None,
                capture_output=True, text=True, timeout=timeout or self.settings.studio_cli_timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            raise ToolError("도구가 제때 응답하지 않았어요") from None
        except OSError:
            raise ToolError("도구를 실행하지 못했어요") from None
        if p.returncode != 0:
            raise _error(p.stderr, p.returncode)
        try:
            return json.loads(p.stdout)
        except json.JSONDecodeError:
            raise ToolError("도구 응답을 읽지 못했어요") from None

    def probe(self, cli: str, now: float | None = None) -> Tool | None:
        """도구 하나의 capabilities(1분 캐시). 실패하거나 계약 버전이 다르면 None — 그 도구는 쓰지 않는다."""
        now = now if now is not None else time.monotonic()
        cached = self._caps.get(cli)
        if cached and now - cached[0] < CAPS_SECONDS:
            return cached[1]
        tool, why = None, ""
        try:
            caps = self.run(cli, "capabilities")
        except ToolError as e:
            why = e.message
        else:
            if isinstance(caps, dict) and caps.get("contract") == CONTRACT and caps.get("tool"):
                tool = Tool(name=str(caps["tool"]), cli=cli, caps=caps)
            else:
                why = f"계약이 다름({caps.get('contract') if isinstance(caps, dict) else None})"
        if cached is None or (cached[1] is None) != (tool is None):  # 1분마다 부르니 상태가 바뀔 때만 남긴다
            log.info("미디어 도구 %s %s", cli, "준비됨" if tool else f"쓰지 않음: {why}")
        self._caps[cli] = (now, tool)
        return tool

    def tools(self) -> list[Tool]:
        return [t for t in (self.probe(p) for p in self.paths()) if t]

    def tool(self, name: str) -> Tool | None:
        return next((t for t in self.tools() if t.name == name), None)

    # 읽기
    def sets(self, tool: Tool) -> list[dict]:
        return self.run(tool.cli, "sets", "--limit=10000").get("sets", [])

    def set(self, tool: Tool, set_key: str) -> dict:
        return self.run(tool.cli, "set", _set_id(set_key))

    # 만들기·바꾸기(계약 2.2~2.8). 요청 본문은 stdin JSON으로 — 프롬프트가 명령줄 인자로 새지 않게.
    def translate(self, tool: Tool, track: str, texts: list[str]) -> list[dict]:
        return self.run(tool.cli, "translate", stdin={"track": track, "texts": texts}, timeout=60).get("items", [])

    def submit(self, tool: Tool, request: dict, dry_run: bool = False) -> dict:
        return self.run(tool.cli, "submit", *(["--dry-run"] if dry_run else []), stdin=request)

    def shorts_update(self, tool: Tool, request: dict) -> dict:
        """쇼츠 씬 고치기(계약 3단계 2.2). 번역·guard 때문에 느려 제한을 60초로 둔다. 걸리면 아무것도 저장되지 않는다."""
        return self.run(tool.cli, "shorts-update", stdin=request, timeout=60)

    def active_jobs(self, tool: Tool) -> list[dict]:
        return self.run(tool.cli, "jobs", "--status=active").get("jobs", [])

    def cancel(self, tool: Tool, job: str) -> dict:
        if not JOB_ID.match(job or ""):
            raise ToolError("잘못된 작업이에요", "bad_request", 2)
        return self.run(tool.cli, "cancel", job)

    def delete(self, tool: Tool, set_key: str, image: str | None = None) -> dict:
        if image is not None and (not IMAGE_ID.match(image) or image.startswith("-")):
            raise ToolError("잘못된 장이에요", "bad_request", 2)
        return self.run(tool.cli, "delete", _set_id(set_key), *([image] if image else []))

    def pod(self, tool: Tool, action: str) -> dict:
        if action not in ("status", "up", "down"):
            raise ToolError("잘못된 요청이에요", "bad_request", 2)
        return self.run(tool.cli, "pod", action)

    def file(self, tool: Tool, set_key: str, image: str, variant: str) -> Path:
        """그 장의 파일 경로. 실제 경로가 도구 data_roots 어디에도 들지 않으면 거절한다(계약 2.6)."""
        if image != "sheet" and (not IMAGE_ID.match(image or "") or image.startswith("-")):
            raise ToolError("잘못된 장이에요", "bad_request", 2)
        if variant not in VARIANTS:
            raise ToolError("잘못된 요청이에요", "bad_request", 2)
        info = self.run(tool.cli, "file", f"--variant={variant}", _set_id(set_key), image)
        real = Path(str(info.get("path") or "")).resolve()
        if (not str(info.get("path") or "") or not real.is_file()
                or not any(real.is_relative_to(root.resolve()) for root in tool.data_roots)):
            raise ToolError("파일이 없어요", "file_missing", 4)
        return real


def _set_id(value: str) -> str:
    if not SET_ID.match(value or "") or value.startswith("-"):
        raise ToolError("잘못된 기록이에요", "bad_request", 2)
    return value


# ---- 누가 무엇을 보나(설계 3.3) ----


def can_view_set(user: User, row: StudioSet) -> bool:
    """메뉴 권한은 부르는 쪽(화면·링크)이 따로 본다. nsfw는 집주인만, sfw는 집주인·만든 사람·공유된 것."""
    if row.track != "sfw":
        return user.is_owner
    return user.is_owner or row.owner_id == user.id or row.shared


def has_menu(user: User, track: str) -> bool:
    """그 트랙의 메뉴를 지금 쓸 수 있나. 비공개 메뉴는 역할이 아니라 집주인 계정에만 붙는다."""
    if track == "nsfw":
        return user.is_owner
    return user.is_owner or "studio" in user.role.permission_keys


# ---- 서명 파일 링크(설계 3.4) ----
# SDUI image 노드는 로그인 헤더 없이 불러오므로, 화면을 그릴 때 그 사람 앞으로 서명한 짧은 링크를 넣는다.
# 경로는 URL에 넣지 않는다 — 세트 번호·장 id만 싣고, 받을 때 권한을 다시 본다(routers/studio.py).


def file_link(secret: str, user_id: int, row: StudioSet, image: str, variant: str, now: float | None = None) -> str:
    step = LINK_STEP.get(row.track, LINK_STEP["nsfw"])
    exp = (int(now or time.time()) // step + 2) * step
    query = urlencode({"u": user_id, "s": row.id, "i": image, "v": variant, "exp": exp,
                       "sig": _sign(secret, user_id, row.id, image, variant, exp)})
    return f"/api/studio/file?{query}"


def check_link(secret: str, user_id: int, set_id: int, image: str, variant: str, exp: int, sig: str,
               track: str, now: float | None = None) -> bool:
    now = now or time.time()
    # 트랙의 최대 유효 시간보다 먼 만료는 받지 않는다(sfw 링크 모양으로 nsfw를 오래 열지 못하게).
    if not now < exp <= now + 2 * LINK_STEP.get(track, LINK_STEP["nsfw"]):
        return False
    return hmac.compare_digest(sig, _sign(secret, user_id, set_id, image, variant, exp))


def _sign(secret: str, user_id: int, set_id: int, image: str, variant: str, exp: int) -> str:
    msg = f"studio-file\n{user_id}\n{set_id}\n{image}\n{variant}\n{exp}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


# ---- 기록 들이기·맞추기(설계 4절) ----


def owner_id(session: Session) -> int | None:
    return session.scalars(select(User.id).where(User.is_owner.is_(True)).order_by(User.id)).first()


def adopt(session: Session, tool: str, summary: dict) -> StudioSet | None:
    """도구가 알려 준 세트를 들인다. 이미 있으면 장 수·표지만 고친다.

    앱에서 낸 세트(`requested_by: moonlet:<사람>`)는 그 사람·그 트랙으로, 그 밖(Claude 세션·옛 기록)은
    집주인 소유·비공개(nsfw)·공유 안 함·'앱 밖'으로 들인다(집주인 답 UP-87). commit은 부르는 쪽이 한다.
    """
    key = str(summary.get("set") or "")
    if not SET_ID.match(key):
        return None
    row = session.scalars(select(StudioSet).where(StudioSet.tool == tool, StudioSet.set_key == key)).first()
    if row is None:
        user_id, track, source = _requester(session, summary)
        if user_id is None:
            user_id, track, source = owner_id(session), "nsfw", "outside"
        row = StudioSet(tool=tool, set_key=key, track=track, owner_id=user_id, source=source,
                        kind=str(summary.get("kind") or "image")[:16], status="ready",
                        created_at=_when(summary.get("created_at")))
        session.add(row)
    if summary.get("kind"):  # 사건으로 먼저 들인 세트도 `set`을 읽으면 영상(video)으로 맞춰진다
        row.kind = str(summary["kind"])[:16]
    if row.kind == "character":  # 캐릭터는 누가 만들었든 집주인 비공개(계약 3단계 3.2) — 가족 쪽으로 새지 않게
        row.track, row.owner_id, row.shared, row.shared_at = "nsfw", owner_id(session), False, None
    row.title = str(summary.get("title") or key)[:200]
    row.recipe = str(summary["recipe"])[:64] if summary.get("recipe") else None
    row.model = str(summary["model"])[:64] if summary.get("model") else None
    if "count" in summary or "images" in summary:
        count, cover = _count_cover(summary, row.kind)
        row.count, row.cover = count, cover
    row.updated_at = utcnow()
    return row


def _requester(session: Session, summary: dict) -> tuple[int | None, str, str]:
    by, track = str(summary.get("requested_by") or ""), summary.get("track")
    if by.startswith("moonlet:") and by[8:].isdigit() and track in MENU_OF_TRACK:
        user = session.get(User, int(by[8:]))
        if user is not None and (track == "sfw" or user.is_owner):
            return user.id, track, "app"
    return None, "nsfw", "outside"


def _when(value) -> datetime:
    """도구의 ISO 시각(시간대 포함) → UTC. 없거나 읽을 수 없으면 지금."""
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return utcnow()
    return when.astimezone(UTC) if when.tzinfo else when.replace(tzinfo=UTC)


def _count_cover(summary: dict, kind: str | None = None) -> tuple[int, str | None]:
    if "images" in summary and not (kind in TOOL_COUNTED and "count" in summary):  # `set`의 전체 모양
        ok = [i for i in summary["images"] if i.get("state") == "ok"]
        cover = next((i["image"] for i in ok if not i.get("hidden")), None)
        return len(ok), cover
    return int(summary.get("count") or 0), summary.get("cover") or None


def reconcile(session: Session, tool: str, sets: list[dict]) -> int:
    """도구의 세트 목록을 DB와 맞춘다. 두 번 돌려도 그대로다. 들인(새로 생긴) 수를 돌려준다."""
    known = set(session.scalars(select(StudioSet.set_key).where(StudioSet.tool == tool)))
    added = 0
    for summary in sets:
        if adopt(session, tool, summary) is not None and summary.get("set") not in known:
            added += 1
    session.commit()
    return added


def saved_seq(session: Session, tool: str) -> int | None:
    record = _watch_record(session, tool)
    return None if record is None else int(record.data.get("seq", 0))


def save_seq(session: Session, tool: str, seq: int) -> None:
    record = _watch_record(session, tool)
    if record is None:
        session.add(Record(collection=WATCH_COLLECTION, data={"tool": tool, "seq": seq}))
    elif record.data.get("seq") != seq:
        record.data = {"tool": tool, "seq": seq}
    session.commit()


def _watch_record(session: Session, tool: str) -> Record | None:
    return next((r for r in session.scalars(select(Record).where(Record.collection == WATCH_COLLECTION))
                 if r.data.get("tool") == tool), None)


# ---- 실시간: watch → SDUI 주제 갱신 ----


class StudioWatcher:
    """준비된 도구마다 `watch`를 하나씩 띄워 두고, 사건으로 DB(상태·장 수·표지)를 고치고 화면 주제를 갱신한다.

    재시작 뒤에는 DB에 남긴 seq부터 이어 받는다(놓친 완료도 받는다). 도구가 `reset`을 주면 `sets`로 다시 맞춘다.
    사건에는 프롬프트·경로가 없다(계약 2.9) — 주제 이름에도 세트 폴더 이름 대신 Moonlet 세트 번호를 쓴다.
    """

    def __init__(self, settings, db, hub, push: PushSender | None = None, notices=None):
        self.settings = settings
        self.db = db
        self.hub = hub
        self.push = PushLane.wrap(push)  # 알림 푸시 줄 — 화면 갱신 묶음이 FCM을 기다리지 않게(#587)
        self.notices = notices  # notices.NoticeBoard — 해결된 알림 지우기
        self.cli = ToolCli(settings)
        self.finished: list[tuple[str, dict]] = []  # (도구, job.done·job.failed 사건) — flush 때 알린다
        self.tasks: dict[str, asyncio.Task] = {}
        self.reconciled: set[str] = set()
        self.latest: dict[str, int] = {}  # 도구 → hello가 알려 준 지금 seq
        self.pending: dict[str, set[str]] = {}  # 트랙 → 주제
        self.changed: dict[str, set[str]] = {}  # 도구 → 다시 읽을 세트
        self._main: asyncio.Task | None = None

    def start(self) -> None:
        self._main = asyncio.create_task(self._loop())

    async def close(self) -> None:
        tasks = [t for t in [self._main, *self.tasks.values()] if t]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _loop(self) -> None:
        last_scan = -1e9
        last_flush = 0.0
        while True:
            now = time.monotonic()
            if now - last_scan >= self.settings.studio_scan_seconds:
                last_scan = now
                for tool in await asyncio.to_thread(self.cli.tools):
                    task = self.tasks.get(tool.name)
                    if task is None or task.done():
                        self.tasks[tool.name] = asyncio.create_task(self._watch(tool))
            if (self.pending or self.changed) and now - last_flush >= self.settings.tf_flush_seconds:
                last_flush = now
                await self.flush()
            await asyncio.sleep(0.5)

    async def _watch(self, tool: Tool) -> None:
        if tool.name not in self.reconciled:  # 서버가 켜진 뒤 처음 붙을 때 한 번
            await self.reconcile(tool)
        with self.db.open() as session:
            since = saved_seq(session, tool.name)
        args = [tool.cli, "watch", "--json"] + ([f"--since={since}"] if since is not None else [])
        try:
            proc = await asyncio.create_subprocess_exec(
                *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=1 << 20
            )
        except OSError as e:
            log.warning("미디어 도구 watch 실행 실패 %s: %s", tool.name, e)
            return
        try:
            assert proc.stdout is not None
            async for line in proc.stdout:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    await self.handle(tool, event)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def reconcile(self, tool: Tool) -> None:
        try:
            sets = await asyncio.to_thread(self.cli.sets, tool)
        except ToolError as e:
            log.warning("미디어 기록 맞추기 실패 %s: %s", tool.name, e.message)
            return
        with self.db.open() as session:
            added = reconcile(session, tool.name, sets)
        self.reconciled.add(tool.name)
        if added:
            log.info("미디어 기록 %s건을 들였습니다(%s)", added, tool.name)
        self.pending.setdefault("sfw", set()).add("studio")
        self.pending.setdefault("nsfw", set()).add("studio.private")

    async def handle(self, tool: Tool, event: dict) -> None:
        kind = str(event.get("type") or "")
        if kind == "hello":
            if event.get("contract") != CONTRACT:
                log.warning("미디어 도구 watch 계약이 다릅니다 %s", tool.name)
            self.latest[tool.name] = int(event.get("latest") or 0)
            with self.db.open() as session:
                if saved_seq(session, tool.name) is None:  # 처음 붙음: 지난 세트는 맞추기로 들였으니 지금부터 받는다
                    save_seq(session, tool.name, self.latest[tool.name])
            return
        if kind == "reset":  # 남긴 seq가 너무 오래돼 이어 받을 수 없다 — 다시 맞추고 도구의 지금 seq부터
            await self.reconcile(tool)
            with self.db.open() as session:
                save_seq(session, tool.name, self.latest.get(tool.name, 0))
            return
        if kind == "pod.state":
            for track in ("sfw", "nsfw"):
                self.pending.setdefault(track, set()).add(f"studio:pod:{tool.name}")
        set_key = str(event.get("set") or "")
        if SET_ID.match(set_key):
            with self.db.open() as session:
                row = session.scalars(select(StudioSet).where(StudioSet.tool == tool.name, StudioSet.set_key == set_key)).first()
                if row is None and kind == "set.created" and not str(event.get("requested_by") or "").startswith("moonlet:"):
                    # 앱 밖에서 생긴 세트 — 바로 들인다. 앱에서 낸 세트는 제출한 쪽이 넣는다(먼저 오면 다음 맞추기·변경에서).
                    row = adopt(session, tool.name, {"set": set_key, "track": None, "requested_by": None, "title": set_key,
                                                     "kind": event.get("kind") or "image"})
                if row is not None:
                    if kind in JOB_STATUS:
                        row.status = JOB_STATUS[kind]
                        row.updated_at = utcnow()
                    session.commit()
                    menu = MENU_OF_TRACK.get(row.track, "studio.private")
                    self.pending.setdefault(row.track, set()).update({menu, f"studio:set:{row.id}"})
                    if kind in ("set.created", "set.changed", "image.added", "image.hidden", "job.done"):
                        self.changed.setdefault(tool.name, set()).add(set_key)
                    if kind in ("job.done", "job.failed") and JOB_ID.match(str(event.get("job") or "")):
                        self.finished.append((tool.name, event))
        if isinstance(event.get("seq"), int) and event["seq"] > 0:
            with self.db.open() as session:
                save_seq(session, tool.name, event["seq"])

    async def flush(self) -> None:
        changed, self.changed = self.changed, {}
        for name, keys in changed.items():
            tool = next((t for t in await asyncio.to_thread(self.cli.tools) if t.name == name), None)
            if tool is None:
                continue
            for key in sorted(keys):
                try:
                    detail = await asyncio.to_thread(self.cli.set, tool, key)
                except ToolError as e:
                    if e.code == "not_found":  # 세트를 통째로 지움(.trash로 옮김)
                        with self.db.open() as session:
                            for row in session.scalars(select(StudioSet).where(StudioSet.tool == name, StudioSet.set_key == key)):
                                row.status, row.updated_at = "deleted", utcnow()
                            session.commit()
                    else:
                        log.info("미디어 세트 다시 읽기 실패 %s: %s", name, e.message)
                    continue
                with self.db.open() as session:
                    adopt(session, name, detail)
                    session.commit()
        pending, self.pending = self.pending, {}
        for track, topics in pending.items():
            with self.db.open() as session:
                # 비공개 기록의 갱신은 집주인 기기에만 보낸다. sfw 주제 이름에는 내용이 없어 모두에게 보낸다.
                user_ids = None if track == "sfw" else set(session.scalars(select(User.id).where(User.is_owner.is_(True))))
            await self.hub.broadcast({"type": "ui", "topics": sorted(topics)}, user_ids=user_ids)
        finished, self.finished = self.finished, []
        for name, event in finished:
            await self.notify_done(name, event)

    async def notify_done(self, tool_name: str, event: dict) -> None:
        """앱에서 낸 작업이 끝나면 낸 사람의 안드로이드 기기에만 알린다(설계 3.5). Claude 세션 작업은 알리지 않는다.

        낸 사람은 사건이 아니라 도구의 작업 기록(`show`)에서 읽는다 — 남의 세트에 [이어서 더 뽑기]를 한 사람도 맞게.
        알린 작업은 DB에 남겨 watch 재연결·재시작 뒤 같은 사건을 다시 받아도 두 번 보내지 않는다.
        """
        if self.push is None:
            return
        job = str(event["job"])
        tool = next((t for t in await asyncio.to_thread(self.cli.tools) if t.name == tool_name), None)
        if tool is None:
            return
        try:
            info = await asyncio.to_thread(self.cli.run, tool.cli, "show", job)
        except ToolError as e:
            log.info("미디어 작업 확인 실패 %s %s: %s", tool_name, job, e.message)
            return
        by = str(info.get("requested_by") or "")
        if not (by.startswith("moonlet:") and by[8:].isdigit()):
            return
        with self.db.open() as session:
            if any(r.data.get("job") == job and r.data.get("tool") == tool_name
                   for r in session.scalars(select(Record).where(Record.collection == NOTIFIED_COLLECTION))):
                return
            row = session.scalars(select(StudioSet).where(
                StudioSet.tool == tool_name, StudioSet.set_key == str(event.get("set") or ""))).first()
            user = session.get(User, int(by[8:]))
            if row is None or user is None:
                return
            payload = notice_payload(row, job, event, info)
            session.add(Record(collection=NOTIFIED_COLLECTION, data={"tool": tool_name, "job": job}))
            session.commit()
            if payload is None:  # 비공개 작업의 실패는 화면에만
                return
            tokens = list(session.scalars(select(Device.push_token).where(
                Device.user_id == user.id, Device.platform == "android", Device.push_token.is_not(None))))
        if self.notices is not None:  # 남기고 순서 표지(rev)를 붙인다(#589)
            payload = self.notices.record(payload, {user.id})
        for token in tokens:
            self.push.submit(token, payload, label=f"미디어 작업 완료 알림 {tool_name} {job}")


NOTICE_WORDS = {
    "image": {"done": "이미지가 준비됐어요", "failed": "이미지를 만들지 못했어요", "unit": "장"},
    "video": {"done": "영상이 준비됐어요", "failed": "영상을 만들지 못했어요", "unit": "개"},
}
# 쇼츠는 오래 걸리는 단계만 알린다(설계 AR-23 2.1). 씬 나누기·내레이션은 1분 안이라 화면만 바뀐다.
SHORTS_DONE = {"keyframes": "키프레임 {n}장이 준비됐어요", "clips": "클립 {n}개가 준비됐어요", "edit": "쇼츠가 완성됐어요"}
# 알림을 누르면 열 화면(메뉴 뒤 경로)
NOTICE_ROUTE = {"shorts": "shorts/project", "character": "character"}


def notice_payload(row: StudioSet, job: str, event: dict, info: dict) -> dict[str, str] | None:
    """범용 알림 푸시(type=notice, FCM data — 값은 모두 문자열). `id`가 없어 옛 앱은 무시한다.

    비공개(nsfw)는 "비공개 작업 완료"만 — 본문·썸네일·프롬프트·세트 이름을 넣지 않는다. 실패는 푸시하지 않는다(None).
    """
    menu = MENU_OF_TRACK.get(row.track, "studio.private")
    failed = event.get("type") == "job.failed"
    if row.kind == "shorts" and str(event.get("step") or info.get("step") or info.get("mode") or "") not in SHORTS_DONE:
        return None
    if row.track != "sfw":
        if failed:
            return None
        title, body = "비공개 작업 완료", ""
    elif row.kind == "shorts":
        step = str(event.get("step") or info.get("step") or info.get("mode"))
        progress = event.get("progress") or info.get("progress") or {}
        error = event.get("error") or info.get("error") or {}
        title, body = (("쇼츠 작업이 멈췄어요", str(error.get("error") if isinstance(error, dict) else "") or "다시 시도해 주세요")
                       if failed else (SHORTS_DONE[step].format(n=int(progress.get("done") or 0)), ""))
    elif failed:
        words = NOTICE_WORDS["video" if row.kind == "video" else "image"]
        error = event.get("error") or info.get("error") or {}
        title, body = words["failed"], str(error.get("error") if isinstance(error, dict) else "") or "다시 시도해 주세요"
    else:
        words = NOTICE_WORDS["video" if row.kind == "video" else "image"]
        progress = event.get("progress") or info.get("progress") or {}
        title, body = words["done"], f"{int(progress.get('done') or 0)}{words['unit']}"
    return {
        "type": "notice",
        "title": title,
        "body": body,
        # 알림을 누르면 열 화면: 그 메뉴의 세트 화면(쇼츠는 프로젝트, 캐릭터는 캐릭터 화면)
        "menu": menu,
        "route": f"{menu}/{NOTICE_ROUTE.get(row.kind, 'set')}",
        "params": json.dumps({"s": row.id}),
        "tag": f"studio:{job}",
    }
