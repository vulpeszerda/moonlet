"""그리핀 예약 작업(집주인 지시 LEADER-565, DV-544). 전부 SDUI — 앱 배포 없이 서버만.

예약 = 정해진 때마다 그 레포에 새 세션(`⏰ <이름>`)을 열어 프롬프트를 돌리는 것. 데이터는 엔진 표 `cc_schedules`
(+ 일시정지 `cc_schedule_state`·실행 기록 `cc_schedule_runs`) 하나라, 그리핀 대화에서 Claude가 스킬 `moonlet-schedule`로
만들거나 지운 예약도 이 화면에 그대로 보인다(엔진이 예약을 돌리고, 이 화면은 읽고 고치기만 한다).
  admin.cc/schedules       목록(r가 있으면 그 레포만, 없으면 레포별로 묶음) — 이름 · 주기 · 다음 실행 · 에이전트 · 프롬프트 앞부분 · 마지막 실행 세션 링크
  admin.cc/schedule        한 예약(id) — 프롬프트 · 주기 · 다음 실행 3번 · 에이전트·모델 · [지금 한 번]·[일시정지/재개] · 실행 기록 · [지우기]
  admin.cc/schedule/edit   만들기(r = 레포, p = 미리 채울 프롬프트, b = 에이전트) / 고치기(id). 무엇을(이름·프롬프트) → 언제 → 누가(에이전트·모델).
                           주기는 프리셋 칩 + 시각 한 줄(→ 바텀시트)이라 cron을 몰라도 되고, 칩을 누를 때마다 액션 preview가
                           같은 화면을 그 값으로 다시 그려 "다음 실행"을 보여 준다. cron 직접 입력은 맨 끝 칩.
에이전트(LEADER-701): 엔진 `/v1/backends` 중 레포에서 도는 에이전트(Claude Code·grok·Codex·OpenCode·Kimi Code). 엔진이 표 8
`cc_schedule_backends`에 두고 그 에이전트로 세션을 연다(줄이 없는 옛 예약은 Claude Code).
Ikran(Discord 핀 메시지 목록)을 참고했지만 슬래시 명령·핀 글 대신 앱 화면으로 다시 짰다.
"""

from datetime import datetime

