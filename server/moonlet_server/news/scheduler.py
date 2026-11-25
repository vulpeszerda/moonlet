"""브리핑 주기 작업(설계 3절) — usage_rollup처럼 서버와 함께 돈다(엔진 예약은 레포 안 그리핀 세션을 열어 맞지 않다).

회차 기준 시각(07·11·15·19·23시 KST, 구성 `slots`)의 10분 전에 시작한다. 서버가 꺼져 놓쳤으면 켜질 때 마지막 회차가
60분 안이면 한 번 따라잡는다. 한 회차는 한 번만 돈다(`news_runs.slot_at` 유일) — 실패한 회차는 다음 회차에 맡긴다. 예외 둘:
- 한도(LEADER-1101, Claude만 — 다른 에이전트는 풀리는 시각을 읽지 않는다): 마지막 회차가 구독 한도로 실패했고 풀리는 시각(`stats.resets_at`)을 알면, 그 시각 2분 뒤 같은 줄로 한 번만 다시 돈다
  (다음 회차 시작까지 30분이 안 남았으면 안 한다).
- 재시작(#901): 회차 도중 서버가 꺼져 running으로 남은 기록은 켜질 때 실패(`restart`)로 적고, 따라잡기 시간 안이면 같은 줄로 다시 돈다.
둘 다 루프 하나에서 차례로 돌아 회차끼리 겹치지 않는다. 한도로 다시 만들다 끊겨도 `stats.retry`는 남아 한도 다시 만들기는 한 번뿐이다.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select

from . import ai_choice
from .ai import NewsAi
from .config import config_path, load_config
from .fetch import HttpFetcher
from .models import NewsRun
from .pipeline import INTERRUPTED, Pipeline

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
START_DELAY_SECONDS = 60.0  # 기동 직후 1분은 쉰다(재시작이 겹칠 때 회차를 두 번 띄우지 않게 — slot_at 유일이 막지만 접속을 아낀다)
MAX_SLEEP_SECONDS = 300.0  # 맥이 잠들었다 깨면 시계가 뛰므로 길게 한 번에 자지 않는다
RETRY_DELAY = timedelta(minutes=2)  # 한도가 풀리고 이만큼 뒤에 다시 만든다
RETRY_ROOM = timedelta(minutes=30)  # 다음 회차 시작까지 이만큼은 남아야 한다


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


def limit_resets_at(run: NewsRun | None) -> datetime | None:
    """한도로 못 만든 회차의 풀리는 시각(시간대 있음). 한도 실패가 아니거나 모르면 None."""
    raw = (run.stats or {}).get("resets_at") if run is not None and run.status == "failed" and run.error_kind == "limit" else None
    return datetime.fromisoformat(raw).replace(tzinfo=UTC) if raw else None


def retry_at(run: NewsRun | None, now: datetime, cfg: dict) -> datetime | None:
    """마지막 회차 run을 다시 만들 시각(시간대 있음). 다시 만들지 않으면 None — 이미 다시 했거나, 풀리는 시각을 모르거나,
    그때부터(늦었으면 지금부터) run 다음 회차 시작까지 30분이 안 남았다."""
    resets = limit_resets_at(run)
    if resets is None or run.stats.get("retry"):
        return None
    at = resets + RETRY_DELAY
    following = next_start(run.slot_at.replace(tzinfo=UTC) - timedelta(minutes=cfg["lead_minutes"]), cfg)
    return at if following - max(at, now) >= RETRY_ROOM else None


def last_run(s) -> NewsRun | None:
    return s.scalars(select(NewsRun).order_by(NewsRun.slot_at.desc()).limit(1)).first()


class NewsScheduler:
    def __init__(self, settings, db, pipeline_factory=None):
        self.settings = settings
        self.db = db
        self.path = config_path(settings)
        self.pipeline_factory = pipeline_factory or self._pipeline
        self._task: asyncio.Task | None = None

    def _pipeline(self, cfg: dict) -> Pipeline:
        fetcher = HttpFetcher(self.path.parent / "etags.json")
        # 집주인이 고른 AI는 회차마다 시작할 때 한 번 읽는다(다시 만들기도 그때 값으로) — 도중에 바꿔도 이 회차는 번역까지 그대로
        choices = ai_choice.resolve_all(ai_choice.load(ai_choice.ai_path(self.settings)), cfg.get("models"))
        return Pipeline(self.db, cfg, fetcher, NewsAi.build(self.settings, choices))

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    def close_interrupted(self) -> None:
        """켜질 때 한 번: running으로 남은 기록은 앞 프로세스가 끊긴 것이다 → 실패로 적는다. 따라잡기 안이면 run_due가 다시 돈다."""
        with self.db.open() as s:
            for run in s.scalars(select(NewsRun).where(NewsRun.status == "running")):
                run.status, run.error, run.error_kind = "failed", "회차 도중 서버가 재시작됐습니다", INTERRUPTED
                run.finished_at = _naive(datetime.now(UTC))
                log.warning("브리핑 회차 %s: 서버 재시작으로 끊겼습니다", run.slot_at)
            s.commit()

    def run_due(self, now: datetime | None = None) -> NewsRun | None:
        """돌 회차가 있고 아직 기록이 없으면(또는 재시작으로 끊겼으면) 한 번 돈다(따라잡기 포함)."""
        now = now or datetime.now(KST)
        cfg = load_config(self.path)
        slot = due_slot(now, cfg)
        if slot is None:
            return None
        with self.db.open() as s:
            done = s.scalar(select(NewsRun).where(NewsRun.slot_at == _naive(slot)))
            if done is not None and done.error_kind != INTERRUPTED:
                return None
        return self._run(cfg, _naive(slot))

    def _run(self, cfg: dict, slot_at: datetime, **kw) -> NewsRun | None:
        pipeline = self.pipeline_factory(cfg)
        try:
            run = pipeline.run(slot_at, **kw)
        finally:
            close = getattr(pipeline.fetcher, "close", None)
            if close:
                close()
        if run:
            log.info("브리핑 %s 회차%s: %s · 카드 %s · AI %d번 · 토큰 %d/%d", slot_at.replace(tzinfo=UTC).astimezone(KST).strftime("%H:00"),
                     " 다시 만들기" if kw else "", run.status, (run.stats or {}).get("items"), run.ai_calls, run.input_tokens, run.output_tokens)
        return run

    def next_retry(self, now: datetime | None = None) -> tuple[datetime, datetime] | None:
        """한도로 못 만든 마지막 회차를 다시 만들 (시각, 그 회차 slot_at). 없으면 None."""
        with self.db.open() as s:
            run = last_run(s)
        at = retry_at(run, now or datetime.now(KST), load_config(self.path))
        return (at, run.slot_at) if at else None

    def run_retry(self, now: datetime | None = None) -> NewsRun | None:
        """한도로 못 만든 마지막 회차를 다시 만들 때가 됐으면 한 번 돈다."""
        now = now or datetime.now(KST)
        due = self.next_retry(now)
        if due is None or now < due[0]:
            return None
        return self._run(load_config(self.path), due[1], retry=True)

    def next_wake(self, now: datetime | None = None) -> datetime:
        now = now or datetime.now(KST)
        start = next_start(now, load_config(self.path))
        retry = self.next_retry(now)
        return min(start, retry[0]) if retry and retry[0] > now else start

    async def _loop(self) -> None:
        await asyncio.sleep(START_DELAY_SECONDS)
        try:
            await asyncio.to_thread(self.close_interrupted)
        except Exception:
            log.exception("끊긴 브리핑 회차를 정리하지 못했습니다")
        while True:
            now = datetime.now(KST)  # 한 바퀴는 같은 시각으로 본다 — 예정 직전에 깨어 "아직"이라 본 뒤 그 시각이 지나도 다음 깰 시각에서 빠지지 않게(#926)
            try:
                await asyncio.to_thread(self.run_due, now)
                await asyncio.to_thread(self.run_retry, now)
            except Exception:
                log.exception("브리핑 회차 작업에 실패했습니다")
            try:
                wait = (await asyncio.to_thread(self.next_wake, now) - datetime.now(KST)).total_seconds()
            except Exception:
                log.exception("브리핑 다음 회차 시각을 정하지 못했습니다")
                wait = MAX_SLEEP_SECONDS
            await asyncio.sleep(max(1.0, min(wait, MAX_SLEEP_SECONDS)))
