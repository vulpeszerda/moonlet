"""미디어 스튜디오 — AI 이미지 만들기(설계 AR-18·AR-19, 집주인 승인 UP-100)와 장 → 영상(i2v, 설계 AR-20, 승인 UP-111).
쇼츠 제작 화면은 studio_shorts.py, 캐릭터 화면은 studio_characters.py(비공개 메뉴만) — 설계 AR-23.

두 메뉴가 같은 화면 함수를 쓴다: `studio`(가족, sfw) · `studio.private`(집주인, nsfw). 트랙·도구·권한은 ctx.feature로만 정한다 —
폼·args에 트랙 칸은 없고, 와도 쓰지 않는다(tools.track_of).
  홈 → 이미지 생성(image) → 확인(image/confirm) → 세트(set) → 장 상세(item) · 기록(history)
  장 상세 [영상으로 만들기] → 영상 생성(video) → 확인(video/confirm) → 영상 세트(set) → 영상 상세(item, video 노드)
생성은 도구 CLI의 worker가 한다. 화면은 요청을 넣고, 진행은 도구 watch 사건(tools.StudioWatcher)으로 다시 그린다.
그림은 서명한 짧은 링크(tools.file_link)로만 싣는다. 세트 폴더 이름(프롬프트 조각)은 주제·링크에 쓰지 않는다.
"""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import or_, select