from ...cc import TOPIC, EngineError, EngineOff
from ..nodes import (
    FORM_WIDTH, back, button, call, card, chips, column, empty_state, icon, icon_button, list_group, list_item, navigate, row, screen, section, sheet,
    status, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen
from .cc import (
    CLAUDE_BACKEND, EFFORT_LABELS, EFFORTS, _backends, _call, _engine, _owner_only, engine_off, model_chip_label, model_choices, short_model,
)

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


AGENT_LABELS = {"claude": "Claude Code", "grok": "grok", "codex": "Codex", "opencode": "OpenCode", "kimi": "Kimi Code"}


def agent_of(sc: dict) -> str:
    """예약이 열 세션의 에이전트(LEADER-701). 엔진이 backend를 안 싣는(옛) 예약은 claude."""
    return sc.get("backend") or "claude"


def agent_label(name: str) -> str:
    return AGENT_LABELS.get(name, name)


def model_label(sc: dict) -> str:
    """'Codex · gpt-6.1-sol · 노력 높음' — 고르지 않은 칸은 빼고, 둘 다 기본이면 '기본 모델'."""
    effort = sc.get("effort") and f"노력 {EFFORT_LABELS.get(sc['effort'], sc['effort'])}"
    return " · ".join(x for x in (agent_label(agent_of(sc)), short_model(sc.get("model")) or (not effort and "기본 모델"), effort) if x)


def schedule_row(sc: dict) -> dict:
    """목록 한 줄(LEADER-701 — 전에는 위·아래 네 줄): 이름, 아래 한 줄에 주기 · 다음 실행, 그 아래 에이전트(Claude Code 밖일 때만)와 프롬프트 앞부분.
    오른쪽은 마지막 실행 세션으로 바로 가는 버튼(마지막 실행 시각은 상세에)."""
    paused = sc.get("paused")
    timing = "일시정지" if paused else f"다음 {when_label(sc.get('next_at'))}" if sc.get("next_at") else "다음 실행 없음"
    _, last = _last_run(sc)
    agent = agent_of(sc) != "claude" and agent_label(agent_of(sc))
    return list_item(
        sc["name"],
        supporting=f"{sc['when']} · {timing}\n" + " · ".join(x for x in (agent, preview_line(sc["prompt"], 40)) if x),
        leading=icon("pause" if paused else "schedule", color="text_muted" if paused else "accent"),
        trailing=last and icon_button("chat", navigate("admin.cc/session", s=last["session_id"]), description="마지막 실행 세션 열기"),
        action=navigate("admin.cc/schedule", id=sc["id"]),
        key=f"sc:{sc['id']}",  # 전폭 목록 줄 key(UX-161) — 예약이 생기고 빠질 때 그 줄만 움직인다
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
        # 무엇을 → 언제 → 누가 순서(LEADER-701). 다음 실행은 한 줄에 하나씩(쉼표로 이으면 폰에서 줄이 끊겨 읽기 어려웠다)
        section("프롬프트"),
        card(text(sc["prompt"], style="body_medium")),
        list_group(
            list_item(sc["when"], overline="주기", supporting=None if once or sc["when"] == sc["cron"] else f"cron {sc['cron']}",
                      leading=icon("schedule", color="text_muted")),
            list_item(when_label(nxt[0]) if nxt else ("일시정지" if paused else "없음"), overline="다음 실행",
                      supporting="\n".join(f"그다음 {when_label(t)}" for t in nxt[1:]) or None, leading=icon("calendar", color="text_muted")),
            list_item(model_label(sc), overline="에이전트 · 모델", leading=icon("chat", color="text_muted")),
        ),
        # 버튼은 둘만 한 줄에(고치기는 상단 바 연필 하나 — 같은 버튼이 두 곳에 있었다)
        row(
            button("지금 한 번", call("run", confirm=f"‘{sc['name']}’을(를) 지금 새 세션에서 한 번 돌릴까요? 정해진 실행은 그대로예요."),
                   icon="play_arrow", weight=1),
            button("재개" if paused else "일시정지", call("pause", paused=not paused), variant="tonal",
                   icon="play_arrow" if paused else "pause", weight=1),
            spacing="sm",
        ),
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
        max_width=FORM_WIDTH,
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
            "cron": ctx.text("cron"), "backend": ctx.text("backend") or "claude",
            # 에이전트 칩을 바꾸면(agent) 모델·노력은 그 에이전트 기본으로 — 앞 에이전트의 모델이 새 에이전트에 안 맞는다
            "model": "" if ctx.arg("agent") else ctx.text("model"), "effort": "" if ctx.arg("agent") else str(g("effort") or ""),
        }
    if sc:
        return {**from_cron(sc["cron"]), "name": sc["name"], "prompt": sc["prompt"], "repo": str(sc["repo_id"]),
                "backend": agent_of(sc), "model": sc.get("model") or "", "effort": sc.get("effort") or ""}
    return {**DEFAULT, "days": list(DEFAULT["days"]), "name": "", "prompt": ctx.params.get("p", ""),
            "repo": ctx.params.get("r", ""), "backend": ctx.params.get("b") or "claude", "model": "", "effort": ""}


def _opts(values: list[str], current: str, label=lambda v: v) -> list[tuple[str, str]]:
    """칩 목록. 지금 값이 목록에 없으면(그리핀 대화에서 만든 08:07 등) 그 값도 넣는다."""
    vals = values if current in values or not current else sorted([*values, current], key=int)
    return [(v, label(v)) for v in vals]


def pick_row(label: str, value: str, icon_name: str, title: str, *body: dict | None) -> dict:
    """한 줄 요약('시각 · 오전 9:00 >') — 누르면 고르는 칩이 든 바텀시트, [확인]이 그 값으로 화면을 다시 그린다(LEADER-701).
    칩을 화면에 펼쳐 두던 것(시각 24칸·모델·노력 11칸)을 접어 폼이 한눈에 들어오게. 시트 안 칩도 화면 폼이라 [저장]에 함께 실린다."""
    return list_item(value, overline=label, leading=icon(icon_name, color="text_muted"), trailing=icon("chevron_right", color="text_muted"),
                     action=sheet(title, *body, button("확인", call("preview"), width="fill")))


def time_label(f: dict) -> str:
    h, m = int(f["hour"]), int(f["minute"])
    return f"매시 {m:02d}분" if f["kind"] == "hours" else f"{'오후' if h >= 12 else '오전'} {h % 12 or 12}:{m:02d}"


def time_row(f: dict) -> dict:
    """시각 줄 → 바텀시트(오전/오후 · 시 · 분 칩). N시간마다는 분만."""
    h = int(f["hour"])
    minute = chips("minute", _opts(MINUTES, f["minute"], lambda v: f"{int(v):02d}"), f["minute"])
    if f["kind"] == "hours":
        return pick_row("매시 몇 분에", time_label(f), "schedule", "매시 몇 분에", minute)
    return pick_row("시각", time_label(f), "schedule", "시각",
                    chips("ampm", [("am", "오전"), ("pm", "오후")], "pm" if h >= 12 else "am", style="segmented"),
                    section("시"), chips("h12", [(v, f"{v}시") for v in H12], str(h % 12 or 12)),
                    section("분"), minute)


def when_fields(f: dict) -> list[dict]:
    """프리셋마다 고를 것만: 요일·날짜·간격, 시각(한 줄 → 바텀시트)."""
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
    if kind in ("daily", "weekdays", "weekly", "monthly", "hours"):
        out.append(list_group(time_row(f)))
    if kind == "cron":
        out += [text_field("cron", label="cron(분 시 일 월 요일)", value=f["cron"], placeholder="0 9 * * 1-5", submit=pv),
                text("이 맥의 시각이에요. 요일 0·7 = 일요일. 다 쓰면 [미리보기]나 Enter.", style="label_small", color="text_muted"),
                button("미리보기", pv, variant="text", icon="refresh")]
    return out


def preview_data(ctx: UiContext, expr: str) -> dict:
    """"다음 실행" 미리보기 값(SDUI 카드·그리핀 알파 네이티브 폼이 같이 쓴다, DV-804):
    error(틀린 cron — outlined면 테두리 카드) · hint(cron이 비었음) · 아니면 title·detail·warn(30분보다 잦음)."""
    try:
        p = _engine(ctx).cron_preview(expr, PREVIEW_N) if expr.strip() else None
    except EngineError as e:
        return {"error": e.detail, "outlined": True}
    except EngineOff:
        return {"error": "세션 엔진이 꺼져 있어 미리 볼 수 없어요", "outlined": False}
    if p is None:
        return {"hint": "cron을 적으면 다음 실행을 보여 드려요"}
    warn = p["frequent"] and (
        f"⚠ {p['min_gap']}분마다 돌 수 있어요. 30분보다 잦은 예약은 그 에이전트 사용량을 많이 써요(Claude Code는 Ikran·tf와 같은 한도).")
    return {"title": p["when"], "warn": warn or None,
            "detail": "다음 실행: " + (", ".join(when_label(t) for t in p["next"]) + " …" if p["next"] else "1년 안에 없어요")}


def preview_card(ctx: UiContext, expr: str) -> dict:
    """"다음 실행" 미리보기 카드."""
    p = preview_data(ctx, expr)
    if "error" in p:
        return card(text(p["error"], style="body_small", color="error"), variant="outlined" if p["outlined"] else None)
    if "hint" in p:
        return card(text(p["hint"], style="body_small", color="text_muted"), variant="outlined")
    return card(
        text(p["title"], style="title_medium"),
        text(p["detail"], style="body_small", color="text_muted"),
        p["warn"] and text(p["warn"], style="body_small", color="warning"), variant="tinted", spacing="xs",
    )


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
        agents = schedule_agents(ctx)
    except EngineOff:
        return engine_off("예약 만들기", [FORM_TOPIC])
    if not repos:
        return screen("예약 만들기", empty_state("folder", "예약을 붙일 레포를 먼저 등록해 주세요",
                                                button=button("레포 관리", navigate("admin.cc/repos"))), topics=[FORM_TOPIC])
    f = form_state(ctx, sc)
    expr = to_cron(f)
    prev = preview_card(ctx, expr)
    repo = next((r for r in repos if str(r["id"]) == f["repo"]), None)
    # 레포는 만들 때만 고른다(레포 화면에서 들어오면 정해져 있다). 고치기는 레포를 바꾸지 않는다.
    pick = None if sc or ctx.params.get("r") else column(
        section("레포"), chips("repo", [(str(r["id"]), r["name"]) for r in repos], f["repo"] or str(repos[0]["id"])), spacing="xs")
    save_ = call("save")
    # 무엇을 → 언제 → 누가(LEADER-701). 저장은 상단 바에도 — 폼이 길어 맨 아래 버튼이 폰 첫 화면 밖이었다
    return screen(
        "예약 고치기" if sc else "예약 만들기",
        pick,
        text_field("name", label="이름", value=f["name"], placeholder="예: 아침 보고"),
        text_field("prompt", label="프롬프트", value=f["prompt"], multiline=True,
                   placeholder="매번 아무 맥락 없이 새 세션이 받아요. 완결된 지시로 적어 주세요."),
        section("언제"),
        chips("kind", KINDS, f["kind"], action=call("preview")),
        *when_fields(f),
        prev,
        section("누가 돌릴까요"),
        *agent_fields(f, agents),
        button("저장" if sc else "예약 만들기", save_, icon="check", width="fill"),
        actions=[icon_button("check", save_, description="저장" if sc else "예약 만들기")],
        subtitle=(sc and sc.get("repo_name")) or (repo and ctx.params.get("r") and repo["name"]) or None,
        topics=[FORM_TOPIC],
        max_width=FORM_WIDTH,
    )


def schedule_agents(ctx: UiContext) -> list[dict]:
    """예약이 열 수 있는 에이전트(LEADER-701): 엔진 `/v1/backends` 중 레포에서 도는 에이전트(엔진 SCHEDULE_BACKENDS와 같은 거르기).
    레포 없는 채팅(openrouter)·명령 하나씩인 bash는 예약 프롬프트를 받을 수 없어 뺀다."""
    return [b for b in _backends(ctx) if b["pick"] == "repo" and b.get("agent")] or [CLAUDE_BACKEND]


def agent_data(f: dict, agents: list[dict]) -> dict:
    """에이전트 칩과 모델·노력 고를 것(SDUI 폼·그리핀 알파 네이티브 폼이 같이 쓴다, DV-804). 고를 것은 에이전트마다 다르다
    (새 대화 입력창 칩과 같은 목록, model_choices): Claude Code 모델·노력 · Codex·grok 모델 목록·노력 · Kimi Code 모델 별칭 ·
    OpenCode는 OpenRouter 모델 id 글(model_field) · bash는 고를 것이 없다(none). 칩 목록은 (값, 이름) 쌍."""
    b = next((x for x in agents if x["name"] == f["backend"]), {"name": f["backend"], "label": agent_label(f["backend"]), "options": []})
    opts = b.get("options") or []
    d: dict = {"agents": [(x["name"], x["label"]) for x in agents] if len(agents) > 1 else None, "agent": b["name"],
               "models": None, "model_field": None, "efforts": None, "effort_note": None, "none": None, "label": None, "value": None}
    choices = model_choices(b) if "model" in opts else None
    if choices:
        listed = [(c["id"], c["name"]) for c in choices]
        if f["model"] and f["model"] not in dict(listed):  # 그리핀 대화에서 이어받은, 목록 밖 모델
            listed.append((f["model"], short_model(f["model"])))
        d["models"] = listed
    elif "model" in opts:  # OpenCode: OpenRouter 모델이 수백 개라 칩 대신 id
        d["model_field"] = {"label": "OpenRouter 모델 id", "placeholder": "비우면 기본 · 예: deepseek/deepseek-chat"}
    if "effort" in opts:
        efforts = list(dict.fromkeys(e for c in choices or [] for e in c["efforts"])) if b["name"] != "claude" else [e for e, _ in EFFORTS]
        d["efforts"] = [(e, EFFORT_LABELS.get(e, e) if e else "기본") for e in efforts]
        d["effort_note"] = "모델마다 받는 노력 단계가 달라요. 안 맞으면 저장할 때 알려 드려요." if b["name"] != "claude" else None
    if d["models"] is None and d["model_field"] is None and d["efforts"] is None:
        d["none"] = f"{b['label']}은(는) 고를 모델이 없어 기본 모델로 돌아요."
        return d
    d["label"] = "모델 · 노력" if "effort" in opts else "모델"
    d["value"] = model_chip_label({"model": f["model"] if choices else short_model(f["model"]), "effort": f["effort"]}, choices)
    return d


def agent_fields(f: dict, agents: list[dict]) -> list[dict | None]:
    """에이전트 칩 + 모델·노력 한 줄(→ 바텀시트)."""
    d = agent_data(f, agents)
    out: list[dict | None] = [chips("backend", d["agents"], d["agent"], action=call("preview", agent="1")) if d["agents"] else None]
    if d["none"]:
        return [*out, text(d["none"], style="body_small", color="text_muted")]
    body: list[dict | None] = []
    if d["models"] is not None:
        body += [section("모델"), chips("model", d["models"], f["model"])]
    elif d["model_field"]:
        body += [text_field("model", label=d["model_field"]["label"], value=f["model"], placeholder=d["model_field"]["placeholder"])]
    if d["efforts"] is not None:
        body += [section("노력(생각 깊이)"), chips("effort", d["efforts"], f["effort"]),
                 d["effort_note"] and text(d["effort_note"], style="label_small", color="text_muted")]
    return [*out, list_group(pick_row(d["label"], d["value"], "chat", "모델", *body))]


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
    fields = {"name": f["name"], "prompt": f["prompt"].strip(), "cron": to_cron(f), "model": f["model"], "effort": f["effort"],
              "backend": f["backend"]}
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
