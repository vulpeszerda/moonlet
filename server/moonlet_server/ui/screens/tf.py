"""tf 모니터링 — 이 맥에서 도는 tf 인스턴스의 모듈 상태·티켓을 보고, 루트 tf의 사람 inbox를 처리한다.

화면: tf(루트 목록) → tf/node(인스턴스: inbox·모듈·하위 tf) → tf/module(모듈 티켓) → tf/ticket(내용·답하기·진행 스레드)
      tf/send(새 지시) · tf/log(실행 로그) · tf/access(누구에게 어떤 tf를 줄지, 집주인 전용)
데이터는 전부 그 인스턴스의 taskforce 명령줄(tf.py)에서 온다. 하위 노드는 보기만 한다.
"""

import re
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ... import tf
from ...models import User, UserStatus
from ..nodes import (
    back, badge, button, call, card, checkbox, chips, column, divider, icon, icon_button, list_item, navigate, open_url, reload,
    row, screen, spacer, text, text_field, toast,
)
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
HUMAN_ADDRS = ("@up", "@up:AU")
OPEN = ("todo", "doing")
KIND_LABELS = {
    "decision": "결정", "report": "보고", "question": "질문", "directive": "지시", "incident": "사고",
    "engine-fix": "엔진 수정", "improve": "개선", "signal": "신호", "watch": "감시",
}
STATUS_LABELS = {"todo": "대기", "doing": "처리 중", "done": "완료", "dropped": "포기", "cancelled": "취소", "blocked": "막힘"}
# tf humanboard.choices와 같은 규칙(결정 외에는 "확인"뿐). tf가 받지 않는 선택이면 tf가 오류로 돌려준다.
DECISION_CHOICES = ("채택", "수정 채택", "기각", "보류")
# 티켓 본문(JSON)의 흔한 키를 사람이 읽는 순서·이름으로. 나머지 키는 뒤에 키 이름 그대로.
BODY_LABELS = {
    "question": "질문", "summary": "요약", "text": "내용", "title": "제목", "recommendation": "추천",
    "reasons": "근거", "background": "배경", "options": "선택지", "check": "확인한 것", "effect": "영향",
    "refs": "참고", "url": "링크",
}
MODULE_FILTERS = (("open", "진행·대기"), ("blocked", "막힘"), ("closed", "끝남"))
CLOSED_PAGE = 20  # 끝남 탭 [더 보기] 한 번에 더 받는 수
PRIORITIES = (("P0", "P0"), ("P1", "P1"), ("P2", "P2"), ("P3", "P3"))
LONG_TEXT = 8  # 접어 둘 때 보여 줄 줄 수
RUN_REF = re.compile(r"\bR-\d+\b")
# 화면에는 모듈 주소(/AU) 대신 한글 이름을 쓴다. 모듈 이름은 tf 모듈 설명(manifest summary)의 " — " 앞부분.
SPECIAL_ADDRS = {"@up": "나", "@up:AU": "나(감사 직통)", "@outer": "나", "@engine": "엔진", "@timer": "정기 일정"}
NAME_TTL = 300
_NAMES: dict[str, tuple[float, dict[str, str]]] = {}  # 노드 → (저장 시각, 주소 → 이름)


# ---- 공통 ----


def _cli(ctx: UiContext) -> tf.TfCli:
    return ctx.app.state.tf


def _visible_nodes(ctx: UiContext) -> list[tf.Node]:
    granted = tf.granted_instances(ctx.session, ctx.user)
    return [n for n in tf.load_nodes(ctx.app.state.settings) if granted is None or n.instance in granted]


def _node(ctx: UiContext) -> tf.Node:
    node_id = ctx.params.get("node", "")
    for n in _visible_nodes(ctx):
        if n.id == node_id:
            return n
    raise UiError("볼 수 없는 tf예요")


def _writable(ctx: UiContext) -> tf.Node:
    node = _node(ctx)
    if not node.is_root:
        raise UiError("하위 tf는 보기만 할 수 있어요")
    return node


def _tf(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except tf.TfError as e:
        raise UiError(str(e)) from None


def _ago(ts: float | None) -> str:
    if not ts:
        return ""
    sec = time.time() - ts
    if sec < 60:
        return "방금"
    if sec < 3600:
        return f"{int(sec // 60)}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    return datetime.fromtimestamp(ts, KST).strftime("%m/%d %H:%M")


def _clock(ts) -> str:
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, KST).strftime("%m/%d %H:%M")
    return str(ts or "")[5:16].replace("T", " ")


