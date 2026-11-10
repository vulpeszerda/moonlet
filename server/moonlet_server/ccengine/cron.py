"""5칸 cron(분 시 일 월 요일) — Ikran `core/cron.py`와 같은 규칙(DV-436). 순수 함수, 받은 datetime의 달력 칸으로만 판단한다.

`*`, `*/n`, `a`, `a-b`, `a-b/n`, `a/n`, 쉼표 목록. 요일은 0-6(0·7 = 일요일).
일·요일이 둘 다 `*`가 아니면 둘 중 하나만 맞아도 된다(Vixie cron). 하나가 `*`면 둘 다 맞아야 한다.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_SEARCH = 366 * 24 * 60  # 1년 안에 안 맞으면(2월 30일 등) None
_DOW_KO = "일월화수목금토"


class CronError(ValueError):
    pass


@dataclass(frozen=True)
class Cron:
    fields: tuple[frozenset[int], ...]
    dom_any: bool
    dow_any: bool
    raw: str

    def matches(self, dt: datetime) -> bool:
        mi, hr, dom, mon, dow = self.fields
        if dt.minute not in mi or dt.hour not in hr or dt.month not in mon:
            return False
        dom_ok, dow_ok = dt.day in dom, (dt.weekday() + 1) % 7 in dow
        if not self.dom_any and not self.dow_any:
            return dom_ok or dow_ok
        return dom_ok and dow_ok

    def next_after(self, dt: datetime) -> datetime | None:
        cur = dt.replace(second=0, microsecond=0) + timedelta(minutes=1)
        for _ in range(_SEARCH):
            if self.matches(cur):
                return cur
            cur += timedelta(minutes=1)
        return None


def parse(expr: str) -> Cron:
    parts = (expr or "").split()
    if len(parts) != 5:
        raise CronError(f"cron은 5칸이어야 한다(분 시 일 월 요일), 받은 것 {len(parts)}칸: {expr!r}")
    fields = [_field(p, lo, hi) for p, (lo, hi) in zip(parts, _RANGES, strict=True)]
    fields[4] = frozenset(0 if d == 7 else d for d in fields[4])
    return Cron(tuple(fields), parts[2] == "*", parts[4] == "*", " ".join(parts))


def _field(field: str, lo: int, hi: int) -> frozenset[int]:
    out: set[int] = set()
    for tok in field.split(","):
        out |= _token(tok.strip(), lo, hi)
    return frozenset(out)


def _token(tok: str, lo: int, hi: int) -> set[int]:
    if not tok:
        raise CronError("cron에 빈 칸이 있다")
    body, step = tok, 1
    if "/" in tok:
        body, _, s = tok.partition("/")
        step = _int(s, tok)
        if step <= 0:
            raise CronError(f"간격은 1 이상이어야 한다: {tok!r}")
    if body == "*":
        start, end = lo, hi
    elif "-" in body:
        a, _, b = body.partition("-")
        start, end = _int(a, tok), _int(b, tok)
    else:
        start = _int(body, tok)
        end = hi if step != 1 else start
    if start < lo or end > hi or start > end:
        raise CronError(f"범위 밖 값 {tok!r}(허용 {lo}-{hi})")
    return set(range(start, end + 1, step))


def _int(s: str, tok: str) -> int:
    try:
        return int(s)
    except ValueError:
        raise CronError(f"숫자가 아니다: {tok!r}") from None


def upcoming(expr: str, after: datetime, n: int) -> list[datetime]:
    """after 뒤로 맞는 시각 n개(앱의 "다음 실행" 미리보기)."""
    c, out, cur = parse(expr), [], after
    while len(out) < n and (cur := c.next_after(cur)) is not None:
        out.append(cur)
    return out


_DELTA = re.compile(r"(\d+)\s*(일|d|시간|h|분|m)")
_UNIT = {"일": "days", "d": "days", "시간": "hours", "h": "hours", "분": "minutes", "m": "minutes"}


def parse_once(at: str, after: str, now: datetime) -> datetime:
    """한 번짜리 예약(DV-697)의 시각. `after`는 지금부터("1분"·"2h"·"1시간 30분"), `at`은 이 맥의 시각
    ("2026-11-10 14:05" 또는 "14:05" — 날짜가 없으면 다음에 오는 그 시각). 둘 중 하나만. 지났거나 1년 넘게 뒤면 CronError."""
    at, after = (at or "").strip(), (after or "").strip()
    if bool(at) == bool(after):
        raise CronError("--in(지금부터 얼마 뒤)과 --at(시각) 중 하나만 주세요")
    if after:
        after = after.removesuffix("뒤").removesuffix("후").strip()
        parts = _DELTA.findall(after)
        if not parts or _DELTA.sub("", after).strip():
            raise CronError(f"알아볼 수 없는 시간: {after!r} (예: 1분, 30m, 2시간, 1h30m, 1일)")
        delta = timedelta()
        for n, unit in parts:
            delta += timedelta(**{_UNIT[unit]: int(n)})
        when = now + delta
    else:
        when = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%H:%M"):
            try:
                when = datetime.strptime(at, fmt)
                break
            except ValueError:
                continue
        if when is None:
            raise CronError(f"알아볼 수 없는 시각: {at!r} (예: 2026-11-10 14:05, 14:05)")
        if fmt == "%H:%M":
            when = now.replace(hour=when.hour, minute=when.minute, second=0, microsecond=0)
            if when <= now:
                when += timedelta(days=1)
    if when <= now:
        raise CronError(f"이미 지난 시각이에요: {when:%Y-%m-%d %H:%M}")
    if when - now > timedelta(days=366):
        raise CronError("1년 안의 시각만 예약할 수 있어요")
    return when


FREQUENT_MINUTES = 30  # 이보다 잦으면 사용량 경고(스킬 moonlet-schedule과 같은 기준)


def min_gap_minutes(expr: str, after: datetime, n: int = 48) -> int | None:
    """앞으로 n번 사이의 가장 짧은 간격(분). 한 번 이하로만 돌면 None."""
    runs = upcoming(expr, after, n)
    gaps = [int((b - a).total_seconds() // 60) for a, b in zip(runs, runs[1:], strict=False)]
    return min(gaps) if gaps else None


def _days(dow: str) -> str | None:
    """요일 칸 → '월·수·금'(월요일부터). 간격(/)이 든 칸은 None."""
    if "/" in dow:
        return None
    days = sorted({0 if d == 7 else d for d in _field(dow, 0, 7)}, key=lambda d: (d + 6) % 7)
    return "·".join(_DOW_KO[d] for d in days)


def describe(expr: str) -> str:
    """자주 쓰는 꼴만 한국어로(앱 예약 화면의 프리셋이 만드는 꼴은 다). 나머지는 원문."""
    try:
        mi, hr, dom, mon, dow = parse(expr).raw.split()
    except CronError:
        return expr
    if mi.startswith("*/") and (hr, dom, mon, dow) == ("*",) * 4:
        return f"{mi[2:]}분마다"
    if mi.isdigit() and (hr, dom, mon, dow) == ("*",) * 4:
        return f"매시 {int(mi):02d}분"
    if mi.isdigit() and hr.startswith("*/") and (dom, mon, dow) == ("*",) * 3:
        return f"{hr[2:]}시간마다 " + ("정각" if int(mi) == 0 else f"{int(mi)}분")
    if mi.isdigit() and hr.isdigit():
        hm = f"{int(hr):02d}:{int(mi):02d}"
        if (dom, mon, dow) == ("*",) * 3:
            return f"매일 {hm}"
        if dom == mon == "*" and (days := _days(dow)):
            if days == "월·화·수·목·금":
                return f"평일 {hm}"
            if days == "토·일":
                return f"주말 {hm}"
            return f"매주 {days}요일 {hm}" if "·" not in days else f"매주 {days} {hm}"
        if dow == mon == "*" and dom.isdigit():
            return f"매월 {int(dom)}일 {hm}"
    return expr
