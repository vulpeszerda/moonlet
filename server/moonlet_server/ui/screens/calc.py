"""부동산 계산기(집주인 지시 LEADER-1031, 화면 UX-297 · 집주인 결정 LEADER-1032 — 셋 다 안 A). 전부 SDUI — 앱 배포 없이 서버만.

  calc          목록 — 묶음(세금·대출·임대·거래·경매·건물·청약·기타)마다 계산기 줄(폼을 만든 것만, calc_forms.FORMS)
  calc/form     계산 화면(slug) — 기본 칸 → [세부 조건] 접힌 줄 → [계산하기] → 출처(API 약관: 계산 화면에 출처 링크)
  calc/result   결과 화면(slug, UP-296 A) — 요약 한 줄 · 표마다 섹션 · 계산 근거(접힘) · 출처

계산은 부동산계산기.com 공식 API가 하고(realcalc.calculate — 키·만원 변환·Y/N은 그 층), 이 화면은 폼과 표만 그린다.
- 고르기·스위치가 다른 칸을 보이게/숨기게 하면 액션 preview가 받은 값 그대로 같은 화면을 다시 준다(예약 만들기와 같은 방식).
  숨은 칸은 그리지도 보내지도 않는다.
- 입력 값·결과는 서버가 사람·계산기마다 마지막 하나씩 메모리에 든다(_FORMS·_RESULTS). 결과 화면 경로에 결과를 싣지 않고,
  결과 화면을 다시 열어도(앱 복귀 갱신) API를 다시 부르지 않는다(한도 1시간 500회). 앱이 ←로 돌아가 계산 화면을 다시 받으면
  든 입력 값으로 채운다. 서버를 다시 켜면 비고, 결과 화면은 "다시 계산해 주세요"가 된다.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

from ... import realcalc
from ...calc_forms import FORMS, SECTIONS, Calc, Field, Items
from ..nodes import (
    FORM_WIDTH, button, call, card, chips, column, disclosure, empty_state, icon, list_group, list_item, navigate, row, screen,
    section, sheet, switch, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

SOURCE_URL = "https://eznm.me/realestate"
SOURCE_NAME = "부동산계산기.com"
FOLD_ROWS = 20  # 열 표(상환표 등)가 이보다 길면 접는다

_LOCK = threading.Lock()
_FORMS: dict[tuple[int, str], dict] = {}  # (사람, 계산기) → 마지막 입력 상태
_RESULTS: dict[tuple[int, str], dict] = {}  # (사람, 계산기) → 마지막 결과


# ---- 입력 상태 --------------------------------------------------------------
# 상태 = {칸 이름: 값, 목록 이름: [항목 {칸 이름: 값, "_floors": [층 면적…]}]}. 폼 id는 칸 이름 · "<목록>.<i>.<칸>" ·
# "<목록>.<i>.floor.<j>"(건폐율 층 면적).


def _calc(ctx: UiContext) -> Calc:
    c = FORMS.get(ctx.params.get("slug") or str(ctx.arg("slug") or ""))
    if c is None:
        raise UiError("없는 계산기예요")
    return c


def _parse(c: Calc, form: dict[str, Any]) -> dict:
    st: dict[str, Any] = {}
    for f in c.fields:
        if not isinstance(f, Items):
            if f.name in form:
                st[f.name] = form[f.name]
            continue
        items: dict[int, dict] = {}
        for key, v in form.items():
            parts = key.split(".")
            if parts[0] != f.name or len(parts) < 3 or not parts[1].isdigit():
                continue
            it = items.setdefault(int(parts[1]), {})
            if parts[2] == "floor" and len(parts) == 4 and parts[3].isdigit():
                it.setdefault("_floors", {})[int(parts[3])] = v
            elif len(parts) == 3:
                it[parts[2]] = v
        lst = []
        for i in sorted(items):
            it = items[i]
            if "_floors" in it:
                it["_floors"] = [it["_floors"][j] for j in sorted(it["_floors"])]
            lst.append(it)
        st[f.name] = lst
    return st


def _state(ctx: UiContext, c: Calc) -> dict:
    """화면에 채울 값: 액션이면 받은 폼, 처음 열면(또는 ←로 돌아와 다시 받으면) 든 마지막 입력, 없으면 기본값."""
    if ctx.form:
        return _parse(c, ctx.form)
    with _LOCK:
        kept = _FORMS.get((ctx.user.id, c.slug))
    return {k: (list(v) if isinstance(v, list) else v) for k, v in (kept or {}).items()}


def _remember(ctx: UiContext, c: Calc, st: dict) -> None:
    with _LOCK:
        _FORMS[(ctx.user.id, c.slug)] = st


def _items(f: Items, st: dict) -> list[dict]:
    lst = st.get(f.name)
    if lst is None:
        lst = [{} for _ in range(f.min)]
        st[f.name] = lst
    return lst


def _value(f: Field, src: dict) -> Any:
    v = src.get(f.name)
    if f.kind == "pick":
        return v if v in dict(f.opts) else f.default
    if f.kind == "yn":
        return v if isinstance(v, bool) else f.default == "Y"
    return "" if v is None else str(v)


def _lookup(c: Calc, name: str, item_of: Items | None) -> Field | None:
    for f in item_of.fields if item_of else ():
        if f.name == name:
            return f
    return next((f for f in c.fields if isinstance(f, Field) and f.name == name), None)


def _shown(c: Calc, f: Field | Items, st: dict, item: dict | None = None, item_of: Items | None = None) -> bool:
    if f.when is None:
        return True
    name, allowed = f.when
    g = _lookup(c, name, item_of)
    if g is None:
        return False
    inner = bool(item_of) and any(x.name == name for x in item_of.fields)
    # 조건 칸 자신이 숨었으면 이 칸도 숨는다(예: 추정소득 '신고 대상'이 숨으면 '연 카드사용액'도).
    if not (_shown(c, g, st, item, item_of) if inner else _shown(c, g, st)):
        return False
    return _value(g, item if inner else st) in allowed


def _filled(v: Any) -> bool:
    return v is not None and v != "" and v is not False


def to_params(c: Calc, st: dict) -> dict:
    """보이는 칸만 API 입력으로(만원 그대로 — 원 단위 변환은 realcalc). 꺼진 스위치는 보내지 않는다(API 기본 N) —
    기본이 켜짐인 칸(default "Y")만 끈 것을 N으로."""
    out: dict[str, Any] = {}

    def put(dst: dict, f: Field, src: dict) -> None:
        v = _value(f, src)
        if f.kind == "yn" and v is False and f.default != "Y":
            return
        if f.kind == "yn" or _filled(v):
            dst[f.name] = v

    for f in c.fields:
        if not _shown(c, f, st):
            continue
        if isinstance(f, Field):
            put(out, f, st)
            continue
        items = _items(f, st)
        if f.kind == "items":
            rows = []
            for it in items:
                one: dict = {}
                for g in f.fields:
                    if _shown(c, g, st, it, f):
                        put(one, g, it)
                rows.append(one)
            out[f.name] = [r for r in rows if r]
            has = bool(out[f.name])
        elif f.kind == "lists":
            for g in f.fields:
                out[g.name] = [_value(g, it) for it in items]
            has = any(_filled(_value(g, it)) for g in f.fields for it in items)
        else:  # floors — 화면은 1층부터 적고, API는 최상층부터(마지막 값이 1층) 받는다
            out[f.name] = [[str(x) for x in reversed(it.get("_floors") or []) if _filled(x)] for it in items]
            has = any(out[f.name])
        if f.flag and has:
            out[f.flag] = True
    return out


# ---- 그리기 ----------------------------------------------------------------


def source() -> dict:
    """출처 줄(API 약관 — 0.9rem 이상·opacity 0.6 이상, 링크 https://eznm.me/realestate). 흐리게 하지 않는다."""
    return text(f"출처: {SOURCE_NAME}", style="body_large", color="text_muted", align="center",
                links=[{"text": SOURCE_NAME, "url": SOURCE_URL}])


def _label(f: Field) -> str:
    return f"{f.label} ({f.unit})" if f.kind in ("money", "num") and f.unit else f.label


def _placeholder(f: Field) -> str | None:
    if f.kind in ("money", "num") and f.default:
        return f"비우면 {f.default}"
    if f.example:
        return f"예: {f.example}"
    return "예: 20260628" if f.kind == "date" else None


def _triggers(c: Calc) -> set[str]:
    names = {f.when[0] for f in c.fields if f.when}
    for f in c.fields:
        if isinstance(f, Items):
            names |= {g.when[0] for g in f.fields if g.when}
    return names


def _pick_row(f: Field, fid: str, value: str) -> dict:
    """7개 이상 고르기: 한 줄 요약 → 바텀시트 칩 + [확인](예약 만들기 화면 pick_row 꼴)."""
    return list_group(list_item(dict(f.opts).get(value, value), overline=f.label, trailing=icon("chevron_right", color="text_muted"),
                                action=sheet(f.label, chips(fid, list(f.opts), value), button("확인", call("preview"), width="fill"))))


def _field(f: Field, fid: str, src: dict, triggers: set[str]) -> list[dict]:
    v = _value(f, src)
    pv = call("preview") if f.name in triggers else None
    if f.kind == "pick":
        n = len(f.opts)
        if n >= 7:
            out = [_pick_row(f, fid, v)]
        else:
            out = [section(f.label), chips(fid, list(f.opts), v, action=pv, style="segmented" if n <= 3 else None)]
    elif f.kind == "yn":
        out = [switch(fid, v, label=f.label, action=pv)]
    else:
        out = [text_field(fid, label=_label(f), value=v, placeholder=_placeholder(f), keyboard=None if f.kind == "text" else "number")]
    if f.help:
        out.append(text(f.help, style="body_small", color="text_muted"))
    return out


def _short(label: str) -> str:
    return label.split(" (")[0].split(" ")[0]


def _detail(title: str, fields: list[Field]) -> str:
    names = list(dict.fromkeys(_short(f.label) for f in fields))
    more = " …" if len(names) > 3 else ""
    return f"{title} · {len(fields)}개 ({'·'.join(names[:3])}{more})" if title == "세부 조건" else f"{title} · {len(fields)}개"


def _item_card(c: Calc, f: Items, st: dict, i: int, it: dict, many: bool, triggers: set[str]) -> dict:
    head = row(text(f"{f.noun} {i + 1}", style="title_medium", font_weight="bold", weight=1),
               many and button(f"이 {f.noun} 빼기", call("item_remove", list=f.name, i=i), variant="text") or None, align="center")
    shown = [g for g in f.fields if _shown(c, g, st, it, f)]
    base = [n for g in shown if g.base for n in _field(g, f"{f.name}.{i}.{g.name}", it, triggers)]
    rest = [g for g in shown if not g.base]
    floors = []
    if f.kind == "floors" and f.floor:
        vals = it.get("_floors") or [""]
        floors = [text_field(f"{f.name}.{i}.floor.{j}", label=f"{j + 1}층 {_label(f.floor)}", value=str(x or ""), keyboard="number",
                             placeholder=_placeholder(f.floor)) for j, x in enumerate(vals)]
        floors.append(button("＋ 층 더하기", call("item_add", list=f.name, i=i), variant="text"))
    more = rest and disclosure(_detail("세부", rest), *[n for g in rest for n in _field(g, f"{f.name}.{i}.{g.name}", it, triggers)]) or None
    return card(head, *base, *floors, more, variant="filled", spacing="md")


def form_screen(ctx: UiContext, c: Calc, st: dict) -> dict:
    triggers = _triggers(c)
    base: list[dict] = []
    rest: list[Field] = []
    for f in c.fields:
        if not _shown(c, f, st):
            continue
        if isinstance(f, Items):
            items = _items(f, st)
            base += [_item_card(c, f, st, i, it, len(items) > 1 or f.min == 0, triggers) for i, it in enumerate(items)]
            base.append(button(f"＋ {f.noun} 더하기", call("item_add", list=f.name), variant="outlined", width="fill"))
        elif f.base:
            base += _field(f, f.name, st, triggers)
        else:
            rest.append(f)
    more = rest and disclosure(_detail("세부 조건", rest), *[n for f in rest for n in _field(f, f.name, st, triggers)]) or None
    return screen(c.title, *base, more, button("계산하기", call("calc", slug=c.slug), width="fill"), source(), max_width=FORM_WIDTH)


def _fmt(f: Field, v: Any) -> str | None:
    if not _filled(v):
        return None
    if f.kind == "pick":
        return dict(f.opts).get(v, v)
    if f.kind == "yn":
        return f.label
    s = str(v).replace(",", "").strip()
    try:
        n = float(s)
        s = f"{int(n):,}" if n.is_integer() else f"{n:,}"
    except ValueError:
        pass
    if f.kind == "num" and f.unit == "%":
        return f"{f.label} {s}%"
    return f"{s}{f.unit}" if f.unit else s


def summary(c: Calc, st: dict) -> str:
    """결과 맨 위 한 줄(예: "매매 · 85,000만원 · 1주택 · 조정대상지역")."""
    names = c.summary or tuple(f.name for f in c.fields if isinstance(f, Field) and f.base)[:4]
    parts = []
    for name in names:
        f = next((g for g in c.fields if isinstance(g, Field) and g.name == name and _shown(c, g, st)), None)
        if f is not None and (s := _fmt(f, _value(f, st))):
            parts.append(s)
    return " · ".join(parts)


def _runs(s: str | None) -> list[dict]:
    return [{"text": t, "bold": True} if b else {"text": t} for t, b in realcalc.html_spans(s)]


def _rich(s: str | None, **kw: Any) -> dict | None:
    runs = _runs(s)
    plain = "".join(r["text"] for r in runs).strip()
    if not plain:
        return None
    return text(plain, runs=runs if any(r.get("bold") for r in runs) else None, **kw)


def _result_row(r: dict) -> dict:
    """표 한 줄: 이름(+ 비고) · 오른쪽 값. 목록 줄(list_item)과 같은 여백인 row — 이름·비고의 굵게 구간(runs)과
    강조 행(strong)의 굵은 이름을 살리려고(list_item 제목은 글 하나만 받는다)."""
    strong = r.get("strong")
    label = _rich(r.get("label"), style="body_large", font_weight="bold" if strong else None) or text("", style="body_large")
    return row(column(label, _rich(r.get("note"), style="body_medium", color="text_muted"), spacing="none", weight=1),
               text(r.get("value") or "", style="title_medium" if strong else "body_large", font_weight="bold" if strong else "semibold",
                    align="end"),
               spacing="md", align="center", padding="lg", width="fill")


def _cell_row(columns: list[str], cells: list[str]) -> dict:
    """열 표 한 줄: 첫 칸이 제목, 나머지는 "열 이름 값 · …"로 아래 줄에 — 360dp에서 열이 잘리지 않게."""
    rest = " · ".join(f"{name} {v}" for name, v in zip(columns[1:], cells[1:]) if v)
    return row(column(text(cells[0] if cells else "", style="body_large"), rest and text(rest, style="body_medium", color="text_muted"),
                      spacing="none", weight=1), padding="lg", width="fill")


def _table(t: dict) -> list[dict]:
    out: list[dict] = [section(t["title"])] if t.get("title") else []
    if t.get("rows"):
        out.append(list_group(*[_result_row(r) for r in t["rows"]]))
    elif t.get("columns"):
        rows = [_cell_row(t["columns"], cells) for cells in t.get("cells") or []]
        group = list_group(*rows)
        out.append(disclosure(f"{len(rows)}줄 펼쳐 보기", group) if len(rows) > FOLD_ROWS else group)
    return out


def result_screen(ctx: UiContext, c: Calc) -> dict:
    title = f"{c.title} 결과"
    with _LOCK:
        kept = _RESULTS.get((ctx.user.id, c.slug))
    if kept is None:
        return screen(title, empty_state("info", "결과가 없어요. ←로 돌아가 [계산하기]를 다시 눌러 주세요"), source(), max_width=FORM_WIDTH)
    res: realcalc.Result = kept["result"]
    body: list[dict | None] = [kept["summary"] and text(kept["summary"], style="body_medium", color="text_muted")]
    for t in res.tables:
        body += _table(t)
    basis = _rich(res.basis, style="body_medium")
    body.append(basis and disclosure("계산 근거", basis))
    body.append(source())
    return screen(title, *body, max_width=FORM_WIDTH)


def list_screen(ctx: UiContext) -> dict:
    body: list[dict] = []
    for title, calcs in SECTIONS:
        rows = [list_item(name, trailing=icon("chevron_right", color="text_muted"), action=navigate("calc/form", slug=slug))
                for slug, name in calcs if slug in FORMS]
        if rows:
            body += [section(title), list_group(*rows)]
    return screen("부동산 계산기", *body)


# ---- 화면·액션 --------------------------------------------------------------


@ui_screen("calc")
def calc_list(ctx: UiContext) -> dict:
    return list_screen(ctx)


@ui_screen("calc/form")
def calc_form(ctx: UiContext) -> dict:
    c = _calc(ctx)
    return form_screen(ctx, c, _state(ctx, c))


@ui_screen("calc/result")
def calc_result(ctx: UiContext) -> dict:
    return result_screen(ctx, _calc(ctx))


def _redraw(ctx: UiContext, c: Calc, st: dict) -> dict:
    _remember(ctx, c, st)
    return form_screen(ctx, c, st)


@ui_action("calc/form", "preview")
def preview(ctx: UiContext):
    """고르기·스위치를 바꿀 때: 받은 값 그대로 같은 화면을 다시 그린다(보일 칸이 바뀐다). 앱이 다시 받아도 그 값이 남게 든다."""
    c = _calc(ctx)
    return _redraw(ctx, c, _state(ctx, c))


def _list_of(c: Calc, ctx: UiContext) -> Items:
    f = next((f for f in c.fields if isinstance(f, Items) and f.name == ctx.arg("list")), None)
    if f is None:
        raise UiError("잘못된 요청입니다")
    return f


@ui_action("calc/form", "item_add")
def item_add(ctx: UiContext):
    """[＋ 물건 더하기] — 빈 항목 하나를 끝에. i가 있으면 그 건물에 층 칸 하나(건폐율). 쓴 값은 그대로."""
    c = _calc(ctx)
    st = _state(ctx, c)
    f = _list_of(c, ctx)
    items = _items(f, st)
    if ctx.arg("i") is not None and f.kind == "floors":
        i = ctx.int_arg("i")
        if not 0 <= i < len(items):
            raise UiError("잘못된 요청입니다")
        items[i]["_floors"] = [*(items[i].get("_floors") or [""]), ""]
    else:
        items.append({})
    return _redraw(ctx, c, st)


@ui_action("calc/form", "item_remove")
def item_remove(ctx: UiContext):
    c = _calc(ctx)
    st = _state(ctx, c)
    f = _list_of(c, ctx)
    items = _items(f, st)
    i = ctx.int_arg("i")
    if not 0 <= i < len(items) or len(items) <= f.min:
        raise UiError("잘못된 요청입니다")
    del items[i]
    return _redraw(ctx, c, st)


@ui_action("calc/form", "calc")
def calculate(ctx: UiContext):
    """[계산하기]: 보이는 칸만 API로. 실패면 계산 화면에 머문 채 안내 한 줄, 성공이면 결과를 들고 결과 화면을 연다."""
    c = _calc(ctx)
    st = _state(ctx, c)
    _remember(ctx, c, st)
    res = asyncio.run(realcalc.calculate(c.slug, to_params(c, st)))
    if not res.ok:
        return [toast(res.message or realcalc.MSG_UNAVAILABLE)]
    with _LOCK:
        _RESULTS[(ctx.user.id, c.slug)] = {"result": res, "summary": summary(c, st), "at": time.time()}
    return [navigate("calc/result", slug=c.slug)]