def _module_name(m: dict, leader: str) -> str:
    if m["address"] == leader:
        return "리더"
    head = (m.get("summary") or "").split(" — ", 1)[0].strip()
    return head if head and len(head) <= 12 else m["address"].lstrip("/")


def _module_desc(m: dict) -> str:
    """설명에서 이름 부분을 뺀 나머지(이름과 겹치지 않게)."""
    parts = (m.get("summary") or "").split(" — ", 1)
    return parts[1].strip() if len(parts) == 2 else (m.get("summary") or "")


def _remember(node: tf.Node, board: dict) -> dict[str, str]:
    names = {m["address"]: _module_name(m, board.get("leader", "")) for m in board["modules"]}
    _NAMES[node.id] = (time.time(), names)
    return names


def _names(ctx: UiContext, node: tf.Node) -> dict[str, str]:
    """티켓 화면처럼 board를 안 부르는 곳용. 모듈 구성은 잘 안 바뀌어서 잠깐 기억해 둔다."""
    cached = _NAMES.get(node.id)
    if cached and time.time() - cached[0] < NAME_TTL:
        return cached[1]
    try:
        return _remember(node, _cli(ctx).board(node))
    except tf.TfError:
        return {}


def _who(names: dict[str, str], addr: str) -> str:
    return SPECIAL_ADDRS.get(addr) or names.get(addr) or (addr or "").lstrip("/")


JOSA = {"이": ("이", "가"), "가": ("이", "가"), "을": ("을", "를"), "를": ("을", "를"), "은": ("은", "는"), "는": ("은", "는"),
        "과": ("과", "와"), "와": ("과", "와")}


