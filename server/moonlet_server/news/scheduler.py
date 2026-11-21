"""브리핑 주기 작업(설계 3절) — usage_rollup처럼 서버와 함께 돈다(엔진 예약은 레포 안 그리핀 세션을 열어 맞지 않다).

회차 기준 시각(07·11·15·19·23시 KST, 구성 `slots`)의 10분 전에 시작한다. 서버가 꺼져 놓쳤으면 켜질 때 마지막 회차가
60분 안이면 한 번 따라잡는다. 한 회차는 한 번만 돈다(`news_runs.slot_at` 유일) — 실패한 회차는 다시 하지 않고 다음 회차에 맡긴다.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from .ai import ClaudeCli
from .config import config_path, load_config
from .fetch import HttpFetcher
from .models import NewsRun
from .pipeline import Pipeline

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
START_DELAY_SECONDS = 60.0  # 기동 직후 1분은 쉰다(재시작이 겹칠 때 회차를 두 번 띄우지 않게 — slot_at 유일이 막지만 접속을 아낀다)
MAX_SLEEP_SECONDS = 300.0  # 맥이 잠들었다 깨면 시계가 뛰므로 길게 한 번에 자지 않는다


def _naive(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


def slot_times(now: datetime, slots: list[int], days=(-1, 0, 1)) -> list[datetime]:
    """now(시간대 있음) 앞뒤 하루의 회차 기준 시각들(KST 정각, 시간대 있음), 오름차순."""
    today = now.astimezone(KST).date()
    out = []
    for d in days:
        day = today + timedelta(days=d)
        out += [datetime(day.year, day.month, day.day, h, tzinfo=KST) for h in slots]
    return sorted(out)


def due_slot(now: datetime, cfg: dict) -> datetime | None:
    """지금 돌아야 할 회차: 시작 시각(기준 - lead)이 지났고 기준 + catchup 안인 가장 늦은 회차."""
    lead, catchup = timedelta(minutes=cfg["lead_minutes"]), timedelta(minutes=cfg["catchup_minutes"])
    due = [t for t in slot_times(now, cfg["slots"]) if t - lead <= now <= t + catchup]
    return due[-1] if due else None


def next_start(now: datetime, cfg: dict) -> datetime:
    lead = timedelta(minutes=cfg["lead_minutes"])
    return next(t - lead for t in slot_times(now, cfg["slots"]) if t - lead > now)


class NewsScheduler:
    def __init__(self, settings, db, pipeline_factory=None):
        self.settings = settings
        self.db = db
        self.path = config_path(settings)
        self.pipeline_factory = pipeline_factory or self._pipeline
        self._task: asyncio.Task | None = None

    def _pipeline(self, cfg: dict) -> Pipeline:
        fetcher = HttpFetcher(self.path.parent / "etags.json")
        ai = ClaudeCli(self.settings.claude_bin, self.settings.claude_config_dir)
        return Pipeline(self.db, cfg, fetcher, ai)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    def run_due(self, now: datetime | None = None) -> NewsRun | None:
        """돌 회차가 있고 아직 기록이 없으면 한 번 돈다(따라잡기 포함)."""
        now = now or datetime.now(KST)
        cfg = load_config(self.path)
        slot = due_slot(now, cfg)
        if slot is None:
            return None
        with self.db.open() as s:
            if s.scalar(select(NewsRun.id).where(NewsRun.slot_at == _naive(slot))):
                return None
        pipeline = self.pipeline_factory(cfg)
        try:
            run = pipeline.run(_naive(slot))
        finally:
            close = getattr(pipeline.fetcher, "close", None)
            if close:
                close()
        if run:
            log.info("브리핑 %s 회차: %s · 카드 %s · AI %d번 · 토큰 %d/%d", slot.strftime("%H:00"), run.status,
                     (run.stats or {}).get("items"), run.ai_calls, run.input_tokens, run.output_tokens)
        return run

    async def _loop(self) -> None:
        await asyncio.sleep(START_DELAY_SECONDS)
        while True:
            try:
                await asyncio.to_thread(self.run_due)
            except Exception:
                log.exception("브리핑 회차 작업에 실패했습니다")
            try:
                cfg = await asyncio.to_thread(load_config, self.path)
                wait = (next_start(datetime.now(KST), cfg) - datetime.now(KST)).total_seconds()
            except Exception:
                log.exception("브리핑 다음 회차 시각을 정하지 못했습니다")
                wait = MAX_SLEEP_SECONDS
            await asyncio.sleep(max(1.0, min(wait, MAX_SLEEP_SECONDS)))
