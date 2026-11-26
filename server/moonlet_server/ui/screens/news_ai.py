"""브리핑 ⋮ "기사 모음 AI" — 집주인이 기사 모음에 쓸 에이전트·모델·노력을 고른다(집주인 지시 LEADER-1101 6, UX-322 · 결정 UP-340 C · UP-341 B).

  news/ai         위 세 줄이 전체, 아래 네 줄은 다르게 할 단계만(누르면 그 단계의 시트). 고르면 바로 저장하고 다음 회차부터 쓴다
  news/ai/models  OpenRouter 모델 고르기 — 그리핀 "모델 고르기"와 같은 꼴(cc.model_list_nodes). st = 단계(없으면 전체)
집주인만(화면·액션 모두 is_owner). 값은 news/ai_choice.py(ai.json). 모델·노력 목록은 엔진 /v1/backends(그리핀 cc.model_choices)에서 받되,
회차는 엔진 없이 돈다. 엔진이 꺼져 목록을 못 받으면 지금 값만 보인다.
"""

import shlex
import time
import tomllib
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from ...cc import EngineError, EngineOff
from ...news import ai_choice
from ...news import feed as news_feed
from ...news.ai import child_env, scratch, spawn
from ...news.config import config_path, load_config
from ...news.models import NewsRun
from ...news.scheduler import KST, next_start
from ..nodes import back, call, card, icon, list_item, navigate, reload, row, screen, section, sheet, text, toast
from ..registry import UiContext, UiError, ui_action, ui_screen
from . import cc as cc_ui
from .news import MIN_RENDERER, _old_app

ROUTE = "news/ai"
MODELS_ROUTE = "news/ai/models"
STAGE_TITLES = {**ai_choice.STAGES, "cluster": "묶기 · 점수"}
AGENT_NOTES = {"claude": "구독", "codex": "구독", "kimi": "구독", "grok": "구독 · 노력 낮음·중간만", "openrouter": "쓴 만큼 요금이 따로 나가요"}
NO_LIST = "목록을 받지 못했어요. 잠시 뒤 다시 열어 주세요"
GROK_LIST_TTL, GROK_FAIL_TTL = 600.0, 60.0
_grok: dict = {}  # `grok models`를 잠깐 기억한다(화면을 다시 그릴 때마다 부르지 않게): {"at", "ttl", "models"}