def _josa(word: str, particle: str) -> str:
    """앞말 받침에 맞춰 조사를 고른다(로/으로는 ㄹ받침도 '로')."""
    last = word[-1] if word else ""
    jong = (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0
    if particle in ("로", "으로"):
        return "으로" if jong and jong != 8 else "로"
    with_batchim, without = JOSA[particle]
    return with_batchim if jong else without


def _humanize(names: dict[str, str], value: str) -> str:
    """엔진이 쓴 글("/DV가 꺼냄", "@outer가 끝냄")의 주소를 이름으로 바꾸고 조사를 맞춘다."""
    table = {**SPECIAL_ADDRS, "@outer": "사람", "@up": "사람", **names}
    pattern = "|".join(re.escape(a) for a in sorted(table, key=len, reverse=True))
    if not pattern:
        return value

    def sub(m: re.Match) -> str:
        name = table[m.group(1)]
        return name + (_josa(name, m.group(2)) if m.group(2) else "")

    states = "|".join(STATUS_LABELS)
    value = re.sub(rf"\b({states}) → ({states})\b", lambda m: f"{STATUS_LABELS[m.group(1)]} → {STATUS_LABELS[m.group(2)]}", value)
    # 경계는 ASCII로만 본다 — 한글 조사("/DV가")는 붙어도 바꾸고, "/AUX"나 경로 속 "/DV"는 그대로 둔다.
    return re.sub(rf"(?<![A-Za-z0-9_/@~.])({pattern})(?![A-Za-z0-9_:])(으로|로|이|가|을|를|은|는|과|와)?", sub, value)


def _kind(kind: str) -> str:
    return KIND_LABELS.get(kind, kind)


def _status(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def _answered(results: list[dict]) -> int:
    skipped = [r for r in results if r.get("choice") == "건너뜀"]
    if skipped and len(skipped) == len(results):
        raise UiError(skipped[0].get("result") or "처리하지 못했어요")
    return len(results) - len(skipped)


def _module_state(m: dict) -> tuple[str, str, str]:
    """(아이콘, 상태 이름, 색)."""
    if m.get("paused"):
        return "pause", "멈춤", "error"
    if m.get("doing"):
        return "play_arrow", "처리 중", "primary"
    if m.get("blocked"):
        return "block", "막힘", "tertiary"
    if m.get("todo"):
        return "circle", "대기", "on_surface_variant"
    return "check_circle", "쉼", "outline"


def _empty(message: str, icon_name: str = "info"):
    return column(
        icon(icon_name, size=40, color="on_surface_variant"),
        text(message, style="body_medium", color="on_surface_variant", align="center"),
        align="center", spacing=8, width="fill", padding=32,
    )


def _section(title: str):
    return text(title, style="title_small", color="primary", padding=[12, 4, 0, 4])


# ---- 루트 목록 ----


@ui_screen("tf")
def tf_home(ctx: UiContext) -> dict:
    roots = sorted((n for n in _visible_nodes(ctx) if n.is_root), key=lambda n: (not n.alive, n.id))
    cards = []
    for node in roots:
        alive = node.alive
        lines = []
        if alive:
            try:
                board = _cli(ctx).board(node)
            except tf.TfError as e:
                lines.append(text(f"불러오지 못했어요: {e}", style="body_small", color="error"))
            else:
                names = _remember(node, board)
                doing = [t for m in board["modules"] for t in m["doing"]]
                blocked = sum(len(m["blocked"]) for m in board["modules"])
                paused = sum(1 for m in board["modules"] if m.get("paused"))
                counts = f"사람 대기 {len(board['inbox'])} · 처리 중 {len(doing)} · 막힘 {blocked}"
                lines.append(text(counts + (f" · 멈춘 모듈 {paused}" if paused else ""), style="body_small"))
                for t in doing[:2]:
                    lines.append(
                        text(f"{_who(names, t['to'])}  {t['progress'] or t['title']}", style="body_small",
                             color="on_surface_variant", max_lines=1)
                    )
                if not doing:
                    closed = sorted((t for m in board["modules"] for t in m["closed"]), key=lambda t: t["updated_at"] or 0)
                    if closed:
                        last = closed[-1]
                        lines.append(
                            text(f"최근 {_ago(last['updated_at'])} · {_who(names, last['to'])}  {last['title'] or _kind(last['kind'])}", style="body_small",
                                 color="on_surface_variant", max_lines=1)
                        )
        cards.append(
            card(
                row(
                    text(node.instance, style="title_medium", weight=1),
                    badge("실행 중" if alive else "꺼짐", color=None if alive else "surface_variant"),
                    align="center", spacing=8, width="fill",
                ),
                *lines,
                not alive and text(f"마지막 신호 {_ago(node.alive_at)}", style="body_small", color="on_surface_variant"),
                spacing=4,
                click=navigate("tf/node", node=node.id),
            )
        )
    return screen(
        "TF",
        *cards,
        not cards and _empty("이 맥에서 도는 tf가 없어요" if ctx.user.is_owner else "받은 tf가 없어요"),
        actions=[icon_button("person", navigate("tf/access"), description="접근 관리")] if ctx.user.is_owner else None,
        topics=["tf"],
    )


# ---- 인스턴스(노드) ----


def _inbox_card(node: tf.Node, t: dict, readonly: bool, names: dict[str, str]):
    body = t.get("body") if isinstance(t.get("body"), dict) else {}
    headline = body.get("question") or body.get("summary") or t.get("title") or ""
    open_ticket = navigate("tf/ticket", node=node.id, t=t["id"])
    return card(
        row(
            text(t["id"], style="label_large", font_weight="semibold"),
            badge(_kind(t["kind"]), color="tertiary_container" if t["kind"] == "decision" else None),
            text(f"{_who(names, t['from'])}{' · 감사 직통' if t.get('to') == '@up:AU' else ''} · {_ago(t['created_at'])}", style="label_small", color="on_surface_variant", weight=1),
            align="center", spacing=8, width="fill",
        ),
        row(
            text(headline, style="body_small", max_lines=2, weight=1),
            # 보고는 카드에서 바로 확인, 결정은 내용을 봐야 하니 열어서 답한다
            not readonly and t["kind"] != "decision" and button("확인", call("ack", t=t["id"]), variant="tonal"),
            spacing=8, align="center", width="fill",
        ),
        spacing=4,
        padding=12,
        variant="outlined",
        click=open_ticket,
    )


@ui_screen("tf/node")
def node_screen(ctx: UiContext) -> dict:
    node = _node(ctx)
    readonly = not node.is_root
    board = _tf(_cli(ctx).board, node)
    names = _remember(node, board)
    modules = board["modules"]
    doing = sum(len(m["doing"]) for m in modules)
    blocked = sum(len(m["blocked"]) for m in modules)
    paused = sum(1 for m in modules if m.get("paused"))
    inbox = board["inbox"]
    reports = [t for t in inbox if t["kind"] != "decision"]

    header = card(
        text(node.id, style="label_medium", color="on_surface_variant"),
        text(
            f"엔진 {'실행 중' if node.alive else '꺼짐'} · 신호 {_ago(node.alive_at)}" + (" · 보기 전용" if readonly else ""),
            style="body_medium",
        ),
        row(
            not readonly and badge(f"사람 대기 {len(inbox)}", color="tertiary_container" if inbox else None),
            badge(f"처리 중 {doing}"),
            badge(f"막힘 {blocked}", color="error_container" if blocked else None),
            paused and badge(f"멈춤 {paused}", color="error_container"),
            spacing=6, wrap=True,
        ),
        spacing=6,
        variant="filled",
    )

    inbox_nodes = []
    if not readonly:
        inbox_nodes.append(_section(f"내 처리 필요 {len(inbox)}"))
        inbox_nodes += [_inbox_card(node, t, readonly, names) for t in inbox]
        if not inbox:
            inbox_nodes.append(text("처리할 일이 없어요", style="body_small", color="on_surface_variant", padding=[0, 4]))
        if len(reports) >= 2:
            inbox_nodes.append(
                button(f"보고 {len(reports)}건 모두 확인", call("ack_all", confirm=f"보고 {len(reports)}건을 모두 '확인'으로 닫을까요?"),
                       variant="outlined", icon="done_all")
            )

    module_rows = []
    busy = lambda m: bool(m.get("paused") or m["doing"] or m["blocked"] or m["todo"])  # noqa: E731
    for m in sorted(modules, key=lambda m: not busy(m)):
        icon_name, state, color = _module_state(m)
        counts = " · ".join([state] + [f"{label} {len(m[k])}" for k, label in (("doing", "처리 중"), ("todo", "대기"), ("blocked", "막힘")) if m[k]])
        current = next((t for t in m["doing"] if t.get("progress")), None)
        if m.get("paused"):
            detail = f"멈춤: {m['paused'].get('reason') or '이유 없음'}"
        elif current:
            detail = f"{current['progress']} · {_ago(current['progress_at'])}"
        else:
            detail = _module_desc(m)
        module_rows.append(
            list_item(
                names[m["address"]],
                supporting=(f"{counts}\n{detail}" if detail else counts) if busy(m) else detail,
                leading=icon(icon_name, color=color),
                trailing=icon("chevron_right", color="on_surface_variant"),
                action=navigate("tf/module", node=node.id, addr=m["address"]),
            )
        )

    children = [n for n in tf.load_nodes(ctx.app.state.settings) if n.parent == node.id]
    child_rows = [
        list_item(
            c.layer, supporting=f"{'실행 중' if c.alive else '꺼짐'} · 보기 전용", leading=icon("account_tree"),
            trailing=icon("chevron_right", color="on_surface_variant"), action=navigate("tf/node", node=c.id),
        )
        for c in children
    ]

    mine = [] if readonly else board.get("mine", [])[:5]
    mine_rows = [
        list_item(
            t["title"], overline=f"{t['id']} · {_status(t['status'])} · {_ago(t['created_at'])}",
            action=navigate("tf/ticket", node=node.id, t=t["id"]),
        )
        for t in mine
    ]

    return screen(
        node.instance if node.is_root else f"{node.instance} {node.layer}",
        header,
        *inbox_nodes,
        _section("모듈"),
        *module_rows,
        child_rows and _section("하위 tf"),
        *child_rows,
        mine_rows and _section("내가 보낸 지시"),
        *mine_rows,
        not readonly and spacer(4),
        not readonly and button("새 지시 보내기", navigate("tf/send", node=node.id), icon="send"),
        topics=[f"tf:{node.id}"],
    )


@ui_action("tf/node", "ack")
def ack(ctx: UiContext) -> list:
    node = _writable(ctx)
    _answered(_tf(_cli(ctx).answer, node, ctx.user, [(str(ctx.arg("t", "")), "확인", "")]))
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("확인했어요"), reload()]


@ui_action("tf/node", "ack_all")
def ack_all(ctx: UiContext) -> list:
    node = _writable(ctx)
    board = _tf(_cli(ctx).board, node)
    ids = [t["id"] for t in board["inbox"] if t["kind"] != "decision"]
    if not ids:
        raise UiError("확인할 보고가 없어요")
    n = _answered(_tf(_cli(ctx).answer, node, ctx.user, [(i, "확인", "") for i in ids]))
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"보고 {n}건을 확인했어요"), reload()]


