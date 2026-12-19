"""관심 단지와 주간 브리핑(우리 집 부동산 4단계 — LEADER-1434, 화면 UX-462 시안 2절, DV-16926).

브리핑 하나 = 단지 하나의 한 주(그 주 월요일). 만드는 것은 셋이다.
- 실거래: 아직 쓰지 않는다(deals=None → 화면에서 그 칸을 그리지 않는다). 공공데이터포털 국토교통부 실거래가 API를 붙일 때 채운다.
- 뉴스: 브리핑 수집(news 표)의 real_estate 기사 중 지난 7일 안에 단지 이름·지역이 나온 것을 AI 한 번으로 3줄 요약(링크와 함께).
  기사 원문은 여기에 저장하지 않는다. 없으면 "이번 주 관련 기사 없음".
- 매수 총비용: 생각하는 매수가로 취득세(acquisition)·중개보수(commission) 계산기를 돌린다 — 손 계산과 같은 API.
  주택 수 등은 1단계 우리 집 조건(대장)을 쓴다. 자동 계산은 하루 100회 안에서(HomeAutoCalls).
만들기는 예약(weekly.py, 매주 월요일 아침)과 단지를 넣거나 고칠 때 한 번 — 같은 주 것은 새로 덮어쓴다.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import realcalc
from ..calc_forms import FORMS
from ..models import utcnow
from . import store
from .models import HomeAsset, HomeHousehold
from .watch_models import HomeAutoCalls, HomeBrief, HomeWatch

log = logging.getLogger(__name__)

Ask = Callable[[str, str], Any]  # (system, prompt) → 답 JSON
Calc = Callable[[str, dict[str, Any]], Any]  # (계산기 slug, 폼 상태) → realcalc.Result(동기)

MAX_WATCHES = 20
AUTO_DAILY = 100  # 자동 계산 하루 상한(3단계 정책 알림과 같은 수)
NEWS_DAYS = 7
NEWS_MAX = 8  # AI에 넣는 기사 수
KEEP_BRIEFS = 26  # 단지마다 남기는 주(반년)
NO_NEWS = "이번 주 관련 기사 없음"
METRO = ("서울", "경기", "인천")
TOTALS = {"acquisition": ("취득세 합계",), "commission": ("부가세 포함", "중개 수수료")}


def claude(settings, model: str = "sonnet") -> Ask:
    """집주인 Claude 구독으로 도구 없는 한 번(생일 선물·출근 알림과 같은 호출)."""
    from ..news.ai import ClaudeCli
    cli = ClaudeCli(settings.claude_bin, settings.claude_config_dir, timeout=180.0, token_file=settings.claude_token_file)

    def ask(system: str, prompt: str) -> Any:
        out = cli.ask("home_re", model, system, prompt)
        st = cli.tally.stages.get("home_re") or {}
        log.info("home_re 브리핑: 뉴스 요약 한 번 토큰 입력 %s·출력 %s · %sms", st.get("input_tokens"), st.get("output_tokens"), st.get("ms"))
        cli.tally.stages.clear()
        return out

    return ask


# ---- 읽기 ----


def watches(s: Session, uid: int) -> list[HomeWatch]:
    return list(s.scalars(select(HomeWatch).where(HomeWatch.owner_user_id == uid).order_by(HomeWatch.created_at, HomeWatch.id)))


def watch(s: Session, uid: int, wid: Any) -> HomeWatch | None:
    try:
        w = s.get(HomeWatch, int(wid))
    except (TypeError, ValueError):
        return None
    return w if w is not None and w.owner_user_id == uid else None


def briefs(s: Session, w: HomeWatch) -> list[HomeBrief]:
    """그 단지 브리핑, 최근 주부터."""
    return list(s.scalars(select(HomeBrief).where(HomeBrief.watch_id == w.id).order_by(HomeBrief.week.desc())))


def latest(s: Session, w: HomeWatch) -> HomeBrief | None:
    return s.scalars(select(HomeBrief).where(HomeBrief.watch_id == w.id).order_by(HomeBrief.week.desc()).limit(1)).first()


def week_of(day: date) -> str:
    """그 날이 든 주의 월요일 'YYYY-MM-DD'."""
    return (day - timedelta(days=day.weekday())).isoformat()


# ---- 쓰기 ----


def _area(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        n = float(str(v).replace("㎡", "").replace(",", "").strip())
    except ValueError:
        raise store.HomeError("면적은 ㎡ 숫자예요(예: 84)") from None
    if not 10 <= n <= 500:
        raise store.HomeError("면적은 10~500㎡예요")
    return n


def _words(v: Any, what: str, example: str) -> str:
    out = " ".join(str(v or "").split())
    if not out:
        raise store.HomeError(f"{what}을(를) 적어 주세요(예: {example})")
    if len(out) > 40:
        raise store.HomeError(f"{what}은(는) 40자까지예요")
    return out


def save_watch(s: Session, uid: int, args: dict[str, Any]) -> HomeWatch:
    """넣기(id 없음)·고치기(id). 이름·지역·매수가는 꼭. commit은 부르는 쪽."""
    wid = args.get("id")
    if wid in (None, ""):
        if len(watches(s, uid)) >= MAX_WATCHES:
            raise store.HomeError(f"관심 단지는 {MAX_WATCHES}개까지예요")
        w = HomeWatch(owner_user_id=uid)
        s.add(w)
    else:
        w = watch(s, uid, wid)
        if w is None:
            raise store.HomeError("없는 관심 단지예요")
    w.name = _words(args.get("name"), "단지 이름", "잠실 ○○")
    w.region = _words(args.get("region"), "지역", "서울 송파구")
    w.area = _area(args.get("area"))
    w.price = store._money(args.get("price"), "생각하는 매수가", required=True)
    w.con_area = store._bool(args.get("con_area", False))
    s.flush()
    return w


def delete_watch(s: Session, uid: int, wid: Any) -> str:
    w = watch(s, uid, wid)
    if w is None:
        raise store.HomeError("없는 관심 단지예요")
    name = w.name
    s.execute(delete(HomeBrief).where(HomeBrief.watch_id == w.id))
    s.delete(w)
    s.flush()
    return name


# ---- 자동 계산 하루 상한 ----


def take_auto(s: Session, n: int, today: date) -> bool:
    """오늘 자동 계산을 n번 더 써도 되면 적고 True. 넘으면 False(적지 않는다). commit은 부르는 쪽."""
    row = s.get(HomeAutoCalls, today.isoformat())
    if row is None:
        row = HomeAutoCalls(day=today.isoformat(), calls=0)
        s.add(row)
    if row.calls + n > AUTO_DAILY:
        return False
    row.calls += n
    s.flush()
    return True


# ---- 매수 총비용 ----


def houses_after(rows: list[HomeAsset], h: HomeHousehold) -> str:
    """이 단지를 사면 몇 주택인가(취득세 own) — 대장이 비면 1, 1세대 1주택이면 2, 아니면 대장 수 + 1."""
    n = 0 if not rows else (1 if h.one_house else len(rows))
    return {1: "one", 2: "two", 3: "three"}.get(n + 1, "more")


def area_type(area: float | None) -> str:
    if area is None:
        return "85"
    return "40" if area <= 40 else "60" if area <= 60 else "85" if area <= 85 else "big"


def acquisition_values(w: HomeWatch, rows: list[HomeAsset], h: HomeHousehold) -> dict[str, Any]:
    return {"how": "buy", "amount": w.price, "own": houses_after(rows, h), "realEstateType": "house", "conArea": w.con_area,
            "areaType": area_type(w.area), "metro": any(w.region.startswith(m) for m in METRO)}


def commission_values(w: HomeWatch) -> dict[str, Any]:
    return {"dealType": "sale", "amount": w.price, "realEstateType": "house"}


def api_calc(slug: str, values: dict[str, Any]) -> realcalc.Result:
    """계산기와 같은 길(손 계산·1단계 다시 계산과 같다)."""
    return asyncio.run(store._run(slug, values))


def cost(w: HomeWatch, rows: list[HomeAsset], h: HomeHousehold, calc: Calc, allowed: bool) -> dict[str, Any]:
    """매수 총비용 {price, acquisition, commission, total(원 — 못 낸 것이 있으면 아는 것만 더함), complete, error, calcs}."""
    from ..ui.screens import calc as calc_ui
    price = w.price * 10_000
    out: dict[str, Any] = {"price": price, "acquisition": None, "commission": None, "calcs": {}, "error": None}
    if not allowed:
        out["error"] = f"오늘 자동 계산 한도({AUTO_DAILY}회)를 다 써서 세금은 다음에 계산해요"
    else:
        for slug, values in (("acquisition", acquisition_values(w, rows, h)), ("commission", commission_values(w))):
            try:
                res = calc(slug, values)
            except Exception as e:  # 연결 실패 등 — 그 줄만 빠진다
                log.warning("home_re 브리핑: %s 계산 실패 %s", slug, type(e).__name__)
                res = realcalc.Result(ok=False, message=realcalc.MSG_UNAVAILABLE)
            won = next((v for lbl in TOTALS[slug] if (v := store.row_won(res.tables, lbl)) is not None), None) if res.ok else None
            out[slug] = won
            out["calcs"][slug] = {"slug": slug, "values": values, "summary": calc_ui.summary(FORMS[slug], dict(values)),
                                  "ok": res.ok and won is not None, "message": res.message, "tables": res.tables, "basis": res.basis}
            if won is None and out["error"] is None:
                out["error"] = res.message or "세금을 계산하지 못했어요"
    out["total"] = price + (out["acquisition"] or 0) + (out["commission"] or 0)
    out["complete"] = out["acquisition"] is not None and out["commission"] is not None
    return out


def breakdown(c: dict[str, Any]) -> str:
    """'매매 20.5억 + 취득세 0.6억 + 중개보수 0.2억'(못 낸 줄은 빠진다)."""
    parts = [f"매매 {store.won_text(c['price'])}"]
    for key, label in (("acquisition", "취득세"), ("commission", "중개보수")):
        if c.get(key) is not None:
            parts.append(f"{label} {store.won_text(c[key])}")
    return " + ".join(parts)


# ---- 뉴스 ----

SYSTEM = """너는 Moonlet 앱 '우리 집 부동산' 메뉴의 주간 브리핑 도우미다. 집주인이 사려고 지켜보는 아파트 단지에 대해,
이번 주 부동산 기사 묶음을 읽고 그 단지·지역과 관련된 것만 3줄로 요약한다. JSON 하나만 답한다(다른 말 없이):
{"lines": ["첫 줄", "둘째 줄", "셋째 줄"], "used": [쓴 기사 번호…]}

