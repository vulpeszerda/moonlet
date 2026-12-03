"""미디어 스튜디오 3단계 — 캐릭터(설계 AR-23 2.2, 계약 docs/media-tool-contract.md 5.3). **비공개 메뉴에만 등록한다.**

캐릭터는 같은 얼굴을 여러 장면에 쓰려고 모아 둔 참고 이미지 묶음이다(LoRA를 학습하면 더 잘 고정된다).
  홈 "캐릭터" → 목록(characters) → [새 캐릭터](character/new) · 캐릭터 하나(character)
  장 상세(item) [캐릭터 재료에 담기] → 바구니(입력 임시 저장 kind character) → 새 캐릭터
재료는 스튜디오에서 만든 이미지만 쓴다(휴대폰 사진 올리기 없음 — 실제 사람 얼굴을 비공개 생성에 고정하는 길을 만들지 않는다).
바구니에는 세트 번호·장 id만 담고, 만들 때 서버가 원본 도구 `file`로 data_roots 안 경로를 받아 넘긴다(앱이 보낸 경로는 받지 않는다).
가족 메뉴(`studio`)에는 route 자체가 없다 — 캐릭터 세트는 늘 집주인·nsfw로 들인다(tools.adopt).
"""

import re

from ... import tools
from ...models import StudioSet
from ..nodes import (
    FORM_WIDTH, box, button, call, card, column, empty_state, icon, image, list_group, list_item, navigate, row, screen, section, status,
    text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .studio import (
    TILE, _character_tools, _cli, _clear_draft, _day, _detail, _draft, _image_of, _job_card, _key, _link, _models,
    _not_ready, _row, _run, _safe_int, _save_draft, _submit, _thumb, _tool_of, _track, _visible, set_cancel, set_delete,
)
from .studio_shorts import _active_job, _pod_note

MENU = "studio.private"
KIND = ("character",)
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")  # LoRA 파일 이름 char_<name>에 쓰인다(계약 5.3.1)
LORA = {"ready": ("LoRA 있음", "done"), "training": ("LoRA 학습 중", "live"), "failed": ("LoRA 학습 실패", "blocked"),
        "none": ("참고 이미지만", "idle")}
FORM_KEYS = ("name", "title", "description")
CHEVRON = icon("chevron_right", size="m", color="text_faint")


def _limits(tool: tools.Tool) -> dict:
    return {"refs_min": 1, "refs_max": 20, "train_refs_min": 8, **(tool.caps.get("character_limits") or {})}


def _tool(ctx: UiContext, found: StudioSet | None = None) -> tools.Tool:
    tool = next((t for t in _character_tools(ctx) if found is None or t.name == found.tool), None)
    if tool is None:
        raise UiError("캐릭터 도구 준비 중이에요")
    return tool


def _lora_state(tool: tools.Tool | None, row_: StudioSet, detail: dict | None = None) -> str:
    """세트 상세가 있으면 그 값, 없으면(목록) capabilities의 characters[]에서 이름으로."""
    if detail is not None:
        return str((detail.get("character") or {}).get("lora_state") or "none")
    name = row_.set_key.removeprefix("char.")
    found = next((c for c in (tool.caps.get("characters") or []) if c.get("name") == name), {}) if tool else {}
    return str(found.get("lora_state") or ("ready" if found.get("lora") else "none"))


# ---- 목록 ----


def characters_list(ctx: UiContext) -> dict:
    tools_ = _character_tools(ctx)
    if not tools_:
        return _not_ready(ctx)
    by_name = {t.name: t for t in tools_}
    found = list(ctx.session.scalars(_visible(ctx, KIND).order_by(StudioSet.created_at.desc(), StudioSet.id.desc())))
    items = []
    for r in found:
        label, _ = LORA.get(_lora_state(by_name.get(r.tool), r), LORA["none"])
        items.append(list_item(r.title, supporting=f"{label} · 참고 이미지 {r.count}장 · {_day(r.created_at)}",
                               leading=_thumb(ctx, r, 56), trailing=CHEVRON, action=navigate(f"{MENU}/character", s=r.id), key=f"c:{r.id}"))
    return screen(
        "캐릭터",
        button("새 캐릭터", navigate(f"{MENU}/character/new"), icon="add", width="fill"),
        items and list_group(*items),
        not items and empty_state("person", "아직 캐릭터가 없어요"),
        topics=[MENU],
    )


# ---- 바구니 · 새 캐릭터 ----


def _basket(ctx: UiContext) -> dict:
    return _draft(ctx, "character")


def _basket_rows(ctx: UiContext, items: list[dict]) -> list[tuple[StudioSet, str]]:
    """담은 장 중 지금도 쓸 수 있는 것: 이 메뉴(nsfw)의 이미지 세트이고 지우지 않았다. 장의 상태는 만들 때 다시 본다."""
    out = []
    for it in items:
        found = ctx.session.get(StudioSet, _safe_int(it.get("s"), 0))
        if (found is not None and found.track == _track(ctx) and found.kind == "image" and found.status != "deleted"
                and tools.can_view_set(ctx.user, found) and tools.IMAGE_ID.match(str(it.get("i") or ""))):
            out.append((found, str(it["i"])))
    return out


def new_screen(ctx: UiContext) -> dict:
    tools_ = _character_tools(ctx)
    if not tools_:
        return _not_ready(ctx)
    basket = _basket(ctx)
    picked = _basket_rows(ctx, basket.get("items") or [])
    if not picked:
        return screen("새 캐릭터", empty_state("person", "기록에서 장을 열고 [캐릭터 재료에 담기]를 눌러 주세요",
                                                button=button("기록 열기", navigate(f"{MENU}/history"))))
    limits = _limits(tools_[0])
    tiles = [column(image(_link(ctx, found, i, "thumb"), width=TILE, height=TILE, scale="crop", radius="sm"),
                    button("빼기", call("drop", s=found.id, i=i), variant="text"), spacing="xs") for found, i in picked]
    return screen(
        "새 캐릭터",
        section(f"담은 이미지 {len(picked)}장"),
        row(*tiles, spacing="sm", wrap=True),
        text(f"같은 사람이 나온 장을 {limits['refs_min']}~{limits['refs_max']}장 담아 주세요. "
             f"LoRA 학습은 {limits['train_refs_min']}장 이상일 때 할 수 있어요", style="body_small", color="text_muted"),
        text_field("name", label="영문 이름(LoRA 파일 이름)", value=str(basket.get("name") or ""), placeholder="예: mina"),
        text_field("title", label="표시 이름", value=str(basket.get("title") or ""), placeholder="예: 미나"),
        text_field("description", label="생김새 설명", value=str(basket.get("description") or ""), multiline=True,
                   placeholder="예: 20대 후반, 긴 생머리 검은 머리, 갈색 눈. 한국어로 적어도 돼요"),
        button("만들기", call("submit"), icon="check", width="fill"),
        button("기록에서 더 담기", navigate(f"{MENU}/history"), variant="outlined", width="fill"),
        max_width=FORM_WIDTH,
    )


def new_drop(ctx: UiContext) -> None:
    basket = _basket(ctx)
    for k in FORM_KEYS:  # 쓰던 이름·설명은 남긴다
        if k in ctx.form:
            basket[k] = ctx.text(k)
    s, i = _safe_int(ctx.arg("s"), 0), str(ctx.arg("i") or "")
    basket["items"] = [it for it in basket.get("items") or [] if not (_safe_int(it.get("s"), 0) == s and it.get("i") == i)]
    _save_draft(ctx, basket, "character")


def new_submit(ctx: UiContext) -> list:
    """바구니의 장마다 원본 도구 `file --variant=original`로 경로를 받아(data_roots 안인지 확인) refs로 넘긴다."""
    basket = _basket(ctx)
    for k in FORM_KEYS:
        if k in ctx.form:
            basket[k] = ctx.text(k)
    _save_draft(ctx, basket, "character")  # 거절돼도 쓰던 이름·설명이 남게
    tool = _tool(ctx)
    limits = _limits(tool)
    name = str(basket.get("name") or "").strip()
    if not NAME.match(name):
        raise UiError("영문 이름은 소문자·숫자·-·_로 2~32자로 적어 주세요")
    picked = _basket_rows(ctx, basket.get("items") or [])
    if not limits["refs_min"] <= len(picked) <= limits["refs_max"]:
        raise UiError(f"이미지를 {limits['refs_min']}~{limits['refs_max']}장 담아 주세요")
    refs = []
    for found, i in picked:
        src = _tool_of(ctx, found)
        _, im = _image_of_key(ctx, found, src, i)
        path = _run(_cli(ctx).file, src, found.set_key, im["image"], "original")
        refs.append({"tool": src.name, "set": found.set_key, "image": im["image"], "path": str(path)})
    made = _submit(ctx, tool, {
        "track": "nsfw", "kind": "character", "requested_by": f"moonlet:{ctx.user.id}", "mode": "new", "name": name,
        "title": str(basket.get("title") or "").strip() or name, "description": str(basket.get("description") or "").strip(),
        "refs": refs,
    })
    made.status = "ready"  # new는 대기열을 거치지 않고 바로 끝난다(계약 5.3.1)
    ctx.session.commit()
    _clear_draft(ctx, "character")
    return [toast("캐릭터를 만들었어요"), navigate(f"{MENU}/character", s=made.id)]


def _image_of_key(ctx: UiContext, found: StudioSet, tool: tools.Tool, i: str) -> tuple[int, dict]:
    images = _detail(ctx, found, tool).get("images") or []
    index = next((n for n, im in enumerate(images) if im.get("image") == i and im.get("state") == "ok"), None)
    if index is None:
        raise UiError("담은 장 중 지워진 것이 있어요. 빼고 다시 만들어 주세요")
    return index, images[index]


def item_basket(ctx: UiContext) -> list:
    """장 상세의 [캐릭터 재료에 담기]. 숨긴 장도 담는다(비공개 메뉴라 집주인만 쓴다)."""
    found = _row(ctx)
    if found.kind != "image":
        raise UiError("이미지만 담을 수 있어요")
    tool = _tool(ctx)
    _, im = _image_of(ctx, _detail(ctx, found, _tool_of(ctx, found)))
    if im.get("state") != "ok":
        raise UiError("지워진 장이에요")
    basket = _basket(ctx)
    items = list(basket.get("items") or [])
    if any(_safe_int(it.get("s"), 0) == found.id and it.get("i") == im["image"] for it in items):
        return [toast(f"이미 담았어요 ({len(items)}장)")]
    limit = int(_limits(tool)["refs_max"])
    if len(items) >= limit:
        raise UiError(f"캐릭터 재료는 {limit}장까지 담을 수 있어요")
    basket["items"] = items + [{"s": found.id, "i": im["image"]}]
    _save_draft(ctx, basket, "character")
    return [toast(f"캐릭터 재료에 담았어요 ({len(basket['items'])}장)")]


# ---- 캐릭터 하나 ----


def character_screen(ctx: UiContext) -> dict:
    found = _row(ctx, KIND)
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    job = _active_job(ctx, tool, found)
    info = detail.get("character") or {}
    refs = [im for im in detail.get("images") or [] if im.get("state") == "ok"]
    limits = _limits(tool)
    state = _lora_state(tool, found, detail)
    label, tone = LORA.get(state, LORA["none"])
    enough = len(refs) >= int(limits["train_refs_min"])
    can_train = enough and job is None and state != "training" and "character" in tool.caps.get("kinds", [])
    return screen(
        found.title,
        _job_card(ctx, job, True),
        row(status(label, tone), text(f"참고 이미지 {len(refs)}장 · {_day(found.created_at)}"
                                      + (" · 앱 밖에서 만듦" if found.source == "outside" else ""),
                                      style="body_small", color="text_muted"), spacing="sm", align="center"),
        info.get("description") and text(str(info["description"]), style="body_small"),
        info.get("trigger") and text(f"트리거: {info['trigger']}", style="body_small", color="text_muted"),
        # 주 버튼은 참고 이미지 격자 위 — 장 수와 상관없이 첫 화면 안(moonlet #973)
        button("이 캐릭터로 이미지 만들기", call("use"), icon="image", width="fill"),
        row(*(image(_link(ctx, found, im["image"], "thumb"), width=TILE, height=TILE, scale="crop", radius="sm")
              for im in refs), spacing="sm", wrap=True),
        not refs and box(icon("person", color="text_faint"), align="center", width=TILE, height=TILE, bg="track", radius="sm"),
        section("LoRA"),
        text("LoRA를 학습하면 얼굴이 더 잘 고정돼요. Pod에서 10~20분쯤 걸려요", style="body_small", color="text_muted"),
        not enough and text(f"참고 이미지가 {limits['train_refs_min']}장 이상일 때 학습할 수 있어요", style="body_small",
                            color="danger"),
        button("LoRA 다시 학습" if state == "ready" else "LoRA 학습",
               call("train", confirm=f"LoRA 학습 · 약 15분{_pod_note(ctx, tool)}. 시작할까요?"), variant="tonal",
               enabled=can_train),
        button("캐릭터 지우기", call("delete", confirm="이 캐릭터를 지울까요? 30일 안에는 되살릴 수 있어요"), variant="danger",
               icon="delete"),
        topics=[MENU, f"studio:set:{found.id}"],
    )


def character_train(ctx: UiContext) -> list:
    found = _row(ctx, KIND)
    tool = _tool(ctx, found)
    detail = _detail(ctx, found, tool)
    refs = [im for im in detail.get("images") or [] if im.get("state") == "ok"]
    need = int(_limits(tool)["train_refs_min"])
    if len(refs) < need:
        raise UiError(f"참고 이미지가 {need}장 이상일 때 학습할 수 있어요")
    _submit(ctx, tool, {"track": "nsfw", "kind": "character", "requested_by": f"moonlet:{ctx.user.id}", "mode": "train",
                        "set": found.set_key})
    return [toast("LoRA 학습을 시작했어요"), {"type": "reload"}]


def character_use(ctx: UiContext) -> list:
    """이미지 생성 폼을 이 캐릭터로 채운다. 캐릭터를 낸 도구의 첫 이미지 모델을 고른다(그래야 캐릭터 칩이 뜬다)."""
    found = _row(ctx, KIND)
    tool = _tool(ctx, found)
    models = _models(ctx, [tool])
    draft = _draft(ctx)
    draft["character"] = found.set_key.removeprefix("char.")
    if models:
        draft["model"] = _key(models[0][0], models[0][1]["name"])
        draft["recipe"] = ""
    _save_draft(ctx, draft)
    return [navigate(f"{MENU}/image")]


# ---- 등록: 비공개 메뉴에만(가족 메뉴에는 route가 없다) ----

ui_screen(f"{MENU}/characters")(characters_list)
ui_screen(f"{MENU}/character/new")(new_screen)
ui_action(f"{MENU}/character/new", "drop")(new_drop)
ui_action(f"{MENU}/character/new", "submit")(new_submit)
ui_screen(f"{MENU}/character")(character_screen)
ui_action(f"{MENU}/character", "train")(character_train)
ui_action(f"{MENU}/character", "use")(character_use)
ui_action(f"{MENU}/character", "cancel")(lambda ctx: set_cancel(ctx, KIND))
ui_action(f"{MENU}/character", "delete")(lambda ctx: set_delete(ctx, KIND))
ui_action(f"{MENU}/item", "basket")(item_basket)