# ---- 모듈 ----


def _find_module(board: dict, addr: str) -> dict:
    for m in board["modules"]:
        if m["address"] == addr:
            return m
    raise UiError("없는 모듈이에요")


@ui_screen("tf/module")
def module_screen(ctx: UiContext) -> dict:
    node = _node(ctx)
    readonly = not node.is_root
    board = _tf(_cli(ctx).board, node)
    names = _remember(node, board)
    m = _find_module(board, ctx.params.get("addr", ""))
    current = ctx.params.get("filter", "")
    if current not in dict(MODULE_FILTERS):
        # 들어가자마자 빈 화면이 아니게: 진행·대기 → 막힘 → 최근 끝남 중 처음으로 비지 않은 것
        current = "open" if m["doing"] or m["todo"] else "blocked" if m["blocked"] else "closed" if m["closed"] else "open"
    tickets = {"open": m["doing"] + m["todo"], "blocked": m["blocked"], "closed": m["closed"]}[current]
    more = False
    if current == "closed":
        raw = ctx.params.get("pages", "1")
        pages = min(int(raw), 50) if raw.isdigit() and int(raw) > 0 else 1
        paged = _closed_tickets(ctx, node, m["address"], CLOSED_PAGE * pages)
        if paged is not None:
            tickets, more = paged
    icon_name, state, color = _module_state(m)
    counts = {"open": len(m["doing"]) + len(m["todo"]), "blocked": len(m["blocked"])}

    pause_area = None
    if not readonly and m.get("paused") is not None:
        if m.get("paused"):
            info = m["paused"]
            pause_area = column(
                text(f"멈춤 — {info.get('by') or ''} {info.get('reason') or ''}".strip(), style="body_small", color="error"),
                button("다시 켜기", call("resume", confirm=f"{m['address']}를 다시 켤까요?"), variant="tonal", icon="play_arrow"),
                spacing=8,
            )
        else:
            pause_area = row(
                text_field("reason", placeholder="멈추는 이유", weight=1),
                button("멈춤", call("pause", confirm=f"{m['address']}가 새 일을 잡지 않게 멈출까요?"), variant="outlined", icon="pause"),
                spacing=8, align="center", width="fill",
            )

    rows = []
    for t in tickets:
        if t.get("progress") and t["status"] == "doing":
            supporting = f"{t['progress']} · {_ago(t['progress_at'])}"
        elif t.get("blocked_by"):
            supporting = "기다리는 티켓: " + ", ".join(t["blocked_by"])
        elif t["status"] not in OPEN and t.get("result"):
            supporting = t["result"].splitlines()[0][:160]
        else:
            supporting = f"{_who(names, t['from'])}에게서 · {_ago(t['created_at'])}"
        rows.append(
            list_item(
                t["title"] or t["id"],
                overline=f"{t['id']} · {t['priority']} · {_kind(t['kind'])} · {_status(t['status'])}",
                supporting=supporting,
                action=navigate("tf/ticket", node=node.id, t=t["id"]),
            )
        )

    return screen(
        f"{node.instance} › {names[m['address']]}",
        card(
            row(icon(icon_name, color=color), text(state, style="title_small"), spacing=8, align="center"),
            _module_desc(m) and text(_module_desc(m), style="body_small", color="on_surface_variant"),
            pause_area,
            spacing=8,
            variant="filled",
        ),
        chips("filter", [(k, f"{label} {counts[k]}" if k in counts else label) for k, label in MODULE_FILTERS], current, action=call("filter")),
        *rows,
        more and button("더 보기", call("more"), variant="outlined", width="fill"),
        not rows and _empty("티켓이 없어요"),
        topics=[f"tf:{node.id}"],
    )


