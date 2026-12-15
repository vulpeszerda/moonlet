"""요리(집주인 지시 LEADER-1343, 화면 UX-422 · 결정 LEADER-1345 안 A) — 전부 SDUI, 앱 배포 없이 서버만. 데이터·AI는 moonlet_server/cooking.py.

  cooking              A1 첫 화면 — 이번 주에 해 먹을 것 · 레시피북(정리 중인 줄 포함) · [＋ 넣기] → A2 시트
  cooking/add          A3 레시피 넣기 — 사진·유튜브 링크·글을 카드 입력창으로. 보내면 A1로 돌아가 "정리하는 중" 줄
  cooking/recipe       A4 레시피(id, 또는 냉장고 추천의 새 메뉴 j·n) — 인분 칩 · 바꾼 양 띠 · 재료(줄 → A5 시트) · [이번 주에 해 먹기] → A6 시트
  cooking/edit         고치기(⋮) — 이름·인분·시간·재료(한 줄에 하나)·만드는 법
  cooking/fridge/new   A7 입력 — 냉장고 사진(필수) + 말(선택)
  cooking/fridge       A7 결과(j) — 찾은 재료 · 바로 되는 것 · 조금만 사면 되는 것 · 새 메뉴 추천(AI)

바꾼 양은 화면에서만 보인다(사람·레시피마다 서버 메모리 _VIEWS) — ⋮ "이 양으로 저장"을 눌러야 레시피에 남는다.
시트 안의 입력 칸 id는 시트마다 다르다(DV-1833 — 앱이 시트 칸까지 화면 폼 하나에 모은다): A5 `have<줄>:<재료>`, A6 `buy<판>:<재료>`.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import urlencode

from ... import cooking
from ...cooking import COLLECTION, CookError
from ...nova_packs import COOKING, NOVA
from ..compat import GLYPH_RENDERER
from ..nodes import (
    FORM_WIDTH, back, button, call, card, checkbox, chips, column, composer, disclosure, empty_state, icon, icon_button, icon_item,
    image, image_picker, list_group, list_item, navigate, open_url, progress, reload, row, screen, section, sheet, swipe_action, text, text_field,
    toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .. import store

HOME = "cooking"
SERVING_CHIPS = (2, 4, 6, 8)
FOLD_AFTER = 5  # 재료가 이보다 많으면 앞 5개 + "… 외 n" 접기 줄
CHUNK = 8 * 1024 * 1024

_VIEWS: dict[tuple[int, str], dict] = {}  # (사람, 레시피 key) → {"factor"?, "pins"?, "ai"?} — 바꾼 양(저장 전)
_FRIDGE: dict[str, dict] = {}  # 냉장고 찾기 작업 id → {user, state, text, result, error, at}


def _ai(ctx_or_app):
    app = getattr(ctx_or_app, "app", ctx_or_app)
    return getattr(app.state, "cooking_ai", None) or cooking.CookAi(app.state.settings)


def _run(fn, *a):
    try:
        return fn(*a)
    except CookError as e:
        raise UiError(str(e)) from None


# ── 데이터 ───────────────────────────────────────────────────────────

def _recipes(ctx: UiContext) -> list:
    return list(reversed(store.records(ctx.session, COLLECTION)))  # 최근 넣은 것이 위


def _migrate(ctx: UiContext) -> None:
    """옛 레시피북(qol)의 바질페스토를 한 번 넣는다(UP-395 2). 집주인이 처음 요리 화면을 열 때 — 서버 재시작은 DB를 바꾸지 않는다."""
    if not ctx.user.is_owner or store.records(ctx.session, cooking.MIGRATED):
        return
    store.add(ctx.session, COLLECTION, dict(cooking.PESTO), created_by_id=ctx.user.id)
    store.add(ctx.session, cooking.MIGRATED, {"from": "~/workspace/qol/recipe-book", "files": ["README.md", "basil-pesto.md"]},
              created_by_id=ctx.user.id)


def _recipe(ctx: UiContext) -> tuple[str, dict, object] | None:
    """화면의 레시피 → (view key, 레시피 dict, Record 또는 None(냉장고 추천 새 메뉴)). 없으면 None."""
    if ctx.params.get("j"):
        job = _FRIDGE.get(ctx.params["j"])
        try:
            n = int(ctx.params.get("n", ""))
            d = job["result"]["new"][n] if job and job.get("user") == ctx.user.id else None
        except (ValueError, IndexError, KeyError, TypeError):
            d = None
        return (f"j:{ctx.params['j']}:{n}", d, None) if d else None
    try:
        rec = store.get(ctx.session, COLLECTION, int(ctx.params.get("id", "")))
    except ValueError:
        rec = None
    if rec is None or rec.data.get("status", "ready") != "ready":
        return None
    return str(rec.id), rec.data, rec


def _source(d: dict) -> str:
    return cooking.SOURCES.get(d.get("source") or "", "AI 추천" if not d.get("source") else "글")


def _view(ctx: UiContext, key: str) -> dict:
    return _VIEWS.get((ctx.user.id, key)) or {}


def _shown(d: dict, v: dict) -> tuple[list[dict], float]:
    """지금 보일 재료와 인분(바꾼 양이 있으면 그것)."""
    base = float(d.get("servings") or 2)
    if v.get("ai"):
        return v["ai"]["ingredients"], float(v["ai"].get("servings") or base)
    f = float(v.get("factor") or 1)
    return cooking.scaled(d["ingredients"], f), base * f


def _changed(old: dict, new: dict) -> bool:
    a = cooking.base_unit(old.get("qty"), str(old.get("unit") or ""))
    b = cooking.base_unit(new.get("qty"), str(new.get("unit") or ""))
    if a[0] is None or b[0] is None:
        return False
    return abs(a[0] - b[0]) > 1e-6 * max(1.0, abs(a[0])) or a[1].lower() != b[1].lower()


def _amount(ing: dict) -> str:
    return cooking.amount_text(ing) or "-"


def _nova_button(ctx: UiContext, target: str) -> list[dict]:
    """앱 바 [노바](LEADER-1358, UX-432 — 부동산 계산기 calc._nova_button과 같은 꼴) — 늘 새 대화. 집주인만(요리 메뉴가 역할로 가족에게
    켜져 있어도), 노바 문양을 그리는 렌더러만. 없으면 빈 목록."""
    if not ctx.user.is_owner or ctx.client_version < GLYPH_RENDERER:
        return []
    return [icon_button("chat", navigate("chat/new", scope=NOVA, target=target), description="노바에게 묻기", glyph="nova")]


# ── A1 첫 화면 ──────────────────────────────────────────────────────

def _left(ctx: UiContext, plan: dict) -> int:
    n = 0
    for rid in plan.get("items") or []:
        r = store.get(ctx.session, cooking.CHECKLIST, int(rid))
        n += bool(r is not None and not r.data.get("done"))
    return n


_planned = cooking.planned


def _working_row(r) -> dict:
    d, inp = r.data, r.data.get("input") or {}
    if inp.get("url"):
        what = inp["url"].split("://", 1)[-1]
        what = what[:24] + ("…" if len(what) > 24 else "")
    elif inp.get("photos"):
        what = f"사진 {len(inp['photos'])}장"
    else:
        t = " ".join(str(inp.get("text") or "").split())
        what = t[:20] + ("…" if len(t) > 20 else "")
    alive = d.get("status") == "working" and cooking.running(f"r:{r.id}")
    src = cooking.SOURCES.get(d.get("source") or "", "")
    if alive:
        return list_item(f"{src} 레시피 정리하는 중…", supporting=f"{what} · 1분쯤 걸려요", leading=progress(variant="circular", size="m"),
                         key=f"r:{r.id}")
    why = d.get("error") or "서버가 다시 켜져 멈췄어요"
    return list_item(f"{src} 레시피", supporting=f"정리하지 못했어요 — 눌러서 다시 · {why}", leading=icon("warning", size="m", color="text_muted"),
                     action=call("retry", id=r.id), key=f"r:{r.id}",
                     swipe=swipe_action("지우기", "delete", call("discard", id=r.id)))


def _add_sheet() -> dict:
    """A2 [＋ 넣기] — DS 아이콘 면(icon_badge)으로(시안의 🧊·📖 이모지는 작고 흐려 쓰지 않는다, DV-13593)."""
    return sheet("넣기", card(
        icon_item("레시피 넣기", "menu_book", "사진·유튜브 링크·글을 주면 AI가 정리해요", navigate("cooking/add"), more=True),
        icon_item("냉장고 사진으로 메뉴 찾기", "kitchen", "지금 있는 재료로 되는 메뉴를 골라 드려요", navigate("cooking/fridge/new"), more=True),
        padding="none"))


@ui_screen(HOME)
def home(ctx: UiContext) -> dict:
    _migrate(ctx)
    recs = _recipes(ctx)
    ready = [r for r in recs if r.data.get("status", "ready") == "ready"]
    pending = [r for r in recs if r.data.get("status") in ("working", "failed")]
    week = [r for r in ready if _planned(r.data)]
    week_rows = []
    for r in sorted(week, key=lambda r: r.data["plan"]["at"], reverse=True):
        n = _left(ctx, r.data["plan"])
        week_rows.append(list_item(r.data["name"], supporting=f"장보기 {n}개 남음 · 할 일에 있음" if n else "장보기 다 봤어요",
                                   trailing=icon("chevron_right", size="m", color="text_faint"),
                                   action=navigate("cooking/recipe", id=r.id), key=f"w:{r.id}"))
    rows = [_working_row(r) for r in pending]
    for r in ready:
        d = r.data
        rows.append(list_item(d["name"], supporting=f"{cooking.fmt_qty(float(d.get('servings') or 2))}인분 · 재료 {len(d['ingredients'])}개 · {_source(d)}",
                              trailing=icon("chevron_right", size="m", color="text_faint"),
                              action=navigate("cooking/recipe", id=r.id), key=f"b:{r.id}"))
    alive = any(r.data.get("status") == "working" and cooking.running(f"r:{r.id}") for r in pending)
    return screen(
        "요리",
        week_rows and section("이번 주에 해 먹을 것"),
        week_rows and list_group(*week_rows),
        rows and section(f"레시피북 · {len(ready)}"),
        rows and list_group(*rows),
        not rows and empty_state("restaurant", "레시피 사진·유튜브 링크·글을 주면 AI가 정리해 드려요"),
        fab=button("넣기", _add_sheet(), icon="add"),
        actions=_nova_button(ctx, COOKING) or None,  # ⋮ 없는 화면이라 맨 오른쪽
        topics=[HOME, "checklist"],
        **({"refresh": 5} if alive else {}),
    )


@ui_action(HOME, "retry")
def retry(ctx: UiContext) -> None:
    r = store.get(ctx.session, COLLECTION, ctx.int_arg("id"))
    if r is None or r.data.get("status") not in ("working", "failed"):
        raise UiError("이미 정리됐거나 지운 줄이에요")
    store.update(ctx.session, r, status="working", error=None)
    _start_parse(ctx.app, r.id)
    ctx.invalidate(HOME)


@ui_action(HOME, "discard")
def discard(ctx: UiContext) -> list:
    r = store.get(ctx.session, COLLECTION, ctx.int_arg("id"))
    if r is not None and r.data.get("status") in ("working", "failed") and not cooking.running(f"r:{r.id}"):
        store.delete(ctx.session, r)
        cooking.forget(ctx.app.state.settings, f"jobs/r{r.id}")
    ctx.invalidate(HOME)
    return [toast("지웠어요")]


# ── 사진 맡기기(A3·A7 입력창 [+]) ────────────────────────────────────

PHOTOS = "photos"


def _picker() -> dict:
    return image_picker(PHOTOS, label="사진 붙이기", max=cooking.MAX_PHOTOS, upload="upload", chunk=CHUNK)


def _upload(ctx: UiContext) -> list:
    value = ctx.form.get(PHOTOS)
    if not isinstance(value, list) or len(value) != 1:
        raise UiError("사진을 읽지 못했어요")
    got = _run(cooking.stage, ctx.app.state.settings, value[0])
    return [{"type": "attached", "id": PHOTOS, "file_id": got["file_id"], "name": got["name"]}]


ui_action("cooking/add", "upload")(_upload)
ui_action("cooking/fridge/new", "upload")(_upload)


def _photo_ids(ctx: UiContext) -> list[str]:
    """입력창 첨부 → 맡긴 사진 id. 옛 앱(렌더러 11 이하)은 base64를 싣고 오니 여기서 맡긴다."""
    value = ctx.form.get(PHOTOS) or []
    if not isinstance(value, list) or len(value) > cooking.MAX_PHOTOS:
        raise UiError(f"사진은 {cooking.MAX_PHOTOS}장까지예요")
    ids = []
    for item in value:
        if isinstance(item, dict) and item.get("file_id"):
            ids.append(str(item["file_id"]))
        elif isinstance(item, dict) and item.get("data"):
            ids.append(_run(cooking.stage, ctx.app.state.settings, item)["file_id"])
        else:
            raise UiError("사진을 올리는 중이에요. 다 올라간 뒤 보내 주세요")
    return ids


def _input_composer(send_placeholder: str, autofocus: bool = True) -> dict:
    return composer("text", call("submit"), placeholder=send_placeholder, attach=_picker(), style="card", autofocus=autofocus)


# ── A3 레시피 넣기 ──────────────────────────────────────────────────

@ui_screen("cooking/add")
def add_screen(ctx: UiContext) -> dict:
    return screen(
        "레시피 넣기",
        text("사진(찍기·앨범), 유튜브 링크, 레시피 글 중 무엇이든 주세요. 여러 장도 돼요. AI가 재료·양·순서로 정리해 레시피북에 넣어요.",
             style="body_medium", color="text_muted"),
        composer=_input_composer("https://youtu.be/… 또는 레시피 글"),
        topics=["cooking/add"],
    )


@ui_action("cooking/add", "submit")
def add_submit(ctx: UiContext) -> list:
    body = ctx.text("text")[:20000]
    ids = _photo_ids(ctx)
    if not body and not ids:
        raise UiError("사진·유튜브 링크·글 중 하나를 주세요")
    url = cooking.YOUTUBE.search(body)
    source = "photo" if ids else "youtube" if url else "text"
    inp = {"text": body, **({"url": url.group(0)} if url else {})}
    rec = store.add(ctx.session, COLLECTION, {"status": "working", "source": source, "input": inp}, created_by_id=ctx.user.id)
    if ids:
        names = _run(cooking.keep, ctx.app.state.settings, ids, f"jobs/r{rec.id}")
        store.update(ctx.session, rec, input={**inp, "photos": names})
    _start_parse(ctx.app, rec.id)
    ctx.invalidate(HOME)
    return [back()]


def _start_parse(app, rid: int) -> None:
    settings = app.state.settings
    ai = _ai(app)

    def job():
        with app.state.db.open() as s:
            rec = store.get(s, COLLECTION, rid)
            inp = dict(rec.data.get("input") or {}) if rec else None
        if inp is None:
            return
        try:
            paths = cooking.photo_files(settings, f"jobs/r{rid}", inp.get("photos") or [])
            photos = [cooking.b64(cooking.photo_bytes(p.read_bytes())) for p in paths]
            transcript = cooking.youtube_text(inp["url"], settings.cooking_yt_script) if inp.get("url") else ""
            text_in = inp.get("text") or ""
            got = cooking.parse_recipe(ai, text_in, photos, transcript)
            done = {**got, "status": "ready", "error": None, "url": inp.get("url") or "", "input": {}}
        except CookError as e:
            done = {"status": "failed", "error": str(e)}
        except Exception:
            cooking.log.exception("cooking: 레시피 정리 실패 r%s", rid)
            done = {"status": "failed", "error": "정리하지 못했어요"}
        with app.state.db.open() as s:
            rec = store.get(s, COLLECTION, rid)
            if rec is not None:
                store.update(s, rec, **done)
        if done["status"] == "ready":
            cooking.forget(settings, f"jobs/r{rid}")

    cooking.start(f"r:{rid}", job)


# ── A4 레시피 ───────────────────────────────────────────────────────

def _have_sheet(key: str, d: dict, shown: list[dict], i: int) -> dict:
    """A5 — 재료 i의 가진 양. 다른 재료도 같은 시트에서(접힌 줄) 적을 수 있어 시트를 닫지 않고 둘 이상을 맞춘다(#401 소고기 1.3kg + 돼지고기 0.7kg).
    하나면 코드가 비례로, 둘 이상이면 AI가 한 번 맞춘다(UX-422 "AI와 코드")."""
    ing = d["ingredients"][i]
    unit = str(ing.get("unit") or "")
    others = [j for j, x in enumerate(d["ingredients"]) if j != i and x.get("qty") is not None]
    field = lambda j: text_field(f"have{i}:{j}", label=f"{d['ingredients'][j]['name']}" + (f" ({d['ingredients'][j].get('unit')})" if d['ingredients'][j].get('unit') else ""),
                                 placeholder=f"레시피는 {_amount(d['ingredients'][j])}", keyboard="number")
    return sheet(
        f"{ing['name']} — 가진 양",
        text(f"레시피는 {_amount(ing)}", style="body_medium", color="text_muted"),
        text_field(f"have{i}:{i}", label=unit or "양", placeholder=cooking.fmt_qty(float(ing["qty"])) if ing.get("qty") is not None else "",
                   keyboard="number", submit=call("fit", row=i)),
        others and disclosure("다른 재료도 가진 양 정하기", *[field(j) for j in others]),
        button("이 양에 맞추기", call("fit", row=i), width="fill"),
    )


def _buy_sheet(key: str, d: dict, shown: list[dict], checked: list[bool] | None = None, gen: int = 0) -> dict:
    """A6 — 할 일에 넣을 재료. 처음엔 모두 체크. 냉장고 사진으로 체크를 대신 뺄 수 있다(AI 한 번 — 결과는 다시 고칠 수 있다).
    체크 수에 따라 바뀌는 단추 글은 앱이 그 자리에서 셀 수 없어(SDUI 노드에 셈이 없다) 처음 수만 적는다 — 0개면 서버가 되묻는다."""
    checked = checked if checked is not None else [True] * len(shown)
    n = sum(checked)
    return sheet(
        "할 일에 넣을 재료",
        text("집에 있는 것은 체크를 빼세요", style="body_medium", color="text_muted"),
        card(*[row(checkbox(f"buy{gen}:{j}", checked[j], shape="circle"),
                   text(f"{x['name']} {_amount(x)}".strip(), style="body_large", weight=1), spacing="md", align="center")
               for j, x in enumerate(shown)]),
        image_picker(f"fridge{gen}", label="냉장고 사진 고르기", max=2),
        button("냉장고 사진으로 있는 것 빼기", call("uncheck", gen=gen), variant="text", icon="kitchen"),
        button(f"할 일에 {n}개 넣기" if gen else "체크한 재료를 할 일에 넣기", call("shop", gen=gen), width="fill", enabled=n > 0),
    )


def _menu_sheet(ctx: UiContext, d: dict, rec, changed: bool) -> dict:
    if rec is None:  # 냉장고 추천 새 메뉴 — 저장 전
        return sheet(d["name"], card(icon_item("레시피북에 넣기", "add", "이 메뉴를 레시피북에 저장해요", call("save_draft")), padding="none"))
    return sheet(d["name"], card(
        d.get("url") and icon_item("원본 열기", "open_in_new", None, open_url(d["url"])),
        icon_item("고치기", "edit", None, navigate("cooking/edit", id=rec.id), more=True),
        changed and icon_item("이 양으로 저장", "check", "지금 보이는 양을 레시피에 남겨요", call("save_amounts")),
        icon_item("지우기", "delete", None, call("delete", confirm="이 레시피를 지울까요?")),
        padding="none"))


def _band(d: dict, v: dict, shown: list[dict]) -> dict | None:
    """A4 3 — 바꾼 양 띠(재료 기준으로 바꿨을 때만, 인분 칩만이면 없음)."""
    pins = v.get("pins") or {}
    if not pins:
        return None
    pinned = " · ".join(f"{d['ingredients'][int(j)]['name']} {_amount(shown[int(j)])}" for j in pins)
    tail = "양념도 맞춰 바꿨어요 (AI)" if v.get("ai") else "다른 재료도 같은 비율로 바꿨어요"
    note = v.get("ai", {}).get("note") if v.get("ai") else None
    return card(
        row(column(text(f"바꾼 양: {pinned} → {tail}", style="body_medium", color="on_accent_soft"),
                   note and text(note, style="body_small", color="on_accent_soft"), spacing="xs", weight=1),
            button("되돌리기", call("reset"), variant="text"), spacing="sm", align="center"),
        variant="tinted", radius="lg", padding="md")


@ui_screen("cooking/recipe")
def recipe_screen(ctx: UiContext) -> dict:
    got = _recipe(ctx)
    if got is None:
        return screen("레시피", empty_state("restaurant", "지워졌거나 아직 정리 중인 레시피예요"), topics=[HOME])
    key, d, rec = got
    v = _view(ctx, key)
    shown, servings = _shown(d, v)
    base = float(d.get("servings") or 2)
    changed = any(_changed(a, b) for a, b in zip(d["ingredients"], shown))
    opts = sorted({float(s) for s in SERVING_CHIPS} | {base})
    value = next((cooking.fmt_qty(o) for o in opts if abs(o - servings) < 1e-6), "")
    meta = " · ".join(x for x in (_source(d), d.get("time") or "", f"레시피는 {cooking.fmt_qty(base)}인분 기준") if x)
    rows = []
    for i, (old, new) in enumerate(zip(d["ingredients"], shown)):
        diff = _changed(old, new)
        rows.append(list_item(new["name"], trailing=text(_amount(new), style="body_medium", color="accent" if diff else "text_muted",
                                                        font_weight="bold" if diff else None),
                              action=_have_sheet(key, d, shown, i) if old.get("qty") is not None else None, key=f"i:{i}"))
    head, rest = (rows, []) if len(rows) <= FOLD_AFTER + 1 else (rows[:FOLD_AFTER], rows[FOLD_AFTER:])
    fold_title = f"{', '.join(x['name'] for x in shown[FOLD_AFTER:FOLD_AFTER + 2])} 외 {len(rest)}" if rest else ""
    steps = [text(f"{i}. {s}", style="body_medium") for i, s in enumerate(d.get("steps") or [], 1)]
    notes = d.get("notes") or []
    return screen(
        d["name"],
        text(meta, style="body_medium", color="text_muted"),
        chips("servings", [(cooking.fmt_qty(o), f"{cooking.fmt_qty(o)}인분") for o in opts], value, action=call("serve"), style="scroll"),
        _band(d, v, shown),
        section("재료 · 줄을 누르면 가진 양에 맞춰요"),
        list_group(*head),
        rest and disclosure(fold_title, list_group(*rest)),  # list_group 안에 두면 좌우 여백 없이 화면 끝에 붙는다(a4 캡처)
        button("이번 주에 해 먹기", _buy_sheet(key, d, shown), variant="tonal", width="fill"),
        steps and section("만드는 법"),
        steps and column(*steps, spacing="sm"),
        notes and section("메모"),
        notes and column(*[text(f"· {n}", style="body_medium", color="text_muted") for n in notes], spacing="xs"),
        # [노바]는 ⋮ 바로 왼쪽(UX-432). 냉장고 추천 새 메뉴(저장 전, rec 없음)는 레시피 번호가 없어 노바 도구가 읽을 수 없으니 달지 않는다
        actions=[*(_nova_button(ctx, f"{COOKING}:{rec.id}") if rec is not None else []),
                 icon_button("more_vert", _menu_sheet(ctx, d, rec, changed), description="메뉴")],
        topics=[HOME, f"cooking:{key}"],
    )


def _need(ctx: UiContext) -> tuple[str, dict, object]:
    got = _recipe(ctx)
    if got is None:
        raise UiError("지워진 레시피예요")
    return got


@ui_action("cooking/recipe", "serve")
def serve(ctx: UiContext) -> None:
    key, d, _ = _need(ctx)
    try:
        s = float(ctx.text("servings"))
    except ValueError:
        return
    base = float(d.get("servings") or 2)
    if s <= 0:
        return
    if abs(s - base) < 1e-6:
        _VIEWS.pop((ctx.user.id, key), None)
    else:
        _VIEWS[(ctx.user.id, key)] = {"factor": s / base}


@ui_action("cooking/recipe", "fit")
def fit(ctx: UiContext) -> None:
    """A5 [이 양에 맞추기]: 적은 칸이 하나면 코드 비례, 둘 이상이면 AI 한 번."""
    key, d, _ = _need(ctx)
    i = ctx.int_arg("row")
    pins: dict[int, str] = {}
    for k, val in ctx.form.items():
        if not k.startswith(f"have{i}:") or not str(val or "").strip():
            continue
        j = int(k.split(":", 1)[1]) if k.split(":", 1)[1].isdigit() else -1
        if 0 <= j < len(d["ingredients"]):
            pins[j] = str(val).strip()
    if not pins:
        raise UiError("가진 양을 적어 주세요")
    if len(pins) == 1:
        [(j, have)] = pins.items()
        f = _run(cooking.factor_for, d["ingredients"][j], have)
        _VIEWS[(ctx.user.id, key)] = {"factor": f, "pins": {str(j): have}}
        return
    for j, have in pins.items():  # 단위·숫자가 맞는지 먼저(AI 부르기 전)
        _run(cooking.factor_for, d["ingredients"][j], have)
    got = _run(cooking.fit_amounts, _ai(ctx), d, d["ingredients"], pins)
    _VIEWS[(ctx.user.id, key)] = {"ai": got, "pins": {str(j): v for j, v in pins.items()}}


@ui_action("cooking/recipe", "reset")
def reset(ctx: UiContext) -> None:
    key, _, _ = _need(ctx)
    _VIEWS.pop((ctx.user.id, key), None)


@ui_action("cooking/recipe", "save_amounts")
def save_amounts(ctx: UiContext) -> list:
    key, d, rec = _need(ctx)
    if rec is None:
        raise UiError("먼저 레시피북에 넣어 주세요")
    shown, servings = _shown(d, _view(ctx, key))
    store.update(ctx.session, rec, ingredients=shown, servings=round(servings, 2))
    _VIEWS.pop((ctx.user.id, key), None)
    ctx.invalidate(HOME)
    return [toast("이 양으로 저장했어요"), reload()]


@ui_action("cooking/recipe", "delete")
def delete(ctx: UiContext) -> list:
    key, _, rec = _need(ctx)
    if rec is not None:
        store.delete(ctx.session, rec)
    _VIEWS.pop((ctx.user.id, key), None)
    ctx.invalidate(HOME)
    return [toast("지웠어요"), back()]


def _save_draft(ctx: UiContext, d: dict):
    rec = store.add(ctx.session, COLLECTION, {**d, "source": d.get("source") or "", "status": "ready", "url": ""}, created_by_id=ctx.user.id)
    ctx.invalidate(HOME)
    return rec


@ui_action("cooking/recipe", "save_draft")
def save_draft(ctx: UiContext) -> list:
    key, d, rec = _need(ctx)
    if rec is not None:
        return [toast("이미 레시피북에 있어요")]
    rec = _save_draft(ctx, d)
    return [toast("레시피북에 넣었어요"), back(), navigate("cooking/recipe", id=rec.id)]


def _checks(ctx: UiContext, gen: int, n: int) -> list[bool]:
    return [bool(ctx.form.get(f"buy{gen}:{j}", True)) for j in range(n)]


@ui_action("cooking/recipe", "uncheck")
def uncheck(ctx: UiContext) -> list:
    """A6 '냉장고 사진으로 있는 것 빼기' — 사진에 보인 재료의 체크를 뺀 시트를 다시 연다(AI 한 번, 체크 반영은 코드)."""
    key, d, _ = _need(ctx)
    shown, _ = _shown(d, _view(ctx, key))
    gen = int(ctx.arg("gen") or 0)
    checked = _checks(ctx, gen, len(shown))
    pics = [x for x in ctx.form.get(f"fridge{gen}") or [] if isinstance(x, dict) and x.get("data")]
    if not pics:
        return [toast("먼저 냉장고 사진을 골라 주세요"), _buy_sheet(key, d, shown, checked, gen + 1)]
    import base64
    import binascii

    try:
        photos = [cooking.b64(cooking.photo_bytes(base64.b64decode(str(p["data"]), validate=True))) for p in pics[:2]]
    except (binascii.Error, ValueError):
        raise UiError("사진을 읽지 못했어요") from None
    except CookError as e:
        raise UiError(str(e)) from None
    have = _run(cooking.find_have, _ai(ctx), [x["name"] for x in shown], photos)
    hit = [j for j in have if checked[j]]
    for j in hit:
        checked[j] = False
    said = f"사진에서 {len(hit)}개를 찾아 체크를 뺐어요" if hit else "사진에서 장볼 재료를 찾지 못했어요"
    return [toast(said), _buy_sheet(key, d, shown, checked, gen + 1)]


@ui_action("cooking/recipe", "shop")
def shop(ctx: UiContext) -> list:
    """A6 [할 일에 n개 넣기] — 체크한 재료마다 '할 일' 줄 하나(text "<재료> <양>", memo "장보기 · <레시피>"). 알림은 보내지 않는다(UP-395 3)."""
    key, d, rec = _need(ctx)
    shown, _ = _shown(d, _view(ctx, key))
    gen = int(ctx.arg("gen") or 0)
    checked = _checks(ctx, gen, len(shown))
    picked = [x for x, c in zip(shown, checked) if c]
    if not picked:
        return [toast("체크한 재료가 없어요"), _buy_sheet(key, d, shown, checked, gen + 1)]
    if rec is None:  # 냉장고 추천 새 메뉴는 레시피북에 먼저 넣는다('이번 주에 해 먹을 것'이 레시피를 가리킨다)
        rec = _save_draft(ctx, d)
    ids = cooking.put_shopping(ctx.session, rec, picked, ctx.user.id)  # 노바 add_shopping과 같은 길(LEADER-1358)
    ctx.invalidate(HOME, "checklist")
    return [toast(f"할 일에 {len(ids)}개 넣었어요"), *([back(), navigate("cooking/recipe", id=rec.id)] if ctx.params.get("j") else [reload()])]


# ── 고치기 ──────────────────────────────────────────────────────────

def _line(x: dict) -> str:
    amt = "" if x.get("qty") is None else f"{cooking.fmt_small(float(x['qty']))}{x.get('unit') or ''}"
    note = x.get("text") or ""
    return " ".join(p for p in (x["name"], amt) if p) + (f" · {note}" if note else "")


def _unline(line: str) -> dict | None:
    line, _, note = line.partition(" · ")
    words = line.split()
    if not words:
        return None
    q, unit = cooking.parse_amount(words[-1]) if len(words) > 1 else (None, "")
    if q is None:
        return {"name": " ".join(words), "qty": None, "unit": "", "text": note.strip()}
    return {"name": " ".join(words[:-1]), "qty": q, "unit": unit, "text": note.strip()}


@ui_screen("cooking/edit")
def edit_screen(ctx: UiContext) -> dict:
    got = _recipe(ctx)
    if got is None or got[2] is None:
        return screen("고치기", empty_state("restaurant", "지워진 레시피예요"), topics=[HOME])
    d = got[1]
    return screen(
        "고치기",
        text_field("name", label="이름", value=d["name"]),
        row(text_field("servings", label="인분", value=cooking.fmt_small(float(d.get("servings") or 2)), keyboard="number", weight=1),
            text_field("time", label="시간", value=d.get("time") or "", weight=1), spacing="sm"),
        text_field("ingredients", label="재료 — 한 줄에 하나(이름 양 · 덧말)", value="\n".join(_line(x) for x in d["ingredients"]), multiline=True),
        text_field("steps", label="만드는 법 — 한 줄에 한 단계", value="\n".join(d.get("steps") or []), multiline=True),
        text_field("notes", label="메모 — 한 줄에 하나", value="\n".join(d.get("notes") or []), multiline=True),
        button("저장", call("save"), icon="check", width="fill"),
        max_width=FORM_WIDTH,
        topics=[HOME],
    )


@ui_action("cooking/edit", "save")
def edit_save(ctx: UiContext) -> list:
    got = _recipe(ctx)
    if got is None or got[2] is None:
        raise UiError("지워진 레시피예요")
    key, d, rec = got
    lines = lambda k: [ln.strip() for ln in ctx.text(k).splitlines() if ln.strip()]
    clean = _run(cooking.clean_recipe, {"name": ctx.text("name"), "servings": ctx.text("servings"), "time": ctx.text("time"),
                                        "ingredients": [x for x in map(_unline, lines("ingredients")) if x],
                                        "steps": lines("steps"), "notes": lines("notes")})
    store.update(ctx.session, rec, **clean)
    _VIEWS.pop((ctx.user.id, key), None)
    ctx.invalidate(HOME)
    return [toast("저장했어요"), back()]


# ── A7 냉장고로 메뉴 찾기 ───────────────────────────────────────────

@ui_screen("cooking/fridge/new")
def fridge_new(ctx: UiContext) -> dict:
    return screen(
        "냉장고로 메뉴 찾기",
        text("냉장고 사진을 주세요(여러 장도 돼요). 레시피북에서 바로 되는 것과 조금만 사면 되는 것, 새 메뉴를 골라 드려요.",
             style="body_medium", color="text_muted"),
        composer=_input_composer("점심용 같은 말(선택)"),
        topics=["cooking/fridge/new"],
    )


def _sign(secret: str, user_id: int, job: str, exp: int) -> str:
    return hmac.new(secret.encode(), f"cooking-photo\n{user_id}\n{job}\n{exp}".encode(), hashlib.sha256).hexdigest()


def photo_link(secret: str, user_id: int, job: str, now: float | None = None) -> str:
    """A7 썸네일 — 이미지 노드는 로그인 머리를 못 실어 그 사람 앞으로 서명한 짧은 링크(routers/cooking.py가 받는다)."""
    exp = (int(now or time.time()) // 3600 + 2) * 3600
    return "/api/cooking/photo?" + urlencode({"u": user_id, "j": job, "exp": exp, "sig": _sign(secret, user_id, job, exp)})


def check_link(secret: str, user_id: int, job: str, exp: int, sig: str, now: float | None = None) -> bool:
    now = now or time.time()
    return now < exp <= now + 3 * 3600 and hmac.compare_digest(sig, _sign(secret, user_id, job, exp))


@ui_action("cooking/fridge/new", "submit")
def fridge_submit(ctx: UiContext) -> list:
    ids = _photo_ids(ctx)
    if not ids:
        raise UiError("냉장고 사진을 붙여 주세요")
    settings, app = ctx.app.state.settings, ctx.app
    for old, job in list(_FRIDGE.items()):  # 하루 지난 찾기는 치운다
        if time.time() - job["at"] > 86400:
            _FRIDGE.pop(old, None)
            cooking.forget(settings, f"fridge/{old}")
    jid = os.urandom(8).hex()
    names = _run(cooking.keep, settings, ids, f"fridge/{jid}")
    _FRIDGE[jid] = {"user": ctx.user.id, "state": "working", "text": ctx.text("text")[:500], "at": time.time()}
    ai = _ai(ctx)

    def job():
        j = _FRIDGE[jid]
        try:
            parts = [cooking.photo_bytes(p.read_bytes()) for p in cooking.photo_files(settings, f"fridge/{jid}", names)]
            (cooking.root(settings) / "fridge" / jid / "thumb").write_bytes(parts[0][1])
            with app.state.db.open() as s:
                book = [{"id": r.id, "name": r.data["name"], "ingredients": r.data["ingredients"]}
                        for r in store.records(s, COLLECTION) if r.data.get("status", "ready") == "ready"]
            j["result"] = cooking.fridge(ai, book, j["text"], [cooking.b64(p) for p in parts])
            j["state"] = "done"
        except CookError as e:
            j.update(state="failed", error=str(e))
        except Exception:
            cooking.log.exception("cooking: 냉장고 찾기 실패")
            j.update(state="failed", error="찾지 못했어요")

    cooking.start(f"f:{jid}", job)
    return [back(), navigate("cooking/fridge", j=jid)]


@ui_screen("cooking/fridge")
def fridge_screen(ctx: UiContext) -> dict:
    jid = ctx.params.get("j", "")
    job = _FRIDGE.get(jid)
    title = "냉장고로 메뉴 찾기"
    if not job or job["user"] != ctx.user.id:
        return screen(title, empty_state("kitchen", "찾은 결과가 없어요 — 다시 찍어 주세요",
                                         button=button("다시 찾기", navigate("cooking/fridge/new"))), topics=[HOME])
    if job["state"] == "working":
        return screen(title, row(progress(variant="circular", size="m"), text("사진에서 재료를 찾는 중… 1분쯤 걸려요", style="body_medium"),
                                 spacing="md", align="center"), topics=[HOME], refresh=3)
    if job["state"] == "failed":
        return screen(title, empty_state("kitchen", f"찾지 못했어요 — {job.get('error') or ''}".rstrip(" —"), variant="error",
                                         button=button("다시 찾기", navigate("cooking/fridge/new"))), topics=[HOME])
    res = job["result"]
    found = res["found"]
    book = {r.id: r.data for r in store.records(ctx.session, COLLECTION) if r.data.get("status", "ready") == "ready"}
    head = row(image(photo_link(ctx.app.state.settings.jwt_secret, ctx.user.id, jid), shape="rounded", scale="crop", width=56, height=56,
                     description="찍은 사진"),
               text(f"찍은 사진에서 찾은 재료 {len(found)}개 · {', '.join(found[:5])}{' …' if len(found) > 5 else ''}",
                    style="body_medium", weight=1), spacing="md", align="center")

    def book_row(x, sub):
        d = book.get(x["id"])
        return d and list_item(d["name"], supporting=sub, trailing=icon("chevron_right", size="m", color="text_faint"),
                               action=navigate("cooking/recipe", id=x["id"]), key=f"b:{x['id']}")

    ready = [r for r in (book_row(x, f"재료 {x['total']}/{x['total']} 있음") for x in res["ready"]) if r]
    almost = [r for r in (book_row(x, "모자람: " + ", ".join(x["missing"])) for x in res["almost"]) if r]
    new = [list_item(d["name"], supporting="있는 재료만으로" + (f" · {d['time']}" if d.get("time") else ""),
                     trailing=icon("chevron_right", size="m", color="text_faint"), action=navigate("cooking/recipe", j=jid, n=i), key=f"n:{i}")
           for i, d in enumerate(res["new"])]
    return screen(
        title, head,
        ready and section("레시피북에서 — 지금 바로 되는 것"), ready and list_group(*ready),
        almost and section("레시피북에서 — 조금만 사면 되는 것"), almost and list_group(*almost),
        new and section("새 메뉴 추천(AI)"), new and list_group(*new),
        not (ready or almost or new) and empty_state("kitchen", "맞는 메뉴를 찾지 못했어요"),
        topics=[HOME],
    )
