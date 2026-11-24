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
from ...nova_packs import NOVA
from ..compat import GLYPH_RENDERER
from ..nodes import (
    FORM_WIDTH, button, call, card, chips, column, disclosure, empty_state, icon, icon_button, list_group, list_item, navigate, row,
    screen, section, sheet, switch, text, text_field, toast,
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
    return screen(c.title, *base, more, button("계산하기", call("calc", slug=c.slug), width="fill"), source(), max_width=FORM_WIDTH,
                  actions=_nova_button(ctx, nova_target(c)))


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
    nova = _nova_button(ctx, nova_target(c))
    with _LOCK:
        kept = _RESULTS.get((ctx.user.id, c.slug))
    if kept is None:
        return screen(title, empty_state("info", "결과가 없어요. ←로 돌아가 [계산하기]를 다시 눌러 주세요"), source(), max_width=FORM_WIDTH,
                      actions=nova)
    res: realcalc.Result = kept["result"]
    body: list[dict | None] = [kept["summary"] and text(kept["summary"], style="body_medium", color="text_muted")]
    for t in res.tables:
        body += _table(t)
    basis = _rich(res.basis, style="body_medium")
    body.append(basis and disclosure("계산 근거", basis))
    body.append(source())
    return screen(title, *body, max_width=FORM_WIDTH, actions=nova)


def list_screen(ctx: UiContext) -> dict:
    body: list[dict] = []
    for title, calcs in SECTIONS:
        rows = [list_item(name, trailing=icon("chevron_right", color="text_muted"), action=navigate("calc/form", slug=slug))
                for slug, name in calcs if slug in FORMS]
        if rows:
            body += [section(title), list_group(*rows)]
    return screen("부동산 계산기", *body, actions=_nova_button(ctx, NOVA_MENU))


# ---- 노바(집주인 지시 LEADER-1047, 화면 UX-302) ----------------------------------
# 세 화면 앱 바 [노바] → 계산기 노바 대화. 노바의 계산 도구 셋(엔진 MCP `moonlet_calc` → 엔진 훅 → 서버 로컬 창구 `/calc/*`)은
# 아래 catalog·describe·nova_calculate를 부른다 — 손 계산과 같은 길(같은 API 키·한도, 같은 _FORMS·_RESULTS).

NOVA_MENU = "calc"  # 노바 대상: 메뉴 전체 `calc`, 계산기에서 연 대화 `calc:<slug>`(nova_packs.CALC와 같은 값)


def _nova_button(ctx: UiContext, target: str) -> list[dict] | None:
    """앱 바 [노바](DS 노바 버튼, 브리핑 홈 news._nova_button과 같은 꼴) — 늘 새 대화. 집주인만, 노바 문양을 그리는 렌더러 34 이상만
    (옛 앱엔 한 색 대체 그림을 보내지 않는다). ⋮가 없는 화면이라 앱 바 맨 오른쪽."""
    if not ctx.user.is_owner or ctx.client_version < GLYPH_RENDERER:
        return None
    return [icon_button("chat", navigate("chat/new", scope=NOVA, target=target), description="노바에게 묻기", glyph="nova")]


def nova_target(c: Calc) -> str:
    return f"{NOVA_MENU}:{c.slug}"


def catalog() -> list[dict]:
    """list_calcs: 묶음·slug·이름(목록 화면 순서 그대로)."""
    return [{"section": title, "slug": slug, "name": name} for title, calcs in SECTIONS for slug, name in calcs if slug in FORMS]


def _required(c: Calc) -> set[str]:
    """API가 조건 없이 늘 필수로 받는 칸 이름(realcalc_spec — 목록 안 칸은 '<목록>.<칸>')."""
    from ...realcalc_spec import SPEC
    out: set[str] = set()
    for p in SPEC.get(c.slug, {}).get("params", []):
        if p.get("required"):
            out.add(p["name"])
        for f in p.get("fields") or []:
            if f.get("required"):
                out.add(f"{p['name']}.{f['name']}")
    return out


def _describe_field(f: Field, required: bool) -> dict:
    d: dict[str, Any] = {"name": f.name, "label": f.label, "kind": f.kind}
    if f.kind == "money":
        d["unit"] = f.unit or "만원"
    elif f.unit:
        d["unit"] = f.unit
    if required:
        d["required"] = True
    if f.kind == "pick":
        d["options"] = [{"value": v, "label": label} for v, label in f.opts]
        d["default"] = f.default
    elif f.kind == "yn":
        d["default"] = f.default == "Y"
    elif f.default:
        d["default"] = f.default
    if f.example:
        d["example"] = f.example
    if f.help:
        d["help"] = f.help
    if f.when:
        d["shown_when"] = {"field": f.when[0], "is": list(f.when[1])}
    if not f.base:
        d["detail"] = True  # 화면 '세부 조건' 안 칸 — 집주인이 말하지 않으면 기본값으로
    return d


def describe(slug: str) -> dict:
    """describe_calc: 칸마다 이름·라벨·종류·단위·필수·기본값·선택지·보이는 조건·도움말, 목록 칸의 꼴과 최소 개수."""
    c = FORMS.get(slug)
    if c is None:
        raise UiError("없는 계산기예요")
    req = _required(c)
    fields: list[dict] = []
    for f in c.fields:
        if isinstance(f, Field):
            fields.append(_describe_field(f, f.name in req))
            continue
        lst: dict[str, Any] = {"name": f.name, "kind": "list", "noun": f.noun, "min": f.min,
                               "item_fields": [_describe_field(g, f"{f.name}.{g.name}" in req or (f.kind == "lists" and g.name in req))
                                               for g in f.fields]}
        if f.kind == "floors":
            lst["floors"] = {"label": f.floor.label if f.floor else "층 면적", "unit": f.floor.unit if f.floor else None,
                             "how": "항목마다 \"_floors\": [1층, 2층, …] 값 목록(1층부터)"}
        if f.name in req:
            lst["required"] = True
        if f.when:
            lst["shown_when"] = {"field": f.when[0], "is": list(f.when[1])}
        fields.append(lst)
    return {"slug": c.slug, "name": c.title, "fields": fields,
            "values_shape": "calculate의 values = {칸 이름: 값, 목록 이름: [{항목 칸 이름: 값}, …]}. money·num은 숫자(만원·단위 그대로), "
                            "pick은 options의 value, yn은 true/false, date는 \"YYYYMMDD\". 안 준 칸은 기본값, shown_when이 안 맞는 칸은 버린다."}


def _clean(c: Calc, values: Any) -> dict:
    """노바가 준 값 → 화면 폼과 같은 상태(_parse 결과 꼴). 모르는 칸은 거절(노바가 이름을 고치게), yn의 "Y"/"N"은 참/거짓으로."""
    if not isinstance(values, dict):
        raise UiError("values는 {칸 이름: 값} 꼴이어야 해요")
    top = {f.name: f for f in c.fields}

    def one(f: Field, v: Any) -> Any:
        if f.kind == "yn" and isinstance(v, str) and v.upper() in ("Y", "N"):
            return v.upper() == "Y"
        if isinstance(v, (dict, list)):
            raise UiError(f"{f.label} 값 꼴이 틀렸어요 — 글·숫자·참거짓 하나")
        return v

    st: dict[str, Any] = {}
    unknown = [k for k in values if k not in top]
    if unknown:
        raise UiError(f"모르는 칸: {', '.join(map(str, unknown))} — describe_calc의 칸 이름으로 주세요")
    for k, v in values.items():
        f = top[k]
        if isinstance(f, Field):
            st[k] = one(f, v)
            continue
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            raise UiError(f"{f.noun} 목록({k})은 [{{칸 이름: 값}}, …] 꼴이어야 해요")
        inner = {g.name: g for g in f.fields}
        items = []
        for x in v:
            it: dict[str, Any] = {}
            for name, iv in x.items():
                if name == "_floors" and f.kind == "floors" and isinstance(iv, list):
                    it["_floors"] = [str(y) for y in iv]
                elif name in inner:
                    it[name] = one(inner[name], iv)
                else:
                    raise UiError(f"{f.noun} 목록({k})에 모르는 칸: {name}")
            items.append(it)
        st[k] = items
    return st


def _plain_table(t: dict) -> dict:
    """노바에게 줄 표: HTML을 뗀 글. 열 표(상환표 등)는 앞 12줄만."""
    out: dict[str, Any] = {"title": t.get("title")}
    if t.get("rows"):
        out["rows"] = [{"label": realcalc.html_text(r.get("label")).strip(), "value": r.get("value") or "",
                        **({"note": n} if (n := realcalc.html_text(r.get("note")).strip()) else {}),
                        **({"strong": True} if r.get("strong") else {})} for r in t["rows"]]
    elif t.get("columns"):
        cells = t.get("cells") or []
        out |= {"columns": t["columns"], "cells": cells[:12], **({"more_rows": len(cells) - 12} if len(cells) > 12 else {})}
    return out


def _keep(user_id: int, c: Calc, st: dict, res: realcalc.Result) -> str:
    s = summary(c, st)
    with _LOCK:
        _RESULTS[(user_id, c.slug)] = {"result": res, "summary": s, "at": time.time()}
    return s


async def nova_calculate(user_id: int, slug: str, values: Any) -> dict:
    """calculate: 손 계산([계산하기])과 같은 길 — 입력을 그 사람의 _FORMS에 들고, 보이는 칸만 API로, 성공하면 _RESULTS에.
    그래서 [결과 자세히 보기]는 다시 계산하지 않고, [계산 화면에서 고치기]는 노바가 넣은 값으로 채워진 폼을 연다."""
    c = FORMS.get(slug)
    if c is None:
        raise UiError("없는 계산기예요")
    st = _clean(c, values)
    with _LOCK:
        _FORMS[(user_id, c.slug)] = st
    res = await realcalc.calculate(c.slug, to_params(c, st))
    if not res.ok:
        return {"ok": False, "error": res.message or realcalc.MSG_UNAVAILABLE}
    return {"ok": True, "slug": c.slug, "name": c.title, "summary": _keep(user_id, c, st, res),
            "tables": [_plain_table(t) for t in res.tables], "basis": realcalc.html_text(res.basis).strip()[:3000],
            "open_result": {"route": "calc/result", "params": {"slug": c.slug}},
            "open_form": {"route": "calc/form", "params": {"slug": c.slug}},
            "source": {"name": SOURCE_NAME, "url": SOURCE_URL}}


def nova_context(user_id: int, slug: str) -> str:
    """`calc:<slug>` 노바 대화 맥락(메시지마다 다시): 지금 연 계산기 · 마지막으로 넣은 값 · 마지막 결과 요약(있을 때만)."""
    import json
    c = FORMS[slug]
    with _LOCK:
        kept = _FORMS.get((user_id, slug))
        res = _RESULTS.get((user_id, slug))
    out = ["## 지금 연 계산기", f"- slug: {c.slug} · 이름: {c.title}"]
    if kept:
        out += ["", "## 이 계산기에 마지막으로 넣은 값(집주인이 화면에서 넣었거나 노바가 계산한 것 — 쓸 때는 대화에 밝혀라)",
                json.dumps(kept, ensure_ascii=False)]
    if res:
        out += ["", "## 마지막 결과 요약", f"- 조건: {res['summary']}"]
        for t in res["result"].tables:
            strong = [r for r in t.get("rows") or [] if r.get("strong")][:4]
            if strong:
                out.append(f"- {t.get('title') or '결과'}: " + " · ".join(f"{realcalc.html_text(r['label']).strip()} {r['value']}" for r in strong))
    return "\n".join(out)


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
    _keep(ctx.user.id, c, st, res)
    return [navigate("calc/result", slug=c.slug)]