@ui_action("tf/module", "filter")
def module_filter(ctx: UiContext) -> None:
    value = ctx.text("filter", "open")
    ctx.params["filter"] = value if value in dict(MODULE_FILTERS) else "open"
    ctx.params.pop("pages", None)


@ui_action("tf/module", "more")
def module_more(ctx: UiContext) -> None:
    pages = ctx.params.get("pages", "1")
    ctx.params["pages"] = str(min(int(pages) + 1 if pages.isdigit() else 2, 50))


def _closed_tickets(ctx: UiContext, node: tf.Node, addr: str, want: int) -> tuple[list[dict], bool] | None:
    """끝난 티켓 최신순 want건과 더 있는지. 화면을 다시 그릴 때마다 처음부터 받는다(실시간 갱신에도 목록이 어긋나지 않게).
    tickets 명령이 없는 옛 tf면 None — board의 최근 5건만 보여 준다."""
    out: list[dict] = []
    before = None
    try:
        while len(out) < want:
            page = _cli(ctx).tickets(node, addr, "closed", min(100, want - len(out)), before)
            out += page["tickets"]
            before = page.get("next")
            if not before:
                return out, False
    except tf.TfError:
        return None if not out else (out, False)
    return out, True


@ui_action("tf/module", "pause")
def pause(ctx: UiContext) -> list:
    node = _writable(ctx)
    _tf(_cli(ctx).pause, node, ctx.user, ctx.params.get("addr", ""), ctx.text("reason"))
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("멈췄어요"), reload()]