from ... import tools
from ...catalog import FEATURES_BY_KEY, OWNER_FEATURES_BY_KEY
from ...models import Record, StudioFavorite, StudioSet, utcnow
from ..nodes import (
    back, box, button, call, card, chips, column, empty_state, icon, icon_button, image, list_item, navigate, open_url,
    progress, row, screen, section, status, switch, text, text_field, toast, video,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

MENUS = ("studio", "studio.private")
DRAFT = "studio_draft"  # 사람 × 메뉴 × 종류(image·video) 하나: 입력 중인 폼과 확인 화면 값. 제출하면 지운다.
PAGE = 20
TILE = 104  # 격자 칸 폭(dp) — 360dp 폰에서 한 줄 3칸
N_CHOICES = [("1", "1장"), ("2", "2장"), ("4", "4장"), ("8", "8장")]
KINDS = [("", "전체"), ("image", "이미지"), ("video", "영상"), ("shorts", "쇼츠")]  # 기록의 종류 칩
# 세트·장 화면이 그릴 줄 아는 세트 종류. 그 밖은 세트·장 화면으로 열지 않는다(AR-23 PR-A)
SET_KINDS = ("image", "video")
# 기록·홈에 나오는 종류. 쇼츠는 쇼츠 프로젝트 화면으로 연다(studio_shorts.py). 캐릭터 등 그 밖은 빼 둔다
LIST_KINDS = (*SET_KINDS, "shorts")
KST = timezone(timedelta(hours=9))
POD_TONE = {"ready": "live", "starting": "human", "stopping": "human", "off": "idle", "error": "blocked"}
POD_LABEL = {"ready": "켜짐", "starting": "켜는 중", "stopping": "끄는 중", "off": "꺼짐", "error": "오류"}
# 쇼츠 작업 단계(submit mode = 사건 step, 계약 5.2.1) → 사람이 읽는 이름
SHORTS_STEPS = {"new": "씬 나누기", "plan": "씬 다시 나누기", "narration": "내레이션 입히기", "keyframes": "키프레임 만들기",
                "clips": "클립 만들기", "edit": "완성하기"}


def _title(ctx: UiContext) -> str:
    return {**FEATURES_BY_KEY, **OWNER_FEATURES_BY_KEY}[ctx.feature].title


def _track(ctx: UiContext) -> str:
    return tools.track_of(ctx.feature)


def _cli(ctx: UiContext) -> tools.ToolCli:
    return ctx.app.state.studio


def _tools(ctx: UiContext) -> list[tools.Tool]:
    """이 메뉴에서 쓸 도구: 계약을 내놓았고, 이 트랙에서 쓸 수 있는 이미지 모델이 하나라도 있는 것."""
    track = _track(ctx)
    return [t for t in _cli(ctx).tools()
            if t.accepts(track) and "image" in t.caps.get("kinds", [])
            and any(track in m.get("tracks", []) for m in t.caps.get("models", []))]


def _video_tools(ctx: UiContext) -> list[tools.Tool]:
    """영상을 맡는 도구: 이 트랙의 영상 모델(`video_models`)을 내놓은 것(계약 4절). 없으면 영상 메뉴는 "준비 중"."""
    return [t for t in _cli(ctx).tools() if t.video_models(_track(ctx))]


def _shorts_tools(ctx: UiContext) -> list[tools.Tool]:
    """쇼츠를 맡는 도구: kinds에 shorts가 있고 이 트랙의 쇼츠를 받는 것(계약 5.1). 없으면 "쇼츠 제작"은 "준비 중"."""
    track = _track(ctx)
    return [t for t in _cli(ctx).tools() if t.accepts(track) and "shorts" in t.caps.get("kinds", [])
            and track in (t.caps.get("shorts") or {}).get("tracks", [])]


def _character_tools(ctx: UiContext) -> list[tools.Tool]:
    """캐릭터를 맡는 도구: 비공개 메뉴에서만, kinds에 character가 있는 것(계약 5.3). 가족 메뉴는 늘 빈 목록."""
    if _track(ctx) != "nsfw":
        return []
    return [t for t in _cli(ctx).tools() if t.accepts("nsfw") and "character" in t.caps.get("kinds", [])]


def _characters(ctx: UiContext, tool: tools.Tool) -> list[tuple[str, str]]:
    """이미지 요청에 고를 수 있는 캐릭터: 비공개 메뉴에서만, nsfw를 쓸 수 있는 것(tracks가 없으면 nsfw, 계약 5.1)."""
    if _track(ctx) != "nsfw":
        return []
    return [(c["name"], c.get("title") or c["name"]) for c in tool.caps.get("characters") or []
            if c.get("name") and "nsfw" in (c.get("tracks") or ["nsfw"])]


def _home_tools(ctx: UiContext) -> list[tools.Tool]:
    """홈의 Pod 카드·진행 중 작업을 볼 도구: 이미지 도구 + 영상·쇼츠 도구(이름이 같으면 하나)."""
    found = {t.name: t for t in _tools(ctx)}
    for t in [*_video_tools(ctx), *_shorts_tools(ctx)]:
        found.setdefault(t.name, t)
    return list(found.values())


def _open(menu: str, row_: StudioSet) -> dict:
    """기록 줄을 누르면 열 화면: 쇼츠는 프로젝트, 그 밖은 세트."""
    return navigate(f"{menu}/shorts/project" if row_.kind == "shorts" else f"{menu}/set", s=row_.id)


def _not_ready(ctx: UiContext) -> dict:
    return screen(_title(ctx), empty_state("info", "도구 준비 중이에요. 잠시 뒤 다시 열어 주세요"))


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except tools.ToolError as e:
        raise UiError(e.message) from None


def _day(value: datetime) -> str:
    return value.replace(tzinfo=UTC).astimezone(KST).strftime("%m/%d")


def _link(ctx: UiContext, row_: StudioSet, image_: str, variant: str) -> str:
    return tools.file_link(ctx.app.state.settings.jwt_secret, ctx.user.id, row_, image_, variant)


def _can_edit(ctx: UiContext, row_: StudioSet) -> bool:
    return ctx.user.is_owner or row_.owner_id == ctx.user.id


def _int_param(ctx: UiContext, key: str) -> int:
    try:
        return int(ctx.params.get(key, ""))
    except ValueError:
        raise UiError("잘못된 요청입니다") from None


def _row(ctx: UiContext, kinds: tuple[str, ...] = SET_KINDS) -> StudioSet:
    """params s의 세트. 이 메뉴의 트랙이 아니거나 볼 수 없거나, 이 화면이 그리는 종류가 아니면 없는 것과 같다
    (비공개 기록이 가족 메뉴로, 쇼츠·캐릭터가 이미지 화면으로 열리지 않게)."""
    found = ctx.session.get(StudioSet, _int_param(ctx, "s"))
    if (found is None or found.track != _track(ctx) or found.status == "deleted" or (found.kind or "image") not in kinds
            or not tools.can_view_set(ctx.user, found)):
        raise UiError("볼 수 없는 기록이에요")
    return found


def _tool_of(ctx: UiContext, row_: StudioSet) -> tools.Tool:
    tool = _cli(ctx).tool(row_.tool)
    if tool is None:
        raise UiError("도구 준비 중이에요")
    return tool


def _detail(ctx: UiContext, row_: StudioSet, tool: tools.Tool) -> dict:
    try:
        return _cli(ctx).set(tool, row_.set_key)
    except tools.ToolError as e:
        if e.code == "not_found":
            row_.status = "deleted"
            ctx.session.commit()
            raise UiError("지워진 기록이에요") from None
        raise UiError(e.message) from None


# ---- 재료: 모델·레시피·크기 ----


def _models(ctx: UiContext, tools_: list[tools.Tool]) -> list[tuple[tools.Tool, dict]]:
    track = _track(ctx)
    return [(t, m) for t in tools_ for m in t.caps.get("models", []) if track in m.get("tracks", [])]


def _recipes(ctx: UiContext, tools_: list[tools.Tool]) -> list[tuple[tools.Tool, dict]]:
    """가족 메뉴에는 audience=family 레시피만. 값이 없으면 owner로 본다(계약 2.1 — 빠뜨려도 가족에게 새지 않게)."""
    family = _track(ctx) == "sfw"
    return [(t, r) for t in tools_ for r in t.caps.get("recipes", [])
            if not family or r.get("audience", "owner") == "family"]


def _key(tool: tools.Tool, name: str) -> str:
    return f"{tool.name}:{name}"


def _find(pairs, key: str):
    return next(((t, x) for t, x in pairs if _key(t, x.get("name", "")) == key), (None, None))


def _sizes(tool: tools.Tool) -> list[tuple[str, str]]:
    return [(s["name"], s.get("title") or s["name"]) for s in tool.caps.get("sizes", []) if s.get("name")]


# ---- 입력 임시 저장 ----


def _draft_record(ctx: UiContext, kind: str) -> Record | None:
    """사람 × 메뉴 × 종류 하나(영상 폼을 열어도 쓰던 이미지 폼이 지워지지 않게). kind가 없는 옛 줄은 image."""
    return next((r for r in ctx.session.scalars(select(Record).where(Record.collection == DRAFT))
                 if r.data.get("user") == ctx.user.id and r.data.get("menu") == ctx.feature
                 and r.data.get("kind", "image") == kind), None)


def _draft(ctx: UiContext, kind: str = "image") -> dict:
    found = _draft_record(ctx, kind)
    return dict(found.data.get("draft") or {}) if found else {}


def _save_draft(ctx: UiContext, draft: dict, kind: str = "image") -> None:
    found = _draft_record(ctx, kind)
    data = {"user": ctx.user.id, "menu": ctx.feature, "kind": kind, "draft": draft}
    if found is None:
        ctx.session.add(Record(collection=DRAFT, data=data, created_by_id=ctx.user.id))
    else:
        found.data, found.updated_at = data, utcnow()
    ctx.session.commit()


def _clear_draft(ctx: UiContext, kind: str = "image") -> None:
    if (found := _draft_record(ctx, kind)) is not None:
        ctx.session.delete(found)
        ctx.session.commit()


FORM_KEYS = ("recipe", "variant", "model", "scenes", "n", "size", "advanced", "negative", "seed", "steps", "cfg", "character")


def _form_into(ctx: UiContext, draft: dict) -> dict:
    for k in FORM_KEYS:
        if k in ctx.form:
            draft[k] = ctx.form[k] if k == "advanced" else ctx.text(k)
    return draft


# ---- 요청 만들기(계약 2.3) ----


def _number(value, kind, label: str, bounds=None):
    if value in (None, ""):
        return None
    try:
        number = kind(value)
    except (TypeError, ValueError):
        raise UiError(f"{label}는 숫자로 적어 주세요") from None
    if bounds and not bounds[0] <= number <= bounds[1]:
        raise UiError(f"{label}는 {bounds[0]}~{bounds[1]} 사이로 적어 주세요")
    return number


def _scene_lines(draft: dict) -> list[str]:
    return [line.strip() for line in str(draft.get("scenes") or "").splitlines() if line.strip()]


def _request(ctx: UiContext, draft: dict, prompts: list[str]) -> tuple[tools.Tool, dict]:
    """폼 값 → (도구, submit 요청). 트랙은 메뉴로만 정한다. 가족 메뉴는 owner 레시피를 받지 않는다(다시 거절)."""
    tools_ = _tools(ctx)
    tool, model = _find(_models(ctx, tools_), str(draft.get("model") or ""))
    if tool is None:
        raise UiError("모델을 골라 주세요")
    recipe = None
    if draft.get("recipe"):
        r_tool, recipe = _find(_recipes(ctx, tools_), str(draft["recipe"]))
        if recipe is None:
            raise UiError("이 메뉴에서 쓸 수 없는 레시피예요")
        if r_tool.name != tool.name:
            raise UiError("레시피와 모델은 같은 도구여야 해요")
    caps = tool.caps
    limits = caps.get("limits", {})
    if not prompts:
        raise UiError("장면을 한 줄 이상 적어 주세요")
    if len(prompts) > int(limits.get("scenes", 8)):
        raise UiError(f"장면은 {limits.get('scenes', 8)}개까지예요")
    if any(len(p) > int(limits.get("prompt_chars", 1000)) for p in prompts):
        raise UiError("장면 글이 너무 길어요")
    n = _number(draft.get("n") or "4", int, "장수", (1, int(limits.get("per_scene", 8))))
    if n * len(prompts) > int(limits.get("per_request", 32)):
        raise UiError(f"한 번에 {limits.get('per_request', 32)}장까지 만들 수 있어요")
    size = str(draft.get("size") or "")
    if size and size not in dict(_sizes(tool)) and not _wxh(size):
        raise UiError("크기를 다시 골라 주세요")
    adv = caps.get("advanced", {})
    advanced = bool(draft.get("advanced"))
    # 캐릭터는 비공개 메뉴에서만, 그 도구가 내놓은 nsfw 캐릭터만 싣는다(가족 메뉴는 보내도 버린다, 설계 AR-23 3절)
    character = str(draft.get("character") or "")
    extra = {"character": character} if character and character in dict(_characters(ctx, tool)) else {}
    return tool, extra | {
        "track": _track(ctx),
        "kind": "image",
        "requested_by": f"moonlet:{ctx.user.id}",
        "mode": draft.get("mode") or "new",
        "set": draft.get("set"),
        "source": draft.get("source"),
        "title": draft.get("title") or None,
        "recipe": recipe["name"] if recipe else None,
        "variant": draft.get("variant") or None,
        "model": model["name"],
        "size": size or None,
        "scenes": [{"prompt": p, "n": n} for p in prompts],
        "negative": str(draft.get("negative") or "") if advanced else "",
        "seed": _number(draft.get("seed"), int, "seed", adv.get("seed")) if advanced else draft.get("fixed_seed"),
        "steps": _number(draft.get("steps"), int, "steps", adv.get("steps")) if advanced else None,
        "cfg": _number(draft.get("cfg"), float, "cfg", adv.get("cfg")) if advanced else None,
    }


def _wxh(size: str) -> bool:
    w, _, h = size.partition("x")
    return w.isdigit() and h.isdigit()


def _submit(ctx: UiContext, tool: tools.Tool, request: dict) -> StudioSet:
    """도구에 넣고 세트 줄을 만든다(이미 있으면 그대로 — 더 뽑기·watch가 먼저 들인 경우)."""
    out = _run(_cli(ctx).submit, tool, request)
    key = str(out.get("set") or "")
    if not tools.SET_ID.match(key):
        raise UiError("도구 응답을 읽지 못했어요")
    found = ctx.session.scalars(select(StudioSet).where(StudioSet.tool == tool.name, StudioSet.set_key == key)).first()
    if found is None:
        found = StudioSet(tool=tool.name, set_key=key, track=request["track"], owner_id=ctx.user.id, source="app",
                          kind=request.get("kind") or "image",
                          title=(request.get("title") or request["scenes"][0]["prompt"])[:200],
                          recipe=request.get("recipe"), model=request.get("model"))
        ctx.session.add(found)
    found.status, found.updated_at = "queued", utcnow()
    ctx.session.commit()
    ctx.invalidate(ctx.feature, f"studio:set:{found.id}")
    return found


# ---- 홈 ----


def _pod_card(ctx: UiContext, tool: tools.Tool, many: bool) -> dict:
    try:
        pod = _cli(ctx).pod(tool, "status")
    except tools.ToolError as e:
        return card(text(f"Pod 상태를 모르겠어요 · {e.message}", style="body_small", color="text_muted"))
    state = str(pod.get("state") or "off")
    money = []
    if pod.get("cost_per_hour") is not None:
        money.append(f"시간당 ${float(pod['cost_per_hour']):.2f}")
    if pod.get("session_cost") is not None:
        money.append(f"이번 ${float(pod['session_cost']):.2f}")
    if state == "ready" and not pod.get("busy") and pod.get("idle_off_minutes") is not None:
        money.append(f"{max(0, int(pod['idle_off_minutes']) - int(pod.get('idle_minutes') or 0))}분 뒤 자동 꺼짐")
    return card(
        row(text("GPU" + (f" · {tool.name}" if many else ""), style="title_small", weight=1),
            status(POD_LABEL.get(state, state), POD_TONE.get(state, "idle")), align="center", width="fill"),
        money and text(" · ".join(money), style="body_small", color="text_muted"),
        state in ("off", "error") and button("미리 켜기", call("pod_up", tool=tool.name), variant="tonal"),
        state == "ready" and button("지금 끄기", call("pod_down", tool=tool.name, confirm="GPU를 지금 끌까요?"), variant="outlined"),
        spacing="sm",
    )


def _visible(ctx: UiContext, kinds: tuple[str, ...] = LIST_KINDS):
    q = select(StudioSet).where(StudioSet.track == _track(ctx), StudioSet.status != "deleted", StudioSet.kind.in_(kinds))
    if _track(ctx) == "sfw" and not ctx.user.is_owner:
        q = q.where(or_(StudioSet.owner_id == ctx.user.id, StudioSet.shared.is_(True)))
    return q


def _thumb(ctx: UiContext, row_: StudioSet, size: int = 72) -> dict:
    if not row_.cover:
        return box(icon("image", color="text_faint"), align="center", width=size, height=size, bg="track", radius="sm")
    return image(_link(ctx, row_, row_.cover, "thumb"), width=size, height=size, scale="crop", radius="sm",
                 description=row_.title)


def _progress_of(ctx: UiContext, tool_names: set[str]) -> dict[tuple[str, str], dict]:
    out = {}
    for tool in _home_tools(ctx):
        if tool.name in tool_names:
            try:
                out |= {(tool.name, str(j.get("set"))): j for j in _cli(ctx).active_jobs(tool)}
            except tools.ToolError:
                pass
    return out


def _job_line(job: dict | None) -> tuple[str, float | None]:
    if not job:
        return "기다리는 중", None
    p = job.get("progress") or {}
    done, total = int(p.get("done") or 0), int(p.get("total") or 0)
    if job.get("status") == "queued":
        return f"차례 기다리는 중 · 앞에 {job.get('position') or 0}개", None
    if job.get("kind") == "shorts":  # 쇼츠는 단계 이름과 함께(계약 5.4 step)
        return (f"{SHORTS_STEPS.get(str(job.get('step')), '작업')} 중" + (f" · {total}개 중 {done}개" if total > 1 else ""),
                done / total if total else None)
    if job.get("kind") == "video":  # 영상 하나가 1분 넘게 걸려 그 안의 진행(percent)도 더한다(계약 4.4)
        percent = int(p.get("percent") or 0)
        return (f"만드는 중 · 영상 {total}개 중 {done}개" + (f" · {percent}%" if percent else ""),
                (done + percent / 100) / total if total else None)
    return f"만드는 중 · {total}장 중 {done}장", (done / total if total else None)


def studio_home(ctx: UiContext) -> dict:
    tools_ = _home_tools(ctx)
    if not tools_:
        return _not_ready(ctx)
    videos = bool(_video_tools(ctx))
    shorts = bool(_shorts_tools(ctx))
    menu = ctx.feature
    running = list(ctx.session.scalars(_visible(ctx).where(StudioSet.status.in_(("queued", "running")))
                                       .order_by(StudioSet.updated_at.desc()).limit(5)))
    jobs = _progress_of(ctx, {r.tool for r in running}) if running else {}
    recent = list(ctx.session.scalars(_visible(ctx).order_by(StudioSet.created_at.desc()).limit(3)))
    soon = dict(supporting="준비 중", color="text_muted", leading=icon("image", color="text_faint"))
    rows_ = []
    for r in running:
        line, value = _job_line(jobs.get((r.tool, r.set_key)))
        rows_.append(column(
            list_item(r.title, supporting=line, leading=_thumb(ctx, r, 40),
                      trailing=icon("chevron_right", size="m", color="text_faint"), action=_open(menu, r)),
            progress(value, variant="linear", width="fill"),
            spacing="xs",
        ))
    return screen(
        _title(ctx),
        rows_ and section("진행 중"),
        rows_ and card(*rows_, spacing="sm"),
        section("만들기"),
        card(
            list_item("이미지 생성", supporting="장면을 적으면 AI가 그려요", leading=icon("image", color="accent"),
                      trailing=icon("chevron_right", size="m", color="text_faint"), action=navigate(f"{menu}/image")),
            list_item("영상 생성", supporting="고른 장을 5초 안팎으로 움직여요", leading=icon("play_arrow", color="accent"),
                      trailing=icon("chevron_right", size="m", color="text_faint"), action=navigate(f"{menu}/video"))
            if videos else list_item("영상 생성", **soon),
            list_item("쇼츠 제작", supporting="대본부터 완성 영상까지 단계별로 고쳐 가며", leading=icon("description", color="accent"),
                      trailing=icon("chevron_right", size="m", color="text_faint"), action=navigate(f"{menu}/shorts"))
            if shorts else list_item("쇼츠 제작", **soon),
            menu == "studio.private" and (
                list_item("캐릭터", supporting="같은 얼굴을 여러 장면에 쓰려고 모아 둔 참고 이미지", leading=icon("person", color="accent"),
                          trailing=icon("chevron_right", size="m", color="text_faint"), action=navigate(f"{menu}/characters"))
                if _character_tools(ctx) else list_item("캐릭터", **soon)),
            list_item("기록", supporting="만든 세트 모아 보기", leading=icon("history", color="accent"),
                      trailing=icon("chevron_right", size="m", color="text_faint"), action=navigate(f"{menu}/history")),
            padding="none", spacing="none",
        ),
        # GPU 카드는 만들기 아래에 둔다 — 만들기 메뉴를 첫 화면에, 끄기·켜기 버튼은 맨 위에서 빼려고(#176).
        section("GPU"),
        *(_pod_card(ctx, t, len(tools_) > 1) for t in tools_),
        recent and section("최근 기록"),
        recent and row(*(column(_thumb(ctx, r, TILE), text(r.title, style="label_small", max_lines=1, width=TILE),
                                spacing="xs", click=_open(menu, r)) for r in recent), spacing="sm"),
        topics=[menu, *(f"studio:pod:{t.name}" for t in tools_)],
    )


def pod_action(ctx: UiContext, action: str) -> list:
    tool = next((t for t in _home_tools(ctx) if t.name == ctx.arg("tool")), None)
    if tool is None:
        raise UiError("도구 준비 중이에요")
    _run(_cli(ctx).pod, tool, action)
    ctx.invalidate(f"studio:pod:{tool.name}")
    return [toast("GPU를 켜고 있어요. 약 4분 걸려요" if action == "up" else "GPU를 끄고 있어요"), {"type": "reload"}]


# ---- 이미지 생성(폼) ----


def image_form(ctx: UiContext) -> dict:
    tools_ = _tools(ctx)
    if not tools_:
        return _not_ready(ctx)
    draft = _draft(ctx)
    models = _models(ctx, tools_)
    recipes = _recipes(ctx, tools_)
    many = len({t.name for t, _ in models}) > 1
    model_key = str(draft.get("model") or _key(*models[0]))
    tool, _ = _find(models, model_key)
    tool = tool or models[0][0]
    _, recipe = _find(recipes, str(draft.get("recipe") or ""))
    sizes = _sizes(tool)
    size = str(draft.get("size") or (sizes[0][0] if sizes else ""))
    advanced = bool(draft.get("advanced"))
    mode = draft.get("mode")
    characters = _characters(ctx, tool)
    return screen(
        "이미지 생성",
        mode in ("variant", "resize") and card(
            text("이 seed로 변형" if mode == "variant" else "크기 바꿔 다시", style="label_large", color="accent"),
            text("고른 장의 seed를 그대로 써요. " + ("장면 글만 고쳐 보세요" if mode == "variant" else "크기만 바꿔 보세요"),
                 style="body_small", color="on_accent_soft"),
            variant="tinted",
        ),
        recipes and section("레시피"),
        recipes and chips("recipe", [("", "없음")] + [(_key(t, r["name"]), r.get("title") or r["name"]) for t, r in recipes],
                          str(draft.get("recipe") or ""), action=call("change")),
        recipe and recipe.get("description") and text(recipe["description"], style="body_small", color="text_muted"),
        recipe and recipe.get("variants") and chips("variant", [("", "기본")] + [(v, v) for v in recipe["variants"]],
                                                     str(draft.get("variant") or "")),
        section("모델"),
        chips("model", [(_key(t, m["name"]), (m.get("title") or m["name"]) + (f" · {t.name}" if many else ""))
                        for t, m in models], model_key, action=call("change")),
        characters and section("캐릭터"),
        characters and chips("character", [("", "없음")] + characters,
                             str(draft.get("character") or "") if draft.get("character") in dict(characters) else ""),
        text_field("scenes", label="장면", value=str(draft.get("scenes") or ""), multiline=True,
                   placeholder="한 줄에 장면 하나. 한국어로 적어도 돼요"),
        section("장면당 장수"),
        chips("n", N_CHOICES, str(draft.get("n") or "4"), style="segmented"),
        sizes and section("크기"),
        sizes and chips("size", sizes, size),
        switch("advanced", advanced, label="고급 설정", action=call("change")),
        advanced and text_field("negative", label="빼고 싶은 것(네거티브)", value=str(draft.get("negative") or ""), multiline=True),
        advanced and row(
            text_field("seed", label="seed", value=str(draft.get("seed") or ""), keyboard="number", weight=1),
            text_field("steps", label="steps", value=str(draft.get("steps") or ""), keyboard="number", weight=1),
            text_field("cfg", label="cfg", value=str(draft.get("cfg") or ""), keyboard="number", weight=1),
            spacing="sm", width="fill",
        ),
        button("다음", call("preview"), icon="chevron_right", width="fill"),
    )


def form_change(ctx: UiContext) -> None:
    """레시피·모델·고급 설정을 바꾸면 입력을 남기고 다시 그린다. 레시피를 고르면 그 레시피 값이 기본값이 된다."""
    draft = _draft(ctx)
    before = draft.get("recipe")
    draft = _form_into(ctx, draft)
    if draft.get("recipe") and draft["recipe"] != before:
        tool, recipe = _find(_recipes(ctx, _tools(ctx)), str(draft["recipe"]))
        if recipe:
            if recipe.get("model"):
                draft["model"] = _key(tool, recipe["model"])
            if recipe.get("size"):
                draft["size"] = recipe["size"]
            if recipe.get("n") and str(recipe["n"]) in dict(N_CHOICES):
                draft["n"] = str(recipe["n"])
            if not _scene_lines(draft) and recipe.get("scenes"):
                draft["scenes"] = "\n".join(recipe["scenes"])
            draft["variant"] = ""
    _save_draft(ctx, draft)


def form_preview(ctx: UiContext) -> list:
    """입력을 남기고, 한국어 장면을 영어로 옮기고(translate), 검사·예상(submit --dry-run)을 받아 확인 화면으로."""
    draft = _form_into(ctx, _draft(ctx))
    _save_draft(ctx, draft)
    lines = _scene_lines(draft)
    tool, _ = _request(ctx, draft, lines)  # 입력 검사(레시피·모델·장수·한도)
    items = _run(_cli(ctx).translate, tool, _track(ctx), lines)
    if len(items) != len(lines):
        raise UiError("영어로 옮기지 못했어요. 영어로 적어 주세요")
    _, request = _request(ctx, draft, [str(i.get("english") or "") for i in items])
    estimate = _run(_cli(ctx).submit, tool, request, dry_run=True).get("estimate") or {}
    draft["preview"] = {"items": items, "estimate": estimate}
    _save_draft(ctx, draft)
    return [navigate(f"{ctx.feature}/image/confirm")]


# ---- 확인 ----


def _estimate_text(draft: dict, est: dict) -> str:
    scenes = len(draft.get("preview", {}).get("items", []))
    n = int(draft.get("n") or 4)
    minutes = max(1, round(int(est.get("seconds") or 0) / 60))
    pod = ""
    if est.get("pod_state") not in (None, "ready") and est.get("pod_boot_seconds"):
        pod = f", GPU 켜는 {max(1, round(int(est['pod_boot_seconds']) / 60))}분 포함"
    return f"{scenes}장면 × {n}장 = {est.get('images') or scenes * n}장 · 약 {minutes}분{pod}"


def confirm_screen(ctx: UiContext) -> dict:
    draft = _draft(ctx)
    preview = draft.get("preview")
    if not preview:
        return screen("확인", empty_state("info", "먼저 장면을 적어 주세요", button=button("이미지 생성으로", back())))
    blocks = []
    for i, item in enumerate(preview.get("items", [])):
        guard = item.get("guard") or {"ok": True}
        blocks.append(column(
            text_field(f"en:{i}", label=f"장면 {i + 1}", value=str(item.get("english") or ""), multiline=True),
            item.get("translated") and text(f"원문: {item.get('source', '')}", style="body_small", color="text_muted"),
            not guard.get("ok") and text(f"걸린 곳: {guard.get('reason') or '금칙어 검사'}", style="body_small", color="danger"),
            spacing="xs",
        ))
    return screen(
        "확인",
        text("영어로 옮긴 장면이에요. 고칠 곳이 있으면 고친 뒤 제출하세요.", style="body_small", color="text_muted"),
        *blocks,
        card(text("예상", style="label_large", color="accent"),
             text(_estimate_text(draft, preview.get("estimate") or {}), color="on_accent_soft"), variant="tinted"),
        row(button("고치기", back(), variant="outlined", weight=1), button("제출", call("submit"), icon="send", weight=1),
            spacing="sm", width="fill"),
    )


def confirm_submit(ctx: UiContext) -> list:
    draft = _draft(ctx)
    items = (draft.get("preview") or {}).get("items")
    if not items:
        raise UiError("먼저 장면을 적어 주세요")
    prompts = [ctx.text(f"en:{i}") or str(item.get("english") or "") for i, item in enumerate(items)]
    tool, request = _request(ctx, draft, prompts)
    found = _submit(ctx, tool, request)
    _clear_draft(ctx)
    return [toast("만들기 시작했어요"), navigate(f"{ctx.feature}/set", s=found.id)]


# ---- 영상 생성(i2v, 설계 AR-20 2.1 · 계약 4절) ----

CLIP_CHOICES = [("1", "1개"), ("2", "2개"), ("4", "4개")]
VIDEO_FORM_KEYS = ("model", "prompt", "seconds", "n", "advanced", "negative", "seed")


def _video_models(ctx: UiContext) -> list[tuple[tools.Tool, dict]]:
    track = _track(ctx)
    return [(t, m) for t in _video_tools(ctx) for m in t.video_models(track)]


def _source(ctx: UiContext, s, i) -> tuple[StudioSet, tools.Tool, dict]:
    """원본 장: 이 메뉴 트랙의 이미지 세트이고, 지금 볼 수 있고, 그 장이 ok이고 숨김이 아니어야 한다(집주인도)."""
    found = ctx.session.get(StudioSet, _safe_int(s, 0))
    if (found is None or found.track != _track(ctx) or found.status == "deleted" or (found.kind or "image") != "image"
            or not tools.can_view_set(ctx.user, found)):
        raise UiError("영상으로 만들 수 없는 장이에요")
    tool = _tool_of(ctx, found)
    im = next((x for x in _detail(ctx, found, tool).get("images") or [] if x.get("image") == i), None)
    if im is None or im.get("state") != "ok" or im.get("hidden"):
        raise UiError("영상으로 만들 수 없는 장이에요")
    return found, tool, im


def _video_model(ctx: UiContext, draft: dict) -> tuple[tools.Tool, dict]:
    models = _video_models(ctx)
    if not models:
        raise UiError("영상 도구 준비 중이에요")
    if not draft.get("model"):  # 모델이 하나면 폼에 칸이 없다
        return models[0]
    tool, model = _find(models, str(draft["model"]))
    if tool is None:
        raise UiError("모델을 다시 골라 주세요")
    return tool, model


def _video_request(ctx: UiContext, draft: dict, prompt: str) -> tuple[tools.Tool, dict]:
    """폼 값 → (영상 도구, submit 요청). 원본 경로는 서버가 원본 도구 `file`로 받아 data_roots 안인지 본 것만 싣는다."""
    tool, model = _video_model(ctx, draft)
    limits = tool.caps.get("video_limits", {})
    if not prompt:
        raise UiError("움직임을 적어 주세요")
    if len(prompt) > int(limits.get("prompt_chars", 500)):
        raise UiError("움직임 설명이 너무 길어요")
    n = _number(draft.get("n") or "1", int, "후보 수", (1, int(limits.get("per_request", 4))))
    seconds = _number(draft.get("seconds") or model.get("default_seconds") or 5, int, "길이")
    if seconds not in model.get("seconds", [seconds]):
        raise UiError("길이를 다시 골라 주세요")
    src = draft.get("source") or {}
    found, src_tool, im = _source(ctx, src.get("s"), src.get("i"))
    path = _run(_cli(ctx).file, src_tool, found.set_key, im["image"], "original")
    advanced = bool(draft.get("advanced"))
    return tool, {
        "track": _track(ctx),
        "kind": "video",
        "requested_by": f"moonlet:{ctx.user.id}",
        "mode": "i2v",
        "set": None,
        "source": {"tool": src_tool.name, "set": found.set_key, "image": im["image"], "path": str(path)},
        "title": f"{found.title} — 영상"[:200],
        "model": model["name"],
        "seconds": seconds,
        "scenes": [{"prompt": prompt, "n": n}],
        "negative": str(draft.get("negative") or "") if advanced else "",
        "seed": _number(draft.get("seed"), int, "seed", tool.caps.get("advanced", {}).get("seed")) if advanced else None,
    }


def video_form(ctx: UiContext) -> dict:
    """장 상세의 [영상으로 만들기]가 원본(s·i)을 params로 넘긴다. 그냥 열면 입력 중이던 원본을 쓴다."""
    models = _video_models(ctx)
    if not models:
        return _not_ready(ctx)
    draft = _draft(ctx, "video")
    empty = screen("영상 생성", empty_state("image", "기록에서 장을 열고 [영상으로 만들기]를 눌러 주세요",
                                            button=button("기록 열기", navigate(f"{ctx.feature}/history"))))
    if ctx.params.get("s"):
        found, _, im = _source(ctx, ctx.params["s"], ctx.params.get("i", ""))
    elif draft.get("source"):
        try:
            found, _, im = _source(ctx, draft["source"].get("s"), draft["source"].get("i"))
        except UiError:  # 입력 중이던 원본이 그새 지워지거나 숨겨졌다
            return empty
    else:
        return empty
    tool, model = _find(models, str(draft.get("model") or ""))
    if tool is None:
        tool, model = models[0]
    seconds = [(str(s), f"{s}초") for s in model.get("seconds") or [5]]
    per_request = int(tool.caps.get("video_limits", {}).get("per_request", 4))
    advanced = bool(draft.get("advanced"))
    return screen(
        "영상 생성",
        card(image(_link(ctx, found, im["image"], "preview"), width="fill", scale="fit", radius="md", aspect=_aspect(im),
                   description=found.title),
             text(f"첫 장면: {found.title}", style="body_small", color="text_muted", max_lines=1),
             spacing="sm"),
        len(models) > 1 and section("모델"),
        len(models) > 1 and chips("model", [(_key(t, m["name"]), m.get("title") or m["name"]) for t, m in models],
                                  _key(tool, model["name"]), action=call("change")),
        text_field("prompt", label="움직임", value=str(draft.get("prompt") or ""), multiline=True,
                   placeholder="예: 코기가 몸을 털고, 카메라가 천천히 다가가요. 한국어로 적어도 돼요"),
        section("길이"),
        chips("seconds", seconds, str(draft.get("seconds") or model.get("default_seconds") or seconds[-1][0]), style="segmented"),
        section("후보 수"),
        chips("n", [c for c in CLIP_CHOICES if int(c[0]) <= per_request], str(draft.get("n") or "1"), style="segmented"),
        text(f"영상 하나에 약 {int(model.get('seconds_per_clip') or 70)}초 · 소리 없음", style="body_small", color="text_muted"),
        switch("advanced", advanced, label="고급 설정", action=call("change")),
        advanced and text_field("negative", label="빼고 싶은 것(네거티브)", value=str(draft.get("negative") or ""), multiline=True),
        advanced and text_field("seed", label="seed", value=str(draft.get("seed") or ""), keyboard="number"),
        button("다음", call("preview"), icon="chevron_right", width="fill"),
    )


def _video_form_into(ctx: UiContext, draft: dict) -> dict:
    """폼 값만 받는다 — 경로·트랙 같은 다른 칸은 와도 버린다. 원본은 화면 params(s·i)로만."""
    for k in VIDEO_FORM_KEYS:
        if k in ctx.form:
            draft[k] = ctx.form[k] if k == "advanced" else ctx.text(k)
    if ctx.params.get("s"):
        draft["source"] = {"s": ctx.params["s"], "i": ctx.params.get("i", "")}
    return draft


def video_change(ctx: UiContext) -> None:
    _save_draft(ctx, _video_form_into(ctx, _draft(ctx, "video")), "video")


def video_preview(ctx: UiContext) -> list:
    """움직임 설명을 영어로 옮기고(translate — guard 포함), 검사·예상(submit --dry-run)을 받아 확인 화면으로."""
    draft = _video_form_into(ctx, _draft(ctx, "video"))
    draft.pop("preview", None)
    src = draft.get("source") or {}
    _source(ctx, src.get("s"), src.get("i"))  # 쓸 수 없는 원본은 남기지 않는다(폼이 그 원본으로 계속 열리지 않게)
    _save_draft(ctx, draft, "video")
    prompt = str(draft.get("prompt") or "").strip()
    if not prompt:
        raise UiError("움직임을 적어 주세요")
    tool, _ = _video_model(ctx, draft)
    items = _run(_cli(ctx).translate, tool, _track(ctx), [prompt])
    if len(items) != 1:
        raise UiError("영어로 옮기지 못했어요. 영어로 적어 주세요")
    _, request = _video_request(ctx, draft, str(items[0].get("english") or ""))
    estimate = _run(_cli(ctx).submit, tool, request, dry_run=True).get("estimate") or {}
    draft["preview"] = {"items": items, "estimate": estimate}
    _save_draft(ctx, draft, "video")
    return [navigate(f"{ctx.feature}/video/confirm")]


def video_confirm_screen(ctx: UiContext) -> dict:
    draft = _draft(ctx, "video")
    preview = draft.get("preview")
    if not preview or not preview.get("items"):
        return screen("확인", empty_state("info", "먼저 움직임을 적어 주세요", button=button("영상 생성으로", back())))
    item = preview["items"][0]
    guard = item.get("guard") or {"ok": True}
    est = preview.get("estimate") or {}
    minutes = max(1, round(int(est.get("seconds") or 0) / 60))
    pod = ""
    if est.get("pod_state") not in (None, "ready") and est.get("pod_boot_seconds"):
        pod = f", GPU 켜는 {max(1, round(int(est['pod_boot_seconds']) / 60))}분 포함"
    count_ = est.get("images") or draft.get("n") or 1
    return screen(
        "확인",
        text("영어로 옮긴 움직임이에요. 고칠 곳이 있으면 고친 뒤 만드세요.", style="body_small", color="text_muted"),
        text_field("en:0", label="움직임", value=str(item.get("english") or ""), multiline=True),
        item.get("translated") and text(f"원문: {item.get('source', '')}", style="body_small", color="text_muted"),
        not guard.get("ok") and text(f"걸린 곳: {guard.get('reason') or '금칙어 검사'}", style="body_small", color="danger"),
        card(text("예상", style="label_large", color="accent"),
             text(f"영상 {count_}개 · {draft.get('seconds') or 5}초 · 약 {minutes}분{pod}", color="on_accent_soft"),
             variant="tinted"),
        row(button("고치기", back(), variant="outlined", weight=1), button("만들기", call("submit"), icon="send", weight=1),
            spacing="sm", width="fill"),
    )


def video_confirm_submit(ctx: UiContext) -> list:
    draft = _draft(ctx, "video")
    items = (draft.get("preview") or {}).get("items")
    if not items:
        raise UiError("먼저 움직임을 적어 주세요")
    tool, request = _video_request(ctx, draft, ctx.text("en:0") or str(items[0].get("english") or ""))
    found = _submit(ctx, tool, request)
    _clear_draft(ctx, "video")
    return [toast("영상을 만들기 시작했어요"), navigate(f"{ctx.feature}/set", s=found.id)]


# ---- 기록 ----


def history(ctx: UiContext) -> dict:
    menu, family = ctx.feature, _track(ctx) == "sfw"
    scopes = [("mine", "내 기록"), ("shared", "가족 공유")] + ([("all", "전체")] if ctx.user.is_owner else [])
    scope = ctx.params.get("scope", "mine") if family else "all"
    if scope not in dict(scopes):
        scope = "mine"
    q = _visible(ctx)
    if family and scope == "mine":
        q = q.where(StudioSet.owner_id == ctx.user.id)
    elif family and scope == "shared":
        q = q.where(StudioSet.shared.is_(True))
    pool = list(ctx.session.scalars(q.order_by(StudioSet.created_at.desc(), StudioSet.id.desc())))
    recipes = sorted({r.recipe for r in pool if r.recipe})
    models = sorted({r.model for r in pool if r.model})
    recipe, model = ctx.params.get("recipe", ""), ctx.params.get("model", "")
    kind = ctx.params.get("kind", "") if ctx.params.get("kind") in dict(KINDS) else ""
    fav = ctx.params.get("fav") == "1"
    favorites = set(ctx.session.scalars(select(StudioFavorite.set_id).where(StudioFavorite.user_id == ctx.user.id)))
    shown = [r for r in pool if (not recipe or r.recipe == recipe) and (not model or r.model == model)
             and (not kind or (r.kind or "image") == kind) and (not fav or r.id in favorites)]
    pages = max(1, _safe_int(ctx.params.get("pages"), 1))
    page = shown[: pages * PAGE]
    items = []
    for r in page:
        flags = [f for f, on in (("공유됨", r.shared and family), ("진행 중", r.status in ("queued", "running")),
                                 ("앱 밖", r.source == "outside")) if on]
        size = {"video": f"영상 {r.count}개", "shorts": f"쇼츠 · 씬 {r.count}개"}.get(r.kind, f"이미지 {r.count}장")
        bits = [size, r.model, _day(r.created_at), *flags]
        items.append(list_item(r.title, supporting=" · ".join(b for b in bits if b), leading=_thumb(ctx, r, 56),
                               trailing=icon("chevron_right", size="m", color="text_faint"),
                               action=_open(menu, r)))
    return screen(
        "기록",
        family and chips("scope", scopes, scope, action=call("filter"), style="segmented"),
        chips("kind", KINDS, kind, action=call("filter"), style="segmented"),
        recipes and chips("recipe", [("", "모든 레시피")] + [(x, x) for x in recipes], recipe, action=call("filter")),
        models and chips("model", [("", "모든 모델")] + [(x, x) for x in models], model, action=call("filter")),
        switch("fav", fav, label="즐겨찾기한 것만", action=call("filter")),
        items and card(*items, padding="none", spacing="none"),
        not items and empty_state("image", "아직 기록이 없어요"),
        len(shown) > len(page) and button("더 보기", call("more"), variant="outlined", width="fill"),
    )


def _safe_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def history_filter(ctx: UiContext) -> None:
    for k in ("scope", "kind", "recipe", "model"):
        if k in ctx.form:
            ctx.params[k] = ctx.text(k)
    if "fav" in ctx.form:
        ctx.params["fav"] = "1" if ctx.form["fav"] else ""
    ctx.params["pages"] = "1"


def history_more(ctx: UiContext) -> None:
    ctx.params["pages"] = str(_safe_int(ctx.params.get("pages"), 1) + 1)


# ---- 세트 ----


def _gray(label: str, click=None) -> dict:
    return box(text(label, style="label_small", color="text_muted", align="center"), align="center",
               width=TILE, height=TILE, bg="track", radius="sm", click=click)


def _tile(ctx: UiContext, row_: StudioSet, im: dict) -> dict:
    """숨긴 장(노출 판별)은 회색 칸 — 집주인만 눌러 볼 수 있다. 지운 장은 '삭제됨'(링크 없음)."""
    open_ = navigate(f"{ctx.feature}/item", s=row_.id, i=im["image"])
    if im.get("state") != "ok":
        return _gray("삭제됨")
    if im.get("hidden"):
        return _gray("자동으로 숨김" + (" · 보기" if ctx.user.is_owner else ""), click=open_ if ctx.user.is_owner else None)
    thumb = image(_link(ctx, row_, im["image"], "thumb"), width=TILE, height=TILE, scale="crop", radius="sm",
                  click=None if row_.kind == "video" else open_)
    if row_.kind == "video":  # 영상은 포스터 위에 ▶
        return box(thumb, icon("play_arrow", size="l", color="on_accent"), align="center", click=open_)
    return thumb


def _job_card(ctx: UiContext, job: dict | None, edit: bool) -> dict | None:
    if not job:
        return None
    line, value = _job_line(job)
    return card(row(text(line, style="body_medium", weight=1),
                    edit and button("취소", call("cancel", confirm="만들기를 멈출까요? 이미 나온 장은 남아요"), variant="text"),
                    align="center", width="fill"),
                progress(value, variant="linear", width="fill"), spacing="sm")


def _source_item(ctx: UiContext, detail: dict) -> dict | None:
    """영상 세트의 '원본 장' 줄. 원본 세트를 이 메뉴에서 지금 볼 수 있을 때만(지웠거나 남의 비공유 세트면 없음)."""
    src = detail.get("source") or {}
    origin = ctx.session.scalars(select(StudioSet).where(
        StudioSet.tool == str(src.get("tool") or ""), StudioSet.set_key == str(src.get("set") or ""))).first()
    if (origin is None or origin.track != _track(ctx) or origin.status == "deleted"
            or not tools.can_view_set(ctx.user, origin) or not tools.IMAGE_ID.match(str(src.get("image") or ""))):
        return None
    return list_item(origin.title, supporting="이 장에서 시작했어요",
                     leading=image(_link(ctx, origin, src["image"], "thumb"), width=40, height=40, scale="crop", radius="sm"),
                     trailing=icon("chevron_right", size="m", color="text_faint"),
                     action=navigate(f"{ctx.feature}/item", s=origin.id, i=src["image"]))


def _video_set_screen(ctx: UiContext, found: StudioSet, detail: dict, job: dict | None) -> dict:
    """영상 세트: 포스터 격자 · [이어서 더 뽑기](more) · [전부 다시](redo) · 원본 장. 장면별 더 뽑기·설정 복사는 없다."""
    edit = _can_edit(ctx, found)
    prompt = next((s.get("prompt") for s in detail.get("scenes") or [] if s.get("prompt")), "")
    size = detail.get("size") or [None, None]
    settings = [f"모델 {detail.get('model') or '-'}", detail.get("seconds") and f"{detail['seconds']}초",
                size[0] and f"{size[0]}×{size[1]}", detail.get("fps") and f"{detail['fps']}fps"]
    source = _source_item(ctx, detail)
    return screen(
        found.title,
        _job_card(ctx, job, edit),
        card(text(" · ".join(s for s in settings if s), style="body_small"),
             text(f"{_day(found.created_at)} · 영상 {found.count}개" + (" · 앱 밖에서 만듦" if found.source == "outside" else ""),
                  style="body_small", color="text_muted"),
             spacing="xs"),
        found.track == "sfw" and edit and switch("shared", found.shared, label="가족에게 공유", action=call("share")),
        not detail.get("legacy") and row(
            edit and button("이어서 더 뽑기", call("more"), variant="tonal"),
            button("전부 다시", call("redo"), variant="outlined"),
            spacing="sm", wrap=True,
        ),
        section("움직임"),
        prompt and text(prompt, style="body_small", color="text_muted", max_lines=3),
        row(*(_tile(ctx, found, im) for im in detail.get("images") or []), spacing="sm", wrap=True),
        source and section("원본 장"),
        source and card(source, padding="none"),
        edit and button("세트 지우기", call("delete", confirm="이 세트를 지울까요? 30일 안에는 되살릴 수 있어요"), variant="danger", icon="delete"),
        topics=[ctx.feature, f"studio:set:{found.id}"],
    )


def set_screen(ctx: UiContext) -> dict:
    found = _row(ctx)
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    edit = _can_edit(ctx, found)
    job = next((j for j in _run(_cli(ctx).active_jobs, tool) if j.get("set") == found.set_key), None)
    if found.kind == "video":
        return _video_set_screen(ctx, found, detail, job)
    images = detail.get("images") or []
    scenes = detail.get("scenes") or []
    if not scenes and images:  # 옛 기록(legacy)은 장면 없이 장만
        scenes = [{"index": None, "prompt": ""}]
    seeds = sorted({im.get("seed") for im in images if im.get("seed") is not None})
    size = detail.get("size") or [None, None]
    settings = [f"모델 {detail.get('model') or '-'}", size[0] and f"{size[0]}×{size[1]}", detail.get("recipe") and f"레시피 {detail['recipe']}",
                seeds and (f"seed {seeds[0]}" if len(seeds) == 1 else f"seed {seeds[0]}~{seeds[-1]}")]
    blocks = []
    for scene in scenes:
        mine = [im for im in images if scene["index"] is None or im.get("scene") == scene["index"]]
        blocks.append(column(
            section(f"장면 {scene['index']}" if scene["index"] else "장"),
            scene.get("prompt") and text(scene["prompt"], style="body_small", color="text_muted", max_lines=2),
            row(*(_tile(ctx, found, im) for im in mine), spacing="sm", wrap=True),
            edit and scene["index"] and not detail.get("legacy") and button(
                "이 장면만 더", call("scene_more", scene=scene["index"]), variant="text", icon="add"),
            spacing="sm",
        ))
    return screen(
        found.title,
        _job_card(ctx, job, edit),
        card(text(" · ".join(s for s in settings if s), style="body_small"),
             text(f"{_day(found.created_at)} · 이미지 {found.count}장" + (" · 앱 밖에서 만듦" if found.source == "outside" else ""),
                  style="body_small", color="text_muted"),
             spacing="xs"),
        found.track == "sfw" and edit and switch("shared", found.shared, label="가족에게 공유", action=call("share")),
        not detail.get("legacy") and row(
            edit and button("이어서 더 뽑기", call("more"), variant="tonal"),
            button("전부 다시", call("redo"), variant="outlined"),
            button("설정 복사해 새로 만들기", call("copy"), variant="outlined"),
            spacing="sm", wrap=True,
        ),
        *blocks,
        edit and button("세트 지우기", call("delete", confirm="이 세트를 지울까요? 30일 안에는 되살릴 수 있어요"), variant="danger", icon="delete"),
        topics=[ctx.feature, f"studio:set:{found.id}"],
    )


def _redo_request(ctx: UiContext, found: StudioSet, detail: dict, mode: str, scene: int | None = None) -> dict:
    """세트의 설정 그대로 요청을 만든다(이미 영어 프롬프트라 옮기지 않는다). 장면마다 장 수는 그 장면에 있던 만큼."""
    images = [im for im in detail.get("images") or [] if im.get("state") == "ok"]
    scenes = [s for s in detail.get("scenes") or [] if scene is None or s.get("index") == scene]
    if not scenes:
        raise UiError("장면이 없는 기록이에요")
    limit = int(_tool_of(ctx, found).caps.get("limits", {}).get("per_scene", 8))
    size = detail.get("size") or [None, None]
    if detail.get("recipe") and _track(ctx) == "sfw":
        tool = _tool_of(ctx, found)
        if not any(r.get("name") == detail["recipe"] for t, r in _recipes(ctx, [tool])):
            raise UiError("이 메뉴에서 쓸 수 없는 레시피예요")
    return {
        "track": _track(ctx), "kind": "image", "requested_by": f"moonlet:{ctx.user.id}", "mode": mode,
        "set": found.set_key if mode in ("more", "scene_more") else None, "source": None,
        "title": found.title, "recipe": detail.get("recipe"), "variant": detail.get("variant"), "model": detail.get("model"),
        "size": f"{size[0]}x{size[1]}" if size[0] else None,
        "scenes": [{"prompt": s.get("prompt") or "",
                    "n": max(1, min(limit, sum(1 for im in images if im.get("scene") == s.get("index"))))} for s in scenes],
        "negative": detail.get("negative") or "", "seed": None, "steps": detail.get("steps"), "cfg": detail.get("cfg"),
    }


def _video_redo_request(ctx: UiContext, tool: tools.Tool, found: StudioSet, detail: dict, mode: str) -> dict:
    """영상 세트의 more·redo: 설명·길이·모델 그대로. 원본은 도구가 세트에 복사해 둔 것을 쓴다(source 없음, 계약 4.3)."""
    if not tool.video_models(_track(ctx)):
        raise UiError("영상 도구 준비 중이에요")
    prompt = next((s.get("prompt") for s in detail.get("scenes") or [] if s.get("prompt")), "")
    if not prompt:
        raise UiError("움직임 설명이 없는 기록이에요")
    limit = int(tool.caps.get("video_limits", {}).get("per_request", 4))
    clips = sum(1 for im in detail.get("images") or [] if im.get("state") == "ok")
    return {
        "track": _track(ctx), "kind": "video", "requested_by": f"moonlet:{ctx.user.id}", "mode": mode,
        "set": found.set_key if mode == "more" else None, "source": None, "title": found.title,
        "model": detail.get("model"), "seconds": detail.get("seconds"),
        "scenes": [{"prompt": prompt, "n": max(1, min(limit, clips))}],
        "negative": detail.get("negative") or "", "seed": None,
    }


def _set_submit(ctx: UiContext, mode: str) -> list:
    found = _row(ctx)
    if mode in ("more", "scene_more") and not _can_edit(ctx, found):
        raise UiError("만든 사람만 이 세트에 더 뽑을 수 있어요")
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    if found.kind == "video":
        if mode not in ("more", "redo"):
            raise UiError("영상 세트에는 쓸 수 없어요")
        out = _submit(ctx, tool, _video_redo_request(ctx, tool, found, detail, mode))
        return ([toast("더 뽑기 시작했어요"), {"type": "reload"}] if out.id == found.id
                else [toast("새 세트로 만들기 시작했어요"), navigate(f"{ctx.feature}/set", s=out.id)])
    scene = _safe_int(ctx.arg("scene"), 0) or None if mode == "scene_more" else None
    if mode == "scene_more" and scene is None:
        raise UiError("잘못된 요청입니다")
    out = _submit(ctx, tool, _redo_request(ctx, found, detail, mode, scene))
    if out.id == found.id:
        return [toast("더 뽑기 시작했어요"), {"type": "reload"}]
    return [toast("새 세트로 만들기 시작했어요"), navigate(f"{ctx.feature}/set", s=out.id)]


def set_copy(ctx: UiContext) -> list:
    """설정을 폼에 채워 이미지 생성 화면으로(새 세트)."""
    found = _row(ctx)
    if found.kind == "video":
        raise UiError("영상 세트에는 쓸 수 없어요")
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    size = detail.get("size") or [None, None]
    named = next((s["name"] for s in tool.caps.get("sizes", []) if [s.get("width"), s.get("height")] == list(size)), "")
    recipe = detail.get("recipe")
    allowed = recipe and any(r.get("name") == recipe for _, r in _recipes(ctx, [tool]))
    _save_draft(ctx, {
        "recipe": _key(tool, recipe) if allowed else "", "variant": detail.get("variant") or "",
        "model": _key(tool, detail.get("model") or ""), "size": named,
        "scenes": "\n".join(s.get("prompt") or "" for s in detail.get("scenes") or []),
        "n": "4", "title": found.title,
    })
    return [navigate(f"{ctx.feature}/image")]


def set_share(ctx: UiContext, kinds: tuple[str, ...] = SET_KINDS) -> None:
    found = _row(ctx, kinds)
    if found.track != "sfw" or not _can_edit(ctx, found):
        raise UiError("만든 사람만 공유를 바꿀 수 있어요")
    found.shared = bool(ctx.form.get("shared"))
    found.shared_at = utcnow() if found.shared else None
    ctx.session.commit()
    ctx.invalidate(ctx.feature, f"studio:set:{found.id}")


def set_cancel(ctx: UiContext, kinds: tuple[str, ...] = SET_KINDS) -> list:
    found = _row(ctx, kinds)
    if not _can_edit(ctx, found):
        raise UiError("만든 사람만 멈출 수 있어요")
    tool = _tool_of(ctx, found)
    job = next((j for j in _run(_cli(ctx).active_jobs, tool) if j.get("set") == found.set_key), None)
    if job is None:
        raise UiError("이미 끝난 작업이에요")
    _run(_cli(ctx).cancel, tool, str(job.get("job")))
    ctx.invalidate(ctx.feature, f"studio:set:{found.id}")
    return [toast("멈췄어요"), {"type": "reload"}]


def set_delete(ctx: UiContext, kinds: tuple[str, ...] = SET_KINDS) -> list:
    found = _row(ctx, kinds)
    if not _can_edit(ctx, found):
        raise UiError("만든 사람만 지울 수 있어요")
    _run(_cli(ctx).delete, _tool_of(ctx, found), found.set_key)
    found.status, found.updated_at = "deleted", utcnow()
    ctx.session.commit()
    ctx.invalidate(ctx.feature)
    return [toast("지웠어요"), back()]


# ---- 장 상세 ----


def _image_of(ctx: UiContext, detail: dict) -> tuple[int, dict]:
    images = detail.get("images") or []
    i = ctx.params.get("i", "")
    index = next((n for n, im in enumerate(images) if im.get("image") == i), None)
    if index is None:
        raise UiError("없는 장이에요")
    return index, images[index]


def item_screen(ctx: UiContext) -> dict:
    found = _row(ctx)
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    index, im = _image_of(ctx, detail)
    if im.get("state") != "ok":
        return screen("장", empty_state("delete", "삭제된 장이에요"))
    if im.get("hidden") and not ctx.user.is_owner:
        return screen("장", empty_state("block", "자동으로 숨긴 장이에요"))
    images = [x for x in detail.get("images") or [] if x.get("state") == "ok" and (ctx.user.is_owner or not x.get("hidden"))]
    pos = next(n for n, x in enumerate(images) if x["image"] == im["image"])
    prompt = next((s.get("prompt") for s in detail.get("scenes") or [] if s.get("index") == im.get("scene")), "")
    fav = ctx.session.get(StudioFavorite, (ctx.user.id, found.id, im["image"])) is not None
    edit = _can_edit(ctx, found)
    nav = lambda x: navigate(f"{ctx.feature}/item", s=found.id, i=x["image"])  # noqa: E731
    is_video = found.kind == "video"
    if is_video:  # 앱 렌더러 4(Android)는 앱 안에서 재생, 그 밖은 fallback(포스터 → 브라우저)
        media = video(_link(ctx, found, im["image"], "original"), _link(ctx, found, im["image"], "preview"),
                      aspect=_aspect(im), description=f"{found.title} ({pos + 1}/{len(images)})", width="fill", radius="md")
    else:
        media = image(_link(ctx, found, im["image"], "preview"), width="fill", scale="fit", radius="md", aspect=_aspect(im))
    remake = [] if is_video else [
        *([] if detail.get("legacy") else [button("이 seed로 변형", call("variant"), variant="tonal"),
                                           button("크기 바꿔 다시", call("resize"), variant="tonal")]),
        # 숨긴 장(노출 판별)은 집주인이라도 영상 원본이 될 수 없다
        *([button("영상으로 만들기", navigate(f"{ctx.feature}/video", s=found.id, i=im["image"]), variant="tonal",
                  icon="play_arrow")] if not im.get("hidden") and _video_tools(ctx) else []),
        # 비공개 메뉴만: 캐릭터 재료로 담는다(숨긴 장도 — 비공개라 판별과 상관없음, 설계 AR-23 2.2)
        *([button("캐릭터 재료에 담기", call("basket"), variant="tonal", icon="person")] if _character_tools(ctx) else []),
    ]
    return screen(
        f"{pos + 1} / {len(images)}",
        im.get("hidden") and text("자동으로 숨긴 장이에요(집주인에게만 보여요)", style="body_small", color="danger"),
        media,
        prompt and text(prompt, style="body_small"),
        text(" · ".join(x for x in (im.get("seed") is not None and f"seed {im['seed']}",
                                    im.get("width") and f"{im['width']}×{im['height']}",
                                    im.get("seconds") and f"{float(im['seconds']):.1f}초") if x),
             style="body_small", color="text_muted"),
        row(
            button("이전", nav(images[pos - 1]), variant="text", enabled=pos > 0),
            button("원본 열기", open_url(_link(ctx, found, im["image"], "original")), variant="outlined", icon="open_in_new"),
            button("다음", nav(images[pos + 1]) if pos + 1 < len(images) else navigate(f"{ctx.feature}/item", s=found.id, i=im["image"]),
                   variant="text", enabled=pos + 1 < len(images)),
            spacing="sm", wrap=True,
        ),
        remake and row(*remake, spacing="sm", wrap=True),
        edit and button("이 영상 지우기" if is_video else "이 장 지우기",
                        call("delete", confirm="이 영상을 지울까요?" if is_video else "이 장을 지울까요?"), variant="danger", icon="delete"),
        actions=[icon_button("favorite" if fav else "star", call("favorite"), description="즐겨찾기",
                             color="accent" if fav else "text_faint")],
        topics=[ctx.feature, f"studio:set:{found.id}"],
    )


def _aspect(im: dict) -> float | None:
    w, h = im.get("width"), im.get("height")
    return round(w / h, 4) if w and h else None


def item_favorite(ctx: UiContext) -> None:
    found = _row(ctx)
    i = ctx.params.get("i", "")
    if not tools.IMAGE_ID.match(i):
        raise UiError("없는 장이에요")
    current = ctx.session.get(StudioFavorite, (ctx.user.id, found.id, i))
    if current is None:
        ctx.session.add(StudioFavorite(user_id=ctx.user.id, set_id=found.id, image=i))
    else:
        ctx.session.delete(current)
    ctx.session.commit()


def item_delete(ctx: UiContext) -> list:
    found = _row(ctx)
    if not _can_edit(ctx, found):
        raise UiError("만든 사람만 지울 수 있어요")
    tool = _tool_of(ctx, found)
    _, im = _image_of(ctx, _detail(ctx, found, tool))
    _run(_cli(ctx).delete, tool, found.set_key, im["image"])
    ctx.invalidate(ctx.feature, f"studio:set:{found.id}")
    return [toast("지웠어요"), back()]


def item_redo(ctx: UiContext, mode: str) -> list:
    """[이 seed로 변형]·[크기 바꿔 다시]: 고른 장의 seed를 고정해 폼에 채우고 이미지 생성 화면으로."""
    found = _row(ctx)
    if found.kind == "video":
        raise UiError("영상에는 쓸 수 없어요")
    tool = _tool_of(ctx, found)
    detail = _detail(ctx, found, tool)
    _, im = _image_of(ctx, detail)
    if im.get("hidden") and not ctx.user.is_owner:
        raise UiError("자동으로 숨긴 장이에요")
    prompt = next((s.get("prompt") for s in detail.get("scenes") or [] if s.get("index") == im.get("scene")), "")
    named = next((s["name"] for s in tool.caps.get("sizes", [])
                  if (s.get("width"), s.get("height")) == (im.get("width"), im.get("height"))), "")
    _save_draft(ctx, {
        "mode": mode, "source": {"set": found.set_key, "image": im["image"]}, "fixed_seed": im.get("seed"),
        "model": _key(tool, detail.get("model") or ""), "size": named, "scenes": prompt or "", "n": "1", "title": found.title,
    })
    return [navigate(f"{ctx.feature}/image")]


# ---- 등록: 두 메뉴에 같은 화면 ----

for _menu in MENUS:
    ui_screen(_menu)(studio_home)
    ui_action(_menu, "pod_up")(lambda ctx: pod_action(ctx, "up"))
    ui_action(_menu, "pod_down")(lambda ctx: pod_action(ctx, "down"))
    ui_screen(f"{_menu}/image")(image_form)
    ui_action(f"{_menu}/image", "change")(form_change)
    ui_action(f"{_menu}/image", "preview")(form_preview)
    ui_screen(f"{_menu}/image/confirm")(confirm_screen)
    ui_action(f"{_menu}/image/confirm", "submit")(confirm_submit)
    ui_screen(f"{_menu}/video")(video_form)
    ui_action(f"{_menu}/video", "change")(video_change)
    ui_action(f"{_menu}/video", "preview")(video_preview)
    ui_screen(f"{_menu}/video/confirm")(video_confirm_screen)
    ui_action(f"{_menu}/video/confirm", "submit")(video_confirm_submit)
    ui_screen(f"{_menu}/history")(history)
    ui_action(f"{_menu}/history", "filter")(history_filter)
    ui_action(f"{_menu}/history", "more")(history_more)
    ui_screen(f"{_menu}/set")(set_screen)
    ui_action(f"{_menu}/set", "more")(lambda ctx: _set_submit(ctx, "more"))
    ui_action(f"{_menu}/set", "redo")(lambda ctx: _set_submit(ctx, "redo"))
    ui_action(f"{_menu}/set", "scene_more")(lambda ctx: _set_submit(ctx, "scene_more"))
    ui_action(f"{_menu}/set", "copy")(set_copy)
    ui_action(f"{_menu}/set", "share")(set_share)
    ui_action(f"{_menu}/set", "cancel")(set_cancel)
    ui_action(f"{_menu}/set", "delete")(set_delete)
    ui_screen(f"{_menu}/item")(item_screen)
    ui_action(f"{_menu}/item", "favorite")(item_favorite)
    ui_action(f"{_menu}/item", "delete")(item_delete)
    ui_action(f"{_menu}/item", "variant")(lambda ctx: item_redo(ctx, "variant"))
    ui_action(f"{_menu}/item", "resize")(lambda ctx: item_redo(ctx, "resize"))
