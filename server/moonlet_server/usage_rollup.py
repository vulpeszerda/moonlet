"""이용 기록 요약·정리(설계 AR-17 4절).

한 시간마다 깨어 (1) 빠진 날의 하루 요약 `daily/<날>.md·json`을 만들고 (2) `latest.md`(최근 7일 + 그 앞 7일 대비)를 다시 쓰고
(3) 30일 지난 `usage_events` 줄을 지운다. 위치는 `releases_dir`의 부모 아래 `usage/`(운영: `~/srv/moonlet/data/usage/`).
moonlet tf 모듈은 원본 대신 `latest.md` 하나만 읽는다 — 80줄 안(그중 `## 쓰는 모양`은 지난 7일에만), 사람 이름 없이 역할 단위로.
하루는 한국 시간 기준이다. 기동 직후 5분은 쉬어서 시험·짧게 뜨는 앱은 요약을 만들지 않는다.
"""

import asyncio
import json
import logging
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, select

from .catalog import ALL_FEATURES
from .models import UsageEvent, User
from .views import hidden_keys

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
KEEP_DAYS = 30
START_DELAY_SECONDS = 300.0
INTERVAL_SECONDS = 3600.0
MAX_LINES = 80  # "쓰는 모양"(많아야 14줄)을 더해 60 → 80(DV-1631)
# "눈여겨볼 것" 규칙
MAX_NOTABLE = 5
REVISIT_MINUTES = 10  # 같은 사람이 같은 화면을 이 안에 다시 연 것(웹소켓 재연결·실시간 갱신)은 방문 한 번
VISIT_DETAILS = {None, "native"}  # 서버 `screen` 줄 중 화면 열기인 것: SDUI 화면(None)·앱이 그리는 화면의 데이터(native). state·git은 재료 받기
SLOW_P95_MS = 2000
SLOW_MIN_SAMPLES = 5
SHORT_STAY_MS = 5000
SHORT_STAY_RATIO = 0.5
SHORT_STAY_MIN_VISITS = 5
GROWTH_FACTOR = 2
GROWTH_MIN_COUNT = 5
BURST_GAP = timedelta(seconds=60)  # 이 안으로 이어지면 같은 끊김의 재시도 — 타임아웃으로 간격이 벌어져도 끊김 1번(DV-612·#607)
SLOW_SKIP_TARGETS = {"/api/cc/file"}  # 내려받기가 끝날 때까지 재는 스트리밍 — 느린 게 아니라 크게 받은 것(#607)
# "쓰는 모양" 규칙(집주인 지시 LEADER-1012, DV-1631) — 지난 7일 latest.md에만 싣는다
SHAPE_TOP = 3  # 신호마다 많아야 이만큼
# 연 뒤 이 동작을 해야 끝인 화면. 열기만 해도 쓰임이 되는 화면(tf/ticket — 결정 아닌 티켓도 연다, home/deploy — 상태만 본다)은
# 기록이 결정 티켓인지·올릴 것이 있었는지를 안 남겨 넣지 않는다 — 대신 "실패 뒤 다시 못 함"으로 막힌 것을 본다
FLOWS = {"admin.cc/new": "start"}
FLOW_GRACE = timedelta(seconds=5)  # 끝 동작 기록이 다음 화면 열기보다 조금 늦게 남는 것
REPEAT_GAP = timedelta(seconds=30)
REPEAT_MIN = 3
BOUNCE_STAY = timedelta(seconds=10)
BOUNCE_LINK = timedelta(seconds=3)  # 앞 화면을 떠난 때와 다음 화면을 연 때가 이 안이면 잇달아 연 것(screen-leaves와 같은 3초)
# 이보다 짧게 머문 화면은 거쳐 간 화면(경유)이라 쓰는 모양에서 뺀다 — 결정에 답하면 서버가 "뒤로 → 다음 결정 열기"를 함께 보내
# 다음 결정을 받는 0.1~0.6초 동안 tf 목록이 그려져 tf → tf/ticket → tf 오가기로 잘못 세졌다(UX-357, LEADER-1192)
TRANSIT_STAY = timedelta(seconds=1)
SHAPE_MIN = 2  # 반복·오가기는 이만큼은 돼야 싣는다(한 번은 우연)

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

    def _opens(self) -> list[tuple[int | None, str, datetime]]:
        """화면을 연 시각들 (사람, 화면, 시각). 서버 화면 열기(`screen`)와 앱이 떠날 때 남긴 머문 시간(`screen_time`, 연 시각 = 떠난 시각 - 머문 시간)을
        함께 쓴다 — 옛 앱(서버 화면)·새 앱(앱이 그림) 어느 쪽이 연 주든 같은 방식이 되게(DV-1597). 서버 `screen` 줄 중 데이터만 받는 것
        (detail `state`·`git` — 새 대화 화면 재료를 미리·따로 받는 것, 사람이 화면을 열지 않아도 남는다)은 방문이 아니라 뺀다."""
        out = []
        for r in self.rows:
            if not r.target:
                continue
            if r.name == "screen" and (r.status or 0) < 400 and r.detail in VISIT_DETAILS:
                out.append((r.user_id, r.target, r.at))
            elif r.name == "screen_time":
                out.append((r.user_id, r.target, r.at - timedelta(milliseconds=r.ms or 0)))
        return out

    def _visit_list(self) -> list[tuple[int | None, str, datetime]]:
        """방문(사람, 화면, 연 시각). 같은 사람이 같은 화면을 10분 안에 다시 연 것(서버 기록과 앱 기록이 한 번 열기에 둘 다 남는 것 포함)은 한 번."""
        out = []
        last: dict[tuple, datetime] = {}
        for user, target, at in sorted(self._opens(), key=lambda o: o[2]):
            key = (user, target)
            if key not in last or at - last[key] > timedelta(minutes=REVISIT_MINUTES):
                out.append((user, target, at))
            last[key] = at
        return out

    def visits(self) -> Counter:
        """화면별 방문 수(`_visit_list`)."""
        return Counter(target for _, target, _ in self._visit_list())

    def _stays_by_device(self) -> dict[str | None, list[tuple[datetime, datetime, str, int | None]]]:
        """기기마다 앱이 화면을 떠날 때 남긴 줄(`screen_time`)을 연 차례로: (연 시각, 떠난 시각, 화면, 사람).
        쓰는 모양(흐름·오가기)은 이것만 본다 — 서버 `screen` 줄은 실시간 갱신·두 칸 화면의 목록 다시 받기로도 남아 화면을 오간 차례가 아니다.
        TRANSIT_STAY보다 짧게 머문 줄(거쳐 간 화면)은 빼고 앞뒤를 이어 붙인다."""
        out: dict[str | None, list] = defaultdict(list)
        for r in self.rows:
            if r.name == "screen_time" and r.target and (r.ms or 0) >= TRANSIT_STAY.total_seconds() * 1000:
                out[r.device_id].append((r.at - timedelta(milliseconds=r.ms or 0), r.at, r.target, r.user_id))
        for v in out.values():
            v.sort()
        return out

    def unfinished(self) -> dict[str, tuple[int, int]]:
        """끝 동작이 정해진 화면(FLOWS) → (연 번수, 끝 동작 없이 떠난 번수). 연 때(-5초)부터 떠난 때(+5초) 사이에 같은 사람의 끝 동작이 있으면 끝냄
        (`dvops.py screen-leaves`의 '대화 시작'과 같은 셈)."""
        ends: dict[tuple, list[datetime]] = defaultdict(list)
        for r in self.rows:
            if r.name == "action" and FLOWS.get(r.target) == r.detail and (r.status or 0) < 400:
                ends[(r.user_id, r.target)].append(r.at)
        out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for stays in self._stays_by_device().values():
            for opened, left, target, user in stays:
                if target in FLOWS:
                    v = out[target]
                    v[0] += 1
                    v[1] += not any(opened - FLOW_GRACE <= t <= left + FLOW_GRACE for t in ends[(user, target)])
        return {k: (a, b) for k, (a, b) in out.items()}

    def failed_unrecovered(self) -> Counter:
        """'route 동작' → 실패(400 이상) 뒤 같은 사람이 10분 안에 같은 동작을 성공하지 못한 수 — 해 보다가 막혀 그만둔 것."""
        tries: dict[tuple, list[tuple[datetime, bool]]] = defaultdict(list)
        for r in self.rows:
            if r.name == "action":
                tries[(r.user_id, f"{r.target} {r.detail or '-'}")].append((r.at, (r.status or 0) >= 400))
        out: Counter = Counter()
        for (_, key), items in tries.items():
            items.sort()
            for i, (t, failed) in enumerate(items):
                if failed and not any(not f and t < u <= t + timedelta(minutes=REVISIT_MINUTES) for u, f in items[i + 1:]):
                    out[key] += 1
        return out

    def repeats(self) -> Counter:
        """'route 동작' → 같은 사람이 같은 동작을 REPEAT_GAP 간격 안으로 REPEAT_MIN번 넘게 잇달아 한 덩어리 수."""
        times: dict[tuple, list[datetime]] = defaultdict(list)
        for r in self.rows:
            if r.name == "action":
                times[(r.user_id, f"{r.target} {r.detail or '-'}")].append(r.at)
        out: Counter = Counter()
        for (_, key), ts in times.items():
            ts.sort()
            run = 1
            for a, b in zip(ts, ts[1:]):
                run = run + 1 if b - a <= REPEAT_GAP else 1
                if run == REPEAT_MIN:
                    out[key] += 1
        return out

    def bounces(self) -> Counter:
        """'A → B' → 같은 기기에서 A를 떠나 B를 열고 BOUNCE_STAY 안에 B를 떠나 다시 A를 연 수(들어갔다 바로 나옴 — 찾는 게 없어 오가는 것).
        잇달아 연 것만 본다: 앞 화면을 떠나고 BOUNCE_LINK 안에 다음 화면을 열었을 때."""
        out: Counter = Counter()
        for stays in self._stays_by_device().values():
            for (_, a_left, a, _), (b_open, b_left, b, _), (c_open, _, c, _) in zip(stays, stays[1:], stays[2:]):
                if (a == c != b and b_left - b_open <= BOUNCE_STAY
                        and abs(b_open - a_left) <= BOUNCE_LINK and abs(c_open - b_left) <= BOUNCE_LINK):
                    out[f"{a} → {b} → {a}"] += 1
        return out

    def screen_people(self) -> dict[str, int]:
        people: dict[str, set] = defaultdict(set)
        for user, target, _ in self._opens():
            people[target].add(user)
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
            if r.source == "server" and r.ms is not None and r.target not in SLOW_SKIP_TARGETS:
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
    """정렬된 시각들에서 BURST_GAP 안으로 이어진 덩어리를 길이와 상관없이 끊김 1번으로 센다."""
    return sum(1 for i, t in enumerate(times) if i == 0 or t - times[i - 1] > BURST_GAP)