@ui_action("tf/module", "resume")
def resume(ctx: UiContext) -> list:
    node = _writable(ctx)
    _tf(_cli(ctx).pause, node, ctx.user, ctx.params.get("addr", ""), "", resume=True)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("다시 켰어요"), reload()]


# ---- 티켓 ----


def _is_long(value) -> bool:
    if isinstance(value, str):
        return len(value) > 250 or value.count("\n") >= LONG_TEXT
    if isinstance(value, list):
        return any(_is_long(v) for v in value)
    if isinstance(value, dict):
        return any(_is_long(v) for v in value.values())
    return False


def _value_nodes(value, full: bool) -> list:
    if isinstance(value, str) and value.startswith(("https://", "http://")):
        return [button(value[:60], open_url(value), variant="text", icon="open_in_new")]
    if isinstance(value, str):
        return [text(value, style="body_medium", max_lines=None if full else LONG_TEXT)]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, dict):
                head = item.get("choice") or item.get("title") or ""
                rest = " · ".join(f"{v}" for k, v in item.items() if k not in ("choice", "title") and v)
                out.append(text(f"• {head}" + (f"\n  {rest}" if rest else ""), style="body_medium", max_lines=None if full else LONG_TEXT))
            else:
                out.append(text(f"• {item}", style="body_medium"))
        return out
    if isinstance(value, dict):
        return [text(f"{k}: {v}", style="body_medium") for k, v in value.items()]
    return [text(str(value), style="body_medium")]


def _body_nodes(body, full: bool) -> list:
    if not isinstance(body, dict):
        return _value_nodes(body, full)
    keys = [k for k in BODY_LABELS if k in body] + [k for k in body if k not in BODY_LABELS]
    out = []
    for k in keys:
        if body[k] in (None, "", []):
            continue
        out.append(text(BODY_LABELS.get(k, k), style="label_medium", color="on_surface_variant"))
        out += _value_nodes(body[k], full)
    return out


def _thread_entry(entry: dict, names: dict[str, str]):
    is_error = any(w in str(entry.get("type", "")) for w in ("error", "fail"))
    return column(
        row(
            is_error and icon("warning", size=16, color="error"),
            text(f"{_clock(entry.get('at'))}  {_who(names, entry.get('author', ''))}", style="label_small", color="error" if is_error else "on_surface_variant"),
            spacing=4, align="center",
        ),
        text(_humanize(names, str(entry.get("text", ""))), style="body_small", color="error" if is_error else None),
        spacing=2, padding=[4, 4],
    )