def _owner(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있습니다")


def _settings(ctx: UiContext):
    return ctx.app.state.settings


def _cfg(ctx: UiContext) -> dict:
    return load_config(config_path(_settings(ctx)))


def _load(ctx: UiContext) -> dict:
    return ai_choice.load(ai_choice.ai_path(_settings(ctx)))


def next_round(cfg: dict, now: datetime | None = None) -> str:
    """지금 고른 값이 처음 쓰일 회차 시각("19:00") — 회차는 시각보다 먼저 시작하니, 이미 시작한 회차는 건너뛴다."""
    at = next_start(now or datetime.now(KST), cfg)
    return f"{at.astimezone(KST) + timedelta(minutes=cfg['lead_minutes']):%H:00}"


# ---- 고를 수 있는 것 ----


def _grok_models(bin: str) -> list[str]:
    """`grok models`의 모델 id(기본이 맨 앞이 아닐 수 있다). 못 받으면 빈 목록(기본만)."""
    if _grok and time.monotonic() - _grok["at"] < _grok["ttl"]:
        return _grok["models"]
    models: list[str] = []
    try:
        with scratch() as (cwd, _):
            code, out, _err = spawn([*shlex.split(bin), "models"], None, cwd, child_env(), 8.0)
        for line in out.splitlines() if code == 0 else []:
            words = line.split()
            if len(words) >= 2 and words[0] in ("*", "-") and ai_choice.SAFE.fullmatch(words[1]):
                models.append(words[1])
    except Exception:  # 없는 CLI·시간 초과 — 기본만 보인다
        models = []
    _grok.update(at=time.monotonic(), ttl=GROK_LIST_TTL if models else GROK_FAIL_TTL, models=models)
    return models


def _kimi_efforts(path: str) -> tuple[str | None, dict[str, list[str]]]:
    """(기본 모델 별칭, 별칭 → 받는 노력). `[models]` 칸의 support_efforts만 읽는다."""
    try:
        raw = tomllib.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, {}
    models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    return raw.get("default_model"), {k: [str(e) for e in m.get("support_efforts") or []] for k, m in models.items() if isinstance(m, dict)}


def _backends(ctx: UiContext) -> list[dict]:
    try:
        return cc_ui._backends(ctx)
    except EngineOff:
        return []


def choices(ctx: UiContext, agent: str, backends: list[dict]) -> list[dict] | None:
    """그 에이전트에서 고를 모델 줄(id "" = 기본 · 이름 · 설명 · 받는 노력 · 기본 노력). None = 목록을 못 받음, [] = 찾기 화면(OpenRouter)."""
    if agent == "openrouter":
        return []
    if agent == "grok":
        listed = _grok_models(_settings(ctx).news_grok_bin)
        return [{"id": m, "name": m or "기본", "note": None if m else "grok CLI 기본값", "efforts": list(ai_choice.GROK_EFFORTS)} for m in ["", *listed]]
    b = next((x for x in backends if x["name"] == agent), cc_ui.CLAUDE_BACKEND if agent == "claude" else None)
    rows = cc_ui.model_choices(b) if b else None
    if rows is None:
        return None
    if agent == "claude":  # 기본 모델은 구성 파일 것이라 엔진이 배운 기본(대화 모델·노력)을 쓰지 않는다
        return [{"id": c["id"], "name": c["name"], "note": cc_ui.MODEL_NOTES.get(c["id"]) if c["id"] else None,
                 "efforts": ["", *ai_choice.CLAUDE_EFFORTS]} for c in rows]
    if agent == "kimi":
        default, efforts = _kimi_efforts(_settings(ctx).news_kimi_config)
        return [{**c, "efforts": ["", *efforts.get(c["id"] or default or b.get("default_model"), [])]} for c in rows]
    default = next((c for c in rows if c["id"] and c["id"] == b.get("default_model")), None)  # 기본이 풀린 모델이 받는 단계만
    return [{**c, "efforts": default["efforts"]} if not c["id"] and default else c for c in rows]


def _row_of(rows: list[dict] | None, model: str) -> dict:
    return next((c for c in rows or [] if c["id"] == model), {"id": model, "name": cc_ui.short_model(model) or "기본", "efforts": []})


def _fit(agent: str, effort: str, row_: dict) -> str:
    """모델을 바꿨을 때의 노력 — 그 모델이 안 받으면 기본(grok은 낮음)."""
    return effort if effort in row_["efforts"] else ai_choice.fresh(agent)["effort"]


# ---- 글 ----


def claude_default(models: dict, stage: str | None) -> str:
    """Claude 기본 모델 글 — 단계면 "haiku", 전체면 "묶기 haiku · 나머지 sonnet"(가장 많은 모델이 나머지)."""
    if stage:
        return ai_choice.claude_model(models, stage)
    each = {s: ai_choice.claude_model(models, s) for s in ai_choice.STAGES}
    most = Counter(each.values()).most_common(1)[0][0]
    odd = [f"{ai_choice.STAGES[s]} {m}" for s, m in each.items() if m != most]
    return " · ".join([*odd, f"나머지 {most}"]) if odd else most


def effort_label(effort: str) -> str:
    return cc_ui.EFFORT_LABELS.get(effort, effort)


def menu_line(ctx: UiContext) -> str:
    """⋮ 줄: "Claude Code · 노력 기본 · 단계 1개 따로 · 모델 기본". 엔진에 묻지 않는다(피드가 느려지지 않게).
    길이가 들쭉날쭉한 모델 이름을 맨 끝에 둬, 두 줄에서 잘려도 노력·단계는 보이게 한다(DV-2166). OpenRouter엔 노력이 없다."""
    conf = _load(ctx)
    v, n = conf["all"], len(conf["stages"])
    parts = [ai_choice.AGENTS[v["agent"]],
             None if v["agent"] == "openrouter" else f"노력 {effort_label(v['effort'])}",
             f"단계 {n}개 따로" if n else None,
             f"모델 {cc_ui.short_model(v['model']) or '기본'}"]
    return " · ".join(x for x in parts if x)


def _stage_line(conf: dict, stage: str, models: dict) -> str:
    if stage not in conf["stages"]:
        return "전체와 같이"
    v = conf["stages"][stage]
    model = cc_ui.short_model(v["model"]) or (claude_default(models, stage) if v["agent"] == "claude" else "모델 기본")
    effort = None if v["agent"] == "openrouter" else effort_label(v["effort"]) if v["effort"] else "노력 기본"
    return " · ".join(x for x in (ai_choice.AGENTS[v["agent"]], model, effort) if x)


def _model_text(ctx: UiContext, v: dict, stage: str | None, rows: list[dict] | None, models: dict) -> str:
    if v["model"]:
        return _row_of(rows, v["model"])["name"]
    if v["agent"] == "claude":
        return f"기본 · {claude_default(models, stage)}"
    known = cc_ui.short_model(_settings(ctx).news_openrouter_model) if v["agent"] == "openrouter" else _row_of(rows, "").get("resolved")
    return f"기본 · {known}" if known else "기본"


def money(usd: float) -> str:
    return f"${usd:.2f}" if usd >= 0.01 else f"${usd:.4f}"


def _short(agent: str, model: str) -> str:
    """회차 기록의 모델 → 짧은 이름(claude-haiku-5-5 → haiku, vendor/model → model). 빈 글이면 기본."""
    if agent == "claude":
        for alias, _ in cc_ui.MODELS:
            if alias and alias in model:
                return alias
    return cc_ui.short_model(model) or "기본"


def last_line(ctx: UiContext) -> str | None:
    """지난 회차 한 줄: "지난 15:00 회차: Claude Code · haiku·sonnet · 2분 9초 · 요금 $0.03". 실패면 까닭, 값을 안 적은 옛 회차는 시각·걸린 시간만."""
    with ctx.app.state.db.open() as s:
        run = s.scalars(select(NewsRun).where(NewsRun.status != "running").order_by(NewsRun.slot_at.desc()).limit(1)).first()
        if run is None:
            return None
        st = run.stats or {}
        head = f"지난 {news_feed.slot_label(run.slot_at)} 회차"
        if run.status != "ok":
            return f"{head}: {news_feed.fail_text(run)}"
    by: dict[str, list[str]] = {}
    for stage in ai_choice.STAGES:
        u = (st.get("ai") or {}).get(stage)
        if u:
            name = _short(u.get("agent"), u.get("model") or "")
            names = by.setdefault(u.get("agent"), [])
            if name not in names:
                names.append(name)
    used = ", ".join(f"{ai_choice.AGENTS.get(a, a)} · {'·'.join(names)}" for a, names in by.items())
    sec = round(st["seconds"]) if st.get("seconds") else None
    took = sec is not None and (f"{sec // 60}분 {sec % 60}초" if sec >= 60 else f"{sec}초")
    cost = st.get("ai_cost_usd") and f"요금 {money(st['ai_cost_usd'])}"
    tail = " · ".join(x for x in (used, took, cost) if x)
    return f"{head}: {tail}" if tail else head


# ---- 시트 ----


def _arrow():
    return icon("chevron_right", color="text_muted")


def _check(on: bool):
    return icon("check", color="accent") if on else None


def _value(label: str, more: bool = True):
    shown = text(label, style="body_medium", color="text_muted")
    return row(shown, _arrow(), spacing="xs", align="center") if more else shown


def _agent_sheet(st: str, now: str) -> dict:
    def pick(agent: str) -> dict:
        ask = "OpenRouter는 회차마다 쓴 만큼 요금이 따로 나가요. 기사 모음에 쓸까요?" if agent == "openrouter" and agent != now else None
        return call("agent", confirm=ask, st=st, agent=agent)
    return sheet(
        "에이전트",
        card(*[list_item(name, supporting=AGENT_NOTES[a], trailing=_check(a == now), action=pick(a)) for a, name in ai_choice.AGENTS.items()],
             padding="none", spacing="none"),
        text("에이전트마다 점수를 매기는 버릇이 달라 카드 수가 달라질 수 있어요.", style="body_small", color="text_muted"),
    )


def _model_sheet(st: str, v: dict, rows: list[dict], models: dict) -> dict:
    shown = rows if v["model"] in {c["id"] for c in rows} else [*rows, _row_of(rows, v["model"])]

    def note(c: dict) -> str | None:
        return claude_default(models, st or None) if v["agent"] == "claude" and not c["id"] else c.get("note")
    return sheet("모델", card(*[
        list_item(c["name"], supporting=note(c) or None, trailing=_check(c["id"] == v["model"]), action=call("model", st=st, model=c["id"]))
        for c in shown], padding="none", spacing="none"))


def _effort_sheet(st: str, v: dict, cur: dict) -> dict:
    default = cur.get("effort_default")
    base = (f"지금 {effort_label(default)} · " if default else "") + "모델마다 정해진 기본값"
    return sheet(
        "노력(생각 깊이)",
        card(*[list_item(effort_label(e), supporting=None if e else base, trailing=_check(e == v["effort"]), action=call("effort", st=st, effort=e))
               for e in cur["efforts"]], padding="none", spacing="none"),
        text("높일수록 오래 걸려요. 한 번에 7분을 넘으면 그 회차를 못 만들어요.", style="body_small", color="text_muted"),
    )


def _three(ctx: UiContext, st: str, v: dict, backends: list[dict], models: dict) -> list:
    """에이전트·모델·노력 세 줄(카드 하나)과, 목록을 못 받았으면 그 한 줄. st = 단계("" = 전체)."""
    rows = choices(ctx, v["agent"], backends)
    if v["agent"] == "openrouter":
        pick_model = navigate(MODELS_ROUTE, **({"st": st} if st else {}))
    else:
        pick_model = rows and _model_sheet(st, v, rows, models)
    cur = _row_of(rows, v["model"])
    if rows is None:
        effort = list_item("노력", trailing=_value(effort_label(v["effort"]), more=False))
    elif len(cur["efforts"]) > 1:
        effort = list_item("노력", trailing=_value(effort_label(v["effort"])), action=_effort_sheet(st, v, cur))
    else:
        effort = list_item("노력", supporting="이 에이전트에서는 못 바꿔요")
    return [
        card(list_item("에이전트", trailing=_value(ai_choice.AGENTS[v["agent"]]), action=_agent_sheet(st, v["agent"])),
             list_item("모델", supporting=_model_text(ctx, v, st or None, rows, models), trailing=_arrow() if pick_model else None,
                       action=pick_model or None),
             effort, padding="none", spacing="none"),
        rows is None and text(NO_LIST, style="body_small", color="text_muted"),
    ]


def _stage_sheet(ctx: UiContext, conf: dict, stage: str, backends: list[dict], models: dict) -> dict:
    same = stage not in conf["stages"]
    return sheet(STAGE_TITLES[stage],
                 card(list_item("전체와 같이", trailing=_check(same), action=call("same", st=stage)), padding="none", spacing="none"),
                 *_three(ctx, stage, ai_choice.of(conf, stage), backends, models))


# ---- 화면 ----


@ui_screen(ROUTE)
def ai_screen(ctx: UiContext) -> dict:
    _owner(ctx)
    if ctx.client_version < MIN_RENDERER:
        return _old_app()
    cfg, conf, backends = _cfg(ctx), _load(ctx), _backends(ctx)
    models = cfg.get("models") or {}
    last = last_line(ctx)
    return screen(
        "기사 모음 AI",
        section("전체"),
        *_three(ctx, "", conf["all"], backends, models),
        section("단계마다 다르게"),
        card(*[list_item(title, supporting=_stage_line(conf, stage, models), trailing=_arrow(), action=_stage_sheet(ctx, conf, stage, backends, models))
               for stage, title in STAGE_TITLES.items()], padding="none", spacing="none"),
        text(f"다음 회차({next_round(cfg)})부터 적용돼요.", style="body_small", color="text_muted"),
        last and text(last, style="body_small", color="text_muted"),
        bg="bg_grouped",
    )


def _stage(raw) -> str | None:
    st = str(raw or "")
    if st and st not in ai_choice.STAGES:
        raise UiError("잘못된 요청입니다")
    return st or None


def _save(ctx: UiContext, st: str | None, value: dict | None, said: str) -> dict:
    """저장하고 알림 하나. 단계에서 하나를 고르면(전체와 같이였어도) 세 값이 그 단계 것이 된다."""
    ai_choice.update(ai_choice.ai_path(_settings(ctx)), st, value)
    return toast(f"다음 회차({next_round(_cfg(ctx))})부터 {said}")


@ui_action(ROUTE, "agent")
def set_agent(ctx: UiContext) -> list:
    _owner(ctx)
    st, agent = _stage(ctx.arg("st")), str(ctx.arg("agent") or "")
    if agent not in ai_choice.AGENTS:
        raise UiError("모르는 에이전트예요")
    v = ai_choice.of(_load(ctx), st)
    value = dict(v) if v["agent"] == agent else ai_choice.fresh(agent)  # 같은 것을 다시 고르면 모델·노력은 그대로
    return [_save(ctx, st, value, f"{ai_choice.AGENTS[agent]}(으)로 해요"), reload()]


def _rows_for(ctx: UiContext, v: dict) -> list[dict]:
    rows = choices(ctx, v["agent"], _backends(ctx))
    if rows is None:
        raise UiError(NO_LIST)
    return rows


@ui_action(ROUTE, "model")
def set_model(ctx: UiContext) -> list:
    _owner(ctx)
    st, model = _stage(ctx.arg("st")), str(ctx.arg("model") or "")
    v = ai_choice.of(_load(ctx), st)
    picked = next((c for c in _rows_for(ctx, v) if c["id"] == model), None)
    if picked is None:
        raise UiError("목록에 없는 모델이에요")
    value = {**v, "model": model, "effort": _fit(v["agent"], v["effort"], picked)}
    return [_save(ctx, st, value, f"{picked['name']}(으)로 해요" if model else "기본 모델(으)로 해요"), reload()]


@ui_action(ROUTE, "effort")
def set_effort(ctx: UiContext) -> list:
    _owner(ctx)
    st, effort = _stage(ctx.arg("st")), str(ctx.arg("effort") or "")
    v = ai_choice.of(_load(ctx), st)
    if effort not in _row_of(_rows_for(ctx, v), v["model"])["efforts"]:
        raise UiError("이 모델이 받지 않는 노력이에요")
    return [_save(ctx, st, {**v, "effort": effort}, f"노력 {effort_label(effort)}(으)로 해요"), reload()]


@ui_action(ROUTE, "same")
def set_same(ctx: UiContext) -> list:
    _owner(ctx)
    st = _stage(ctx.arg("st"))
    if st is None:
        raise UiError("잘못된 요청입니다")
    return [_save(ctx, st, None, f"{ai_choice.STAGES[st]}도 전체와 같이 해요"), reload()]


# ---- OpenRouter 모델 고르기 ----


NOT_OPENROUTER = "OpenRouter를 고른 뒤에 모델을 고를 수 있어요"


def _openrouter(ctx: UiContext) -> tuple[str | None, dict]:
    st = _stage(ctx.params.get("st"))
    return st, ai_choice.of(_load(ctx), st)


@ui_screen(MODELS_ROUTE)
def models_screen(ctx: UiContext) -> dict:
    _owner(ctx)
    _, v = _openrouter(ctx)
    if v["agent"] != "openrouter":  # 되살린 화면 — 그 사이 다른 에이전트로 바꿨다
        return screen("모델 고르기", text(NOT_OPENROUTER, style="body_medium", color="text_muted"))
    q = ctx.params.get("q", "")
    try:
        data = cc_ui._engine(ctx).models(q, cc_ui.MODEL_LIMIT)
    except (EngineOff, EngineError):
        return screen("모델 고르기", text(NO_LIST, style="body_medium", color="text_muted"))
    return screen(
        "모델 고르기",
        *cc_ui.model_list_nodes(data, q, v["model"] or _settings(ctx).news_openrouter_model),
        text("고르면 다음 회차부터 이 모델로 해요. 쓴 만큼 요금이 나가요.", style="body_small", color="text_muted"),
    )


@ui_action(MODELS_ROUTE, "search")
def search_models(ctx: UiContext) -> list:
    _owner(ctx)
    params = {k: v for k, v in ctx.params.items() if k != "q"}
    return [back(), navigate(MODELS_ROUTE, **params, q=ctx.text("q"))]


@ui_action(MODELS_ROUTE, "pick")
def pick_model(ctx: UiContext) -> list:
    _owner(ctx)
    st, v = _openrouter(ctx)
    if v["agent"] != "openrouter":
        raise UiError(NOT_OPENROUTER)
    model = str(ctx.arg("model") or "")
    if "/" not in model or not ai_choice.SAFE.fullmatch(model):
        raise UiError("모델을 골라 주세요")
    kept = "" if model == _settings(ctx).news_openrouter_model else model  # 기본 모델을 고르면 "기본"
    said = _save(ctx, st, {**v, "model": kept}, f"{cc_ui.short_model(model)}(으)로 해요")
    return [back(), said]