def _menu_used(key: str, visits: Iterable[str]) -> bool:
    return any(v.split("/", 1)[0] == key for v in visits)


def _sec(ms: float) -> str:
    return f"{ms / 1000:.1f}초"


def _change(cur: int, prev: int) -> str:
    if prev == 0:
        return "새" if cur else "-"
    return f"{(cur - prev) * 100 // prev:+d}%"


def _top(counter: Counter, prev: Counter, text) -> list[str]:
    return [f"- {text(k, n)}(지난주 {prev[k]})" for k, n in counter.most_common() if n >= SHAPE_MIN][:SHAPE_TOP]


def shape_lines(cur: Period, prev: Period, month: Period) -> list[str]:
    """`## 쓰는 모양` 단락: 안 쓰는 기능 · 끝까지 못 간 흐름 · 같은 동작 반복 · 오가는 경로(신호마다 많아야 SHAPE_TOP줄).
    month는 지난 28일(cur 포함) — 예전엔 쓰다 지난 7일 안 쓴 것을 가르려고."""
    out = ["## 쓰는 모양 (오류가 아니라 손이 가거나 막히는 곳 · 화면은 틀 이름이라 같은 틀의 다른 항목일 수 있음)"]
    if not cur.rows:
        return out + ["기록 없음", ""]
    visits, month_visits = cur.visits(), month.visits()
    menus28: Counter = Counter()
    for k, n in month_visits.items():
        menus28[k.split("/", 1)[0]] += n
    # 버튼(동작) 단위는 세지 않는다 — 앱이 그리는 화면으로 옮긴 버튼은 서버 `action` 줄을 안 남겨, 옮긴 것이 '안 씀'으로 보인다(DV-1631)
    # 지금 앱 메뉴 목록에 안 보이는 메뉴(예: 'AI 사용량'이 대신하는 'Claude', UP-262)는 열 길이 없어 0회가 신호가 아니다(LEADER-1193)
    shown = [f for f in ALL_FEATURES if f.key not in hidden_keys(sys.maxsize)]
    dropped = [(menus28[f.key], f"메뉴 {f.key}({f.title})") for f in shown if menus28[f.key] and not _menu_used(f.key, visits)]
    never = [f.key for f in shown if not menus28[f.key]]
    room = SHAPE_TOP - bool(never)
    lines = [f"- 안 쓰는 기능: {what} — 지난 7일 0회, 지난 28일 {n}회" for n, what in sorted(dropped, key=lambda d: (-d[0], d[1]))[:room]]
    if never:
        lines.append(f"- 안 쓰는 기능: 28일 동안 아무도 안 연 메뉴 {', '.join(never)}")
    out += lines or ["- 안 쓰는 기능: 없음"]

    lines = []
    prev_flows = prev.unfinished()
    for k, (n, left) in sorted(cur.unfinished().items()):
        pn, pleft = prev_flows.get(k, (0, 0))
        before = f"{pleft * 100 // pn}%" if pn else "-"
        lines.append(f"- 못 끝낸 흐름: {k} 열고 {FLOWS[k]} 없이 떠남 {left}/{n}번({left * 100 // n}%, 지난주 {before})")
    lines += _top(cur.failed_unrecovered(), prev.failed_unrecovered(),
                  lambda k, n: f"못 끝낸 흐름: {k} 실패 뒤 10분 안에 다시 성공 못 함 {n}번")
    out += lines[:SHAPE_TOP] or ["- 못 끝낸 흐름: 없음"]

    out += _top(cur.repeats(), prev.repeats(),
                lambda k, n: f"반복: {k} 30초 간격 안으로 {REPEAT_MIN}번 이상 잇달아 {n}번") or ["- 반복: 없음"]
    out += _top(cur.bounces(), prev.bounces(),
                lambda k, n: f"오가기: {k} 가운데 화면에 10초 안 머물고 돌아옴 {n}번") or ["- 오가기: 없음"]
    return out + [""]


def summarize(cur: Period, prev: Period, *, title: str, prev_label: str, check_menus: bool,
              shape: list[str] | None = None) -> tuple[str, dict]:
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
             + (f" · 옛 버전 기기 {len(old)}({', '.join(old)})" if old else ""), "", *(shape or [])]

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
        cur, prev = self._period(start, 7), self._period(start - timedelta(days=7), 7)
        text, _ = summarize(cur, prev, title=f"Moonlet 이용 요약 — {start} ~ {last_day} (지난 7일 대비)", prev_label="지난주",
                            check_menus=True, shape=shape_lines(cur, prev, self._period(last_day - timedelta(days=27), 28)))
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
