"""그리핀 예약 작업(집주인 지시 LEADER-565, DV-544). 전부 SDUI — 앱 배포 없이 서버만.

예약 = 정해진 때마다 그 레포에 새 세션(`⏰ <이름>`)을 열어 프롬프트를 돌리는 것. 데이터는 엔진 표 `cc_schedules`
(+ 일시정지 `cc_schedule_state`·실행 기록 `cc_schedule_runs`) 하나라, 그리핀 대화에서 Claude가 스킬 `moonlet-schedule`로
만들거나 지운 예약도 이 화면에 그대로 보인다(엔진이 예약을 돌리고, 이 화면은 읽고 고치기만 한다).
  admin.cc/schedules       목록(r가 있으면 그 레포만, 없으면 레포별로 묶음) — 이름 · 주기 · 다음 실행 · 마지막 실행(세션 링크) · 프롬프트 앞부분
  admin.cc/schedule        한 예약(id) — 다음 실행 3번 · 모델 · 프롬프트 · [지금 한 번]·[일시정지/재개]·[고치기] · 실행 기록 · [지우기]
  admin.cc/schedule/edit   만들기(r = 레포, p = 미리 채울 프롬프트) / 고치기(id). 주기는 프리셋 칩 + 시각 칩이라 cron을 몰라도 되고,
                           칩을 누를 때마다 액션 preview가 같은 화면을 그 값으로 다시 그려 "다음 실행"을 보여 준다. cron 직접 입력은 맨 끝 칩.
Ikran(Discord 핀 메시지 목록)을 참고했지만 슬래시 명령·핀 글 대신 앱 화면으로 다시 짰다.
"""

from datetime import datetime

