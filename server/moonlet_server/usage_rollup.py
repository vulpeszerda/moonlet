"""이용 기록 요약·정리(설계 AR-17 4절).

한 시간마다 깨어 (1) 빠진 날의 하루 요약 `daily/<날>.md·json`을 만들고 (2) `latest.md`(최근 7일 + 그 앞 7일 대비)를 다시 쓰고
(3) 30일 지난 `usage_events` 줄을 지운다. 위치는 `releases_dir`의 부모 아래 `usage/`(운영: `~/srv/moonlet/data/usage/`).
moonlet tf 모듈은 원본 대신 `latest.md` 하나만 읽는다 — 60줄 안, 사람 이름 없이 역할 단위로.
하루는 한국 시간 기준이다. 기동 직후 5분은 쉬어서 시험·짧게 뜨는 앱은 요약을 만들지 않는다.
"""

import asyncio
import json
import logging
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, select

from .catalog import ALL_FEATURES
from .models import UsageEvent, User

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
KEEP_DAYS = 30
START_DELAY_SECONDS = 300.0
INTERVAL_SECONDS = 3600.0
MAX_LINES = 60
# "눈여겨볼 것" 규칙
MAX_NOTABLE = 5
REVISIT_MINUTES = 10  # 같은 사람이 같은 화면을 이 안에 다시 연 것(웹소켓 재연결·실시간 갱신)은 방문 한 번
SLOW_P95_MS = 2000
SLOW_MIN_SAMPLES = 5
SHORT_STAY_MS = 5000
SHORT_STAY_RATIO = 0.5
SHORT_STAY_MIN_VISITS = 5
GROWTH_FACTOR = 2
GROWTH_MIN_COUNT = 5
BURST_GAP = timedelta(seconds=10)  # 이 안으로 이어지면 같은 끊김의 재시도(DV-612)
BURST_MIN_COUNT = 11  # "10회 넘게"

SERVER_TARGETS = {"screen": "POST /api/ui/screen", "action": "POST /api/ui/action"}
PLATFORM_LABEL = {"android": "Android", "ios": "iOS", "desktop": "데스크톱", "web": "웹"}


def usage_dir(settings) -> Path:
    return Path(settings.releases_dir).parent / "usage"


def kst_today(now: datetime | None = None) -> date:
    return (now or datetime.now(KST)).astimezone(KST).date()


def _utc_bounds(start: date, days: int) -> tuple[datetime, datetime]:
    """한국 시간 start부터 days일을 시간대 없는 UTC 구간으로(표에 그렇게 저장한다)."""
    lo = datetime.combine(start, time(), KST).astimezone(timezone.utc).replace(tzinfo=None)
    return lo, lo + timedelta(days=days)