지킬 것:
- 줄마다 한 문장, 50자 안팎. 기사에 있는 사실만 쓴다. 숫자는 기사 그대로. 사라/팔라 같은 권유는 하지 않는다.
- 그 단지나 지역과 관련 없는 기사는 빼고, 관련된 것이 하나도 없으면 {"lines": [], "used": []}.
- 관련 기사가 적으면 줄 수를 줄여도 된다(지어내서 채우지 않는다).
- 번역투(추상명사 주어, '~하는 것은 ~이다')를 쓰지 않는다."""


def _region_words(region: str) -> list[str]:
    """'서울 송파구' → ['송파구', '송파'] (시·도 이름은 너무 넓어 뺀다)."""
    words = region.split()
    last = words[-1] if words else ""
    out = [last] if last else []
    if len(last) > 2 and last[-1] in "시군구":
        out.append(last[:-1])
    return out


def related(s: Session, w: HomeWatch, now: datetime) -> list[Any]:
    """지난 7일 real_estate 기사 중 단지 이름이나 지역이 나온 것(단지 이름이 나온 것 먼저, 최근 것부터, 8개까지)."""
    from ..news.models import NewsArticle
    since = now - timedelta(days=NEWS_DAYS)
    rows = s.scalars(select(NewsArticle).where(NewsArticle.perspective == "real_estate", NewsArticle.fetched_at >= since,
                                               NewsArticle.signal_only.is_(False))
                     .order_by(NewsArticle.fetched_at.desc())).all()
    name, near = w.name.replace(" ", ""), _region_words(w.region)
    hits = []
    for a in rows:
        hay = f"{a.title} {a.summary or ''} {(a.body or '')[:4000]}"
        if name and name in hay.replace(" ", ""):
            hits.append((0, a))
        elif any(x in hay for x in near):
            hits.append((1, a))
    hits.sort(key=lambda t: t[0])  # 안정 정렬이라 같은 무리 안은 최근 것부터
    return [a for _, a in hits[:NEWS_MAX]]


def news_prompt(w: HomeWatch, arts: list[Any]) -> str:
    return json.dumps({"단지": {"이름": w.name, "지역": w.region, "면적": w.area and f"{w.area:g}㎡"},
                       "기사": [{"번호": i + 1, "제목": a.title, "요약": (a.summary or "")[:400], "본문 앞": (a.body or "")[:1200]}
                              for i, a in enumerate(arts)]}, ensure_ascii=False, indent=1)


def news(s: Session, w: HomeWatch, now: datetime, ask: Ask | None) -> dict[str, Any]:
    arts = related(s, w, now)
    if not arts:
        return {"lines": [], "links": [], "none": True}
    links = [{"title": a.title[:120], "url": a.url} for a in arts]
    if ask is None:
        return {"lines": [], "links": links, "error": "요약 AI가 설정되지 않았어요"}
    prompt = news_prompt(w, arts)
    s.commit()  # AI를 부르는 동안 DB 쓰기를 쥐지 않게(생일 선물 gifts.make와 같다)
    try:
        ans = ask(SYSTEM, prompt)
    except Exception as e:  # 한도·시간 초과·JSON 아님
        log.warning("home_re 브리핑: 뉴스 요약 실패 %s: %s", type(e).__name__, str(e)[:200])
        return {"lines": [], "links": links, "error": "이번 주 뉴스 요약을 만들지 못했어요"}
    a = ans if isinstance(ans, dict) else {}
    lines = [" ".join(x.split())[:120] for x in (a.get("lines") or []) if isinstance(x, str) and x.strip()][:3]
    used = [i for i in (a.get("used") or []) if isinstance(i, int) and 1 <= i <= len(arts)]
    if not lines:
        return {"lines": [], "links": [], "none": True}
    if used:
        links = [links[i - 1] for i in dict.fromkeys(used)]
    return {"lines": lines, "links": links}


# ---- 만들기 ----


def make(s: Session, uid: int, w: HomeWatch, now: datetime, today: date, ask: Ask | None, calc: Calc = api_calc) -> HomeBrief:
    """이번 주 브리핑을 만든다(있으면 새로 덮어씀). 뉴스·계산이 실패해도 그 칸에 실패 글을 두고 브리핑은 만든다.
    now는 시간대 없는 UTC(기사 fetched_at과 같은 꼴), today는 KST 날짜."""
    rows, h = store.assets(s, uid), store.household(s, uid)
    allowed = take_auto(s, 2, today)
    s.commit()
    c = cost(w, rows, h, calc, allowed)
    n = news(s, w, now, ask)
    week = week_of(today)
    b = s.scalar(select(HomeBrief).where(HomeBrief.watch_id == w.id, HomeBrief.week == week))
    if b is None:
        b = HomeBrief(watch_id=w.id, owner_user_id=uid, week=week)
        s.add(b)
    b.deals, b.news, b.cost, b.created_at = None, n, c, utcnow()
    s.flush()
    old = briefs(s, w)[KEEP_BRIEFS:]
    for x in old:
        s.delete(x)
    s.commit()
    return b


# ---- 글 ----


def week_label(week: str) -> str:
    d = date.fromisoformat(week)
    return f"{d.month}월 {d.day}일 주간 브리핑"


def total_text(c: dict[str, Any] | None) -> str:
    if not c:
        return "-"
    return store.won_text(c["total"]) + ("" if c.get("complete") else "+")


def line_sub(b: HomeBrief | None) -> str:
    """목록 줄 작은 글자: '12/15 브리핑 · 실거래 2건 · 총비용 21.4억'."""
    if b is None:
        return "브리핑을 기다리고 있어요"
    d = date.fromisoformat(b.week)
    parts = [f"{d.month}/{d.day} 브리핑"]
    if b.deals is not None:
        parts.append(f"실거래 {len(b.deals)}건")
    parts.append(f"총비용 {total_text(b.cost)}")
    return " · ".join(parts)


def push_text(w: HomeWatch, b: HomeBrief) -> str:
    """'잠실 ○○ 주간 브리핑 — 실거래 2건 · 총비용 21.4억'."""
    parts = []
    if b.deals is not None:
        parts.append(f"실거래 {len(b.deals)}건")
    parts.append(f"총비용 {total_text(b.cost)}")
    return f"{w.name} 주간 브리핑 — " + " · ".join(parts)
