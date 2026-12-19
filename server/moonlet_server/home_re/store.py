"""우리 집 부동산 대장 읽기·쓰기와 세금 다시 계산(LEADER-1434·1435, UX-462 → DV-16923).

모든 함수는 사용자 번호(uid)를 받아 그 사람 대장만 본다. 화면(ui/screens/home_re.py)과 노바 도구(서버 로컬 창구 /calc/home_*)가
같은 함수를 쓴다.

세금은 계산기와 같은 길로 낸다: 대장 → 계산기 폼 상태(to_values — 계산기 노바 calculate의 values와 같은 꼴)
→ calc.to_params → realcalc.calculate. 결과(금액·표·근거·계산한 때)는 HomeHousehold.taxes에 들어, 화면을 열 때 API를 부르지 않는다.
recompute 하나가 대장 → 세금 목록과 합계를 만든다(3단계 정책 알림도 이것을 부른다).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import realcalc
from ..calc_forms import FORMS
from ..models import utcnow
from .models import HomeAsset, HomeHousehold

MAX_ASSETS = 30
USES = (("live", "거주"), ("rent", "임대"), ("empty", "비어 있음"))
USE_LABEL = dict(USES)

# 세금 줄(UX-462 3절 표). 납부 시기는 세법으로 확인(DV-16923):
#  재산세 — 지방세법 115조: 주택분은 7월 16~31일(1/2)·9월 16~30일(1/2)
#  종합부동산세 — 종합부동산세법 16조: 12월 1~15일
#  주택임대소득세 — 소득세법 70조: 다음 해 5월 종합소득세 신고(분리과세를 골라도 같은 때)
#  양도소득세 — 소득세법 105조: 양도일이 속한 달의 말일부터 2개월 안 예정신고
WHEN_PROPERTY = "7월 · 9월"
WHEN_SYNTH = "12월 1~15일"
WHEN_RENT = "다음 해 5월"


class HomeError(ValueError):
    """화면·노바에 그대로 보일 거절 글."""


# ---- 읽기 ----


def assets(s: Session, uid: int) -> list[HomeAsset]:
    return list(s.scalars(select(HomeAsset).where(HomeAsset.owner_user_id == uid).order_by(HomeAsset.created_at, HomeAsset.id)))


def asset(s: Session, uid: int, aid: int) -> HomeAsset | None:
    a = s.get(HomeAsset, aid)
    return a if a is not None and a.owner_user_id == uid else None


def household(s: Session, uid: int) -> HomeHousehold:
    """우리 집 조건(없으면 기본값으로 만든다 — commit은 부르는 쪽)."""
    h = s.get(HomeHousehold, uid)
    if h is None:
        h = HomeHousehold(owner_user_id=uid, one_house=True, joint=False)
        s.add(h)
    return h


# ---- 금액·날짜 글 ----


def won_text(won: int | None) -> str:
    """원 → 화면 글: 만원 단위 반올림, 1억 이상은 '20.5억'(UX-462 지키는 것). 0원은 '0원', 만원 아래는 원 그대로."""
    if won is None:
        return "-"
    man = round(won / 10_000)
    if man >= 10_000:
        return f"{man / 10_000:.1f}".rstrip("0").rstrip(".") + "억"
    if man == 0:
        return f"{won:,}원"
    return f"{man:,}만원"


def man_text(man: int | None) -> str:
    """만원 → 같은 꼴의 글(공시가격 줄)."""
    return won_text(None if man is None else man * 10_000)


def _ymd(v: str | None) -> date | None:
    try:
        return datetime.strptime(v or "", "%Y%m%d").date()
    except ValueError:
        return None


def _years(start: str | None, end: date) -> int:
    d = _ymd(start)
    if d is None or d > end:
        return 0
    return end.year - d.year - ((end.month, end.day) < (d.month, d.day))


def transfer_when(sell_date: str | None) -> str:
    """양도세 예정신고 기한: 판 달 말일부터 2개월(예 20270315 → '2027년 5월 31일까지 예정신고')."""
    d = _ymd(sell_date)
    if d is None:
        return "판 달 말일부터 2개월 안 예정신고"
    y, m = (d.year, d.month + 2) if d.month <= 10 else (d.year + 1, d.month - 10)
    last = (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days
    return f"{y}년 {m}월 {last}일까지 예정신고"


# ---- 대장 → 계산기 입력 ----


def _held(a: HomeAsset, today: date) -> int:
    return _years(a.acquired, today)


def holding_values(rows: list[HomeAsset], h: HomeHousehold, today: date) -> dict[str, Any]:
    """보유세(holding) 폼 상태. 물건마다 공시가격·도시지역·지분율·거주 중·조정대상지역, 우리 집 조건은 1세대 1주택·나이·
    부부공동 1주택 특례, 보유기간은 1세대 1주택일 때 거주 중인 집(없으면 첫 집)의 취득일부터. 기준연도 = 올해, 2026 개편안 켬."""
    v: dict[str, Any] = {
        "property": [{"amount": a.price, "cityArea": a.city_area, "share": _num(a.share), "resident": a.use == "live",
                      "conArea": a.con_area} for a in rows],
        "oneHouse": h.one_house,
        "baseYear": today.year,
        "taxReform2026": True,
    }
    if h.age is not None and h.age >= 60:
        v |= {"oldone": True, "age": h.age}
    if h.one_house and rows:
        home = next((a for a in rows if a.use == "live"), rows[0])
        if (n := _held(home, today)) >= 5:
            v |= {"longone": True, "long": n}
        if h.joint:
            v["jointSpecial"] = True
    return v


def houserent_values(rows: list[HomeAsset]) -> dict[str, Any] | None:
    """주택임대소득세(houserent) 폼 상태 — 보증금·월세를 적은 부동산을 합친다(없으면 None = 그 줄을 그리지 않는다)."""
    leased = [a for a in rows if a.deposit or a.rent]
    if not leased:
        return None
    return {"rent": sum(a.rent or 0 for a in leased), "deposit": sum(a.deposit or 0 for a in leased), "register": False}


def transfer_values(a: HomeAsset, rows: list[HomeAsset], h: HomeHousehold) -> dict[str, Any] | None:
    """양도세(transfer) 폼 상태 — 팔 계획(날짜·예상가)을 적었을 때만. 주택 수는 1세대 1주택이면 1, 아니면 대장 수(2 이상)."""
    if not (a.sell_date and a.sell_price):
        return None
    sell = _ymd(a.sell_date)
    n = len(rows)
    own = "one" if h.one_house else ("two" if n <= 2 else "more")
    v: dict[str, Any] = {"buyAmt": a.buy_price or "", "sellAmt": a.sell_price, "buyDate": a.acquired or "", "sellDate": a.sell_date,
                         "own": own, "conArea": a.con_area, "liveYear": _years(a.acquired, sell) if (a.use == "live" and sell) else 0,
                         "taxReform2026": True}
    if h.joint:
        v |= {"jointOwnership": True, "jointRate": _num(a.share)}
    return v


def _num(x: float) -> int | float:
    return int(x) if float(x).is_integer() else x


def to_values(rows: list[HomeAsset], h: HomeHousehold, today: date) -> dict[str, tuple[str, dict[str, Any], HomeAsset | None]]:
    """대장 → 계산할 것 {계산 키: (계산기 slug, 폼 상태, 그 부동산)}. 부동산이 없으면 빈 dict."""
    if not rows:
        return {}
    out: dict[str, tuple[str, dict[str, Any], HomeAsset | None]] = {"holding": ("holding", holding_values(rows, h, today), None)}
    if (v := houserent_values(rows)) is not None:
        out["houserent"] = ("houserent", v, None)
    for a in rows:
        if (v := transfer_values(a, rows, h)) is not None:
            out[f"transfer:{a.id}"] = ("transfer", v, a)
    return out


# ---- 결과 표에서 금액 ----


def _won(v: str | None) -> int | None:
    s = (v or "").replace(",", "").replace("원", "").strip()
    try:
        return int(float(s))
    except ValueError:
        return None


def row_won(tables: list[dict], *labels: str) -> int | None:
    """결과 표에서 그 이름(적요)의 첫 값(원). 없으면 None."""
    for t in tables:
        for r in t.get("rows") or []:
            if realcalc.html_text(r.get("label")).strip() in labels:
                return _won(r.get("value"))
    return None


TOTAL_LABELS = {"holding": ("총 납부액",), "houserent": ("납부할 세액",), "transfer": ("총 납부금액", "총 납부액")}


# ---- 다시 계산 ----


@dataclass
class Line:
    key: str  # property | synth | houserent | transfer:<부동산>
    title: str
    when: str
    won: int | None  # None = 계산 못 함(error)
    calc: str  # taxes["calcs"]의 키 — 누르면 그 결과 화면
    error: str | None = None
    asset_id: int | None = None


async def _run(slug: str, values: dict[str, Any]) -> realcalc.Result:
    from ..ui.screens import calc as calc_ui
    return await realcalc.calculate(slug, calc_ui.to_params(FORMS[slug], dict(values)))


async def compute(rows: list[HomeAsset], h: HomeHousehold, today: date) -> dict[str, Any]:
    """대장 → {"lines": [세금 줄], "calcs": {계산 키: 결과}, "total": 합계(원)}. 계산기는 손 계산과 같은 API·한도를 쓴다."""
    from ..ui.screens import calc as calc_ui
    want = to_values(rows, h, today)
    keys = list(want)
    results = await asyncio.gather(*[_run(want[k][0], want[k][1]) for k in keys])
    calcs: dict[str, dict] = {}
    lines: list[Line] = []
    for k, res in zip(keys, results):
        slug, values, a = want[k]
        calcs[k] = {"slug": slug, "values": values, "summary": calc_ui.summary(FORMS[slug], dict(values)),
                    "ok": res.ok, "message": res.message, "tables": res.tables, "basis": res.basis}
        err = None if res.ok else (res.message or realcalc.MSG_UNAVAILABLE)
        total = row_won(res.tables, *TOTAL_LABELS[slug]) if res.ok else None
        if res.ok and total is None:
            err = "결과에서 금액을 찾지 못했어요"
        if slug == "holding":
            synth = (row_won(res.tables, "종부세 합산금액") or 0) if total is not None else None
            lines.append(Line("property", "재산세", WHEN_PROPERTY, None if total is None else total - synth, k, err))
            lines.append(Line("synth", "종합부동산세", WHEN_SYNTH, synth, k, err))
        elif slug == "houserent":
            lines.append(Line("houserent", "주택임대소득세", WHEN_RENT, total, k, err))
        else:
            lines.append(Line(k, f"예상 양도소득세 · {a.name}" if len([x for x in want if x.startswith("transfer:")]) > 1 else "예상 양도소득세",
                              transfer_when(a.sell_date), total, k, err, a.id))
    return {"lines": [ln.__dict__ for ln in lines], "calcs": calcs,
            "total": sum(ln.won for ln in lines if ln.won is not None), "complete": all(ln.won is not None for ln in lines)}


def recompute(s: Session, uid: int, today: date) -> dict[str, Any] | None:
    """대장을 고친 뒤 부른다: 세금을 다시 계산해 들고(금액·계산한 때) 돌려준다. 부동산이 없으면 결과를 비운다.
    동기 함수 — 화면 액션·로컬 창구(스레드)에서 부른다(계산기 [계산하기]와 같은 asyncio.run)."""
    rows = assets(s, uid)
    h = household(s, uid)
    if not rows:
        h.taxes, h.computed_at = None, None
        s.commit()
        return None
    h.taxes = asyncio.run(compute(rows, h, today))
    h.computed_at = utcnow()
    s.commit()
    return h.taxes


# ---- 쓰기 ----

LIMITS = {"name": 40}
MONEY_MAX = 10_000_000  # 만원(1,000억)


def _money(v: Any, what: str, required: bool = False) -> int | None:
    if v in (None, ""):
        if required:
            raise HomeError(f"{what}을(를) 적어 주세요")
        return None
    if isinstance(v, bool):
        raise HomeError(f"{what}은(는) 만원 숫자예요")
    try:
        n = round(float(str(v).replace(",", "").strip()))
    except ValueError:
        raise HomeError(f"{what}은(는) 만원 숫자예요") from None
    if not 0 <= n <= MONEY_MAX:
        raise HomeError(f"{what}은(는) 0~{MONEY_MAX:,}만원이에요")
    return n


def _date(v: Any, what: str) -> str | None:
    if v in (None, ""):
        return None
    s = str(v).replace("-", "").replace(".", "").strip()
    if _ymd(s) is None:
        raise HomeError(f"{what}은(는) 20180512처럼 8자리 날짜예요")
    return s


def _bool(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("y", "yes", "true", "1", "on", "예")
    return bool(v)


def _share(v: Any) -> float:
    if v in (None, ""):
        return 100.0
    try:
        n = float(str(v).replace("%", "").strip())
    except ValueError:
        raise HomeError("지분율은 0~100 숫자예요") from None
    if not 0 < n <= 100:
        raise HomeError("지분율은 0~100 숫자예요")
    return n


ASSET_FIELDS = ("name", "price", "acquired", "use", "city_area", "con_area", "share", "loan", "sell_date", "sell_price", "buy_price",
                "deposit", "rent")


def save_asset(s: Session, uid: int, args: dict[str, Any]) -> HomeAsset:
    """넣기(id 없음)·고치기(id). 준 칸만 바꾼다(빈 값은 지움 — 이름·공시가격은 지울 수 없다). commit은 부르는 쪽."""
    aid = args.get("id")
    if aid in (None, ""):
        if len(assets(s, uid)) >= MAX_ASSETS:
            raise HomeError(f"부동산은 {MAX_ASSETS}개까지예요")
        a = HomeAsset(owner_user_id=uid, name="", price=0, use="live", city_area=True, con_area=False, share=100.0)
        new = True
    else:
        try:
            a = asset(s, uid, int(aid))
        except (TypeError, ValueError):
            a = None
        if a is None:
            raise HomeError("없는 부동산이에요")
        new = False
    for k in ASSET_FIELDS:
        if k not in args and not (new and k in ("name", "price")):
            continue
        v = args.get(k)
        if k == "name":
            name = " ".join(str(v or "").split())
            if not name:
                raise HomeError("이름을 적어 주세요(예: 잠실 ○○ 84㎡)")
            if len(name) > LIMITS["name"]:
                raise HomeError(f"이름은 {LIMITS['name']}자까지예요")
            a.name = name
        elif k == "price":
            a.price = _money(v, "공시가격", required=True)
        elif k in ("acquired", "sell_date"):
            setattr(a, k, _date(v, "취득일" if k == "acquired" else "팔 날짜"))
        elif k == "use":
            if v not in USE_LABEL:
                raise HomeError("쓰임은 live(거주)·rent(임대)·empty(비어 있음)예요")
            a.use = v
        elif k in ("city_area", "con_area"):
            setattr(a, k, _bool(v))
        elif k == "share":
            a.share = _share(v)
        else:
            setattr(a, k, _money(v, {"loan": "대출 잔액", "sell_price": "예상 매도가", "buy_price": "취득가", "deposit": "보증금",
                                     "rent": "월세"}[k]))
    if new:
        s.add(a)
    s.flush()
    return a


def delete_asset(s: Session, uid: int, aid: Any) -> str:
    try:
        a = asset(s, uid, int(aid))
    except (TypeError, ValueError):
        a = None
    if a is None:
        raise HomeError("없는 부동산이에요")
    name = a.name
    s.delete(a)
    s.flush()
    return name


def save_household(s: Session, uid: int, args: dict[str, Any]) -> HomeHousehold:
    h = household(s, uid)
    if "one_house" in args:
        h.one_house = _bool(args["one_house"])
    if "joint" in args:
        h.joint = _bool(args["joint"])
    if "age" in args:
        v = args["age"]
        if v in (None, ""):
            h.age = None
        else:
            try:
                n = int(str(v).strip())
            except ValueError:
                raise HomeError("나이는 숫자예요") from None
            if not 0 < n < 130:
                raise HomeError("나이는 1~129예요")
            h.age = n
    s.flush()
    return h


# ---- 노바 도구가 보는 꼴 ----


def asset_out(a: HomeAsset) -> dict[str, Any]:
    return {"id": a.id, "name": a.name, "price_manwon": a.price, "price_text": man_text(a.price), "acquired": a.acquired,
            "use": a.use, "use_text": USE_LABEL.get(a.use, a.use), "city_area": a.city_area, "con_area": a.con_area,
            "share": _num(a.share), "loan_manwon": a.loan, "sell_date": a.sell_date, "sell_price_manwon": a.sell_price,
            "buy_price_manwon": a.buy_price, "deposit_manwon": a.deposit, "rent_manwon": a.rent}


def taxes_out(h: HomeHousehold) -> dict[str, Any] | None:
    t = h.taxes
    if not t:
        return None
    return {"total_won": t["total"], "total_text": won_text(t["total"]), "complete": t.get("complete", True),
            "computed_at": h.computed_at and h.computed_at.isoformat() + "Z",
            "lines": [{"title": ln["title"], "when": ln["when"], "won": ln["won"], "text": won_text(ln["won"]) if ln["won"] is not None else None,
                       **({"error": ln["error"]} if ln.get("error") else {})} for ln in t["lines"]]}


def ledger_out(s: Session, uid: int) -> dict[str, Any]:
    h = household(s, uid)
    return {"ok": True, "assets": [asset_out(a) for a in assets(s, uid)],
            "household": {"one_house": h.one_house, "age": h.age, "joint": h.joint}, "taxes": taxes_out(h)}


def nova_context(s: Session, uid: int) -> str:
    """`home_re` 노바 대화 맥락(메시지마다 다시): 지금 대장과 마지막 세금 결과(계산기 calc.nova_context와 같은 꼴)."""
    import json
    led = ledger_out(s, uid)
    out = ["## 지금 대장(서버가 넣는다 — 고칠 때 이 id를 쓴다. 금액은 만원)",
           json.dumps({"assets": led["assets"], "household": led["household"]}, ensure_ascii=False)]
    if led["taxes"]:
        out += ["", "## 마지막 세금 결과", json.dumps(led["taxes"], ensure_ascii=False)]
    elif not led["assets"]:
        out += ["", "부동산이 아직 없다. 집주인에게 이름·공시가격·쓰임부터 물어 save_asset으로 넣는다."]
    return "\n".join(out)


WRITE_OPS = ("home_save", "home_delete", "home_household")
OPS = ("home_list", "home_article") + WRITE_OPS


def nova(s: Session, uid: int, op: str, args: dict[str, Any], today: date) -> dict[str, Any]:
    """노바 도구 하나(엔진 MCP moonlet_calc의 list_assets·read_article·save_asset·delete_asset·save_household). 쓰기는 바로 다시 계산한다.
    read_article(2단계 기사 해설, DV-16924)은 DB에 아무것도 쓰지 않는다. 거절은 {ok: False, error}."""
    if op == "home_article":
        from . import article
        return article.read((args or {}).get("url"))
    try:
        if op == "home_list":
            return ledger_out(s, uid)
        if op == "home_save":
            a = save_asset(s, uid, args)
            done = {"done": "고침" if args.get("id") not in (None, "") else "넣음", "asset": asset_out(a)}
        elif op == "home_delete":
            done = {"done": "지움", "name": delete_asset(s, uid, args.get("id"))}
        elif op == "home_household":
            save_household(s, uid, args)
            done = {"done": "고침"}
        else:
            return {"ok": False, "error": f"op는 {'·'.join(OPS)}다"}
    except HomeError as e:
        s.rollback()
        return {"ok": False, "error": str(e)}
    s.commit()
    recompute(s, uid, today)
    return {**ledger_out(s, uid), **done,
            "message": "저장하고 세금을 다시 계산했다. taxes의 금액을 그대로 짧게 알려라(지어내지 마라)."}
