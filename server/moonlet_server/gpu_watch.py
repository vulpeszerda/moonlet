"""GPU 디스패처 멈춤 감시(집주인 지시 LEADER-1099, DV-1843).

디스패처(`media_kit/gpu`, launchd `com.stella.media-gpu`)는 한 바퀴를 다 돌 때마다 `dispatcher.json`에 `alive_at`을 적는다.
그 파일만 읽는다 — 멈춘 디스패처·gpu.db에도, tf 실행·Claude 사용량 한도에도 기대지 않는다.

- 멈춤: heartbeat가 STALE초보다 오래됨, 또는 파일이 없거나 깨진 채(아직 못 쓴 순간일 수 있다) STALE초가 지남.
- 멈춤도 풀림도 두 번 이어 보여야 친다: 맥이 잠에서 깬 직후·서버를 다시 켠 직후·파일을 쓰는 순간에 잘못 울리지 않게.
- 한 사건에 집주인에게 알림 한 번, 풀리면 한 번. 알린 사건은 JSON 파일에 두어 서버를 다시 켜도 다시 울리지 않는다.
- 스위치(`enabled`)에 도구 이름이 없으면 디스패처가 맡은 것이 없으니 보지 않는다.
"""

import asyncio
import json
import logging
import math
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from .claude_quota import KST
from .models import User

log = logging.getLogger(__name__)

TICK = 60.0
STALE = 300.0
KIND = "gpu"
OK, BAD, OFF = "ok", "bad", "off"


def heartbeat(path: Path) -> float | None:
    """마지막으로 한 바퀴를 다 돈 시각. 파일이 없거나 깨졌으면 None."""
    try:
        at = float(json.loads(path.read_text())["alive_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return at if math.isfinite(at) else None


def switched_on(path: Path) -> bool:
    try:
        return any(line.strip() and not line.strip().startswith("#") for line in path.read_text().splitlines())
    except (OSError, ValueError):
        return False


class GpuWatch:
    def __init__(self, data_dir: Path, conf_dir: Path, state_path: Path, db, messenger, clock=time.time):
        self.heartbeat_file, self.switch_file = Path(data_dir) / "dispatcher.json", Path(conf_dir) / "enabled"
        self.path, self.db, self.messenger, self.clock = Path(state_path), db, messenger, clock
        self._task: asyncio.Task | None = None
        self._seen: tuple[str, int] = ("", 0)  # (마지막으로 본 것, 이어 본 횟수)
        self._no_file_since: float | None = None
        self._logged = ""
        self.alerted = self._load()  # 알린 사건 {"since": 멈춘 시각} — 없으면 None

    def _load(self) -> dict | None:
        try:
            raw = json.loads(self.path.read_text())
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            log.warning("GPU 감시 파일을 읽지 못함: %s", type(e).__name__)
            return None
        return raw if isinstance(raw, dict) and isinstance(raw.get("since"), (int, float)) else None

    def _save(self, alerted: dict | None) -> None:
        self.alerted = alerted
        try:
            if alerted is None:
                self.path.unlink(missing_ok=True)
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(alerted))
            tmp.replace(self.path)
        except OSError as e:
            log.warning("GPU 감시 파일을 쓰지 못함: %s", type(e).__name__)

    def look(self) -> tuple[str, float | None]:
        """지금 (상태, heartbeat 시각). 파일이 없거나 깨진 것이 STALE초 안이면 아직 모른다("")."""
        now = self.clock()
        if not switched_on(self.switch_file):
            self._no_file_since = None
            return OFF, None
        at = heartbeat(self.heartbeat_file)
        if at is not None and at - now > STALE:  # 먼 앞날 시각 — 믿을 수 없는 값
            at = None
        if at is not None:
            self._no_file_since = None
            return (BAD if now - at > STALE else OK), at
        if self._no_file_since is None:
            self._no_file_since = now
        return (BAD if now - self._no_file_since > STALE else ""), None

    def tick(self) -> None:
        state, at = self.look()
        self._seen = (state, self._seen[1] + 1 if self._seen[0] == state else 1)
        if self._seen[1] < 2:
            return
        if state and state != self._logged:
            self._logged = state
            log.info("GPU 디스패처 감시: %s%s", {OK: "정상", BAD: "멈춤", OFF: "꺼짐(보지 않음)"}[state],
                     "" if at is None else f" · heartbeat {self.clock() - at:.0f}초 전")
        if state == BAD and self.alerted is None:
            since = at if at is not None else self._no_file_since
            # 보낸 뒤에 남긴다 — DB가 잠깐 막혀 못 보냈으면 다음 확인 때 다시 보낸다
            self._send(*stopped_text(since))
            self._save({"since": since})
        elif state in (OK, OFF) and self.alerted is not None:
            self._send(*(back_text(self.alerted["since"], at) if state == OK else off_text()))
            self._save(None)

    def _send(self, title: str, body: str) -> None:
        """집주인 앱 알림(목록에 남고, 안드로이드 기기에는 웹소켓·FCM으로 — 못 받으면 다시 연결될 때 또 보낸다)."""
        with self.db.open() as session:
            owners = list(session.scalars(select(User.id).where(User.is_owner.is_(True))))
        for user_id in owners:
            message = self.messenger.send(user_id, title, body, kind=KIND, platforms={"android"})
            log.info("GPU 디스패처 알림 message=%s: %s", message.id, title)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("GPU 디스패처 감시에 실패했습니다")
            await asyncio.sleep(TICK)


def stopped_text(since: float) -> tuple[str, str]:
    return ("GPU 디스패처가 멈췄어요",
            f"{datetime.fromtimestamp(since, KST):%m-%d %H:%M}부터 돌지 않아요. "
            "새 그림·영상 GPU 작업은 대기열에 들어가도 시작되지 않아요. 다시 돌면 알려 드려요.")


def back_text(since: float, at: float) -> tuple[str, str]:
    return "GPU 디스패처가 다시 돌아요", f"{datetime.fromtimestamp(since, KST):%m-%d %H:%M}부터 약 {max(1, round((at - since) / 60))}분 멈췄어요."


def off_text() -> tuple[str, str]:
    return "GPU 디스패처 감시를 멈췄어요", "디스패처 스위치가 꺼져 더 보지 않아요."