@dataclass
class Period:
    rows: list[UsageEvent]
    roles: dict[int, str]  # 사람 ID → 역할 키

    def visits(self) -> Counter:
        """화면별 방문 수. 서버 `screen` 줄을 10분 안 다시 열기를 빼고 세고, 서버 화면이 아닌 것(네이티브)은 `screen_time`으로 센다."""
        server: Counter = Counter()
        last: dict[tuple, datetime] = {}
        for r in sorted((r for r in self.rows if r.name == "screen" and (r.status or 0) < 400), key=lambda r: r.at):
            key = (r.user_id, r.target)
            if key not in last or r.at - last[key] > timedelta(minutes=REVISIT_MINUTES):
                server[r.target] += 1
            last[key] = r.at
        native = Counter(r.target for r in self.rows if r.name == "screen_time" and r.target and r.target not in server)
        return server + native

    def screen_people(self) -> dict[str, int]:
        people: dict[str, set] = defaultdict(set)
        for r in self.rows:
            if r.name in ("screen", "screen_time") and r.target:
                people[r.target].add(r.user_id)
        return {k: len(v) for k, v in people.items()}

    def stays(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = defaultdict(list)
        for r in self.rows:
            if r.name == "screen_time" and r.target and r.ms is not None:
                out[r.target].append(r.ms)
        return out

    def actions(self) -> dict[str, tuple[int, int]]:
        """'route 동작' → (횟수, 실패 수). 실패 = 400 이상(입력 검사에 막힘 포함)."""
        out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in self.rows:
            if r.name == "action":
                v = out[f"{r.target} {r.detail or '-'}"]
                v[0] += 1
                v[1] += (r.status or 0) >= 400
        return {k: (a, b) for k, (a, b) in out.items()}

    def errors(self) -> Counter:
        out: Counter = Counter()
        bursts: dict[tuple[str, str | None], list[datetime]] = defaultdict(list)
        for r in self.rows:
            if r.source == "server" and (r.status or 0) >= 500:
                out[f"서버 {r.status} {_server_target(r)}"] += 1
            elif r.name == "client_error":
                # 연결 끊김(network)은 기기 쪽 일이라 버전을 묶지 않는다 — 버전마다 '새 오류'로 다시 뜨지 않게(#299)
                platform = PLATFORM_LABEL.get(r.platform or "", r.platform or "?")
                network = (r.detail or "").startswith("network")
                where = platform if network else f"{platform} v{r.app_version or '?'}"
                key = f"{where} `client_error {r.detail or '-'}` {r.target or '-'}"
                if network:
                    # 기기 하나가 5초 간격 재시도로 길게 끊기면 같은 끊김 하나로 묶는다(DV-612·DV-666)
                    bursts[(key, r.device_id)].append(r.at)
                else:
                    out[key] += 1
        for (key, _device), times in bursts.items():
            out[key] += _count_bursts(sorted(times))
        return out

    def p95(self) -> dict[str, tuple[int, int]]:
        """요청 종류 → (p95 ms, 표본 수). 표본이 적으면 한두 번의 느린 요청으로 흔들리므로 SLOW_MIN_SAMPLES 이상만."""
        samples: dict[str, list[int]] = defaultdict(list)
        for r in self.rows:
            if r.source == "server" and r.ms is not None:
                samples[_server_target(r)].append(r.ms)
        out = {}
        for k, v in samples.items():
            if len(v) >= SLOW_MIN_SAMPLES:
                v.sort()
                out[k] = (v[min(len(v) - 1, math.ceil(len(v) * 0.95) - 1)], len(v))
        return out

    def people(self) -> Counter:
        return Counter(self.roles.get(u, "?") for u in {r.user_id for r in self.rows if r.user_id is not None})

    def devices(self) -> tuple[Counter, list[str]]:
        """플랫폼별 기기 수, 그 플랫폼에서 본 가장 새 버전보다 낮은 기기('Android v10')."""
        seen: dict[str, tuple[str, int]] = {}  # 기기 → (플랫폼, 본 가장 새 버전)
        for r in self.rows:
            if r.device_id and r.platform:
                seen[r.device_id] = (r.platform, max(seen.get(r.device_id, ("", 0))[1], r.app_version or 0))
        newest: dict[str, int] = defaultdict(int)
        for p, v in seen.values():
            newest[p] = max(newest[p], v)
        platforms = Counter(p for p, _ in seen.values())
        old = sorted(f"{PLATFORM_LABEL.get(p, p)} v{v}" for p, v in seen.values() if v and v < newest[p])
        return platforms, old


def _server_target(r: UsageEvent) -> str:
    if r.name in SERVER_TARGETS:
        return f"{SERVER_TARGETS[r.name]} {r.target}"
    return f"{r.detail} {r.target}"


def _count_bursts(times: list[datetime]) -> int:
    """정렬된 시각들에서 BURST_GAP 안으로 이어진 덩어리가 BURST_MIN_COUNT를 넘으면 1번으로, 아니면 그대로 센다."""
    count, i, n = 0, 0, len(times)
    while i < n:
        j = i
        while j + 1 < n and times[j + 1] - times[j] <= BURST_GAP:
            j += 1
        run_len = j - i + 1
        count += 1 if run_len >= BURST_MIN_COUNT else run_len
        i = j + 1
    return count


def _menu_used(key: str, visits: Iterable[str]) -> bool:
    return any(v.split("/", 1)[0] == key for v in visits)


def _sec(ms: float) -> str:
    return f"{ms / 1000:.1f}초"


def _change(cur: int, prev: int) -> str:
    if prev == 0:
        return "새" if cur else "-"
    return f"{(cur - prev) * 100 // prev:+d}%"


def summarize(cur: Period, prev: Period, *, title: str, prev_label: str, check_menus: bool) -> tuple[str, dict]:
    """마크다운 요약과 같은 내용의 숫자(JSON용)."""
    visits, prev_visits = cur.visits(), prev.visits()
    people, stays = cur.screen_people(), cur.stays()
    actions, errors, prev_errors = cur.actions(), cur.errors(), prev.errors()
    slow = cur.p95()
    roles = cur.people()
    platforms, old = cur.devices()

    notable: list[str] = []
    for k, n in errors.most_common():
        if prev_errors[k] == 0:
            notable.append(f"새 오류: {k} {n}회({prev_label} 0)")
        elif n >= GROWTH_MIN_COUNT and n > prev_errors[k] * GROWTH_FACTOR:
            notable.append(f"늘어난 오류: {k} {n}회({prev_label} {prev_errors[k]})")
    for k, (ms, _) in sorted(slow.items(), key=lambda kv: -kv[1][0]):
        if ms > SLOW_P95_MS:
            notable.append(f"느린 API: {k} p95 {_sec(ms)}")
    for k, ms_list in sorted(stays.items()):
        short = sum(m < SHORT_STAY_MS for m in ms_list)
        if len(ms_list) >= SHORT_STAY_MIN_VISITS and short / len(ms_list) > SHORT_STAY_RATIO:
            notable.append(f"열자마자 떠나는 화면: {k} — 5초 미만 {short * 100 // len(ms_list)}%(방문 {len(ms_list)})")
    unused = [f.key for f in ALL_FEATURES if not _menu_used(f.key, visits)] if check_menus and cur.rows else []
    if unused:
        notable.append(f"7일 동안 아무도 안 연 메뉴: {', '.join(unused)}")
    notable = notable[:MAX_NOTABLE]

    role_text = "·".join(f"{k} {v}" for k, v in sorted(roles.items()))
    device_text = " / ".join(f"{PLATFORM_LABEL.get(k, k)} {v}" for k, v in sorted(platforms.items())) or "알 수 없음"
    lines = [f"# {title}", "", "## 눈여겨볼 것", *([f"- {n}" for n in notable] or ["특이 사항 없음"]), "", "## 사람·기기",
             f"쓰는 사람 {sum(roles.values())}명({role_text or '-'}) · 기기 {device_text}"
             + (f" · 옛 버전 기기 {len(old)}({', '.join(old)})" if old else ""), ""]

    lines += ["## 화면 Top 10 (방문 · 사람 수 · 대비 · 평균 머문 시간)", "| 화면 | 방문 | 사람 | 대비 | 머문 시간 |", "|---|---|---|---|---|"]
    for k, n in visits.most_common(10):
        stay = _sec(sum(stays[k]) / len(stays[k])) if stays.get(k) else "-"
        lines.append(f"| {k} | {n} | {people.get(k, 0)} | {_change(n, prev_visits[k])} | {stay} |")
    lines += ["", "## 기능 Top 10 (동작 · 횟수 · 실패율)", "| 동작 | 횟수 | 실패율 |", "|---|---|---|"]
    for k, (n, fail) in sorted(actions.items(), key=lambda kv: -kv[1][0])[:10]:
        lines.append(f"| {k} | {n} | {fail * 100 // n}% |")
    lines += ["", "## 오류 순위 (서버 5xx · 앱 오류, 처음 보인 것에 \"새\")"]
    lines += [f"- {k} {n}회" + (" 새" if prev_errors[k] == 0 else "") for k, n in errors.most_common(5)] or ["없음"]
    lines += ["", "## 느린 API Top 5 (p95)"]
    lines += [f"- {k} {_sec(ms)} ({n}회)" for k, (ms, n) in sorted(slow.items(), key=lambda kv: -kv[1][0])[:5]] or ["없음"]

    data = {
        "people": dict(roles), "devices": dict(platforms), "old_devices": old, "visits": dict(visits),
        "stay_ms": {k: sum(v) // len(v) for k, v in stays.items()}, "actions": {k: list(v) for k, v in actions.items()},
        "errors": dict(errors), "p95_ms": {k: v[0] for k, v in slow.items()}, "notable": notable,
    }
    return "\n".join(lines[:MAX_LINES]) + "\n", data


class UsageRollup:
    def __init__(self, settings, db):
        self.settings = settings
        self.db = db
        self.dir = usage_dir(settings)
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        await asyncio.sleep(START_DELAY_SECONDS)
        while True:
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:
                log.exception("이용 기록 요약에 실패했습니다")
            await asyncio.sleep(INTERVAL_SECONDS)

    def _period(self, start: date, days: int) -> Period:
        lo, hi = _utc_bounds(start, days)
        with self.db.open() as s:
            rows = list(s.scalars(select(UsageEvent).where(UsageEvent.at >= lo, UsageEvent.at < hi)))
            ids = {r.user_id for r in rows if r.user_id is not None}
            roles = {i: k for i, k in s.execute(select(User.id, User.role_key).where(User.id.in_(ids)))} if ids else {}
        return Period(rows, roles)

    def write_daily(self, day: date) -> Path:
        text, data = summarize(self._period(day, 1), self._period(day - timedelta(days=1), 1),
                               title=f"Moonlet 이용 요약 — {day} (전날 대비)", prev_label="전날", check_menus=False)
        daily = self.dir / "daily"
        daily.mkdir(parents=True, exist_ok=True)
        (daily / f"{day}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
        path = daily / f"{day}.md"
        path.write_text(text)
        return path

    def write_latest(self, last_day: date) -> Path:
        start = last_day - timedelta(days=6)
        text, _ = summarize(self._period(start, 7), self._period(start - timedelta(days=7), 7),
                            title=f"Moonlet 이용 요약 — {start} ~ {last_day} (지난 7일 대비)", prev_label="지난주",
                            check_menus=True)
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / "latest.md"
        path.write_text(text)
        return path

    def run_once(self, day: date | None = None) -> list[Path]:
        """day(기본: 한국 시간 어제)까지 빠진 하루 요약을 채우고 latest.md를 다시 쓰고 30일 지난 원본을 지운다."""
        day = day or kst_today() - timedelta(days=1)
        oldest, _ = _utc_bounds(day + timedelta(days=1) - timedelta(days=KEEP_DAYS), 1)
        written = []
        with self.db.open() as s:
            first = s.scalar(select(func.min(UsageEvent.at)).where(UsageEvent.at >= oldest))
        if first is not None:
            d = max(first.replace(tzinfo=timezone.utc).astimezone(KST).date(), day - timedelta(days=KEEP_DAYS - 1))
            while d <= day:
                if d == day or not (self.dir / "daily" / f"{d}.md").exists():
                    written.append(self.write_daily(d))
                d += timedelta(days=1)
        written.append(self.write_latest(day))
        with self.db.open() as s:
            removed = s.execute(delete(UsageEvent).where(UsageEvent.at < oldest)).rowcount
            s.commit()
        if removed:
            log.info("30일 지난 이용 기록 %d줄을 지웠습니다", removed)
        return written
