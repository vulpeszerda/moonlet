"""미디어 스튜디오 3단계 — 쇼츠 제작(설계 AR-23 2.1, 계약 docs/media-tool-contract.md 5.2).

두 메뉴(`studio` 가족 sfw · `studio.private` 집주인 nsfw)에 같은 화면을 등록한다. 트랙은 메뉴로만 정한다(tools.track_of).
  홈 "쇼츠 제작" → 목록(shorts) → [새 쇼츠] 대본(shorts/script) → 프로젝트(shorts/project) → 씬(shorts/scene)
쇼츠 프로젝트는 도구의 세트 하나(kind shorts)다. 단계(씬 나누기·내레이션·키프레임·클립·완성)마다 작업 하나를 넣고,
사람은 단계 사이에 씬을 고친다(`shorts-update`). 진행은 도구 watch 사건으로 다시 그린다(tools.StudioWatcher).
누가 보고 고치나는 1단계 규칙 그대로다(_row·_can_edit). 가족 메뉴에는 캐릭터(cast)가 없다 — 서버도 넣지 않는다.
"""

from ... import tools
from ...models import StudioSet
from ..nodes import (
    back, box, button, call, card, chips, column, empty_state, icon, image, list_item, navigate, row, screen, section, status,
    switch, text, text_field, toast, video,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .studio import (
    MENUS, SHORTS_STEPS, _aspect, _can_edit, _clear_draft, _cli, _day, _detail, _draft, _job_card, _link, _not_ready,
    _row, _run, _safe_int, _save_draft, _shorts_tools, _submit, _thumb, _tool_of, _track, _visible, set_cancel,
    set_delete, set_share,
)

KIND = ("shorts",)
STEP_ORDER = ("scenes", "narration", "keyframes", "clips", "edit")  # 계약 5.2.3 steps
STEP_TITLE = {"scenes": "씬", "narration": "내레이션", "keyframes": "키프레임", "clips": "클립", "edit": "완성"}
STATE = {"done": ("완료", "done"), "running": ("진행 중", "live"), "stale": ("다시 필요", "human"),
         "todo": ("대기", "idle"), "blocked": ("막힘", "blocked")}
STALE = {"narration": "내레이션", "keyframe": "키프레임", "keyframes": "키프레임", "clip": "클립", "clips": "클립",
         "draft": "초안 영상", "final": "완성 영상"}
SCENE_FIELDS = (("narration", "내레이션"), ("caption", "자막"), ("picture", "그림 설명"), ("motion", "움직임 설명"))
SCRIPT_KEYS = ("title", "script", "seconds", "style")
CHEVRON = icon("chevron_right", size="m", color="text_faint")


def _spec(tool: tools.Tool) -> dict:
    return tool.caps.get("shorts") or {}


def _styles(ctx: UiContext, tool: tools.Tool) -> list[dict]:
    """이 트랙에서 그릴 수 있는 화풍. 가족 메뉴는 audience=family만(없으면 owner로 본다 — 레시피와 같은 규칙)."""
    track = _track(ctx)
    return [s for s in _spec(tool).get("styles") or [] if s.get("name") and track in s.get("tracks", [])
            and (track != "sfw" or s.get("audience", "owner") == "family")]


def _cast_options(ctx: UiContext, tool: tools.Tool) -> list[tuple[str, str]]:
    """출연 캐릭터: 비공개 메뉴에서만, nsfw를 쓸 수 있는 캐릭터만(tracks가 없으면 nsfw, 계약 5.1)."""
    if _track(ctx) != "nsfw":
        return []
    return [(c["name"], c.get("title") or c["name"]) for c in tool.caps.get("characters") or []
            if c.get("name") and "nsfw" in (c.get("tracks") or ["nsfw"])]


def _ready_tool(ctx: UiContext, found: StudioSet | None = None) -> tools.Tool:
    """쇼츠를 받는 도구. 프로젝트가 있으면 그 도구가 지금도 쇼츠를 받아야 한다."""
    ready = _shorts_tools(ctx)
    tool = next((t for t in ready if found is None or t.name == found.tool), None)
    if tool is None:
        raise UiError("쇼츠 도구 준비 중이에요")
    return tool


def _editable(ctx: UiContext) -> tuple[StudioSet, tools.Tool, dict]:
    """고치는 동작의 공통 검사: 만든 사람·집주인만, 앱 밖(legacy) 프로젝트는 보기만."""
    found = _row(ctx, KIND)
    if not _can_edit(ctx, found):
        raise UiError("만든 사람만 고칠 수 있어요")
    tool = _ready_tool(ctx, found)
    detail = _detail(ctx, found, tool)
    if detail.get("legacy"):
        raise UiError("앱 밖에서 만든 쇼츠는 고칠 수 없어요")
    return found, tool, detail


def _ok_images(detail: dict) -> dict[str, dict]:
    return {im["image"]: im for im in detail.get("images") or [] if im.get("state") == "ok" and im.get("image")}


def _seen(ctx: UiContext, im: dict | None) -> bool:
    """숨긴 칸(노출 판별)은 집주인에게만 보인다."""
    return bool(im) and (not im.get("hidden") or ctx.user.is_owner)


def _active_job(ctx: UiContext, tool: tools.Tool, found: StudioSet) -> dict | None:
    return next((j for j in _run(_cli(ctx).active_jobs, tool) if j.get("set") == found.set_key), None)


def _pod_note(ctx: UiContext, tool: tools.Tool) -> str:
    """Pod이 꺼져 있으면 켜는 시간을 덧붙인다(확인창용 — submit --dry-run을 화면마다 부르지 않는다)."""
    try:
        pod = _cli(ctx).pod(tool, "status")
    except tools.ToolError:
        return ""
    if pod.get("state") == "ready":
        return ""
    boot = int(pod.get("boot_seconds") or 0)
    return f" + GPU 켜기 약 {max(1, round(boot / 60))}분" if boot else " + GPU 켜기"


def _estimate(ctx: UiContext, tool: tools.Tool, step: str, n: int) -> str:
    per = int(_spec(tool).get("seconds_per_keyframe" if step == "keyframes" else "seconds_per_clip") or
              (10 if step == "keyframes" else 70))
    unit = "장" if step == "keyframes" else "개"
    return f"{STEP_TITLE[step]} {n}{unit} · 약 {max(1, round(per * n / 60))}분{_pod_note(ctx, tool)}"


def _request(ctx: UiContext, found: StudioSet, step: str, only: list[int] | None = None, **extra) -> dict:
    return {"track": _track(ctx), "kind": "shorts", "requested_by": f"moonlet:{ctx.user.id}", "mode": step,
            "set": found.set_key, "only": only, **extra}


def _update(ctx: UiContext, found: StudioSet, tool: tools.Tool, scenes: list[dict], scene_index=None) -> dict:
    """씬 고치기(shorts-update). guard에 걸리면(종료 코드 3) 아무것도 저장되지 않는다 — 그 씬을 함께 알린다."""
    request = {"track": _track(ctx), "set": found.set_key, "requested_by": f"moonlet:{ctx.user.id}", "scenes": scenes}
    try:
        out = _cli(ctx).shorts_update(tool, request)
    except tools.ToolError as e:
        if e.exit_code == 3 and scene_index is not None:
            raise UiError(f"{e.message} (씬 {scene_index})") from None
        raise UiError(e.message) from None
    ctx.invalidate(ctx.feature, f"studio:set:{found.id}")
    return out


# ---- 목록 ----


def _line(r: StudioSet) -> str:
    stage = "진행 중" if r.status in ("queued", "running") else ("완성" if r.cover == "final" else "만드는 중")
    flags = [f for f, on in (("공유됨", r.shared and r.track == "sfw"), ("앱 밖", r.source == "outside")) if on]
    return " · ".join(b for b in (stage, f"씬 {r.count}개", r.model, _day(r.created_at), *flags) if b)


def shorts_list(ctx: UiContext) -> dict:
    if not _shorts_tools(ctx):
        return _not_ready(ctx)
    menu, family = ctx.feature, _track(ctx) == "sfw"
    scopes = [("mine", "내 것"), ("shared", "가족 공유")] + ([("all", "전체")] if ctx.user.is_owner else [])
    scope = ctx.params.get("scope", "mine") if family else "all"
    if scope not in dict(scopes):
        scope = "mine"
    q = _visible(ctx, KIND)
    if family and scope == "mine":
        q = q.where(StudioSet.owner_id == ctx.user.id)
    elif family and scope == "shared":
        q = q.where(StudioSet.shared.is_(True))
    found = list(ctx.session.scalars(q.order_by(StudioSet.created_at.desc(), StudioSet.id.desc()).limit(100)))
    items = [list_item(r.title, supporting=_line(r), leading=_thumb(ctx, r, 56), trailing=CHEVRON,
                       action=navigate(f"{menu}/shorts/project", s=r.id)) for r in found]
    return screen(
        "쇼츠 제작",
        family and chips("scope", scopes, scope, action=call("filter"), style="segmented"),
        button("새 쇼츠", navigate(f"{menu}/shorts/script"), icon="add", width="fill"),
        items and card(*items, padding="none", spacing="none"),
        not items and empty_state("description", "아직 쇼츠가 없어요"),
        topics=[menu],
    )


def shorts_filter(ctx: UiContext) -> None:
    if "scope" in ctx.form:
        ctx.params["scope"] = ctx.text("scope")


# ---- 대본 ----


def script_screen(ctx: UiContext) -> dict:
    """`s`가 없으면 새 프로젝트(입력 중이던 대본을 이어서), 있으면 그 프로젝트의 대본을 고쳐 다시 나누기."""
    if not _shorts_tools(ctx):
        return _not_ready(ctx)
    found = None
    if ctx.params.get("s"):
        found, tool, detail = _editable(ctx)
        draft = {"title": detail.get("title") or found.title, "script": detail.get("script") or "",
                 "seconds": str(detail.get("seconds") or ""), "style": detail.get("style") or "",
                 "cast": list(detail.get("cast") or [])}
    else:
        tool = _ready_tool(ctx)
        draft = _draft(ctx, "shorts")
    spec = _spec(tool)
    styles = _styles(ctx, tool)
    names = [s["name"] for s in styles]
    style = draft.get("style") if draft.get("style") in names else (spec.get("default_style") or {}).get(_track(ctx))
    style = style if style in names else (names[0] if names else "")
    seconds = [(str(s), f"{s}초") for s in spec.get("seconds") or [15, 30, 60]]
    cast = _cast_options(ctx, tool)
    return screen(
        "대본 고치기" if found else "새 쇼츠",
        found and text("다시 나누면 지금 씬·키프레임·클립을 버려요", style="body_small", color="danger"),
        text_field("title", label="제목", value=str(draft.get("title") or "")),
        text_field("script", label="대본", value=str(draft.get("script") or ""), multiline=True,
                   placeholder="장면을 그리듯 적거나, 주제 한 줄만 적어도 돼요"),
        section("길이"),
        chips("seconds", seconds, str(draft.get("seconds") or spec.get("default_seconds") or 30), style="segmented"),
        styles and section("화풍"),
        styles and chips("style", [(s["name"], s.get("title") or s["name"]) for s in styles], style),
        cast and section("출연 캐릭터"),
        cast and chips("cast", cast, [c for c in draft.get("cast") or [] if c in dict(cast)], multi=True),
        text(f"씬 나누기는 1분 안에 끝나요 · 씬은 {int(spec.get('scenes_max') or 15)}개까지, 씬마다 "
             f"{int(spec.get('scene_seconds_max') or 5)}초 이하", style="body_small", color="text_muted"),
        button("씬 나누기", call("submit", confirm="지금 씬·키프레임·클립을 버리고 다시 나눌까요?" if found else None),
               icon="send", width="fill"),
    )


def _script_request(ctx: UiContext, tool: tools.Tool, draft: dict, found: StudioSet | None) -> dict:
    """폼 값 → submit 요청(계약 5.2.1). 화풍은 이 메뉴의 것만, 캐릭터는 비공개 메뉴에서만 — 가족 메뉴는 보내도 버린다."""
    spec = _spec(tool)
    script = str(draft.get("script") or "").strip()
    if not script:
        raise UiError("대본을 적어 주세요")
    if len(script) > int(spec.get("script_chars") or 2000):
        raise UiError(f"대본은 {int(spec.get('script_chars') or 2000)}자까지예요")
    seconds = _safe_int(draft.get("seconds") or spec.get("default_seconds") or 30, 0)
    if seconds not in (spec.get("seconds") or [seconds]):
        raise UiError("길이를 다시 골라 주세요")
    names = [s["name"] for s in _styles(ctx, tool)]
    style = draft.get("style") or (spec.get("default_style") or {}).get(_track(ctx)) or (names[0] if names else "")
    if style not in names:
        raise UiError("이 메뉴에서 쓸 수 없는 화풍이에요")
    allowed = dict(_cast_options(ctx, tool))
    cast = [c for c in draft.get("cast") or [] if c in allowed]
    title = str(draft.get("title") or "").strip() or script.splitlines()[0][:40]
    return {"track": _track(ctx), "kind": "shorts", "requested_by": f"moonlet:{ctx.user.id}",
            "mode": "plan" if found else "new", "set": found.set_key if found else None, "title": title[:200],
            "script": script, "seconds": seconds, "style": style, "cast": cast}


def script_submit(ctx: UiContext) -> list:
    draft = {k: ctx.text(k) for k in SCRIPT_KEYS if k in ctx.form}
    raw = ctx.form.get("cast")
    draft["cast"] = [str(c) for c in raw] if isinstance(raw, list) else []
    if ctx.params.get("s"):
        found, tool, _ = _editable(ctx)
        if _active_job(ctx, tool, found):
            raise UiError("작업이 끝난 뒤 다시 나눌 수 있어요")
        _submit(ctx, tool, _script_request(ctx, tool, draft, found))
        return [toast("씬을 다시 나누고 있어요. 1분쯤 걸려요"), back()]
    _save_draft(ctx, draft, "shorts")  # 거절돼도 쓰던 대본이 남게
    tool = _ready_tool(ctx)
    made = _submit(ctx, tool, _script_request(ctx, tool, draft, None))
    _clear_draft(ctx, "shorts")
    return [toast("씬을 나누고 있어요. 1분쯤 걸려요"), navigate(f"{ctx.feature}/shorts/project", s=made.id)]


# ---- 프로젝트 ----


def _movie(ctx: UiContext, found: StudioSet, images: dict[str, dict]) -> dict | None:
    """맨 위 영상: 완성 영상, 없으면 내레이션 초안. 둘 다 소리(내레이션)가 있어 소리를 켠다."""
    for key, label in (("final", "완성 영상"), ("draft", "초안 영상 · 내레이션 들어 보기")):
        im = images.get(key)
        if _seen(ctx, im):
            node = video(_link(ctx, found, key, "original"), _link(ctx, found, key, "preview"), aspect=_aspect(im),
                         description=f"{found.title} {label}", width="fill", radius="md")
            node["loop"], node["muted"] = False, False
            length = f" · {float(im['seconds']):.0f}초" if im.get("seconds") else ""
            return column(node, text(label + length, style="body_small", color="text_muted"), spacing="xs")
    return None


def _pill(step: str, steps: dict) -> dict:
    label, tone = STATE.get(str((steps.get(step) or {}).get("state") or "todo"), STATE["todo"])
    return status(f"{STEP_TITLE[step]} {label}", tone)


NEXT = {  # 다음 할 일 카드: (제목, 설명, 단추)
    "narration": ("씬을 읽어 보고 고쳐 주세요", "다 고쳤으면 내레이션을 입혀 초안 영상으로 들어 봐요 · 1분 안", "내레이션 입히기"),
    "keyframes": ("초안 영상을 들어 보고 키프레임을 만들어요", "씬마다 첫 장면 그림 1장", "키프레임 만들기"),
    "clips": ("씬 그림을 보고 클립을 만들어요", "마음에 안 드는 씬은 그 씬에서 그림 설명을 고쳐 다시 만들어요", "클립 만들기"),
    "edit": ("클립을 모아 완성해요", "자막과 내레이션을 입혀 한 편으로 · 1분 안", "완성하기"),
}


def _next_card(ctx: UiContext, tool: tools.Tool, found: StudioSet, steps: dict, scenes: list, edit: bool,
               busy: bool) -> dict:
    """CLI의 steps에서 처음으로 done이 아닌 단계 하나만 보인다(설계 2.1 — 단계마다 사람이 고치고 넘긴다)."""
    step = next((k for k in STEP_ORDER if (steps.get(k) or {}).get("state") != "done"), None)
    if step is None:
        return card(text("완성됐어요", style="label_large", color="accent"),
                    text("씬을 고치면 완성 영상을 다시 만들어야 해요", style="body_small", color="on_accent_soft"),
                    variant="tinted")
    state = str((steps.get(step) or {}).get("state") or "todo")
    if step == "scenes":  # 씬 나누기가 실패했거나 대본을 고쳐야 할 때
        title, note, label = "대본을 씬으로 나눠요", "대본을 고쳐 다시 나눠 주세요 · 1분 안", "대본 고치기"
        action = navigate(f"{ctx.feature}/shorts/script", s=found.id)
    else:
        title, note, label = NEXT[step]
        action = call("step", step=step)
        if step in ("keyframes", "clips"):
            n = len((steps.get(step) or {}).get("scenes") or scenes)
            note = f"{note} · {_estimate(ctx, tool, step, n)}"
            action = call("step", step=step, confirm=f"{_estimate(ctx, tool, step, n)}. 시작할까요?")
    if state == "blocked":
        note = "숨긴 그림이 있는 씬은 그림 설명을 고쳐 키프레임을 다시 만들어 주세요" if step in ("clips", "edit") else note
    if busy or state == "running":
        title = f"{STEP_TITLE[step]} 진행 중이에요"
        note = "끝나면 이 화면이 바뀌어요"
    return card(
        text(title, style="label_large", color="accent"),
        text(note, style="body_small", color="on_accent_soft"),
        edit and button(label, action, enabled=not busy and state not in ("blocked", "running")),
        not edit and text("만든 사람이 다음 단계를 진행해요", style="body_small", color="text_muted"),
        variant="tinted", spacing="sm",
    )


def _gray(label: str, size: int) -> dict:
    return box(text(label, style="label_small", color="text_muted", align="center"), align="center",
               width=size, height=size, bg="track", radius="sm")


def _scene_item(ctx: UiContext, found: StudioSet, sc: dict, images: dict[str, dict], legacy: bool) -> dict:
    kf = images.get(str(sc.get("keyframe") or ""))
    if _seen(ctx, kf):
        leading = image(_link(ctx, found, kf["image"], "thumb"), width=48, height=48, scale="crop", radius="sm")
    elif kf:
        leading = _gray("숨김", 48)
    else:
        leading = box(icon("image", color="text_faint"), align="center", width=48, height=48, bg="track", radius="sm")
    first = next((str(sc.get(k)).splitlines()[0] for k in ("narration", "picture", "caption") if sc.get(k)), "(빈 씬)")
    notes = [sc.get("duration") and f"{float(sc['duration']):.1f}초", sc.get("stale") and "다시 필요",
             kf and kf.get("hidden") and "자동으로 숨긴 장면", *(sc.get("warnings") or [])]
    return list_item(f"{sc.get('index') or ''}. {first}", supporting=" · ".join(str(n) for n in notes if n) or None,
                     leading=leading, trailing=None if legacy else CHEVRON,
                     action=None if legacy else navigate(f"{ctx.feature}/shorts/scene", s=found.id, scene=sc.get("id")))


def project_screen(ctx: UiContext) -> dict:
    found = _row(ctx, KIND)
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    job = _active_job(ctx, tool, found)
    legacy = bool(detail.get("legacy"))
    owner = _can_edit(ctx, found) and not legacy  # 앱 밖(legacy)은 완성 영상·씬 목록만, 단추 없음
    busy = job is not None
    images = _ok_images(detail)
    steps = detail.get("steps") or {}
    scenes = detail.get("scenes") or []
    info = [_day(found.created_at), f"씬 {len(scenes)}개",
            detail.get("total_seconds") and f"약 {float(detail['total_seconds']):.0f}초",
            detail.get("style") and f"화풍 {detail['style']}", found.source == "outside" and "앱 밖에서 만듦"]
    return screen(
        found.title,
        _movie(ctx, found, images),
        not legacy and row(*(_pill(k, steps) for k in STEP_ORDER), spacing="xs", wrap=True),
        _job_card(ctx, job, owner),
        not legacy and _next_card(ctx, tool, found, steps, scenes, owner, busy),
        text(" · ".join(str(i) for i in info if i), style="body_small", color="text_muted"),
        section(f"씬 {len(scenes)}개"),
        scenes and card(*(_scene_item(ctx, found, sc, images, legacy) for sc in scenes), padding="none", spacing="none"),
        not scenes and empty_state("description", "아직 씬이 없어요"),
        owner and row(
            button("대본 고치기", navigate(f"{ctx.feature}/shorts/script", s=found.id), variant="outlined", enabled=not busy),
            button("씬 더하기", call("add_scene"), variant="outlined", icon="add", enabled=not busy),
            spacing="sm", wrap=True,
        ),
        owner and found.track == "sfw" and switch("shared", found.shared, label="가족에게 공유", action=call("share")),
        owner and button("쇼츠 지우기", call("delete", confirm="이 쇼츠를 지울까요? 30일 안에는 되살릴 수 있어요"),
                         variant="danger", icon="delete"),
        topics=[ctx.feature, f"studio:set:{found.id}"],
    )


def project_step(ctx: UiContext) -> list:
    step = str(ctx.arg("step") or "")
    if step not in NEXT:
        raise UiError("잘못된 요청입니다")
    found, tool, detail = _editable(ctx)
    extra = {"rate": detail.get("rate") or _spec(tool).get("default_rate") or "normal"} if step == "narration" else {}
    _submit(ctx, tool, _request(ctx, found, step, **extra))
    return [toast(f"{SHORTS_STEPS[step]}를 시작했어요"), {"type": "reload"}]


def project_add_scene(ctx: UiContext) -> list:
    found, tool, detail = _editable(ctx)
    scenes = detail.get("scenes") or []
    limit = int(_spec(tool).get("scenes_max") or 15)
    if len(scenes) >= limit:
        raise UiError(f"씬은 {limit}개까지예요")
    before = {s.get("id") for s in scenes}
    out = _update(ctx, found, tool, [{"id": None, "after": scenes[-1].get("id") if scenes else 0}])
    new = next((s for s in out.get("scenes") or [] if s.get("id") not in before), None)
    if new is None:
        return [toast("씬을 더했어요"), {"type": "reload"}]
    return [toast("씬을 더했어요. 내용을 적어 주세요"), navigate(f"{ctx.feature}/shorts/scene", s=found.id, scene=new["id"])]


# ---- 씬 ----


def _scene_of(ctx: UiContext, detail: dict) -> tuple[int, dict]:
    scenes = detail.get("scenes") or []
    sid = _safe_int(ctx.params.get("scene"), -1)
    pos = next((n for n, s in enumerate(scenes) if s.get("id") == sid), None)
    if pos is None:
        raise UiError("없는 씬이에요")
    return pos, scenes[pos]


def scene_screen(ctx: UiContext) -> dict:
    found = _row(ctx, KIND)
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    scenes = detail.get("scenes") or []
    pos, sc = _scene_of(ctx, detail)
    images = _ok_images(detail)
    edit = _can_edit(ctx, found) and not detail.get("legacy")
    busy = _active_job(ctx, tool, found) is not None
    kf, clip = images.get(str(sc.get("keyframe") or "")), images.get(str(sc.get("clip") or ""))
    nav = lambda s: navigate(f"{ctx.feature}/shorts/scene", s=found.id, scene=s.get("id"))  # noqa: E731
    fields = []
    for key, label in SCENE_FIELDS:
        value = str(sc.get(key) or "")
        fields.append(text_field(key, label=label, value=value, multiline=key != "caption") if edit else
                      column(text(label, style="label_small", color="text_muted"), text(value or "-"), spacing="xs"))
        english = sc.get("keyframe_prompt" if key == "picture" else "prompt" if key == "motion" else "")
        if english and key in ("picture", "motion"):
            fields.append(text(f"영어로 옮긴 것: {english}", style="body_small", color="text_muted"))
    stale = [STALE.get(str(s), str(s)) for s in sc.get("stale") or []]
    if _seen(ctx, kf):
        picture = image(_link(ctx, found, kf["image"], "preview"), width="fill", scale="fit", radius="md", aspect=_aspect(kf))
    else:
        picture = text("자동으로 숨긴 장면이에요" if kf else "아직 없어요", style="body_small", color="text_muted")
    if _seen(ctx, clip):
        movie = video(_link(ctx, found, clip["image"], "original"), _link(ctx, found, clip["image"], "preview"),
                      aspect=_aspect(clip), description=f"씬 {sc.get('index')} 클립", width="fill", radius="md")
    else:
        movie = text("자동으로 숨긴 장면이에요" if clip else "아직 없어요", style="body_small", color="text_muted")
    return screen(
        f"씬 {sc.get('index') or pos + 1} / {len(scenes)}",
        stale and text("앞을 고쳐서 다시 만들어야 해요: " + ", ".join(stale), style="body_small", color="danger"),
        *(text(str(w), style="body_small", color="danger") for w in sc.get("warnings") or []),
        *fields,
        edit and button("저장", call("save"), icon="check", width="fill", enabled=not busy),
        edit and text("한국어로 적어도 돼요. 저장하면 영어로 옮기고, 뒤 단계는 다시 만들어야 해요", style="body_small",
                      color="text_muted"),
        section("키프레임"),
        picture,
        edit and button("이 씬 키프레임 다시" if kf else "이 씬 키프레임 만들기",
                        call("again", step="keyframes", confirm=f"{_estimate(ctx, tool, 'keyframes', 1)}. 만들까요?"),
                        variant="tonal", enabled=not busy),
        section("클립"),
        movie,
        edit and button("이 씬 클립 다시" if clip else "이 씬 클립 만들기",
                        call("again", step="clips", confirm=f"{_estimate(ctx, tool, 'clips', 1)}. 만들까요?"),
                        variant="tonal", enabled=not busy and _seen(ctx, kf) and not (kf or {}).get("hidden")),
        row(button("이전 씬", nav(scenes[pos - 1] if pos > 0 else sc), variant="text", enabled=pos > 0),
            button("다음 씬", nav(scenes[pos + 1] if pos + 1 < len(scenes) else sc), variant="text",
                   enabled=pos + 1 < len(scenes)),
            spacing="sm", width="fill"),
        edit and button("씬 지우기", call("remove", confirm="이 씬을 지울까요?"), variant="danger", icon="delete",
                        enabled=not busy and len(scenes) > 1),
        topics=[ctx.feature, f"studio:set:{found.id}"],
    )


def scene_save(ctx: UiContext) -> list:
    """바뀐 칸만 보낸다. guard에 걸리면 도구가 아무것도 저장하지 않는다(계약 5.2.2)."""
    found, tool, detail = _editable(ctx)
    _, sc = _scene_of(ctx, detail)
    change = {"id": sc.get("id")}
    for key, _ in SCENE_FIELDS:
        if key in ctx.form and ctx.text(key) != str(sc.get(key) or "").strip():
            change[key] = ctx.text(key)
    if len(change) == 1:
        return [toast("바뀐 곳이 없어요")]
    _update(ctx, found, tool, [change], scene_index=sc.get("index"))
    return [toast("저장했어요"), {"type": "reload"}]


def scene_again(ctx: UiContext) -> list:
    step = str(ctx.arg("step") or "")
    if step not in ("keyframes", "clips"):
        raise UiError("잘못된 요청입니다")
    found, tool, detail = _editable(ctx)
    _, sc = _scene_of(ctx, detail)
    _submit(ctx, tool, _request(ctx, found, step, only=[sc.get("id")]))
    return [toast(f"이 씬 {STEP_TITLE[step]}를 만들기 시작했어요"), {"type": "reload"}]


def scene_remove(ctx: UiContext) -> list:
    found, tool, detail = _editable(ctx)
    _, sc = _scene_of(ctx, detail)
    if len(detail.get("scenes") or []) <= 1:
        raise UiError("씬이 하나뿐이에요")
    _update(ctx, found, tool, [{"id": sc.get("id"), "delete": True}])
    return [toast("씬을 지웠어요"), back()]


# ---- 등록: 두 메뉴에 같은 화면 ----

for _menu in MENUS:
    ui_screen(f"{_menu}/shorts")(shorts_list)
    ui_action(f"{_menu}/shorts", "filter")(shorts_filter)
    ui_screen(f"{_menu}/shorts/script")(script_screen)
    ui_action(f"{_menu}/shorts/script", "submit")(script_submit)
    ui_screen(f"{_menu}/shorts/project")(project_screen)
    ui_action(f"{_menu}/shorts/project", "step")(project_step)
    ui_action(f"{_menu}/shorts/project", "add_scene")(project_add_scene)
    ui_action(f"{_menu}/shorts/project", "cancel")(lambda ctx: set_cancel(ctx, KIND))
    ui_action(f"{_menu}/shorts/project", "share")(lambda ctx: set_share(ctx, KIND))
    ui_action(f"{_menu}/shorts/project", "delete")(lambda ctx: set_delete(ctx, KIND))
    ui_screen(f"{_menu}/shorts/scene")(scene_screen)
    ui_action(f"{_menu}/shorts/scene", "save")(scene_save)
    ui_action(f"{_menu}/shorts/scene", "again")(scene_again)
    ui_action(f"{_menu}/shorts/scene", "remove")(scene_remove)