from ...cc import TOPIC, EngineError, EngineOff
from ..nodes import (
    back, button, call, card, chips, column, empty_state, icon, icon_button, list_group, list_item, navigate, row, screen, section, status, text,
    text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .cc import EFFORT_LABELS, EFFORTS, MODELS, _call, _engine, _owner_only, engine_off

FORM_TOPIC = f"{TOPIC}:schedule-form"  # 아무도 보내지 않는 주제 — 고치는 동안 세션 이벤트로 다시 그려 칩이 되돌아가지 않게
DOW = "일월화수목금토"
KINDS = [("daily", "매일"), ("weekdays", "평일"), ("weekly", "매주"), ("monthly", "매월"), ("hours", "N시간마다"),
         ("minutes", "N분마다"), ("cron", "직접(cron)")]
WEEK = [("1", "월"), ("2", "화"), ("3", "수"), ("4", "목"), ("5", "금"), ("6", "토"), ("0", "일")]
H12 = ["12", *[str(h) for h in range(1, 12)]]
MINUTES = [f"{m}" for m in range(0, 60, 5)]
EVERY_H = ["1", "2", "3", "4", "6", "8", "12"]
EVERY_M = ["5", "10", "15", "20", "30"]
DEFAULT = {"kind": "daily", "hour": "9", "minute": "0", "days": ["1"], "dom": "1", "every_h": "1", "every_m": "30", "cron": ""}
PREVIEW_N = 3


def when_label(ts: float | None, now: datetime | None = None) -> str:
    """epoch → '11/8(일) 09:00'(올해가 아니면 연도까지)."""
    if not ts:
        return "-"
    d, now = datetime.fromtimestamp(ts), now or datetime.now()
    year = f"{d.year}/" if d.year != now.year else ""
    return f"{year}{d.month}/{d.day}({DOW[(d.weekday() + 1) % 7]}) {d:%H:%M}"


def _last_run(sc: dict) -> tuple[float | None, dict | None]:
    """마지막 실행 시각과 그 세션(실행 기록 표 5 전의 실행은 시각만 — 정해진 분, cc_schedules.last_run)."""
    runs = sc.get("runs") or []
    if runs:
        return runs[0]["at"], runs[0]
    return None, None


def _last_text(sc: dict) -> str | None:
    at, _ = _last_run(sc)
    if at:
        return f"마지막 {when_label(at)}"
    return f"마지막 {sc['last_run'][5:].replace('-', '/')}" if sc.get("last_run") else None


def preview_line(prompt: str, n: int = 60) -> str:
    line = " ".join((prompt or "").split())
    return line if len(line) <= n else line[: n - 1] + "…"


def model_label(sc: dict) -> str:
    return f"{sc.get('model') or '기본 모델'} · 노력 {EFFORT_LABELS.get(sc.get('effort') or '', sc.get('effort'))}"


def schedule_row(sc: dict) -> dict:
    """목록 한 줄: 이름, 위에 주기, 아래 다음·마지막 실행과 프롬프트 앞부분. 오른쪽은 마지막 실행 세션으로 바로 가는 버튼."""
    paused = sc.get("paused")
    timing = "일시정지" if paused else f"다음 {when_label(sc.get('next_at'))}" if sc.get("next_at") else "다음 실행 없음"
    _, last = _last_run(sc)
    return list_item(
        sc["name"],
        overline=f"{sc['when']} · {timing}",  # 위 한 줄에 주기 · 다음(좁은 폰에서도 한 줄), 아래에 마지막 실행 · 프롬프트
        supporting="\n".join(x for x in (_last_text(sc), preview_line(sc["prompt"])) if x),
        leading=icon("pause" if paused else "schedule", color="text_muted" if paused else "accent"),
        trailing=last and icon_button("chat", navigate("admin.cc/session", s=last["session_id"]), description="마지막 실행 세션 열기"),
        action=navigate("admin.cc/schedule", id=sc["id"]),
    )


def _load(fn, *args):
    try:
        return fn(*args)
    except EngineError as e:
        raise UiError(e.detail) from None


@ui_screen("admin.cc/schedules")
def schedules(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        rid = int(ctx.params["r"]) if ctx.params.get("r") else None
    except ValueError:
        rid = None
    try:
        items = _load(_engine(ctx).schedules, rid)
        repos = _load(_engine(ctx).repos)
    except EngineOff:
        return engine_off("예약 작업", [TOPIC])
    repo = next((r for r in repos if r["id"] == rid), None)
    new = navigate("admin.cc/schedule/edit", **({"r": rid} if rid else {}))
    groups: dict[int, list[dict]] = {}
    for sc in items:
        groups.setdefault(sc["repo_id"], []).append(sc)
    names = {r["id"]: r["name"] for r in repos}
    body = []
    for repo_id, scs in sorted(groups.items(), key=lambda g: names.get(g[0], "")):
        if rid is None:
            body.append(section(names.get(repo_id) or f"레포 {repo_id}"))
        body.append(list_group(*[schedule_row(sc) for sc in scs]))
    return screen(
        "예약 작업",
        text("정해진 때마다 새 세션을 열어 프롬프트를 돌려요. 그리핀 대화에서 Claude에게 말로 만든 예약도 여기 보여요.",
             style="body_small", color="text_muted"),
        *body,
        not items and empty_state("schedule", "예약 작업이 없어요" if repos else "예약을 붙일 레포를 먼저 등록해 주세요",
                                  button=button("예약 만들기", new, icon="add") if repos else
                                  button("레포 추가", navigate("admin.cc/repos"), icon="add")),
        actions=[icon_button("add", new, description="예약 만들기")] if repos else [],
        subtitle=repo and repo["name"],
        topics=[TOPIC],
    )


def _sc_id(ctx: UiContext) -> int:
    try:
        return int(ctx.arg("id") or ctx.params.get("id", ""))
    except (TypeError, ValueError):
        raise UiError("잘못된 요청입니다") from None


@ui_screen("admin.cc/schedule")
def schedule_detail(ctx: UiContext) -> dict:
    _owner_only(ctx)
    try:
        sc = _engine(ctx).schedule(_sc_id(ctx), 10)
    except EngineOff:
        return engine_off("예약", [TOPIC])
    except EngineError:
        return screen("예약", empty_state("schedule", "지운 예약이에요"), topics=[TOPIC])
    once = sc.get("once_at") is not None  # 한 번짜리(DV-697, 그리핀 대화에서만 만든다) — 시각은 고칠 수 없어 [고치기]가 없다
    if sc["paused"] or once:
        nxt = [sc["next_at"]] if once and not sc["paused"] and sc.get("next_at") else []
    else:
        try:
            nxt = _engine(ctx).cron_preview(sc["cron"], PREVIEW_N)["next"]
        except (EngineOff, EngineError):
            nxt = []
    paused = sc["paused"]
    edit = None if once else navigate("admin.cc/schedule/edit", id=sc["id"])
    runs = sc.get("runs") or []
    return screen(
        sc["name"],
        paused and card(row(status("일시정지", "idle"), text("정해진 때가 와도 돌지 않아요. [재개]하면 다음 때부터 돌아요.",
                                                         style="body_small", weight=1), spacing="sm", align="center"),
                        variant="tinted"),
        list_group(
            list_item(sc["when"], overline="주기", supporting=None if once or sc["when"] == sc["cron"] else f"cron {sc['cron']}",
                      leading=icon("schedule", color="text_muted")),
            list_item(", ".join(when_label(t) for t in nxt) if nxt else ("일시정지" if paused else "없음"), overline="다음 실행",
                      leading=icon("calendar", color="text_muted")),
            list_item(model_label(sc), overline="모델 · 노력", leading=icon("chat", color="text_muted")),
        ),
        row(
            button("지금 한 번", call("run", confirm=f"‘{sc['name']}’을(를) 지금 새 세션에서 한 번 돌릴까요? 정해진 실행은 그대로예요."),
                   icon="play_arrow"),
            button("재개" if paused else "일시정지", call("pause", paused=not paused), variant="tonal",
                   icon="play_arrow" if paused else "pause"),
            edit and button("고치기", edit, variant="outlined", icon="edit"),
            spacing="sm", wrap=True,
        ),
        section("프롬프트"),
        card(text(sc["prompt"], style="body_medium")),
        section(f"실행 기록 · {len(runs)}" if runs else "실행 기록"),
        runs and list_group(*[list_item(r.get("session_title") or f"세션 {r['session_id']}",
                                        supporting=f"{when_label(r['at'])} · {'지금 한 번' if r.get('manual') else '정해진 시각'}",
                                        trailing=icon("chevron_right", color="text_muted"),
                                        action=navigate("admin.cc/session", s=r["session_id"])) for r in runs]),
        not runs and text(_last_text(sc) + " · 그때 연 세션은 기록 전이라 링크가 없어요" if sc.get("last_run") else "아직 돈 적이 없어요",
                          style="body_small", color="text_muted"),
        button("예약 지우기", call("delete", confirm=f"‘{sc['name']}’ 예약을 지울까요? 이미 연 세션은 그대로 남아요."),
               variant="danger", icon="delete"),
        actions=[icon_button("edit", edit, description="고치기")] if edit else [],
        subtitle=sc.get("repo_name") or None,
        topics=[TOPIC],
    )


@ui_action("admin.cc/schedule", "run")
def run_now(ctx: UiContext):
    _owner_only(ctx)
    s = _call(_engine(ctx).run_schedule, _sc_id(ctx))
    ctx.invalidate(TOPIC)
    return [toast("새 세션에서 돌리기 시작했어요"), navigate("admin.cc/session", s=s["id"])]


@ui_action("admin.cc/schedule", "pause")
def pause(ctx: UiContext):
    _owner_only(ctx)
    paused = bool(ctx.arg("paused"))
    _call(_engine(ctx).update_schedule, _sc_id(ctx), {"paused": paused})
    ctx.invalidate(TOPIC)
    return None


@ui_action("admin.cc/schedule", "delete")
def delete(ctx: UiContext):
    _owner_only(ctx)
    _call(_engine(ctx).delete_schedule, _sc_id(ctx))
    ctx.invalidate(TOPIC)
    return [back(), toast("예약을 지웠어요")]


# ── 만들기·고치기 ──

def to_cron(f: dict) -> str:
    """폼 값 → cron 5칸. 직접 입력이면 그대로(검사는 엔진)."""
    kind, h, m = f["kind"], f["hour"], f["minute"]
    if kind == "daily":
        return f"{m} {h} * * *"
    if kind == "weekdays":
        return f"{m} {h} * * 1-5"
    if kind == "weekly":
        days = sorted(f["days"] or ["1"], key=lambda d: (int(d) + 6) % 7)
        return f"{m} {h} * * {','.join(days)}"
    if kind == "monthly":
        return f"{m} {h} {f['dom']} * *"
    if kind == "hours":
        return f"{m} {'*' if f['every_h'] == '1' else '*/' + f['every_h']} * * *"
    if kind == "minutes":
        return f"*/{f['every_m']} * * * *"
    return " ".join(f["cron"].split())


def from_cron(expr: str) -> dict:
    """저장된 cron → 폼 값. 프리셋이 만드는 꼴이 아니면 직접 입력 칩에 원문을 둔다(그리핀 대화에서 만든 예약 등)."""
    f = {**DEFAULT, "days": list(DEFAULT["days"]), "cron": expr}
    parts = expr.split()
    if len(parts) != 5:
        return {**f, "kind": "cron"}
    mi, hr, dom, mon, dow = parts
    if mon == "*" and mi.isdigit() and hr.isdigit() and int(mi) < 60 and int(hr) < 24:
        f.update(hour=str(int(hr)), minute=str(int(mi)))
        if dom == "*" and dow == "*":
            return {**f, "kind": "daily"}
        if dom == "*" and dow == "1-5":
            return {**f, "kind": "weekdays"}
        if dom == "*" and all(d.isdigit() and int(d) <= 7 for d in dow.split(",")):
            return {**f, "kind": "weekly", "days": sorted({str(int(d) % 7) for d in dow.split(",")})}
        if dow == "*" and dom.isdigit():
            return {**f, "kind": "monthly", "dom": str(int(dom))}
    if (dom, mon, dow) == ("*", "*", "*") and mi.isdigit() and int(mi) < 60:
        n = "1" if hr == "*" else hr[2:] if hr.startswith("*/") else None
        if n in EVERY_H:
            return {**f, "kind": "hours", "every_h": n, "minute": str(int(mi))}
    if (hr, dom, mon, dow) == ("*",) * 4 and mi.startswith("*/") and mi[2:] in EVERY_M:
        return {**f, "kind": "minutes", "every_m": mi[2:]}
    return {**f, "kind": "cron"}


def _pick(value, allowed: list[str], fallback: str) -> str:
    v = str(value) if value is not None else ""
    return v if v in allowed else fallback


def _hour(ampm, h12, hour) -> str:
    """오전/오후 + 12시간 칩 → 0~23(문자열). 칩이 없는 화면(N시간마다)에서 온 폼은 hour 그대로."""
    if str(h12 or "") in H12:
        return str(int(h12) % 12 + (12 if ampm == "pm" else 0))
    return str(hour) if str(hour or "").isdigit() and int(hour) < 24 else DEFAULT["hour"]


def form_state(ctx: UiContext, sc: dict | None) -> dict:
    """화면에 채울 값: 액션(preview)이 다시 그리면 지금 폼, 처음 열면 예약(고치기) 또는 기본값(만들기)."""
    if "kind" in ctx.form:
        g = ctx.form.get
        days = g("days") if isinstance(g("days"), list) else []
        return {
            "name": ctx.text("name"), "prompt": str(g("prompt") or ""), "repo": ctx.text("repo") or ctx.params.get("r", ""),
            "kind": _pick(g("kind"), [k for k, _ in KINDS], "daily"),
            "hour": _hour(g("ampm"), g("h12"), g("hour")), "minute": str(g("minute") or DEFAULT["minute"]),
            "days": [d for d in days if d in dict(WEEK)], "dom": ctx.text("dom") or DEFAULT["dom"],
            "every_h": _pick(g("every_h"), EVERY_H, DEFAULT["every_h"]), "every_m": _pick(g("every_m"), EVERY_M, DEFAULT["every_m"]),
            "cron": ctx.text("cron"), "model": str(g("model") or ""), "effort": str(g("effort") or ""),
        }
    if sc:
        return {**from_cron(sc["cron"]), "name": sc["name"], "prompt": sc["prompt"], "repo": str(sc["repo_id"]),
                "model": sc.get("model") or "", "effort": sc.get("effort") or ""}
    return {**DEFAULT, "days": list(DEFAULT["days"]), "name": "", "prompt": ctx.params.get("p", ""),
            "repo": ctx.params.get("r", ""), "model": "", "effort": ""}


def _opts(values: list[str], current: str, label=lambda v: v) -> list[tuple[str, str]]:
    """칩 목록. 지금 값이 목록에 없으면(그리핀 대화에서 만든 08:07 등) 그 값도 넣는다."""
    vals = values if current in values or not current else sorted([*values, current], key=int)
    return [(v, label(v)) for v in vals]


def when_fields(f: dict) -> list[dict]:
    """프리셋마다 고를 것만: 요일·날짜·간격, 시각(시·분 칩)."""
    kind, pv = f["kind"], call("preview")
    out = []
    if kind == "weekly":
        out += [section("요일"), chips("days", WEEK, f["days"], multi=True, action=pv)]
    if kind == "monthly":
        out += [section("날짜"), row(text_field("dom", value=f["dom"], keyboard="number", submit=pv, weight=1),
                                    text("일", style="body_medium"), spacing="sm", align="center"),
                text("29~31일은 그 날이 없는 달에는 건너뛰어요.", style="label_small", color="text_muted")]
    if kind == "hours":
        out += [section("간격"), chips("every_h", [(v, f"{v}시간") for v in EVERY_H], f["every_h"], action=pv)]
    if kind == "minutes":
        out += [section("간격"), chips("every_m", [(v, f"{v}분") for v in EVERY_M], f["every_m"], action=pv)]
    if kind in ("daily", "weekdays", "weekly", "monthly"):  # 오전/오후 + 12칸 — 24칸 칩은 화면 하나를 다 차지했다
        h = int(f["hour"])
        out += [section("시각"), chips("ampm", [("am", "오전"), ("pm", "오후")], "pm" if h >= 12 else "am", action=pv, style="segmented"),
                chips("h12", [(v, f"{v}시") for v in H12], str(h % 12 or 12), action=pv)]
    if kind in ("daily", "weekdays", "weekly", "monthly", "hours"):
        out += [section("분" if kind != "hours" else "매시 몇 분에"),
                chips("minute", _opts(MINUTES, f["minute"], lambda v: f"{int(v):02d}"), f["minute"], action=pv)]
    if kind == "cron":
        out += [text_field("cron", label="cron(분 시 일 월 요일)", value=f["cron"], placeholder="0 9 * * 1-5", submit=pv),
                text("이 맥의 시각이에요. 요일 0·7 = 일요일. 다 쓰면 [미리보기]나 Enter.", style="label_small", color="text_muted"),
                button("미리보기", pv, variant="text", icon="refresh")]
    return out


def preview_card(ctx: UiContext, expr: str) -> tuple[dict, dict | None]:
    """"다음 실행" 미리보기 카드와 엔진 결과(틀린 cron이면 None)."""
    try:
        p = _engine(ctx).cron_preview(expr, PREVIEW_N) if expr.strip() else None
    except EngineError as e:
        return card(text(e.detail, style="body_small", color="error"), variant="outlined"), None
    except EngineOff:
        return card(text("세션 엔진이 꺼져 있어 미리 볼 수 없어요", style="body_small", color="error")), None
    if p is None:
        return card(text("cron을 적으면 다음 실행을 보여 드려요", style="body_small", color="text_muted"), variant="outlined"), None
    warn = p["frequent"] and text(
        f"⚠ {p['min_gap']}분마다 돌 수 있어요. 30분보다 잦은 예약은 Claude 사용량을 많이 써요(Ikran·tf와 같은 한도).",
        style="body_small", color="warning")
    return card(
        text(p["when"], style="title_medium"),
        text("다음 실행: " + (", ".join(when_label(t) for t in p["next"]) + " …" if p["next"] else "1년 안에 없어요"),
             style="body_small", color="text_muted"),
        warn, variant="tinted", spacing="xs",
    ), p


def edit_screen(ctx: UiContext) -> dict:
    sc = None
    if ctx.params.get("id"):
        try:
            sc = _engine(ctx).schedule(_sc_id(ctx), 1)
        except EngineOff:
            return engine_off("예약 고치기", [FORM_TOPIC])
        except EngineError:
            return screen("예약 고치기", empty_state("schedule", "지운 예약이에요"), topics=[FORM_TOPIC])
    try:
        repos = _load(_engine(ctx).repos)
    except EngineOff:
        return engine_off("예약 만들기", [FORM_TOPIC])
    if not repos:
        return screen("예약 만들기", empty_state("folder", "예약을 붙일 레포를 먼저 등록해 주세요",
                                                button=button("레포 관리", navigate("admin.cc/repos"))), topics=[FORM_TOPIC])
    f = form_state(ctx, sc)
    expr = to_cron(f)
    prev, _ = preview_card(ctx, expr)
    repo = next((r for r in repos if str(r["id"]) == f["repo"]), None)
    # 레포는 만들 때만 고른다(레포 화면에서 들어오면 정해져 있다). 고치기는 레포를 바꾸지 않는다.
    pick = None if sc or ctx.params.get("r") else column(
        section("레포"), chips("repo", [(str(r["id"]), r["name"]) for r in repos], f["repo"] or str(repos[0]["id"])), spacing="xs")
    models = list(MODELS) + ([(f["model"], f["model"])] if f["model"] and f["model"] not in dict(MODELS) else [])
    return screen(
        "예약 고치기" if sc else "예약 만들기",
        pick,
        text_field("name", label="이름", value=f["name"], placeholder="예: 아침 보고"),
        text_field("prompt", label="프롬프트", value=f["prompt"], multiline=True,
                   placeholder="매번 아무 맥락 없이 새 세션이 받아요. 완결된 지시로 적어 주세요."),
        section("주기"),
        chips("kind", KINDS, f["kind"], action=call("preview")),
        *when_fields(f),
        prev,
        section("모델"),
        chips("model", models, f["model"]),
        section("노력(생각 깊이)"),
        chips("effort", EFFORTS, f["effort"]),
        text("‘기본’은 Claude Code 기본값이에요. 그리핀 대화에서 만든 예약은 그 대화의 모델·노력을 이어받아요.",
             style="label_small", color="text_muted"),
        button("저장" if sc else "예약 만들기", call("save"), icon="check", width="fill"),
        subtitle=(sc and sc.get("repo_name")) or (repo and ctx.params.get("r") and repo["name"]) or None,
        topics=[FORM_TOPIC],
    )


@ui_screen("admin.cc/schedule/edit")
def edit(ctx: UiContext) -> dict:
    _owner_only(ctx)
    return edit_screen(ctx)


@ui_action("admin.cc/schedule/edit", "preview")
def preview(ctx: UiContext):
    """칩을 누를 때마다: 지금 폼 값으로 같은 화면을 다시 그린다(다음 실행 미리보기·보일 칸이 바뀐다)."""
    _owner_only(ctx)
    return edit_screen(ctx)


@ui_action("admin.cc/schedule/edit", "save")
def save(ctx: UiContext):
    _owner_only(ctx)
    sc_id = ctx.params.get("id")
    f = form_state(ctx, None)
    fields = {"name": f["name"], "prompt": f["prompt"].strip(), "cron": to_cron(f), "model": f["model"], "effort": f["effort"]}
    if not fields["name"]:
        raise UiError("이름을 적어 주세요")
    if not fields["prompt"]:
        raise UiError("프롬프트를 적어 주세요")
    if sc_id:
        sc = _call(_engine(ctx).update_schedule, _sc_id(ctx), fields)
        ctx.invalidate(TOPIC)
        return [back(), toast(f"‘{sc['name']}’을(를) 고쳤어요 · {sc['when']}")]
    try:
        repo_id = int(ctx.params.get("r") or f["repo"])
    except (TypeError, ValueError):
        raise UiError("레포를 골라 주세요") from None
    sc = _call(_engine(ctx).add_schedule, repo_id, fields)
    ctx.invalidate(TOPIC)
    return [back(), navigate("admin.cc/schedule", id=sc["id"]), toast(f"예약을 만들었어요 · {sc['when']}")]