@ui_screen("tf/ticket")
def ticket_screen(ctx: UiContext) -> dict:
    node = _node(ctx)
    readonly = not node.is_root
    tid = ctx.params.get("t", "")
    t = _tf(_cli(ctx).show, node, tid)
    names = _names(ctx, node)
    full = ctx.params.get("full") == "1"
    is_open = t["status"] in OPEN
    answerable = not readonly and is_open and t["to_addr"] in HUMAN_ADDRS
    cancellable = not readonly and is_open and t["from_addr"] == "@outer"
    choices = DECISION_CHOICES if t["kind"] == "decision" else ("확인",)
    blockers = [b.get("id", b) if isinstance(b, dict) else b for b in t.get("blockers") or []]
    # 끝난 티켓은 run_id가 비므로 진행 스레드에 남은 실행 번호로 로그를 연다.
    runs = list(dict.fromkeys([t["run_id"]] if t.get("run_id") else []) | dict.fromkeys(
        m for e in t.get("thread") or [] for m in RUN_REF.findall(str(e.get("text", "")))
    ))[-3:]
    collapsible = not full and (_is_long(t.get("body")) or _is_long(t.get("result") or ""))

    if t["kind"] == "decision":
        answer_card = answerable and card(
            text("답하기", style="title_small"),
            chips("choice", [(c, c) for c in choices], ""),
            text_field("note", placeholder="코멘트(선택)", multiline=True),
            row(button("답 보내기", call("answer"), icon="send"), arrange="end", width="fill"),
            spacing=8,
            variant="outlined",
        )
    else:
        # 보고는 고를 게 "확인" 하나뿐이라 칩 없이 버튼으로
        answer_card = answerable and card(
            text_field("note", placeholder="코멘트(선택) — 달면 리더에게 피드백으로 가요", multiline=True),
            row(button("확인", call("answer", choice="확인"), icon="check"), arrange="end", width="fill"),
            spacing=8,
            variant="outlined",
        )

    return screen(
        tid,
        column(
            row(
                badge(_kind(t["kind"]), color="tertiary_container" if t["kind"] == "decision" else None),
                badge(t["priority"]),
                badge(_status(t["status"]), color="primary_container" if t["status"] == "doing" else None),
                spacing=6, wrap=True,
            ),
            text(f"{_who(names, t['from_addr'])} → {_who(names, t['to_addr'])} · {_ago(t['created_at'])}", style="body_small", color="on_surface_variant"),
            spacing=6,
        ),
        t.get("progress") and is_open and card(
            text("지금 하는 일", style="label_medium"),
            text(t["progress"], style="body_medium"),
            text(_ago(t.get("progress_at")), style="label_small", color="on_surface_variant"),
            spacing=4, color="secondary_container",
        ),
        blockers and text("기다리는 티켓: " + ", ".join(map(str, blockers)), style="body_small", color="tertiary"),
        *_body_nodes(t.get("body"), full),
        collapsible and button("전체 펼치기", call("expand"), variant="text"),
        t.get("result") and text("결과", style="label_medium", color="on_surface_variant"),
        t.get("result") and text(t["result"], style="body_medium", max_lines=None if full else LONG_TEXT),
        answer_card,
        cancellable and button("지시 취소", call("cancel", confirm="이 지시를 취소할까요?"), variant="danger", icon="close"),
        runs and row(
            *[button(f"로그 {r}", navigate("tf/log", node=node.id, run=r), variant="text", icon="description") for r in runs],
            wrap=True,
        ),
        divider(),
        _section(f"진행 스레드 {len(t.get('thread') or [])}"),
        *[_thread_entry(e, names) for e in t.get("thread") or []],
        not t.get("thread") and text("아직 기록이 없어요", style="body_small", color="on_surface_variant", padding=[0, 4]),
        not readonly and row(
            text_field("text", placeholder="스레드에 글 달기", multiline=True, weight=1),
            icon_button("send", call("note"), description="글 달기"),
            spacing=4, align="center", width="fill",
        ),
        topics=[f"tf:{node.id}:{tid}"],
    )


@ui_action("tf/ticket", "expand")
def expand(ctx: UiContext) -> None:
    ctx.params["full"] = "1"


@ui_action("tf/ticket", "answer")
def answer(ctx: UiContext) -> list:
    node = _writable(ctx)
    choice = ctx.text("choice") or str(ctx.arg("choice", "") or "")
    if not choice:
        raise UiError("답을 골라 주세요")
    _answered(_tf(_cli(ctx).answer, node, ctx.user, [(ctx.params.get("t", ""), choice, ctx.text("note"))]))
    ctx.invalidate("tf", f"tf:{node.id}", f"tf:{node.id}:{ctx.params.get('t', '')}")
    return [toast(f"'{choice}'로 답했어요"), back()]


@ui_action("tf/ticket", "cancel")
def cancel(ctx: UiContext) -> None:
    node = _writable(ctx)
    _tf(_cli(ctx).cancel, node, ctx.user, ctx.params.get("t", ""), "moonlet에서 취소")
    ctx.invalidate("tf", f"tf:{node.id}", f"tf:{node.id}:{ctx.params.get('t', '')}")


@ui_action("tf/ticket", "note")
def note(ctx: UiContext) -> None:
    node = _writable(ctx)
    value = ctx.text("text")
    if not value:
        raise UiError("글을 입력하세요")
    _tf(_cli(ctx).note, node, ctx.user, ctx.params.get("t", ""), value[:4000])
    ctx.invalidate(f"tf:{node.id}:{ctx.params.get('t', '')}")


# ---- 실행 로그 ----


