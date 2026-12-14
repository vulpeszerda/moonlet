"""생일·기념일 날짜 계산(명세 DV-13627 5절) — 판단 없이 코드로만.

음력 → 양력은 인터넷 없이 도는 한국 기준 표(`korean-lunar-calendar`, 한국천문연구원 데이터 기반, 1000~2050년)로 한다.
천문연 API는 부르지 않는다(키 없음). 규칙(UP-397 '날짜 규칙'):
- 음력 날: 해마다 그해 음력 같은 달·날 → 양력. 윤달 생일은 그해 평달 같은 날로 쇤다.
- 그해 그 음력 달이 29일까지면 30일 → 29일.
- 양력 2월 29일 → 평년에는 2월 28일.
target_year는 그 날의 해다 — 음력 날은 음력 해(음력 12월 날은 양력으로 다음 해 1·2월일 수 있다), 양력 날은 양력 해.
"""

import calendar as _calendar
from datetime import date, datetime, timedelta, timezone

from korean_lunar_calendar import KoreanLunarCalendar

KST = timezone(timedelta(hours=9))
WEEK = "월화수목금토일"
SOLAR, LUNAR = "solar", "lunar"
BIRTHDAY, ANNIVERSARY = "birthday", "anniversary"
LAST_YEAR = 2050  # 표가 끝나는 해 — 그 뒤 날은 계산하지 않는다


def today_kst(now: datetime | None = None) -> date:
    return (now or datetime.now(KST)).astimezone(KST).date()


def check(cal: str, month: int, day: int, leap: bool = False) -> None:
    """날짜 꼴이 맞나 — 틀리면 ValueError(노바가 그 글을 그대로 전한다)."""
    if cal not in (SOLAR, LUNAR):
        raise ValueError("calendar는 solar(양력) 또는 lunar(음력)다")
    if not (1 <= month <= 12):
        raise ValueError("month는 1~12다")
    top = 30 if cal == LUNAR else _calendar.monthrange(2024, month)[1]  # 양력 2월은 29일까지 받는다(평년엔 28일로 쇤다)
    if not (1 <= day <= top):
        raise ValueError(f"{'음력' if cal == LUNAR else '양력'} {month}월은 {top}일까지다")
    if leap and cal != LUNAR:
        raise ValueError("윤달(leap)은 음력 날에만 쓴다")


def solar_of(cal: str, month: int, day: int, year: int) -> date | None:
    """그해(year — 음력 날이면 음력 해)의 양력 날짜. 표 밖이면 None. 윤달 생일도 평달로 쇠므로 leap은 받지 않는다."""
    if cal == SOLAR:
        if month == 2 and day == 29 and not _calendar.isleap(year):
            day = 28
        try:
            return date(year, month, day)
        except ValueError:
            return None
    c = KoreanLunarCalendar()
    for d in (day, 29) if day == 30 else (day,):  # 그해 그 달이 작은달(29일)이면 30일 → 29일
        if c.setLunarDate(year, month, d, False):
            return date(c.solarYear, c.solarMonth, c.solarDay)
    return None


def next_on(cal: str, month: int, day: int, today: date) -> tuple[date, int] | None:
    """오늘(포함) 뒤 가장 가까운 그날 (양력 날짜, 그날의 해). 표 밖이면 None."""
    years = range(today.year - 1, today.year + 2) if cal == LUNAR else range(today.year, today.year + 2)
    for y in years:
        if y > LAST_YEAR:
            break
        when = solar_of(cal, month, day, y)
        if when is not None and when >= today:
            return when, y
    return None


def md(d: date) -> str:
    """'12월 28일(월)'."""
    return f"{d.month}월 {d.day}일({WEEK[d.weekday()]})"


def ymd(d: date) -> str:
    """'2027년 12월 17일(금)'."""
    return f"{d.year}년 {md(d)}"


def lunar_short(month: int, day: int, leap: bool = False) -> str:
    """'음력 11.20' · 윤달 '음력 윤6.3'."""
    return f"음력 {'윤' if leap else ''}{month}.{day}"


def lunar_long(month: int, day: int, leap: bool = False) -> str:
    """'음력 11월 20일' · 윤달 '음력 윤6월 3일'."""
    return f"음력 {'윤' if leap else ''}{month}월 {day}일"


def d_label(days: int) -> str:
    """'D-14' · 당일 '오늘'."""
    return "오늘" if days == 0 else f"D-{days}"


def nth(kind: str, label: str, since: int | None, target_year: int) -> str | None:
    """'67번째 생신' · '10주년'. 해를 모르거나 0 이하면 None."""
    if since is None or target_year - since <= 0:
        return None
    n = target_year - since
    return f"{n}주년" if kind == ANNIVERSARY else f"{n}번째 {label or '생일'}"
