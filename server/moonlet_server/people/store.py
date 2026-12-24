"""생일·기념일 읽기·쓰기(명세 DV-13627 2~4·6절). 모든 함수는 사용자 번호(uid)를 받아 그 사람 목록만 본다(UP-397 ②).

노바 도구(엔진 MCP `moonlet_people` → 엔진 훅 `/v1/hook/people` → 서버 로컬 창구 `/people/<op>` → [nova])도 여기 함수만 쓴다.
쓰기 도구의 집주인 확인(owner_said가 그 대화 사람 메시지에 실제로 있나)은 엔진 훅이 본다 — 여기서는 비어 있지 않은지만 다시 본다.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import dates as dt
from .models import PeopleReminder, PeopleTone, Person, PersonDate

WITHIN = 60  # 목록 '다가오는 날' 범위(일)
SOON = 14  # 이 안이면 채운 D-칩, 선물·초안을 만든다(D-14)
HOME_DAYS = 7  # 홈 '오늘' 카드 줄(당일 포함 7일 안)
MAX_PEOPLE = 200
MAX_DATES = 6  # 사람 하나의 날 수
MAX_TONES = 30
TONE_MAX = 2000  # 말투 예시 하나의 글자 수
LIMITS = {"name": 40, "relation": 30, "likes": 200, "memo": 1000, "label": 30}


class PeopleError(ValueError):
    """노바·화면에 그대로 보일 거절 글."""


@dataclass
class Occ:
    """다가오는 그날 하나: 사람 · 날 · 양력 날짜 · 그날의 해(음력 날은 음력 해) · 남은 날 · 그해 선물·초안 기록."""

    person: Person
    row: PersonDate
    when: date
    year: int
    days: int
    rem: PeopleReminder | None = None

    @property
    def title(self) -> str:
        return title(self.person, self.row)

    @property
    def made(self) -> bool:
        return bool(self.rem and self.rem.made_at and self.rem.gifts and self.rem.draft)

    def following(self) -> date | None:
        """그다음 해의 그날(음력 날 카드의 '내년엔')."""
        return dt.solar_of(self.row.calendar, self.row.month, self.row.day, self.year + 1)


def title(p: Person, r: PersonDate) -> str:
    """화면·알림 제목: 생일 '아버지 생신'(이름 + 라벨) · 기념일 '결혼기념일'(라벨, 없으면 '이름 기념일')."""
    if r.kind == dt.ANNIVERSARY:
        return r.label or f"{p.name} 기념일"
    return f"{p.name} {r.label or '생일'}"


def budget_text(won: int | None) -> str | None:
    """100000 → '10만원' · 35000 → '35,000원'."""
    if not won:
        return None
    return f"{won // 10000:,}만원" if won % 10000 == 0 else f"{won:,}원"


def date_text(r: PersonDate) -> str:
    """사람 줄 부제의 날 한 칸: '생신 음력 11.20' · '결혼기념일 1.9'."""
    label = r.label or ("기념일" if r.kind == dt.ANNIVERSARY else "생일")
    when = dt.lunar_short(r.month, r.day, r.leap) if r.calendar == dt.LUNAR else f"{r.month}.{r.day}"
    return f"{label} {when}"


def date_long(r: PersonDate) -> str:
    """'아는 것' 카드의 날: '음력 11월 20일' · '양력 4월 2일'."""
    return dt.lunar_long(r.month, r.day, r.leap) if r.calendar == dt.LUNAR else f"양력 {r.month}월 {r.day}일"


# ---- 읽기 ----


def people(s: Session, uid: int) -> list[Person]:
    return list(s.scalars(select(Person).where(Person.owner_user_id == uid).order_by(Person.created_at, Person.id)))


def person(s: Session, uid: int, pid: int) -> Person | None:
    p = s.get(Person, pid)
    return p if p is not None and p.owner_user_id == uid else None


def rows_by_person(s: Session, uid: int) -> dict[int, list[PersonDate]]:
    out: dict[int, list[PersonDate]] = {}
    q = select(PersonDate).join(Person, Person.id == PersonDate.person_id).where(Person.owner_user_id == uid).order_by(PersonDate.id)
    for r in s.scalars(q):
        out.setdefault(r.person_id, []).append(r)
    return out


def _occ(p: Person, r: PersonDate, today: date) -> Occ | None:
    found = dt.next_on(r.calendar, r.month, r.day, today)
    return Occ(p, r, found[0], found[1], (found[0] - today).days) if found else None


def occurrences(s: Session, uid: int, today: date) -> list[Occ]:
    """그 사람 목록의 모든 날, 가까운 순(같은 날이면 넣은 순). 그해 선물·초안 기록을 붙인다."""
    by = rows_by_person(s, uid)
    out = [o for p in people(s, uid) for r in by.get(p.id, []) if (o := _occ(p, r, today)) is not None]
    if out:
        rems = {(m.date_id, m.target_year): m for m in s.scalars(select(PeopleReminder).where(
            PeopleReminder.date_id.in_([o.row.id for o in out])))}
        for o in out:
            o.rem = rems.get((o.row.id, o.year))
    return sorted(out, key=lambda o: (o.days, o.row.id))


def occ_of_date(s: Session, uid: int, date_id: int, today: date) -> Occ | None:
    """그 사람 목록의 날 하나(남의 날이면 None)."""
    r = s.get(PersonDate, date_id)
    p = r and person(s, uid, r.person_id)
    if not p:
        return None
    o = _occ(p, r, today)
    if o is not None:
        o.rem = s.get(PeopleReminder, (r.id, o.year))
    return o


def tones(s: Session, uid: int) -> list[PeopleTone]:
    return list(s.scalars(select(PeopleTone).where(PeopleTone.owner_user_id == uid).order_by(PeopleTone.id)))


def reminder(s: Session, o: Occ) -> PeopleReminder:
    """그날 그해 기록(없으면 만든다 — commit은 부르는 쪽)."""
    if o.rem is None:
        o.rem = s.get(PeopleReminder, (o.row.id, o.year)) or PeopleReminder(date_id=o.row.id, target_year=o.year)
        s.add(o.rem)
    return o.rem


def home_line(s: Session, uid: int, today: date) -> tuple[str, dict[str, str]] | None:
    """홈 '오늘' 카드 줄(명세 8절, 코드로): 7일 안(당일 포함) 날이 있으면 (글, 이동 route·params), 없으면 None.
    '3일 뒤 아버지 생신 — 초안 준비됨' · 당일 '오늘 아버지 생신' · 여럿 '3일 뒤 아버지 생신 외 1' → 목록."""
    near = [o for o in occurrences(s, uid, today) if o.days < HOME_DAYS]
    if not near:
        return None
    first = near[0]
    head = f"오늘 {first.title}" if first.days == 0 else f"{first.days}일 뒤 {first.title}"
    if len(near) > 1:
        return f"{head} 외 {len(near) - 1}", {"route": "people"}
    return (f"{head} — 초안 준비됨" if first.made and first.days else head), {"route": "people/item", "id": str(first.row.id)}


# ---- 노바 도구가 보는 꼴 ----


def date_out(p: Person, r: PersonDate, today: date) -> dict[str, Any]:
    """날 하나 + 서버가 계산한 다음 양력 날짜(노바는 이 값만 보인다 — 짓지 않는다)."""
    out: dict[str, Any] = {"id": r.id, "kind": r.kind, "label": r.label, "calendar": r.calendar, "month": r.month, "day": r.day,
                           "leap": r.leap, "year": r.year, "title": title(p, r)}
    o = _occ(p, r, today)
    if o is None:
        return {**out, "next": None, "note": f"{dt.LAST_YEAR}년 뒤 날은 계산하지 못한다"}
    out |= {"next": o.when.isoformat(), "next_text": dt.md(o.when), "days_left": o.days}
    if r.calendar == dt.LUNAR:
        nxt = o.following()
        out |= {"lunar_text": date_long(r), "following_text": nxt and dt.ymd(nxt)}
        if r.leap:
            out["note"] = "윤달 생일이라 해마다 평달 같은 날로 쇤다"
    if n := dt.nth(r.kind, r.label, r.year, o.year):
        out["nth"] = n
    return out


def person_out(p: Person, rows: list[PersonDate], today: date) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "relation": p.relation, "likes": p.likes, "budget_won": p.budget_won,
            "budget_text": budget_text(p.budget_won), "memo": p.memo, "dates": [date_out(p, r, today) for r in rows]}


# ---- 쓰기(노바 도구) ----


def _text(args: dict, key: str, required: bool = False) -> str | None:
    if key not in args or args[key] is None:
        if required:
            raise PeopleError(f"{key}를 줘라")
        return None
    v = " ".join(str(args[key]).split()) if key != "memo" else str(args[key]).strip()
    if required and not v:
        raise PeopleError(f"{key}가 비었다")
    if len(v) > LIMITS[key]:
        raise PeopleError(f"{key}는 {LIMITS[key]}자까지다")
    return v


def _int(v: Any, what: str, lo: int, hi: int) -> int:
    if isinstance(v, bool):
        raise PeopleError(f"{what}는 정수다")
    try:
        n = int(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        raise PeopleError(f"{what}는 정수다") from None
    if not (lo <= n <= hi):
        raise PeopleError(f"{what}는 {lo}~{hi}다")
    return n


def parse_dates(raw: Any) -> list[dict[str, Any]]:
    """노바가 준 날 목록 → 검사한 값. 틀리면 PeopleError(그 까닭)."""
    if not isinstance(raw, list):
        raise PeopleError("dates는 [{kind, label, calendar, month, day, leap, year}] 목록이다")
    if len(raw) > MAX_DATES:
        raise PeopleError(f"날은 사람마다 {MAX_DATES}개까지다")
    out = []
    for d in raw:
        if not isinstance(d, dict):
            raise PeopleError("dates의 칸은 {kind, label, calendar, month, day, leap, year} 꼴이다")
        kind = d.get("kind")
        if kind not in (dt.BIRTHDAY, dt.ANNIVERSARY):
            raise PeopleError("kind는 birthday(생일) 또는 anniversary(기념일)다")
        cal, leap = d.get("calendar"), bool(d.get("leap"))
        month, day = _int(d.get("month"), "month", 1, 12), _int(d.get("day"), "day", 1, 31)  # 달별 끝 날(양력 31·음력 30)은 dt.check가 본다
        try:
            dt.check(str(cal), month, day, leap)
        except ValueError as e:
            raise PeopleError(str(e)) from None
        year = d.get("year")
        year = None if year in (None, "") else _int(year, "year", 1900, dt.today_kst().year)
        label = _text(d, "label") or ""
        out.append({"kind": kind, "label": label, "calendar": cal, "month": month, "day": day, "leap": leap, "year": year})
    return out


def _said(args: dict) -> None:
    if not " ".join(str(args.get("owner_said") or "").split()):
        raise PeopleError("owner_said(이 대화에서 사람이 확인한 말, 원문 그대로)를 줘라 — 바뀔 내용을 전/후로 보이고 먼저 물어라")


def save_person(s: Session, uid: int, args: dict, today: date) -> dict[str, Any]:
    """넣기(id 없음)·고치기(id). 준 칸만 바꾼다. dates를 주면 그 목록이 된다 — 같은 날(칸이 모두 같은 것)은 그대로 두어
    이미 보낸 알림 기록이 남는다(같은 해 같은 단계를 두 번 보내지 않게)."""
    _said(args)
    pid = args.get("id")
    if pid in (None, ""):
        if len(people(s, uid)) >= MAX_PEOPLE:
            raise PeopleError(f"사람은 {MAX_PEOPLE}명까지다")
        p = Person(owner_user_id=uid, name=_text(args, "name", required=True), relation="", likes="", memo="")
        s.add(p)
        done = "넣음"
    else:
        p = person(s, uid, _int(pid, "id", 1, 2**31))
        if p is None:
            raise PeopleError("그런 사람이 없다 — list_people로 id를 찾아라")
        if (name := _text(args, "name")) is not None:
            if not name:
                raise PeopleError("name이 비었다")
            p.name = name
        done = "고침"
    for key in ("relation", "likes", "memo"):
        if (v := _text(args, key)) is not None:
            setattr(p, key, v)
    if "budget_won" in args:
        b = args["budget_won"]
        p.budget_won = None if b in (None, "", 0, "0") else _int(b, "budget_won", 1000, 100_000_000)
    s.flush()
    if "dates" in args:
        want = parse_dates(args["dates"])
        have = list(s.scalars(select(PersonDate).where(PersonDate.person_id == p.id)))
        keys = ("kind", "label", "calendar", "month", "day", "leap", "year")
        left = list(want)
        for r in have:
            same = next((w for w in left if all(getattr(r, k) == w[k] for k in keys)), None)
            if same is not None:
                left.remove(same)
            else:
                s.delete(r)
        for w in left:
            s.add(PersonDate(person_id=p.id, **w))
    s.commit()
    rows = rows_by_person(s, uid).get(p.id, [])
    return {"ok": True, "done": done, "person": person_out(p, rows, today),
            "message": "저장했다. 서버가 계산한 다음 양력 날짜(next_text)·내년 날짜(following_text)를 그대로 보여 주고 짧게 알려라."}


def delete_person(s: Session, uid: int, pid: Any) -> dict[str, Any]:
    p = person(s, uid, _int(pid, "id", 1, 2**31))
    if p is None:
        raise PeopleError("그런 사람이 없다 — list_people로 id를 찾아라")
    name = p.name
    s.execute(delete(Person).where(Person.id == p.id))  # 날·선물·초안 기록은 외래 키 CASCADE로 함께
    s.commit()
    return {"ok": True, "done": "지움", "name": name}


def save_tone(s: Session, uid: int, args: dict) -> dict[str, Any]:
    _said(args)
    text = str(args.get("text") or "").strip()
    if not text:
        raise PeopleError("text(사람이 붙여 넣은 보낸 메시지 글 그대로)를 줘라")
    if len(text) > TONE_MAX:
        raise PeopleError(f"말투 예시 하나는 {TONE_MAX}자까지다")
    if len(tones(s, uid)) >= MAX_TONES:
        raise PeopleError(f"말투 예시는 {MAX_TONES}개까지다 — 오래된 것을 delete_tone으로 지우고 넣어라")
    relation = _text(args, "relation") or None
    t = PeopleTone(owner_user_id=uid, text=text, relation=relation)
    s.add(t)
    s.commit()
    return {"ok": True, "done": "넣음", "id": t.id, "count": len(tones(s, uid))}


def delete_tone(s: Session, uid: int, args: dict) -> dict[str, Any]:
    _said(args)
    t = s.get(PeopleTone, _int(args.get("id"), "id", 1, 2**31))
    if t is None or t.owner_user_id != uid:
        raise PeopleError("그런 말투 예시가 없다 — list_people의 tones에서 id를 찾아라")
    s.delete(t)
    s.commit()
    return {"ok": True, "done": "지움", "count": len(tones(s, uid))}


def list_people(s: Session, uid: int, today: date) -> dict[str, Any]:
    by = rows_by_person(s, uid)
    ts = tones(s, uid)
    return {"ok": True, "today": today.isoformat(), "people": [person_out(p, by.get(p.id, []), today) for p in people(s, uid)],
            "tones": [{"id": t.id, "relation": t.relation, "text": t.text[:120]} for t in ts], "tone_count": len(ts)}


def check_dates(args: dict, today: date) -> dict[str, Any]:
    """저장하기 전에 보일 서버 계산 값(넣거나 고칠 날의 다음 양력 날짜·내년 날짜). 저장하지 않는다."""
    fake = Person(id=0, name=str(args.get("name") or "이 사람")[:40], relation="", likes="", memo="")
    rows = [PersonDate(id=0, person_id=0, **d) for d in parse_dates(args.get("dates"))]
    return {"ok": True, "dates": [{k: v for k, v in date_out(fake, r, today).items() if k != "id"} for r in rows]}


WRITE_OPS = ("save_person", "delete_person", "save_tone", "delete_tone")
OPS = ("list_people", "check_dates") + WRITE_OPS


def nova(s: Session, uid: int, op: str, args: dict, today: date) -> dict[str, Any]:
    """노바 도구 하나. 거절은 {ok: False, error}."""
    try:
        if op == "list_people":
            return list_people(s, uid, today)
        if op == "check_dates":
            return check_dates(args, today)
        if op == "save_person":
            return save_person(s, uid, args, today)
        if op == "delete_person":
            _said(args)
            return delete_person(s, uid, args.get("id"))
        if op == "save_tone":
            return save_tone(s, uid, args)
        if op == "delete_tone":
            return delete_tone(s, uid, args)
    except PeopleError as e:
        s.rollback()
        return {"ok": False, "error": str(e)}
    return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