@ui_screen("tf/log")
def log_screen(ctx: UiContext) -> dict:
    node = _node(ctx)
    stream = ctx.params.get("stream", "")
    if stream not in ("err", "out"):
        # 실패한 실행은 에러부터, 에러가 비어 있으면 출력
        out = _tf(_cli(ctx).logs, node, ctx.params.get("run", ""), "err")
        stream = "err" if out.strip() else "out"
        if stream == "out":
            out = _tf(_cli(ctx).logs, node, ctx.params.get("run", ""), "out")
    else:
        out = _tf(_cli(ctx).logs, node, ctx.params.get("run", ""), stream)
    tail = out[-8000:]
    return screen(
        ctx.params.get("run", "로그"),
        chips("stream", [("err", "에러"), ("out", "출력")], stream, action=call("stream")),
        len(out) > len(tail) and text("앞부분은 생략했어요(마지막 8000자)", style="label_small", color="on_surface_variant"),
        text(tail or "(비어 있음)", style="body_small"),
        topics=[f"tf:{node.id}:log"],
    )


@ui_action("tf/log", "stream")
def log_stream(ctx: UiContext) -> None:
    ctx.params["stream"] = "out" if ctx.text("stream") == "out" else "err"


# ---- 새 지시 ----


@ui_screen("tf/send")
def send_screen(ctx: UiContext) -> dict:
    node = _writable(ctx)
    return screen(
        "새 지시",
        text(f"{node.instance}의 Leader에게 보내요", style="body_small", color="on_surface_variant"),
        text_field("text", label="지시", multiline=True),
        text("우선순위", style="label_medium", color="on_surface_variant"),
        chips("priority", list(PRIORITIES), "P2"),
        text_field("refs", label="참고 티켓(선택)", placeholder="UP-3, DV-12"),
        row(button("보내기", call("send"), icon="send"), arrange="end", width="fill"),
        topics=[f"tf:{node.id}:send"],
    )


@ui_action("tf/send", "send")
def send(ctx: UiContext) -> list:
    node = _writable(ctx)
    value = ctx.text("text")
    if not value:
        raise UiError("지시 내용을 입력하세요")
    priority = ctx.text("priority", "P2")
    if priority not in dict(PRIORITIES):
        priority = "P2"
    refs = [r.strip().upper() for r in ctx.text("refs").replace(" ", ",").split(",") if r.strip()]
    r = _tf(_cli(ctx).send, node, ctx.user, value[:8000], priority, refs)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"{r.get('id', '')}로 보냈어요"), back()]


# ---- 접근 관리(집주인) ----


def _owner(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있어요")


@ui_screen("tf/access")
def access_screen(ctx: UiContext) -> dict:
    _owner(ctx)
    instances = sorted({n.instance for n in tf.load_nodes(ctx.app.state.settings)})
    users = ctx.session.scalars(
        select(User).where(User.is_owner.is_(False), User.status != UserStatus.DISABLED).order_by(User.created_at)
    ).all()
    cards = []
    for u in users:
        granted = tf.granted_instances(ctx.session, u) or set()
        cards.append(
            card(
                text(u.display_name or u.email, style="title_small"),
                u.display_name and text(u.email, style="body_small", color="on_surface_variant"),
                row(
                    *[checkbox(f"{u.id}:{i}", i in granted, label=i, action=call("grant", user=u.id, instance=i)) for i in instances],
                    spacing=8, wrap=True,
                ),
                spacing=4,
                variant="outlined",
            )
        )
    return screen(
        "TF 접근 관리",
        text("고른 tf만 그 사람의 TF 메뉴에 보여요. 하위 tf도 함께 보이고, 받은 tf가 없으면 메뉴가 사라져요.",
             style="body_small", color="on_surface_variant"),
        *cards,
        not instances and _empty("이 맥에 등록된 tf가 없어요"),
        instances and not cards and _empty("초대된 사람이 없어요", "person"),
        topics=["tf:access"],
    )


@ui_action("tf/access", "grant")
def grant(ctx: UiContext) -> None:
    _owner(ctx)
    user_id = ctx.int_arg("user")
    instance = str(ctx.arg("instance", ""))
    target = ctx.session.get(User, user_id)
    if target is None or target.is_owner:
        raise UiError("없는 사용자예요")
    granted = tf.granted_instances(ctx.session, target) or set()
    on = bool(ctx.form.get(f"{user_id}:{instance}", instance not in granted))
    tf.set_instances(ctx.session, user_id, granted | {instance} if on else granted - {instance})
    ctx.invalidate("tf:access")
