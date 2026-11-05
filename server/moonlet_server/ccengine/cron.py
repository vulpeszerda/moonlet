"""5칸 cron(분 시 일 월 요일) — Ikran `core/cron.py`와 같은 규칙(DV-436). 순수 함수, 받은 datetime의 달력 칸으로만 판단한다.

`*`, `*/n`, `a`, `a-b`, `a-b/n`, `a/n`, 쉼표 목록. 요일은 0-6(0·7 = 일요일).
일·요일이 둘 다 `*`가 아니면 둘 중 하나만 맞아도 된다(Vixie cron). 하나가 `*`면 둘 다 맞아야 한다.
"""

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


def describe(expr: str) -> str:
    """자주 쓰는 꼴만 한국어로. 나머지는 원문."""
    try:
        mi, hr, dom, mon, dow = parse(expr).raw.split()
    except CronError:
        return expr
    if mi.startswith("*/") and (hr, dom, mon, dow) == ("*",) * 4:
        return f"{mi[2:]}분마다"
    if mi.isdigit() and (hr, dom, mon, dow) == ("*",) * 4:
        return f"매시 {int(mi):02d}분"
    if mi.isdigit() and hr.isdigit():
        hm = f"{int(hr):02d}:{int(mi):02d}"
        if (dom, mon, dow) == ("*",) * 3:
            return f"매일 {hm}"
        if dom == mon == "*" and dow.isdigit():
            return f"매주 {_DOW_KO[int(dow) % 7]}요일 {hm}"
        if dow == mon == "*" and dom.isdigit():
            return f"매월 {int(dom)}일 {hm}"
    return expr
