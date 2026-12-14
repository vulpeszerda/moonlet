"""tf 모니터링 — 이 맥에서 도는 tf 인스턴스의 모듈 상태·티켓을 보고, 루트 tf의 사람 inbox를 처리한다.

화면: tf(루트 목록) → tf/node(인스턴스: inbox·모듈·열린 흐름·하위 tf) → tf/module(모듈 티켓) → tf/ticket(내용·답하기·진행 스레드)
      tf/module/info·doc(모듈 설정·프롬프트) · tf/module/chat(모듈과 읽기 전용 대화) — 집주인 전용
      tf/past(확인·답한 지난 보고·결정) · tf/flows(끝난 흐름) · tf/send(새 지시) · tf/log(실행 로그) · tf/access(누구에게 어떤 tf를 줄지, 집주인 전용)
      tf/settings(모든 모듈의 에이전트·모델·노력 한꺼번에 — 집주인·루트 tf 전용, tf/node ⋮에서)
데이터는 전부 그 인스턴스의 taskforce 명령줄(tf.py)에서 온다. 하위 노드는 보기만 한다.
"""

import base64
import binascii
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from ... import claude_quota, tf, tf_module
from ...cc import EngineError, EngineOff
from ...models import User, UserStatus
from ..compat import (ANSWER_RENDERER, ATTACH_RENDERER as ANY_FILE_RENDERER, COMPOSER_RENDERER, LINK_RENDERER, SHEET_RENDERER,
                      TF_CHAT_RENDERER)
from ..nodes import (
    FORM_WIDTH, back, badge, box, button, call, card, checkbox, chips, column, composer, copy, disclosure, divider, empty_state, icon, icon_button,
    icon_item, image, image_picker, keyed, list_item, navigate, open_menu, open_url, reload, row, screen, section, sheet, spacer, status, text,
    text_field, toast,
)
from ..nodes import count as nodes_count  # _section의 인자 이름 count와 겹치지 않게
from .. import links as app_links
from .. import markdown as md
from ..registry import UiContext, UiError, ui_action, ui_screen

KST = timezone(timedelta(hours=9))
HUMAN_ADDRS = tf.HUMAN_ADDRS
OPEN = ("todo", "doing")
# 묶음(_group·카드)을 쓰는 tf 화면의 바탕: 회색 바탕 + 흰 묶음(moonlet #181). 기록·보내기 화면은 흰 바탕 그대로
GROUPED = "bg_grouped"
KIND_LABELS = {
    "decision": "결정", "report": "보고", "question": "질문", "directive": "지시", "incident": "사고",
    "engine-fix": "엔진 수정", "improve": "개선", "signal": "신호", "watch": "감시", "audit": "정기 감사", "learn": "정기 학습",
    "feedback": "피드백", "ops": "운영",
}
# blocked = 블로커(하위 일)가 남은 todo. 하위 일이 처리되는 정상 기다림이라 "막힘"이 아니다(LEADER-383).
# 빨강 "막힘"은 엔진이 블로커 사슬을 진행시킬 수 없을 때(_step의 stalled — 모듈 멈춤·엔진 꺼짐·사용량 한도)만 티켓 상세에 쓴다.
STATUS_LABELS = {"todo": "대기", "doing": "처리 중", "done": "완료", "dropped": "포기", "cancelled": "취소", "blocked": "하위 일 기다림"}
# tf #131에서 코멘트가 있어야 받는 선택. tf도 거절하지만 화면에서 먼저 막는다.
NEEDS_COMMENT = ("다른 방향", "다시 해 줘", "후속 지시")
# 티켓 본문(JSON)의 흔한 키를 사람이 읽는 순서·이름으로. 나머지 키는 뒤에 키 이름 그대로.
BODY_LABELS = {
    "question": "질문", "summary": "요약", "text": "내용", "title": "제목", "recommendation": "추천",
    "reasons": "근거", "background": "배경", "options": "선택지", "check": "확인한 것", "effect": "영향",
    "refs": "참고", "url": "링크", "scheduled_at": "예정 시각", "issue": "issue 번호",
    "suggestion": "제안", "observation": "관찰", "evidence": "근거 자료",
    "facts": "사실", "source": "출처", "subject": "주제", "note": "메모", "target": "대상", "suspicion": "의심",
    "module": "모듈", "reason": "이유", "problem": "문제", "action": "할 일", "approval": "승인", "type": "종류",
    "check": "확인한 것", "result": "결과",
}
MODULE_FILTERS = (("open", "처리 중·대기"), ("blocked", STATUS_LABELS["blocked"]), ("closed", "끝남"))
CLOSED_PAGE = 20  # 끝남 탭 [더 보기] 한 번에 더 받는 수
PRIORITIES = (("P0", "P0"), ("P1", "P1"), ("P2", "P2"), ("P3", "P3"))
LONG_TEXT = 8  # 접어 둘 때 보여 줄 줄 수(한 줄짜리 글)
MD_BLOCKS = 8  # 접어 둘 때 보여 줄 마크다운 블록 수
RUN_REF = re.compile(r"\bR-\d+\b")
# 화면에는 모듈 주소(/AU) 대신 한글 이름을 쓴다. 모듈 이름은 tf 모듈 설명(manifest summary)의 " — " 앞부분.
SPECIAL_ADDRS = {"@up": "나", "@up:AU": "나(감사 직통)", "@outer": "나", "@engine": "엔진", "@timer": "정기 일정",
                 "@await": "자동 대기"}
NAME_TTL = 300
_NAMES: dict[str, tuple[float, dict[str, str]]] = {}  # 노드 → (저장 시각, 주소 → 이름)
# 새 지시에 붙이는 사진·파일(moonlet #45). 앱이 base64로 올린다. 종류는 가리지 않는다(LEADER-469 — tf가 이름으로 형식을 정한다).
# 앱이 열 때는 서명 링크로 sandbox 헤더를 붙여 내보내므로(routers/tf.py) HTML 같은 파일도 그대로 받는다.
MAX_FILES = 4  # 사진·파일 합쳐서
MAX_FILE_BYTES = 10 * 1024 * 1024
ATTACH_RENDERER = 2  # 상대 주소 이미지·링크를 여는 앱 렌더러 버전
COPY_RENDERER = 5  # copy 명령을 아는 앱 렌더러 버전
TITLE_CLICK_RENDERER = 6  # 화면 title_click(상단 바 제목 누르기)을 아는 앱 렌더러 버전
LONG_CLICK_RENDERER = 7  # 노드 long_click(길게 누르기)을 아는 앱 렌더러 버전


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


def _ticket_data(t: dict) -> dict:
    """기계용 JSON. tf #105부터는 data 칸, 그 전 tf는 body가 JSON이었다."""
    if isinstance(t.get("data"), dict):
        return t["data"]
    return t["body"] if isinstance(t.get("body"), dict) else {}


def _data_title(data: dict) -> str | None:
    key = next((k for k in TITLE_KEYS if isinstance(data.get(k), str) and data[k].strip()), None)
    if not key:
        return None
    first = md.plain(next(line for line in data[key].strip().splitlines() if line.strip()))
    return first if len(first) <= 120 else first[:118] + "…"


def _title_of(t: dict) -> str:
    """한 줄 제목. tf #105의 title을 쓰되, 옛 티켓을 옮기며 생긴 '<종류> 티켓' 같은 빈 제목이면 data에서 찾고, 그래도 없으면 종류 이름."""
    title = (t.get("title") or "").strip()
    if title and title != f"{t.get('kind')} 티켓":
        return md.plain(title)
    return _data_title(_ticket_data(t)) or (md.plain(t["progress"]) if t.get("progress") else "") or _kind(t.get("kind", ""))


def _kind(kind: str) -> str:
    return KIND_LABELS.get(kind, kind)


def _status(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def _answered(results: list[dict]) -> int:
    skipped = [r for r in results if r.get("choice") == "건너뜀"]
    if skipped and len(skipped) == len(results):
        raise UiError(skipped[0].get("result") or "처리하지 못했어요")
    return len(results) - len(skipped)


def _module_state(m: dict) -> tuple[str, str]:
    """(상태 이름, 상태 tone)."""
    if m.get("paused"):
        return "멈춤", "blocked"
    if m.get("doing"):
        return "처리 중", "live"
    if m.get("blocked"):
        return STATUS_LABELS["blocked"], "idle"
    if m.get("todo"):
        return "대기", "idle"
    return "쉼", "idle"


# 상태 색 규칙(#30): 초록 live = 처리 중, 노랑 human = 사람 차례, 빨강 blocked = 정말 멈춤(엔진이 진행시킬 수 없음, LEADER-879),
# 회색 idle = 대기·하위 일 기다림·쉼, 청록 done = 끝남. 알약은 "지금 누가 손대고 있나" 하나로 고른다(LEADER-383).
# 색 값은 앱 테마(라이트·다크)에 있고, 여기서는 tone 이름만 쓴다(docs/design-system.md '상태 표시').
STATUS_TONES = {"doing": "live", "todo": "idle", "blocked": "idle", "done": "done", "dropped": "idle", "cancelled": "idle"}


def _dot(tone: str):
    return status("", tone, style="dot")


def _pill(label: str, tone: str = "idle"):
    return status(label, tone)


def _priority_pill(priority: str):
    # 평범한 우선순위(P2·P3)는 회색으로 두어 급한 것만 눈에 띄게. P1은 주의 색(warning).
    if priority == "P1":
        return badge(priority, color="warning_bg")
    return _pill(priority, "blocked" if priority == "P0" else "idle")


def _status_pill(state: str):
    return _pill(_status(state), STATUS_TONES.get(state, "idle"))


def _kind_pill(kind: str):
    return _pill(_kind(kind), "human" if kind == "decision" else "idle")


def _stat(value: int, label: str, tone: str):
    """숫자 타일. 0이면 차분하게, 아니면 tone 바탕으로."""
    # 폰 목록 카드에서 타일이 66dp라 가로 여백을 sm으로 둬야 '의견 필요'가 한 줄에 들어간다(issue #84)
    return column(
        text(str(value), style="headline_small", font_weight="semibold", color=f"status_{tone}_text" if value else "text"),
        text(label, style="label_small", color=f"status_{tone}_text" if value else "text_muted"),
        spacing="none", bg=f"status_{tone}_bg" if value else "track", radius="lg", padding=["sm", "sm"], weight=1,
    )


def _open_flows(board: dict) -> dict[str, list[tuple[dict, dict | None]]]:
    """tf 전체에서 지금 열린 흐름(issue #178·DV-252, UP-161). 흐름 = trace 뿌리가 같은 티켓 묶음.
    trace는 뿌리 티켓에서 그대로 이어받는 값(예: `/:LEADER-392`)이라 같은 값끼리 한 흐름이다. trace가 없으면 티켓 하나가 한 흐름.
    값은 (티켓, 맡은 모듈) 목록 — 모듈 열의 열린 티켓(todo·doing·blocked)과 받은 일(inbox, 모듈은 None)."""
    rows = [(x, m) for m in board["modules"] for k in OPEN + ("blocked",) for x in m[k]] + [(x, None) for x in board["inbox"]]
    groups: dict[str, list[tuple[dict, dict | None]]] = {}
    for x, m in rows:
        groups.setdefault(x.get("trace") or x["id"], []).append((x, m))
    return groups


def _stats(node: tf.Node, board: dict):
    """숫자 타일. 루트 tf는 사람 기준(의견 필요·보고·진행중·멈춤, issue #139·#178), 보기 전용 하위 tf는 진행중·멈춤만.
    진행중·멈춤은 열린 흐름을 겹치지 않게 나눈 수라 둘을 더하면 열린 흐름 수다(LEADER-879)."""
    flows = _open_flows(board)
    stalled = sum(1 for members in flows.values() if _flow_step(board, members, node)["stalled"])
    moving = (_stat(len(flows) - stalled, "진행중", "idle"), _stat(stalled, "멈춤", "blocked"))
    if not node.is_root:
        return row(*moving, spacing="sm", width="fill")
    inbox = board["inbox"]
    reports = sum(map(_is_report, inbox))
    return row(
        _stat(len(inbox) - reports, "의견 필요", "human"),
        _stat(reports, "보고", "done"),
        *moving,  # moonlet tf가 스스로 시작한 일까지 열린 흐름(issue #178, UP-161)
        spacing="sm", width="fill",
    )


# ---- 열린 흐름(issue #139·#178, DV-252) ----
# 사람이 알고 싶은 것은 "지금 무슨 흐름이 돌고 있나, 정말 멈춘 게 있나"다(내가 시킨 것뿐 아니라 moonlet tf가 스스로
# 시작한 것까지, UP-161). 블로커가 걸린 것 자체는 정상 기다림이라 흐름마다 지금 일하는 티켓을 한 줄로 보이고,
# 엔진이 그 흐름을 진행시킬 수 없을 때(모듈 멈춤·엔진 꺼짐·사용량 한도)만 '멈춤'으로 친다 — 시간이 오래 걸린 것만으로는
# 멈춤이 아니다(LEADER-879). 처리 중·줄 서 있음·하위 일·내 답·알림 대기는 진행중이다.


def _chain(board: dict, t: dict) -> list[tuple[dict, dict | None]]:
    """지시와, blocked_by를 따라가 닿는 열린 티켓들 — (티켓, 맡은 모듈). 사람(@up) 티켓은 모듈 None.
    tf board는 열린 티켓을 모두 모듈 열이나 inbox에 주므로 board만으로 따라간다(tf show를 더 부르지 않는다)."""
    index = {x["id"]: (x, m) for m in board["modules"] for k in OPEN + ("blocked",) for x in m[k]}
    index.update({x["id"]: (x, None) for x in board["inbox"]})
    out, seen, todo = [], set(), [t["id"]]
    while todo:
        tid = todo.pop(0)
        if tid in seen:
            continue
        seen.add(tid)
        x, m = index.get(tid, (t, None) if tid == t["id"] else (None, None))
        if x is None:
            continue  # 끝난 블로커 — tf가 곧 풀어 준다
        out.append((x, m))
        todo += x.get("blocked_by") or []
    return out


def _step_from(board: dict, members: list[tuple[dict, dict | None]], node: tf.Node | None = None) -> dict:
    """어느 티켓 묶음(지시의 블로커 사슬, 또는 흐름 전체)의 지금 단계: {"text": 한 줄, "stalled": 멈춤 이유 또는 None,
    "human": 내 답을 기다리는지, "working": 지금 차례인 티켓을 누가 처리 중(doing)인지, "wake": 알림 대기의 깨울 시각(없으면 0)}."""
    names = {m["address"]: _module_name(m, board.get("leader", "")) for m in board["modules"]}
    ids = {x["id"] for x, _ in members}
    # 잎 = 아직 열린 블로커가 없는 티켓(지금 누군가의 차례)
    leaves = [(x, m) for x, m in members if not set(x.get("blocked_by") or []) & ids] or members[-1:]
    mine_turn = next((x for x, _ in leaves if x["to"] in HUMAN_ADDRS), None)
    if mine_turn:
        return {"text": f"내 답을 기다려요 · {_title_of(mine_turn)}", "stalled": None, "human": True, "working": False,
                "id": mine_turn["id"]}
    doing = sorted((p for p in leaves if p[0]["status"] == "doing"),
                   key=lambda p: p[0].get("progress_at") or p[0].get("updated_at") or 0, reverse=True)
    x, m = (doing or leaves)[0]
    who = _who(names, x["to"])
    # 차례인 티켓이 모두 알림(fyi) todo면 tf가 일부러 다음 실행까지 미루는 중 — 깨울 시각까지는 멈춤이 아니다(issue #192, tf #268)
    fyi_only = all(p.get("fyi") and p["status"] == "todo" for p, _ in leaves)
    wake = max((p.get("fyi_wake_at") or 0 for p, _ in leaves), default=0) if fyi_only else 0
    if x["status"] == "doing":
        when = _ago(x.get("progress_at") or x.get("updated_at"))
        line = f"{who} 처리 중 · {md.plain(x['progress']) if x.get('progress') else _title_of(x)}" + (f" · {when}" if when else "")
    elif fyi_only:
        # 사전 확인([gates])만으로 끝나는 실행은 claude를 안 띄워 알림을 못 챙긴다 — claude가 뜨는 실행만 센다(tf #274, DV-368)
        line = f"{who}에게 급하지 않은 알림으로 왔어요 · claude가 뜨는 다음 차례에 함께" + (f" · 늦어도 {_hm(wake)}" if wake else "")
    else:
        line = f"{who} 차례를 기다려요 · {_title_of(x)}"
    return {"text": line, "stalled": _stall(board, names, members, x, m, node), "human": False,
            "working": x["status"] == "doing", "wake": wake, "fyi": fyi_only, "id": x["id"], "to": x["to"],
            "at": x.get("progress_at") or x.get("updated_at")}


def _stall(board: dict, names: dict[str, str], members: list[tuple[dict, dict | None]], x: dict, m: dict | None,
           node: tf.Node | None) -> str | None:
    """엔진이 이 묶음을 지금 진행시킬 수 없으면 그 이유, 아니면 None — 위 원인이 먼저(LEADER-879)."""
    paused = next((mm for _, mm in members if mm and mm.get("paused")), None)
    if paused:
        return f"{_who(names, paused['address'])} 모듈이 멈춤 — {paused['paused'].get('reason') or '이유 없음'}"
    if node is not None and node.paused:
        return "tf가 멈춰 있어요"  # 인스턴스 멈춤(UX-243) — 엔진은 떠 있다
    if node is not None and not node.alive:
        return f"엔진이 꺼져 있어요 · 신호 {_ago(node.alive_at)}"
    # Claude 로그인 끊김 알림을 보낸 노드(UP-378 B) — 한도면 알림 상태를 세우지 않으니 아래 한도 줄과 같이 서지 않는다
    if node is not None and node.id in tf.LOGIN_OUT:
        return tf.LOGIN_STALL
    # 차례 모듈이 일시 실패(종료 코드 75)로 쉬는 중이고 Claude 사용량 한도가 걸려 있으면 한도가 풀릴 때까지 못 띄운다
    until = (board.get("claude_quota") or {}).get("limited_until") or 0
    if x["status"] == "todo" and m and m.get("backoff_until") and until > time.time():
        return f"사용량 한도에 걸려 못 해요 · {_hm(until)}에 풀려요"
    return None


def _step(board: dict, t: dict, node: tf.Node | None = None) -> dict:
    """열린 티켓 t 하나의 지금 단계 — t와 그 블로커 사슬(blocked_by)만 본다(티켓 상세의 '막힘' 표시용)."""
    return _step_from(board, _chain(board, t), node)


def _flow_step(board: dict, members: list[tuple[dict, dict | None]], node: tf.Node | None = None) -> dict:
    """흐름 하나의 지금 단계 — 흐름 멤버와, 그 블로커 사슬(_chain)에 닿는 다른 trace의 티켓까지 본다.
    Leader가 지시를 기존 티켓에 덧붙이면 블로커의 trace가 달라, 멤버만 보면 일하는 중인데 '멈춤'이 됐다(LEADER-666)."""
    seen, wide = set(), []
    for t, _ in members:
        for p in _chain(board, t):
            if p[0]["id"] not in seen:
                seen.add(p[0]["id"])
                wide.append(p)
    return _step_from(board, wide, node)


def _flow_title(key: str, members: list[tuple[dict, dict | None]]) -> tuple[str, str]:
    """흐름에서 보일 티켓 id와 제목 — 반드시 같은 티켓을 가리킨다(DV-256).
    시작 티켓이 지금 열려 있으면 그 티켓. 아니면(시작 티켓이 타이머처럼 빈 껍데기로 끝남, DV-245) 이 흐름에서
    가장 먼저 생긴 열린 티켓으로 id·제목을 함께 대신한다(show를 더 부르지 않는다) — 번호·제목·링크가 어긋나면 안 된다."""
    root_id = key.rsplit(":", 1)[-1]
    local = next((x for x, _ in members if x["id"] == root_id), None)
    if local:
        return root_id, _title_of(local)
    earliest = min(members, key=lambda p: p[0].get("created_at") or 0)[0]
    return earliest["id"], _title_of(earliest)


def _flow_row(ctx: UiContext, node: tf.Node, key: str, members: list[tuple[dict, dict | None]], step: dict):
    """흐름 한 줄 — 보일 티켓 제목과 지금 단계(issue #178·DV-252). 누르면 그 티켓 상세로(UP-161, DV-256)."""
    shown_id, title = _flow_title(key, members)
    pill = (_pill("멈춤", "blocked") if step["stalled"] else _pill("내 답 기다림", "human") if step["human"]
            else _status_pill("doing" if step["working"] else "todo"))
    started = min(x.get("created_at") or 0 for x, _ in members)
    return _row_item(
        column(
            row(pill, text(f"{shown_id} · {_ago(started)}", style="label_small", color="on_surface_variant", max_lines=1),
                spacing="sm", align="center"),
            text(title, style="body_medium", max_lines=2),
            text(step["text"], style="body_small", color="on_surface_variant", max_lines=2),
            step["stalled"] and text(step["stalled"], style="body_small", color="status_blocked_text", max_lines=2),
            spacing="xs", weight=1,
        ),
        _chevron(),
        click=navigate("tf/ticket", node=node.id, t=shown_id),
        long_click=_long_copy(ctx, shown_id),
    )


def _flow_order(step: dict) -> tuple[int, float]:
    """흐름 정렬 순서 — 멈춤 → 내 답 기다림 → 처리 중 → 대기(예정 시각 빠른 순, 없으면 맨 뒤에 tf 순서, DV-371)."""
    if step["stalled"]:
        return (0, 0)
    if step["human"]:
        return (1, 0)
    if step["working"]:
        return (2, 0)
    wake = step.get("wake") or 0
    return (3, wake) if wake else (4, 0)


def _flow_rows(ctx: UiContext, node: tf.Node, board: dict, flows: dict[str, list[tuple[dict, dict | None]]]):
    """흐름 목록 — 멈춤 → 내 답 기다림 → 처리 중 → 대기 순, 같은 묶음은 tf 순서(안정 정렬, issue #141과 같은 기준)."""
    steps = {key: _flow_step(board, members, node) for key, members in flows.items()}
    ordered = sorted(flows.items(), key=lambda kv: _flow_order(steps[kv[0]]))
    return [keyed(_flow_row(ctx, node, key, members, steps[key]), f"flows/{key}") for key, members in ordered]


def _closed_flow_row(ctx: UiContext, node: tf.Node, key: str, members: list[tuple[dict, dict | None]]):
    """끝난 흐름 한 줄(moonlet #178, DV-252) — 마지막으로 끝난 티켓의 상태·시각과 보일 티켓 제목(DV-256)."""
    shown_id, title = _flow_title(key, members)
    last = max((x for x, _ in members), key=lambda x: x.get("updated_at") or 0)
    return _row_item(
        column(
            row(_status_pill(last["status"]), text(f"{shown_id} · {_ago(last.get('updated_at'))}",
                style="label_small", color="on_surface_variant", max_lines=1), spacing="sm", align="center"),
            text(title, style="body_medium", max_lines=2),
            spacing="xs", weight=1,
        ),
        _chevron(),
        click=navigate("tf/ticket", node=node.id, t=shown_id),
        long_click=_long_copy(ctx, shown_id),
    )


def _group(*rows, key: str | None = None):
    """둥근 배경 하나에 줄을 모으고 사이에 구분선.
    key(DV-934): 묶음 key. 줄에 key(`<묶음>/<줄>`)가 있으면 그 위 선은 `<줄 key>:line` — 다시 받을 때 앱이 바뀐 줄만 펼치고 접으며
    선도 그 줄과 함께 접힌다. 묶음 이름을 앞에 붙여 같은 티켓이 두 묶음에 있어도 key가 겹치지 않는다(겹치면 delta.dedupe가 지운다)."""
    items = [r for r in rows if r]
    if not items:
        return None
    children = []
    for i, r in enumerate(items):
        if i:
            line = divider(color="line", padding=["none", "md"])
            children.append(keyed(line, f"{r['key']}:line") if "key" in r else line)
        children.append(r)
    group = column(*children, spacing="none", bg="surface", radius="lg", width="fill")
    return keyed(group, key) if key else group


def _row_item(*children, click=None, long_click=None):
    return row(*children, spacing="md", align="center", width="fill", padding=["md", "md"], click=click,
               **({"long_click": long_click} if long_click else {}))


def _long_copy(ctx: UiContext, tid: str):
    """티켓 목록 줄을 길게 누르면 번호 복사(moonlet #166, 짧게 누르기는 그 티켓을 연다). long_click을 모르는 옛 앱에는 없음."""
    return copy(tid, f"{tid} 복사했어요") if ctx.client_version >= LONG_CLICK_RENDERER else None


def _empty(message: str, icon_name: str = "info"):
    return empty_state(icon_name, message)


def _section(title: str, count: int | None = None, trailing=None, alert: bool = False, tone: str = "idle"):
    return row(
        text(title, style="title_medium", font_weight="semibold"),
        count is not None and (nodes_count(count, tone="human") if alert and count else _pill(str(count), tone)),
        spacer("none", weight=1),
        trailing,
        spacing="sm", align="center", width="fill", padding=["lg", "xs", "none", "xs"],
    )


def _chevron():
    return icon("chevron_right", size="m", color="text_faint")


def human_turn_titles(ctx: UiContext) -> list[str] | None:
    """볼 수 있는 루트 tf의 사람 차례(보고 아닌 inbox) 제목들. 하나라도 못 읽으면 None(홈이 tf 때문에 실패하지 않게).
    홈 숫자 배지(human_turns)와 출근 알림의 tf 줄(morning.py)이 함께 쓴다."""
    out = []
    for node in _visible_nodes(ctx):
        if not node.is_root or not node.alive:
            continue
        try:
            inbox = _cli(ctx).board(node)["inbox"]
        except Exception:  # 시간 초과·형식 오류까지 — 알약만 빼고 홈은 그린다
            return None
        out += [_title_of(t) for t in inbox if not tf.is_report(t)]
    return out


def human_turns(ctx: UiContext) -> int | None:
    """볼 수 있는 루트 tf의 사람 차례 수. 홈 숫자 배지용 — 하나라도 못 읽으면 None."""
    titles = human_turn_titles(ctx)
    return None if titles is None else len(titles)


# ---- 루트 목록 ----


_hm = claude_quota.hm


def _claude_line(boards: list[dict]):
    """Claude 계정 사용량(쓴 %, LEADER-916) — 5시간 세션·이번 주 두 줄(AR-22, LEADER-402). 계산은 claude_quota(전체메뉴 > Claude 화면과 같음).
    %는 계정 토큰 조회(UP-177)에서, 그게 안 되면 board 값만으로. 둘 다 없으면 그리지 않는다."""
    quota = claude_quota.quota_lines(boards, usage=claude_quota.oauth_usage())
    if not quota:
        return None
    return column(
        text("Claude 사용량" + (f" · {_ago(quota['at'])} 기준" if quota["at"] else ""), style="label_small", color="text_muted"),
        *[row(
            _dot(l["tone"]),
            # 글자가 커도 점 옆 칸 안에서 줄바꿈한다(wrap이면 글이 점 아래로 내려감 — 1.3배 스냅샷)
            text(l["label"], style="body_medium", color=f"status_{l['tone']}_text" if l["tone"] != "idle" else "on_surface_variant",
                 weight=1),
            spacing="sm", align="center", width="fill",
        ) for l in quota["lines"]],
        spacing="xs", padding=["none", "xs"],
    )


# ---- 인스턴스 멈춤·다시 켜기(집주인 지시 LEADER-918, 화면 명세 UX-243, taskforce-engine#448) ----
# 멈춘 동안 엔진 프로세스는 떠 있고(새 실행·정기점검·자동 업데이트만 쉰다), 다시 켜기는 서버가 그 노드의 tf CLI를 직접 부른다.
# 그래서 moonlet 노드 자신(이 층의 Leader·DV)도 멈출 수 있다 — 확인 문구만 바꾼다.
PAUSE_CONFIRM = "멈춘 동안 새 일·정기점검·자동 업데이트를 하지 않아요. 다시 켜면 밀린 tf 업데이트부터 해요"
SELF_PAUSE_CONFIRM = ("멈춘 동안 새 일·정기점검·자동 업데이트를 하지 않아요. Moonlet을 고치는 Leader·DV도 함께 쉬어요. "
                      "다시 켤 때는 이 화면의 [다시 켜기]를 눌러 주세요. 다시 켜면 밀린 tf 업데이트부터 해요")
RESUMING_TEXT = "tf 업데이트부터 하고 있어요"
ROLLED_BACK_TEXT = "다시 켤 때 tf 업데이트가 안 돼 이전 버전으로 되돌렸어요"


def _can_toggle(ctx: UiContext, node: tf.Node) -> bool:
    """멈추기·다시 켜기 버튼은 집주인과 루트 tf에만 — 접근을 받은 가족과 하위 tf는 표시만(UX-243)."""
    return ctx.user.is_owner and node.is_root


def _state_label(node: tf.Node) -> str:
    return "멈춤" if node.paused else "켜는 중" if node.resuming else "실행 중" if node.alive else "꺼짐"


def _paused_line(ctx: UiContext, node: tf.Node) -> str:
    """'3시간 전부터 쉬는 중 · 점검·업데이트도 쉬어요' — 멈춘 시각은 `ticket summary`의 paused.at. 못 읽으면 시각만 뺀다."""
    try:
        info = _cli(ctx).summary(node).get("paused")
    except (tf.TfError, AttributeError):
        info = None
    since = tf.iso_ts(info.get("at")) if isinstance(info, dict) else None
    return (f"{_ago(since)}부터 쉬는 중" if since else "쉬는 중") + " · 점검·업데이트도 쉬어요"


def _resume_failed(node: tf.Node):
    err = tf.RESUME_FAILED.get(node.id)
    return text(f"다시 켜지 못했어요: {err}", style="body_small", color="error") if err else None


def _rolled_back(node: tf.Node):
    return text(ROLLED_BACK_TEXT, style="body_small", color="on_surface_variant") if tf.rolled_back(node.id) else None


@ui_screen("tf")
def tf_home(ctx: UiContext) -> dict:
    roots = sorted((n for n in _visible_nodes(ctx) if n.is_root), key=lambda n: (not n.alive, n.id))
    cards = []
    for node in roots:
        alive = node.alive
        body = []
        # 카드 안 자식 key(DV-934): 다시 받을 때 결정 요청 줄·진행 줄만 펼치고 접힌다. tf 카드가 여럿이어도 겹치지 않게 tf id를 앞에 붙인다
        def k(name: str, pre: str = f"{node.id}/") -> str:
            return pre + name
        if node.paused:
            # 멈춘 tf는 '꺼짐' 카드처럼 짧게 — [새 지시 보내기] 자리에 [다시 켜기](UX-243)
            body.append(keyed(text(_paused_line(ctx, node), style="body_small", color="on_surface_variant"), k("paused")))
            if fail := _resume_failed(node):
                body.append(keyed(fail, k("resume-failed")))
            if _can_toggle(ctx, node):
                body.append(keyed(button("다시 켜기", call("resume", node=node.id), variant="tonal", icon="play_arrow", width="fill"),
                                  k("resume")))
        elif node.resuming:
            body.append(keyed(text(RESUMING_TEXT, style="body_small", color="on_surface_variant"), k("resuming")))
        elif alive:
            if rolled := _rolled_back(node):
                body.append(keyed(rolled, k("rolled-back")))
            try:
                board = _cli(ctx).board(node)
            except tf.TfError as e:
                body.append(text(f"불러오지 못했어요: {e}", style="body_small", color="error"))
            else:
                names = _remember(node, board)
                doing = [t for m in board["modules"] for t in m["doing"]]
                body.append(keyed(_stats(node, board), k("stats")))
                # 결정 답하기·새 지시는 카드에서 바로 시작한다(issue #127). 줄은 2개까지, 전체 수는 위 숫자가 알려 준다
                asks = [t for t in board["inbox"] if not _is_report(t)]
                body.append(_group(*[keyed(_inbox_row(ctx, node, t, False, names), k(f"asks/{t['id']}")) for t in asks[:2]],
                                   key=k("asks")))
                for t in doing[:1 if asks else 2]:
                    body.append(keyed(row(
                        _dot("live"),
                        text(_who(names, t["to"]), style="label_medium", font_weight="semibold"),
                        text(t["progress"] or _title_of(t), style="body_small", color="on_surface_variant", max_lines=1, weight=1),
                        spacing="sm", align="center", width="fill",
                    ), k(f"doing/{t['id']}")))
                if not doing:
                    closed = sorted((t for m in board["modules"] for t in m["closed"]), key=lambda t: t["updated_at"] or 0)
                    if closed:
                        last = closed[-1]
                        body.append(keyed(row(
                            icon("history", size="s", color="outline"),
                            text(f"{_ago(last['updated_at'])} · {_who(names, last['to'])} · {_title_of(last)}",
                                 style="body_small", color="on_surface_variant", max_lines=1, weight=1),
                            spacing="sm", align="center", width="fill",
                        ), k("last")))
                body.append(keyed(button("새 지시 보내기", navigate("tf/send", node=node.id), variant="tonal", icon="send", width="fill"),
                                  k("send")))
        else:
            body.append(text(f"마지막 신호 {_ago(node.alive_at)}", style="body_small", color="on_surface_variant"))
        cards.append(keyed(card(
            row(
                _dot("live" if alive else "idle"),
                text(node.instance, style="title_large", font_weight="semibold", weight=1),
                text(_state_label(node), style="label_medium", color="status_live_text" if alive else "text_muted"),
                _chevron(),
                spacing="sm", align="center", width="fill",
            ),
            *body,
            spacing="md", padding="lg",
            click=navigate("tf/node", node=node.id),
        ), f"node:{node.id}"))
    # 목록에는 tf 카드만 둔다. Claude 사용량·접근 관리는 각 tf 화면(tf/node) 안으로 옮겼다(LEADER-662, UP-228)
    return screen(
        "TF",
        *cards,
        not cards and _empty("이 맥에서 도는 tf가 없어요" if ctx.user.is_owner else "받은 tf가 없어요"),
        topics=["tf"],
        bg=GROUPED,
    )


# ---- 인스턴스(노드) ----


def _inbox_row(ctx: UiContext, node: tf.Node, t: dict, readonly: bool, names: dict[str, str]):
    headline = _title_of(t)
    sender = _who(names, t["from"]) + (" · 감사 직통" if t.get("to") == "@up:AU" else "")
    return _row_item(
        column(
            row(
                _kind_pill(t["kind"]),
                text(f"{t['id']} · {sender} · {_ago(t['created_at'])}", style="label_small", color="on_surface_variant", max_lines=1),
                spacing="sm", align="center",
            ),
            text(headline, style="body_medium", max_lines=2),
            spacing="xs", weight=1,
        ),
        # 보고는 바로 확인, 의견이 필요한 것은 내용을 봐야 하니 열어서 답한다
        not readonly and _is_report(t) and button("확인", call("ack", t=t["id"]), variant="tonal")
        or _chevron(),
        click=navigate("tf/ticket", node=node.id, t=t["id"]),
        long_click=_long_copy(ctx, t["id"]),
    )


def _module_row(node: tf.Node, m: dict, names: dict[str, str]):
    state, tone = _module_state(m)
    busy = state != "쉼"
    current = next((t for t in m["doing"] if t.get("progress")), None)
    if m.get("paused"):
        detail = f"멈춤 — {m['paused'].get('reason') or '이유 없음'}"
    elif current:
        detail = f"{current['progress']} · {_ago(current['progress_at'])}"
    else:
        detail = _module_desc(m)
    # 개수마다 알약을 따로 그려 처리 중인 모듈에서도 대기·하위 일 기다림 수가 보인다(issue #118). 색은 STATUS_TONES(LEADER-383)
    if m.get("paused"):
        pills = [_pill(state, tone)]
    else:
        pills = [_pill(f"{_status(k)} {len(m[k])}", STATUS_TONES[k]) for k in ("doing", "todo", "blocked") if m[k]]
    return _row_item(
        _dot(tone),
        column(
            row(
                text(names[m["address"]], style="title_small", font_weight="semibold", color=None if busy else "on_surface_variant"),
                *pills,
                spacing="sm", align="center", wrap=True,
            ),
            detail and text(detail, style="body_small", color="on_surface_variant", max_lines=1),
            spacing="none", weight=1,
        ),
        _chevron(),
        click=navigate("tf/module", node=node.id, addr=m["address"]),
    )


@ui_screen("tf/node")
def node_screen(ctx: UiContext) -> dict:
    node = _node(ctx)
    readonly = not node.is_root
    board = _tf(_cli(ctx).board, node)
    names = _remember(node, board)
    modules = board["modules"]
    inbox = board["inbox"]
    # 답을 골라야 하는 것과 확인만 하면 되는 보고를 나눠 보인다(#54)
    asks = [t for t in inbox if not _is_report(t)]
    reports = [t for t in inbox if _is_report(t)]
    # 순서는 고정한다(#47): 상태로 정렬하면 갱신 때마다 줄이 뛴다. Leader(사람의 창구)만 맨 위, 나머지는 tf가 주는 순서.
    ordered = sorted(modules, key=lambda m: m["address"] != board.get("leader"))

    children = [n for n in tf.load_nodes(ctx.app.state.settings) if n.parent == node.id]
    # 지금 열린 흐름: 내가 시킨 것뿐 아니라 moonlet tf가 스스로 시작한 것까지(issue #178·#139, DV-252, UP-161)
    flows = {} if readonly else _open_flows(board)

    # 본문 덩이마다 key(DV-934): 섹션이 조건에 따라 생기고 빠져도 아래 묶음이 같은 key로 남아 바뀐 줄만 움직인다
    return screen(
        node.instance if node.is_root else f"{node.instance} {node.layer}",
        keyed(row(
            _dot("live" if node.alive else "idle"),
            text((f"멈춤 · {_paused_line(ctx, node)}" if node.paused
                  else f"켜는 중 · {RESUMING_TEXT}" if node.resuming
                  else f"엔진 {'실행 중' if node.alive else '꺼짐'} · 신호 {_ago(node.alive_at)}") + (" · 보기 전용" if readonly else ""),
                 style="body_medium", color="on_surface_variant", weight=1),
            spacing="sm", align="center", padding=["none", "xs"], width="fill",
        ), "status"),
        node.paused and (fail := _resume_failed(node)) and keyed(fail, "resume-failed"),
        node.alive and not node.resuming and (rolled := _rolled_back(node)) and keyed(rolled, "rolled-back"),
        # 멈춤이 한도 때문인지 보이게(issue #129). 맥 한 대의 모든 tf가 같은 계정이라 하위 tf에도 같은 값(LEADER-662).
        # Claude 계정은 집주인 것이라 집주인에게만(접근을 받은 가족은 안 본다)
        ctx.user.is_owner and keyed(_claude_line([board]), "claude"),
        keyed(_stats(node, board), "stats"),
        # 순서는 사람 기준(issue #139): 내가 답할 것 → 내가 읽을 것 → 내가 시킨 일 → 모듈 안
        not readonly and asks and keyed(_section("의견이 필요해요", len(asks), alert=True), "asks-head"),
        not readonly and asks and _group(*[keyed(_inbox_row(ctx, node, t, readonly, names), f"asks/{t['id']}") for t in asks], key="asks"),
        not readonly and reports and keyed(_section(
            "보고", len(reports),
            trailing=button("모두 확인", call("ack_all", confirm=f"보고 {len(reports)}건을 모두 '확인'으로 닫을까요?"),
                            variant="tonal", icon="done_all"),
        ), "reports-head"),
        not readonly and reports and _group(*[keyed(_inbox_row(ctx, node, t, readonly, names), f"reports/{t['id']}") for t in reports],
                                            key="reports"),
        not readonly and not inbox and keyed(_section("내 처리 필요"), "inbox-empty-head"),
        not readonly and not inbox and _group(_row_item(icon("check_circle", size="m", color="primary"),
                                                        text("처리할 일이 없어요", style="body_medium", color="on_surface_variant")),
                                              key="inbox-empty"),
        # 확인·답하면 위 목록에서 빠지니 다시 볼 길을 바로 아래에 둔다(moonlet #152)
        not readonly and _group(_row_item(icon("history", size="m", color="outline"),
                                          text("지난 보고·결정", style="body_medium", weight=1), _chevron(),
                                          click=navigate("tf/past", node=node.id)), key="past"),
        flows and keyed(_section("열린 흐름", len(flows)), "flows-head"),
        flows and _group(*_flow_rows(ctx, node, board, flows), key="flows"),
        # 끝난 흐름은 목록에서 빠지니 다시 볼 길을 바로 아래에 둔다(moonlet #178, DV-252)
        not readonly and _group(_row_item(icon("history", size="m", color="outline"),
                                          text("지난 흐름", style="body_medium", weight=1), _chevron(),
                                          click=navigate("tf/flows", node=node.id)), key="flows-past"),
        keyed(_section("모듈", len(modules)), "modules-head"),
        _group(*[keyed(_module_row(node, m, names), f"modules/{m['address']}") for m in ordered], key="modules"),
        children and keyed(_section("하위 tf"), "children-head"),
        children and _group(*[
            keyed(_row_item(icon("account_tree", size="m", color="secondary"),
                            column(text(c.layer, style="title_small"), text(f"{_state_label(c)} · 보기 전용", style="body_small", color="on_surface_variant"), spacing="none", weight=1),
                            _chevron(), click=navigate("tf/node", node=c.id)), f"children/{c.id}")
            for c in children
        ], key="children"),
        actions=_node_menu(ctx, node),
        topics=[f"tf:{node.id}"],
        # 가장 자주 하는 일이라 스크롤과 상관없이 늘 보이게 떠 있는 버튼으로(issue #43 → 집주인 지시 fab)
        # 렌더러 2 이하 앱에는 compat이 본문 맨 위로 낮추니 key를 붙여 둔다
        # 멈춘 tf는 [다시 켜기]가 그 자리에(UX-243) — 집주인만, 접근을 받은 가족은 버튼 없이 머리 줄 표시만
        fab=None if readonly else (
            (keyed(button("다시 켜기", call("resume"), icon="play_arrow"), "resume") if _can_toggle(ctx, node) else None)
            if node.paused else keyed(button("새 지시 보내기", navigate("tf/send", node=node.id), icon="send"), "send")),
        bg=GROUPED,
    )


def _node_menu(ctx: UiContext, node: tf.Node) -> list | None:
    """앱 바 오른쪽은 ⋮ 하나(UP-252): 접근 관리 · 전체 설정(루트 tf만 — 하위 tf는 보기 전용). 집주인에게만.
    접근은 인스턴스 단위라 하위 tf에서도 그 인스턴스의 접근 관리로 간다(LEADER-662).
    바텀시트를 못 그리는 옛 앱에는 지금처럼 👤 하나(_module_menu와 같은 이유) — 전체 설정 입구가 없다."""
    if not ctx.user.is_owner:
        return None
    access = navigate("tf/access", instance=node.instance)
    if ctx.client_version < SHEET_RENDERER:
        return [icon_button("person", access, description="접근 관리")]
    menu = sheet(node.instance, card(
        icon_item("접근 관리", "person", supporting="이 tf를 볼 수 있는 사람을 초대·관리해요", action=access),
        node.is_root and icon_item("전체 설정", "tune", supporting="모든 모듈의 에이전트·모델·노력을 한꺼번에 바꿔요",
                                   action=navigate("tf/settings", node=node.id)),
        # 가끔 쓰는 동작이라 카드에 늘 두지 않고 ⋮ 안에(UX-243). 멈춘·켜는 중인 tf는 [다시 켜기]가 화면에 있으니 뺀다
        _can_toggle(ctx, node) and node.alive and not node.resuming and icon_item(
            "이 tf 멈추기", "pause", supporting="새 일·정기점검·자동 업데이트를 쉬어요",
            action=call("pause", confirm=SELF_PAUSE_CONFIRM if node.id == ctx.app.state.settings.cc_tf_node else PAUSE_CONFIRM)),
        padding="none", spacing="none",
    ))
    return [icon_button("more_vert", menu, description="tf 메뉴")]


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
    ids = [t["id"] for t in board["inbox"] if _is_report(t)]
    if not ids:
        raise UiError("확인할 보고가 없어요")
    n = _answered(_tf(_cli(ctx).answer, node, ctx.user, [(i, "확인", "") for i in ids]))
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"보고 {n}건을 확인했어요"), reload()]


def _toggle_node(ctx: UiContext, node_id: str) -> tf.Node:
    node = next((n for n in _visible_nodes(ctx) if n.id == node_id), None)
    if node is None:
        raise UiError("볼 수 없는 tf예요")
    if not node.is_root:
        raise UiError("하위 tf는 보기만 할 수 있어요")
    if not ctx.user.is_owner:
        raise UiError("tf 멈추기·다시 켜기는 집주인만 할 수 있어요")
    return node


@ui_action("tf/node", "pause")
def node_pause(ctx: UiContext) -> list:
    node = _toggle_node(ctx, ctx.params.get("node", ""))
    _tf(_cli(ctx).instance, node, ctx.user)
    for d in (tf.RESUMING, tf.RESUME_FAILED, tf.ROLLED_BACK):
        d.pop(node.id, None)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("멈췄어요"), reload()]


def _resume(ctx: UiContext, node_id: str) -> list:
    """다시 켜기 — 실패하면 화면에 빨간 '다시 켜지 못했어요: …'를 남기고 [다시 켜기]로 다시 시도하게 한다(UX-243)."""
    node = _toggle_node(ctx, node_id)
    try:
        _cli(ctx).instance(node, ctx.user, resume=True)
    except tf.TfError as e:
        tf.RESUME_FAILED[node.id] = str(e)
        ctx.invalidate("tf", f"tf:{node.id}")
        return [toast("다시 켜지 못했어요"), reload()]
    tf.RESUME_FAILED.pop(node.id, None)
    tf.ROLLED_BACK.pop(node.id, None)
    tf.RESUMING[node.id] = time.time()  # watch의 instance.resume_upgraded가 지운다
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("다시 켰어요 · tf 업데이트부터 해요"), reload()]


@ui_action("tf/node", "resume")
def node_resume(ctx: UiContext) -> list:
    return _resume(ctx, ctx.params.get("node", ""))


@ui_action("tf", "resume")
def home_resume(ctx: UiContext) -> list:
    return _resume(ctx, str(ctx.arg("node", "")))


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
        # 들어가자마자 빈 화면이 아니게: 처리 중·대기 → 하위 일 기다림 → 최근 끝남 중 처음으로 비지 않은 것
        current = "open" if m["doing"] or m["todo"] else "blocked" if m["blocked"] else "closed" if m["closed"] else "open"
    tickets = {"open": m["doing"] + m["todo"], "blocked": m["blocked"], "closed": m["closed"]}[current]
    more = False
    if current == "closed":
        paged = _closed_tickets(ctx, node, m["address"], CLOSED_PAGE * _pages(ctx))
        if paged is not None:
            tickets, more = paged
    state, tone = _module_state(m)
    counts = {"open": len(m["doing"]) + len(m["todo"]), "blocked": len(m["blocked"])}

    # 멈춰 있으면 중요한 정보라 머리 카드에, 아니면 멈추기는 거의 안 쓰는 비상용이라 맨 아래에 작게 둔다.
    pause_area = pause_footer = None
    if not readonly and m.get("paused") is not None:
        if m.get("paused"):
            info = m["paused"]
            pause_area = row(
                text(f"{_who(names, info.get('by') or '')} · {info.get('reason') or '이유 없음'}", style="body_small", color="error", weight=1),
                button("다시 켜기", call("resume", confirm=f"{names[m['address']]}를 다시 켤까요?"), variant="tonal", icon="play_arrow"),
                spacing="sm", align="center", width="fill",
            )
        elif ctx.params.get("pausing") == "1":
            pause_footer = column(
                text(f"{names[m['address']]}가 새 일을 잡지 않게 멈춰요", style="body_small", color="on_surface_variant"),
                text_field("reason", placeholder="멈추는 이유(선택)", width="fill"),
                row(
                    button("취소", call("pausing", on=""), variant="text"),
                    button("멈춤", call("pause", confirm=f"{names[m['address']]}가 새 일을 잡지 않게 멈출까요?"), variant="outlined", icon="pause"),
                    spacing="sm", align="center",
                ),
                spacing="sm", padding="lg", width="fill",
            )
        else:
            pause_footer = button("이 모듈 멈추기", call("pausing", on="1"), variant="text")

    # 필터마다 다른 묶음 key(DV-934): 필터를 바꾸면 줄이 한꺼번에 접히고 펼쳐지지 않고 새 묶음으로 바로 바뀐다
    group = f"tickets:{current}"
    rows = [keyed(_ticket_row(ctx, node, t, names), f"{group}/{t['id']}") for t in tickets]
    return screen(
        f"{node.instance} › {names[m['address']]}",
        column(
            row(_dot(tone), text(state, style="title_medium", font_weight="semibold"),
                *[_pill(f"{_status(k)} {len(m[k])}") for k in ("doing", "todo", "blocked") if m[k] and not (_status(k) == state and len(m[k]) == 1)],  # "처리 중"에 "처리 중 1"을 또 달지 않게
                spacing="sm", align="center", wrap=True),  # 큰 글자에서 '하위 일 기다림 N'이 잘리지 않게(issue #86과 같이)
            _module_desc(m) and text(_module_desc(m), style="body_small", color="on_surface_variant"),
            pause_area,
            spacing="sm", bg="surface", radius="lg", padding="lg", width="fill",
        ),
        chips("filter", [(k, f"{label} {counts[k]}" if k in counts else label) for k, label in MODULE_FILTERS], current, action=call("filter")),
        _group(*rows, key=group),
        more and button("더 보기", call("more"), variant="outlined", width="fill"),
        not rows and _empty("티켓이 없어요"),
        pause_footer,
        actions=_module_menu(ctx, node, m["address"], names[m["address"]]),
        topics=[f"tf:{node.id}"],
        bg=GROUPED,
    )


def _module_menu(ctx: UiContext, node: tf.Node, addr: str, name: str) -> list | None:
    """모듈 상세(LEADER-733): 설정·프롬프트 보기와 읽기 전용 대화는 자주 쓰는 길이 아니라 앱 바 ⋮ 바텀시트 뒤에 둔다(UP-236).
    모듈 글과 Claude 계정은 집주인 것이라 집주인에게만. 엔진 몫 주소(@await 등)는 홈·프롬프트가 없어 뺀다.
    바텀시트를 못 그리는 옛 앱에는 ⋮를 달지 않는다(따로 메뉴 화면을 두지 않음).
    "이 모듈과 대화하기"(#571 3단계, UP-247 안 A): 그리핀 화면을 tf 스택에 그리는 앱은 누를 때 그 모듈의 대화 목록(대화가 없으면 새 대화)을 연다
    (chat_open — 누른 때의 대화 수로 고른다). 옛 앱은 옛 화면(업데이트 안내)으로."""
    if not (ctx.user.is_owner and addr.startswith("/")) or ctx.client_version < SHEET_RENDERER:
        return None
    talk = call("chat_open") if ctx.client_version >= TF_CHAT_RENDERER else navigate("tf/module/chat", node=node.id, addr=addr)
    menu = sheet(name, card(
        icon_item("설정·프롬프트 보기", "description", supporting="모델·받는 일·역할 문서를 봐요",
                  action=navigate("tf/module/info", node=node.id, addr=addr)),
        icon_item("이 모듈과 대화하기", "chat", supporting="일할 때와 같은 규칙으로 묻고 답해요 · 읽기만 해요", action=talk),
        padding="none", spacing="none",
    ))
    return [icon_button("more_vert", menu, description="모듈 메뉴")]


def _ticket_row(ctx: UiContext, node: tf.Node, t: dict, names: dict[str, str]):
    if t.get("progress") and t["status"] == "doing":
        sub, sub_color = f"{t['progress']} · {_ago(t['progress_at'])}", "primary"
    elif t.get("blocked_by"):
        sub, sub_color = None, None  # 아래에 누를 수 있는 블로커 줄로 따로 보여 준다
    elif t["status"] not in OPEN and t.get("result"):
        sub, sub_color = md.plain(t["result"])[:160], "on_surface_variant"
    else:
        sub, sub_color = f"{_who(names, t['from'])}에게서", "on_surface_variant"
    when = t["updated_at"] if t["status"] not in OPEN else t["created_at"]
    return _row_item(
        column(
            row(
                _status_pill(t["status"] if not t.get("blocked_by") else "blocked"),
                text(f"{t['id']} · {_kind(t['kind'])}" + (f" · {t['priority']}" if t["priority"] in ("P0", "P1") else ""),
                     style="label_small", color="on_surface_variant", max_lines=1, weight=1),
                text(_ago(when), style="label_small", color="on_surface_variant"),
                spacing="sm", align="center", width="fill",
            ),
            text(_title_of(t), style="body_medium", font_weight="medium", max_lines=2),
            sub and text(sub, style="body_small", color=sub_color, max_lines=2),
            t.get("blocked_by") and row(
                text("기다리는 티켓", style="label_small", color="on_surface_variant"),
                *[_pill(b) | {"click": navigate("tf/ticket", node=node.id, t=b)} for b in t["blocked_by"]],
                spacing="xs", align="center", wrap=True,
            ),
            spacing="xs", weight=1,
        ),
        click=navigate("tf/ticket", node=node.id, t=t["id"]),
        long_click=_long_copy(ctx, t["id"]),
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


def _pages(ctx: UiContext) -> int:
    raw = ctx.params.get("pages", "1")
    return min(int(raw), 50) if raw.isdigit() and int(raw) > 0 else 1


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


@ui_action("tf/module", "chat_open")
def module_chat_open(ctx: UiContext) -> list:
    """⋮ "이 모듈과 대화하기"(#571 3단계, UP-247 안 A): 그 모듈의 대화 목록 — 대화가 하나도 없으면 바로 새 대화(tf_chat.entry).
    tf 스택에 쌓으니 뒤로 가면 이 모듈 화면이다."""
    from ... import tf_chat  # tf_chat이 이 화면 모듈을 쓴다(순환을 피해 여기서)
    node, addr = _owner_module(ctx)
    route, params = tf_chat.entry(ctx, node, addr)
    return [navigate(route, **params)]


@ui_action("tf/module", "pausing")
def pausing(ctx: UiContext) -> None:
    """맨 아래 "이 모듈 멈추기"를 누르면 이유 입력과 멈춤 버튼을 펼친다(취소면 접는다)."""
    if ctx.arg("on", "") == "1":
        ctx.params["pausing"] = "1"
    else:
        ctx.params.pop("pausing", None)


@ui_action("tf/module", "pause")
def pause(ctx: UiContext) -> list:
    node = _writable(ctx)
    _tf(_cli(ctx).pause, node, ctx.user, ctx.params.get("addr", ""), ctx.text("reason"))
    ctx.params.pop("pausing", None)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("멈췄어요"), reload()]


@ui_action("tf/module", "resume")
def resume(ctx: UiContext) -> list:
    node = _writable(ctx)
    _tf(_cli(ctx).pause, node, ctx.user, ctx.params.get("addr", ""), "", resume=True)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast("다시 켰어요"), reload()]


# ---- 모듈 상세: 설정·프롬프트 보기 · 읽기 전용 대화(집주인 지시 LEADER-733) ----
# 홈 위치·설정·시스템 프롬프트는 엔진 명령 `human module`로 받고, 글은 그 홈에서 읽기만 한다(tf_module.py). 홈은 고치지 않는다.


def _owner_module(ctx: UiContext) -> tuple[tf.Node, str]:
    if not ctx.user.is_owner:
        raise UiError("모듈 설정과 대화는 집주인만 볼 수 있어요")
    node = _node(ctx)
    addr = ctx.params.get("addr", "")
    if not tf.MODULE_ADDR.match(addr):
        raise UiError("없는 모듈이에요")
    return node, addr


def _info(ctx: UiContext, node: tf.Node, addr: str) -> tf_module.ModuleInfo:
    return _tf(tf_module.load_info, _cli(ctx), node, addr)


def _kv(label: str, value: str, sub: str | None = None):
    return _row_item(
        text(label, style="body_medium", color="on_surface_variant"),
        column(text(value, style="body_medium", font_weight="medium", align="end"),
               sub and text(sub, style="body_small", color="on_surface_variant", align="end"),
               spacing="none", weight=1, align="end"),
    )


def _is_script(info: tf_module.ModuleInfo) -> bool:
    run = info.manifest.get("run") or {}
    return bool(run.get("command") and "taskforce.sdk.agent_module" not in " ".join(map(str, run["command"])))


def _model_editable(ctx: UiContext, info: tf_module.ModuleInfo) -> bool:
    """설정 줄을 눌러 바꿀 수 있나: 엔진이 고를 목록을 줬고(스크립트·옛 엔진에서 목록 모르는 backend면 없음) 앱이 바텀시트를 그린다.
    집주인 확인은 _owner_module이 이미 했다."""
    return bool(info.home and not _is_script(info) and (info.backends or info.choices) and ctx.client_version >= SHEET_RENDERER)


def _setting_rows(info: tf_module.ModuleInfo, editable: bool) -> list:
    run = info.manifest.get("run") or {}
    models = info.agent.get("models") or {}
    backends = info.agent.get("backends") or {}
    timers = info.manifest.get("timers") or []
    accepts = [a.get("kind") for a in info.manifest.get("accepts") or [] if a.get("kind")]
    script = _is_script(info)
    if script:
        head = [_kv("실행 방식", "스크립트(LLM 없음)")]
    elif info.backends:  # 엔진이 에이전트마다 고를 목록을 준다(taskforce-engine#432, UX-227): 에이전트 · 모델 · 노력
        head = [_agent_row(info, editable), _model_effort_row(info, editable)]
    else:  # 옛 엔진: 모델만 바꾸고 노력(effort)은 적혀 있을 때만 보기
        head = [_kv("실행 방식", f"에이전트 · {info.backend}"),
                _model_row(info, None if info.backend == "claude" else f"{info.backend}의 모델", editable),
                info.agent.get("effort") and _kv("노력(생각 깊이)", str(info.agent["effort"]))]
    rows = [
        *head,
        *[_kv(f"{_kind(k)} 일의 모델", str(v)) for k, v in models.items()],
        *[_kv(f"{_kind(k)} 일의 에이전트", str(v)) for k, v in backends.items()],
        _kv("동시 실행", str(run.get("concurrency", 1))),
        run.get("timeout") and _kv("한 번 실행 한도", str(run["timeout"])),
        accepts and _kv("받는 일", ", ".join(_kind(k) for k in accepts)),
        *[_kv(f"정기 일정 · {t.get('name')}", _cron_label(str(t["cron"])) if t.get("cron") else str(t.get("every") or ""))
          for t in timers],
    ]
    return [r for r in rows if r]


def _cron_label(expr: str) -> str:
    """cron → "30분마다"·"매시 15분"·"매일 오전 9:00"(그리핀 예약의 풀이 cc_schedule.from_cron). 못 풀면 원문."""
    from . import cc_schedule  # cc → tf → cc_schedule → cc 순환을 피해 쓸 때 불러온다
    f = cc_schedule.from_cron(expr)
    if f["kind"] == "minutes":
        return f"{f['every_m']}분마다"
    if f["kind"] == "hours":
        return cc_schedule.time_label(f) if f["every_h"] == "1" else f"{f['every_h']}시간마다 {int(f['minute'])}분"
    if f["kind"] in ("daily", "weekdays"):
        return f"{dict(cc_schedule.KINDS)[f['kind']]} {cc_schedule.time_label(f)}"
    return expr


MODEL_APPLIES = "바꾸면 다음 실행부터 적용돼요. 지금 하고 있는 일은 원래 모델로 끝나요. 엔진을 다시 켤 필요는 없어요."


def _model_opts(info: tf_module.ModuleInfo) -> list[tuple[str, str]]:
    """칩 목록 — 엔진 model_choices에서만 만든다. 지금 값이 목록에 없으면(손으로 적은 이름) 그 값도 넣는다."""
    cur = str(info.agent.get("model") or "")
    vals = list(info.choices or [])
    if cur not in vals:
        vals.append(cur)
    return [(v, v or "기본") for v in vals]


def _model_row(info: tf_module.ModuleInfo, sub: str | None, editable: bool):
    """모델 — 누르면 바텀시트에서 엔진 목록(model_choices) 칩으로 골라 [저장](LEADER-733 할 일 2, 엔진 #391).
    못 바꿀 때(목록 없음·옛 앱)는 보기만."""
    cur = str(info.agent.get("model") or "")
    value = column(text(cur or "기본", style="body_medium", align="end",
                        **({"font_weight": "medium"} if editable else {"color": "text_muted"})),
                   sub and text(sub, style="body_small", color="on_surface_variant", align="end"),
                   spacing="none", weight=1, align="end")
    label = text("모델", style="body_medium", color="on_surface_variant")
    if not editable:
        return _row_item(label, value)
    kept = [f"{_kind(k)} 일은 따로 정한 모델({v})을 그대로 써요." for k, v in (info.agent.get("models") or {}).items()]
    return _row_item(
        label, value, icon("chevron_right", color="text_muted"),
        click=sheet("모델", section("모델"), chips("model", _model_opts(info), cur),
                    text(MODEL_APPLIES, style="body_small", color="text_muted"),
                    kept and text(" ".join(kept), style="body_small", color="text_muted"),
                    button("저장", call("set_model"), width="fill")),
    )


@ui_action("tf/module/info", "set_model")
def set_model(ctx: UiContext) -> list:
    node = _writable(ctx)
    _, addr = _owner_module(ctx)
    info = _info(ctx, node, addr)
    model, cur = ctx.text("model"), str(info.agent.get("model") or "")
    if model == cur:
        return [toast("바뀐 곳이 없어요")]
    if _is_script(info) or model not in (info.choices or []):
        raise UiError("고를 수 없는 모델이에요")
    _tf(_cli(ctx).set_model, node, ctx.user, addr, model)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"다음 실행부터 {model or '기본 모델'}로 돌아요"), reload()]


# ---- 에이전트 · 모델 · 노력(집주인 지시 LEADER-883, 설계 UX-227·결정 UP-252) ----
# 고를 목록은 엔진 `module show`의 model_choices.backends에서만 받는다(taskforce-engine#432). 그리핀 화면(cc.py)의 목록은
# 그리핀 엔진 것이라 섞지 않는다 — 섞으면 tf 엔진이 거절하는 값을 고를 수 있다. 바꾸기도 엔진 명령으로만(홈 파일을 고치지 않음).

AGENT_APPLIES = "에이전트를 바꾸면 모델·노력은 그 에이전트의 기본으로 돌아가요. 다음 실행부터 적용돼요."


def _agent_label(b: str) -> str:
    from .cc_schedule import AGENT_LABELS  # cc → tf → cc_schedule → cc 순환을 피해 쓸 때 불러온다
    return AGENT_LABELS.get(b, b)


def _effort_label(e: str) -> str:
    from .cc import EFFORT_LABELS
    return EFFORT_LABELS.get(e, e) if e else "기본"


def _efforts_of(choice: dict, model: str) -> list[str] | None:
    """그 모델에 고를 노력 단계(None = 노력 없음). 엔진 efforts_for와 같은 규칙: 목록에 있는 모델은 그 모델 것, 아니면 에이전트 공통."""
    for m in choice.get("models") or []:
        if m.get("model") == model:
            return m.get("efforts")
    return choice.get("efforts")


def _choice_label(model: str, effort: str, choice: dict) -> str:
    """'모델 · 노력' 값(정하지 않은 것은 '기본'). 그 모델에 노력이 없으면 모델만."""
    return f"{model or '기본'} · {_effort_label(effort)}" if _efforts_of(choice, model) else model or "기본"


def _conf_label(c: dict, backends: dict) -> str:
    """엔진 set-all 결과의 before·after({backend, model, effort}) → 'Claude Code · opus · 높음'."""
    b = c.get("backend") or "claude"
    return f"{_agent_label(b)} · {_choice_label(c.get('model') or '', c.get('effort') or '', backends.get(b) or {})}"


def _kept_line(models: dict, backends: dict) -> str | None:
    """종류별로 따로 정해 두어 바꾼 뒤에도 남는 것 한 줄. models·backends = {종류: 값}."""
    parts = []
    for k in sorted({*models, *backends}):
        what = "·".join(x for x in (backends.get(k) and f"에이전트({_agent_label(backends[k])})",
                                    models.get(k) and f"모델({models[k]})") if x)
        parts.append(f"{_kind(k)} 일은 따로 정한 {what}{'을' if models.get(k) else '를'} 그대로 써요.")  # 모델(…)을 · 에이전트(…)를
    return " ".join(parts) or None


def _agent_chips(backends: dict, cur: str, action=None):
    return chips("backend", [(b, _agent_label(b)) for b in backends], cur, action=action)


def _model_effort_body(backend: str, choice: dict, model: str, effort: str) -> list:
    """모델 · 노력 시트 안(모듈 설정·전체 설정이 같이 쓴다): 엔진이 준 모델 칩(엔진이 목록을 모르면 이름 입력칸) + 그 모델의 노력 칩."""
    if choice.get("models") is not None:
        opts = [(str(m["model"]), str(m["model"]) or "기본") for m in choice["models"]]
        if model not in dict(opts):  # 손으로 적은 지금 값
            opts.append((model, model))
        out = [section("모델"), chips("model", opts, model)]
    else:
        out = [section("모델"), text_field("model", value=model, width="fill",
                                         placeholder="OpenRouter 모델 id" if backend == "opencode" else "모델 이름 · 비우면 기본")]
    levels = _efforts_of(choice, model)
    if levels:
        out += [section("노력"), chips("effort", [("", "기본"), *[(e, _effort_label(e)) for e in levels]],
                                     effort if effort in levels else "")]
    else:
        out.append(text("이 모델은 노력을 고르지 않아요", style="body_small", color="text_muted"))
    return out


def _value(label: str, editable: bool):
    return column(text(label, style="body_medium", align="end", **({"font_weight": "medium"} if editable else {"color": "text_muted"})),
                  spacing="none", weight=1, align="end")


def _unusable_lines(unusable: dict) -> list[str]:
    """못 쓰는 에이전트 {키: 엔진 error} → 회색 줄 글(issue #705): 이름들 한 줄 + 이유 한 번.
    이유는 앞의 에이전트 이름을 뺀 꼴이 모두 같으면 그 하나, 다르면 서로 다른 문구만 한 줄씩(이름째로), 이름을 깔끔히 못 빼면 첫 문구 하나만."""
    if not unusable:
        return []
    names = "·".join(_agent_label(b) for b in unusable)
    errs = list(dict.fromkeys(unusable.values()))
    heads = [next((n for n in (b, _agent_label(b)) if e.startswith(n + " ")), None) for b, e in unusable.items()]
    if None in heads:
        reasons = errs[:1]
    elif len(errs) > 1 and len(rest := {e[len(h):].strip() for h, e in zip(heads, unusable.values())}) == 1:
        reasons = [*rest]
    else:
        reasons = errs
    return [f"{names}{_josa(names, '는')} 이 모듈에서 쓸 수 없어요.", *reasons]


def _agent_row(info: tf_module.ModuleInfo, editable: bool):
    """에이전트 — 누르면 바텀시트에서 쓸 수 있는 에이전트 칩으로 골라 [저장]. 못 쓰는 에이전트는 칩에서 빼고 회색 줄로 한 번만(issue #705)."""
    label = text("에이전트", style="body_medium", color="on_surface_variant")
    value = _value(_agent_label(info.backend), editable)
    if not editable:
        return _row_item(label, value)
    backends = info.backends or {}
    usable = {b: c for b, c in backends.items() if not c.get("error") or b == info.backend}  # 지금 값은 못 써도 남긴다
    unusable = {b: c["error"] for b, c in backends.items() if b not in usable}
    return _row_item(
        label, value, icon("chevron_right", color="text_muted"),
        click=sheet("에이전트", section("에이전트"), _agent_chips(usable, info.backend),
                    *[text(t, style="body_small", color="text_muted") for t in _unusable_lines(unusable)],
                    text(AGENT_APPLIES, style="body_small", color="text_muted"),
                    button("저장", call("set_backend"), width="fill")),
    )


def _model_effort_row(info: tf_module.ModuleInfo, editable: bool):
    """모델 · 노력 한 줄 — 누르면 바텀시트(모델 칩·노력 칩·적용 시점·종류별로 남는 설정) → [저장]."""
    choice = (info.backends or {}).get(info.backend) or {}
    model, effort = str(info.agent.get("model") or ""), str(info.agent.get("effort") or "")
    label = text("모델 · 노력", style="body_medium", color="on_surface_variant")
    value = _value(_choice_label(model, effort, choice), editable)
    if not editable:
        return _row_item(label, value)
    kept = _kept_line(info.agent.get("models") or {}, info.agent.get("backends") or {})
    return _row_item(
        label, value, icon("chevron_right", color="text_muted"),
        click=sheet("모델 · 노력", *_model_effort_body(info.backend, choice, model, effort),
                    text(MODEL_APPLIES, style="body_small", color="text_muted"),
                    kept and text(kept, style="body_small", color="text_muted"),
                    button("저장", call("set_model_effort"), width="fill")),
    )


def _agent_info(ctx: UiContext) -> tuple[tf.Node, str, tf_module.ModuleInfo]:
    node = _writable(ctx)
    _, addr = _owner_module(ctx)
    info = _info(ctx, node, addr)
    if _is_script(info) or not info.backends:
        raise UiError("이 모듈은 에이전트를 바꿀 수 없어요")
    return node, addr, info


@ui_action("tf/module/info", "set_backend")
def set_backend(ctx: UiContext) -> list:
    node, addr, info = _agent_info(ctx)
    b = ctx.text("backend")
    if b not in info.backends:
        raise UiError("고를 수 없는 에이전트예요")
    if b == info.backend:
        return [toast("바뀐 곳이 없어요")]
    if err := info.backends[b].get("error"):
        raise UiError(f"이 Mac에서 쓸 수 없는 에이전트예요: {err}")
    _tf(_cli(ctx).set_model, node, ctx.user, addr, backend=b)  # 모델·노력은 엔진이 그 에이전트 기본으로 돌린다
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"다음 실행부터 {_agent_label(b)}{_josa(_agent_label(b), '로')} 돌아요"), reload()]


@ui_action("tf/module/info", "set_model_effort")
def set_model_effort(ctx: UiContext) -> list:
    node, addr, info = _agent_info(ctx)
    choice = info.backends.get(info.backend) or {}
    cur_m, cur_e = str(info.agent.get("model") or ""), str(info.agent.get("effort") or "")
    model = ctx.text("model", cur_m)
    effort = ctx.text("effort", cur_e)  # 노력 칩이 없으면(그 모델은 노력 없음) 그대로
    listed = choice.get("models")
    if listed is not None and model != cur_m and model not in [str(m["model"]) for m in listed]:
        raise UiError("고를 수 없는 모델이에요")
    # 모델을 바꿔 고른 노력이 새 모델에 없으면 노력은 넘기지 않는다 — 엔진이 그 모델 기본으로 돌린다
    give_e = effort != cur_e and (not effort or effort in (_efforts_of(choice, model) or ()))
    if model == cur_m and not give_e:
        return [toast("바뀐 곳이 없어요")]
    r = _tf(_cli(ctx).set_model, node, ctx.user, addr, model if model != cur_m else None, effort=effort if give_e else None)
    if not r.get("changed", True):
        return [toast("바뀐 곳이 없어요")]
    after = r.get("after") or {"model": model, "effort": effort}
    what = _choice_label(after.get("model") or "", after.get("effort") or "", choice)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"다음 실행부터 {what}{_josa(what, '로')} 돌아요"), reload()]


@ui_screen("tf/module/info")
def module_info_screen(ctx: UiContext) -> dict:
    node, addr = _owner_module(ctx)
    names = _names(ctx, node)
    info = _info(ctx, node, addr)
    name = _who(names, addr)
    editable = _model_editable(ctx, info)
    return screen(
        f"{name} 설정",
        info.home is None and row(
            icon("warning", size="m", color="error"),
            text("모듈 홈을 찾지 못해 설정·플레이북을 읽지 못했어요. 규칙만 보여요.", style="body_small", color="error", weight=1),
            spacing="sm", align="center", bg="surface", radius="lg", padding="lg", width="fill",
        ),
        _section("설정"),
        _group(*_setting_rows(info, editable)) if info.home else _empty("설정 파일을 읽지 못했어요"),
        # 편집(지시 2·LEADER-883): 엔진 set-model로 바꾼다(홈 파일을 직접 고치지 않는다). 못 바꾸면 안내를 두지 않는다
        editable and text(("" if info.backends else "모델은 ") + "눌러서 바꿀 수 있어요. 바꾸면 다음 실행부터 적용돼요.",
                          style="body_small", color="text_muted", padding=["none", "xs"]),
        _section("프롬프트", len(info.docs)),
        text("모듈이 일할 때 이 순서로 받아요. 위가 우선이에요.", style="body_small", color="on_surface_variant", padding=["none", "xs"]),
        _group(*[_doc_row(node, addr, d, i) for i, d in enumerate(info.docs, 1)]),
        info.skills and _section("스킬", len(info.skills)),
        info.skills and text("일의 종류에 맞을 때 모듈이 꺼내 읽는 절차예요.", style="body_small", color="on_surface_variant", padding=["none", "xs"]),
        info.skills and _group(*[_doc_row(node, addr, d) for d in info.skills]),
        info.masked and text(f"비밀처럼 보이는 글자 {info.masked}곳을 가렸어요.", style="body_small", color="on_surface_variant",
                             padding=["none", "xs"]),
        topics=[f"tf:{node.id}"],
        bg=GROUPED,
    )


def _doc_row(node: tf.Node, addr: str, d: tf_module.Doc, order: int | None = None):
    return _row_item(
        column(
            text(f"{order}. {d.title}" if order else d.title, style="body_medium", font_weight="medium"),
            text(d.source or f"{len(d.text):,}자", style="body_small", color="on_surface_variant", max_lines=2),
            spacing="none", weight=1,
        ),
        _chevron(),
        click=navigate("tf/module/doc", node=node.id, addr=addr, doc=d.key),
    )


@ui_screen("tf/module/doc")
def module_doc_screen(ctx: UiContext) -> dict:
    node, addr = _owner_module(ctx)
    d = _info(ctx, node, addr).doc(ctx.params.get("doc", ""))
    if d is None:
        raise UiError("없는 글이에요")
    return screen(
        d.title,
        text(f"{d.source} · {len(d.text):,}자", style="body_small", color="on_surface_variant", padding=["none", "xs"]),
        column(*md.blocks(d.text), spacing="xs", bg="surface", radius="lg", padding="lg", width="fill"),
        topics=[f"tf:{node.id}"],
        bg=GROUPED,
    )


@ui_screen("tf/module/chat")
def module_chat_screen(ctx: UiContext) -> dict:
    """옛 앱(렌더러 26 이하)의 모듈 대화 입구(#571 3단계). 대화는 이제 세션 엔진에 남는 그리핀식 대화라 옛 앱은 그리지 못한다 —
    업데이트 안내만 보인다(UX-184 '옛 앱' 두 길 중 작은 쪽). 메모리에만 있던 옛 대화는 옮기지 않았다."""
    node, addr = _owner_module(ctx)
    name = _who(_names(ctx, node), addr)
    return screen(
        f"{name}{_josa(name, '와')} 대화",
        empty_state("chat", "앱을 업데이트하면 대화를 쓸 수 있어요"),
        text("모듈과의 대화가 그리핀처럼 여러 개를 두고 이어 가는 대화로 바뀌었어요. 새 앱으로 업데이트해 주세요.",
             style="body_small", color="on_surface_variant", padding=["none", "xs"]),
        topics=[f"tf:{node.id}"],
        bg=GROUPED,
    )


# ---- 지난 보고·결정(moonlet #152) ----
# 사람이 확인·답한 티켓은 tf에서 지워지지 않고 끝남(done 등)이 될 뿐이라, 사람 주소의 끝난 티켓을 최신순으로 보여 준다.


@ui_screen("tf/past")
def past_screen(ctx: UiContext) -> dict:
    node = _writable(ctx)
    names = _names(ctx, node)
    want = CLOSED_PAGE * _pages(ctx)
    found = [p for p in (_closed_tickets(ctx, node, addr, want) for addr in HUMAN_ADDRS) if p is not None]
    merged = sorted((t for tickets, _ in found for t in tickets), key=lambda t: (t["updated_at"] or 0, t["id"]), reverse=True)
    more = any(m for _, m in found) or len(merged) > want
    rows = [keyed(_ticket_row(ctx, node, t, names), f"past/{t['id']}") for t in merged[:want]]
    return screen(
        "지난 보고·결정",
        text("확인하거나 답한 것, 최근 것부터", style="body_medium", color="on_surface_variant", padding=["none", "xs"]),
        _group(*rows, key="past"),
        more and button("더 보기", call("more"), variant="outlined", width="fill"),
        not rows and _empty("이 tf 버전에서는 볼 수 없어요" if not found else "아직 확인한 보고가 없어요", "history"),
        topics=[f"tf:{node.id}"],
        bg=GROUPED,
    )


@ui_action("tf/past", "more")
def past_more(ctx: UiContext) -> None:
    module_more(ctx)


# ---- 지난 흐름(moonlet #178, DV-252, UP-161) ----
# "열린 흐름"에서 끝나면 빠지는 흐름을 최신순으로 보여 준다. board가 모듈마다 이미 들고 있는 최근 끝난 티켓만
# 보므로(tf/past처럼 더 받아 오지 않는다) 호출이 늘지 않고, "최근 것부터 N개면 충분하다"는 요청에도 맞다.


@ui_screen("tf/flows")
def flows_past_screen(ctx: UiContext) -> dict:
    node = _writable(ctx)
    board = _tf(_cli(ctx).board, node)
    open_keys = set(_open_flows(board))
    groups: dict[str, list[tuple[dict, dict | None]]] = {}
    for m in board["modules"]:
        for x in m["closed"]:
            key = x.get("trace") or x["id"]
            if key not in open_keys:  # 일부만 끝난 흐름은 아직 '열린 흐름' 쪽(DV-252)
                groups.setdefault(key, []).append((x, m))
    ordered = sorted(groups.items(), key=lambda kv: max(x.get("updated_at") or 0 for x, _ in kv[1]), reverse=True)
    rows = [keyed(_closed_flow_row(ctx, node, key, members), f"flows/{key}") for key, members in ordered[:CLOSED_PAGE]]
    return screen(
        "지난 흐름",
        text("끝난 흐름, 최근 것부터", style="body_medium", color="on_surface_variant", padding=["none", "xs"]),
        _group(*rows, key="flows"),
        not rows and _empty("끝난 흐름이 없어요", "history"),
        topics=[f"tf:{node.id}"],
    )


# ---- 티켓 ----


def _is_long(value) -> bool:
    if isinstance(value, str):
        return len(md.blocks(value)) > MD_BLOCKS or len(value) > 1200
    if isinstance(value, list):
        return any(_is_long(v) for v in value)
    if isinstance(value, dict):
        return any(_is_long(v) for v in value.values())
    return False


def _value_nodes(value, full: bool) -> list:
    if isinstance(value, str) and value.startswith(("https://", "http://")):
        return [md.link_buttons(value)]
    if isinstance(value, str):
        # 모듈이 쓴 본문·결과는 마크다운이라 블록으로 풀어 그린다
        out = md.blocks(value)
        return out if full else out[:MD_BLOCKS]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, dict):
                if item.get("label"):
                    # tf #131 data.options: {"id", "label", "effect", "recommended"}
                    head = f"{item['id']}: {item['label']}" if item.get("id") else str(item["label"])
                    head += " (추천)" if item.get("recommended") is True else ""
                    skip = ("id", "label", "recommended")
                else:
                    head = item.get("choice") or item.get("title") or ""
                    skip = ("choice", "title")
                rest = " · ".join(f"{v}" for k, v in item.items() if k not in skip and v)
                out.append(text(md.inline(f"• {head}" + (f"\n  {rest}" if rest else "")), style="body_medium", max_lines=None if full else LONG_TEXT))
            else:
                out.append(text(md.inline(f"• {item}"), style="body_medium"))
                out.append(md.link_buttons(str(item)))
        return out
    if isinstance(value, dict):
        return [text(f"{k}: {v}", style="body_medium") for k, v in value.items()]
    return [text(str(value), style="body_medium")]


TITLE_KEYS = ("title", "question", "summary", "suggestion", "text", "observation")
# tf #105 data(기계용) 중 화면에 덧붙일 것
DATA_KEYS = ("url", "issue", "refs", "options", "scheduled_at")


def _body_nodes(body, full: bool, skip: str | None = None) -> list:
    if not isinstance(body, dict):
        return _value_nodes(body, full)
    keys = [k for k in BODY_LABELS if k in body] + [k for k in body if k not in BODY_LABELS]
    out = []
    for k in keys:
        if k == skip or body[k] in (None, "", []):
            continue
        out.append(column(
            text(BODY_LABELS.get(k, k), style="label_medium", color="primary", font_weight="semibold"),
            *_value_nodes(body[k], full),
            spacing="xs", padding=["md", "md"], width="fill",
        ))
    return out


def _thread_text(value: str, is_error: bool) -> list:
    if "\n" in value.strip():
        return md.blocks(value)
    return [text(md.inline(value), style="body_small", color="error" if is_error else "on_surface_variant"), md.link_buttons(value)]


def _author_tone(author: str, is_error: bool) -> str:
    """스레드 점 색: 오류 = 빨강, 사람(@up·@outer) = 노랑, 엔진 = 회색, 모듈 = 청록."""
    if is_error:
        return "blocked"
    if author.startswith("@outer") or author.startswith("@up"):
        return "human"
    if author.startswith("@"):
        return "idle"
    return "done"


def _thread_entry(entry: dict, names: dict[str, str]):
    is_error = any(w in str(entry.get("type", "")) for w in ("error", "fail"))
    author = str(entry.get("author", ""))
    return row(
        column(_dot(_author_tone(author, is_error)), padding=["xs", "none", "none", "none"]),
        column(
            row(
                text(_who(names, author), style="label_medium", font_weight="semibold", color="error" if is_error else None),
                text(_clock(entry.get("at")), style="label_small", color="on_surface_variant"),
                spacing="sm", align="center",
            ),
            *_thread_text(_humanize(names, str(entry.get("text", ""))), is_error),
            spacing="none", weight=1,
        ),
        spacing="md", width="fill", padding=["xs", "xs"],
        bg="error_container" if is_error else None, radius="md" if is_error else None,
    )


def _thread_item(head: str, content, mine: bool = False):
    """대화창 스레드 한 항목의 틀: 위에 누가·언제 한 줄, 아래 내용. 왼쪽 항목은 모두 같은 기준선(머리줄·내용 왼쪽 끝)에 선다
    (LEADER-492 — 엔진 줄 가운데·블로커 점+들여쓰기·말풍선 왼쪽이 섞여 읽는 선이 흔들렸다). 내 글만 메신저처럼 오른쪽."""
    # 맞은편을 xxl 비워 긴 글도 화면 끝까지 차지 않게(그리핀 말풍선과 같은 자리, DV-411)
    return column(text(head, style="label_small", color="text_muted", padding=["none", "xs"]), content,
                  spacing="xs", width="fill", align="end" if mine else "start",
                  padding=["xs", "none", "xs", "xxl"] if mine else ["xs", "xxl", "xs", "none"])


def _thread_bubble(entry: dict, names: dict[str, str]):
    """대화창 모양 스레드 한 글(렌더러 8 앱, LEADER-469): 사람 글은 오른쪽 파란 말풍선, 모듈 글은 왼쪽 흰 말풍선,
    엔진 기록은 말풍선 없는 작은 회색 글, 오류는 빨간 말풍선. 위에 누가·언제를 작게(_thread_item)."""
    is_error = any(w in str(entry.get("type", "")) for w in ("error", "fail"))
    author = str(entry.get("author", ""))
    value = _humanize(names, str(entry.get("text", "")))
    head = " · ".join(x for x in (_who(names, author), _clock(entry.get("at"))) if x)
    if author.startswith("@engine") and not is_error:
        return _thread_item(head, text(md.inline(value), style="body_small", color="text_muted", padding=["none", "xs"]))
    mine = _author_tone(author, is_error) == "human"
    fg = "status_blocked_text" if is_error else "on_accent_soft" if mine else "text"
    body = md.blocks(value) if "\n" in value.strip() else [text(md.inline(value), style="body_medium", color=fg), md.link_buttons(value)]
    bubble = column(*body, spacing="xs", radius="lg", padding=["sm", "md"],
                    bg="status_blocked_bg" if is_error else "accent_soft" if mine else "surface")
    return _thread_item(head, bubble, mine)


def _blocker_row(ctx: UiContext, node: tf.Node, b: dict, names: dict[str, str]):
    """블로커 한 줄 — 제목·상태를 보여 주고 누르면 그 티켓으로. 처리 중/대기는 알약이 말하니 메타에는 담당만(DV-1152)."""
    bid = str(b.get("blocker_id") or b.get("id") or "")
    try:
        info = _cli(ctx).show(node, bid)
    except tf.TfError:
        info = {}
    status = info.get("status") or ("done" if b.get("resolved_at") else "todo")
    title = _ticket_title(info) if info else bid
    ago = _ago(b.get("resolved_at"))
    when = (("방금 끝남" if ago == "방금" else f"{ago}에 끝남") if b.get("resolved_at")
            else f"{_who(names, info.get('to_addr', ''))} 담당")
    return _row_item(
        column(
            row(_status_pill(status), text(f"{bid} · {when}", style="label_small", color="on_surface_variant", max_lines=1), spacing="sm", align="center"),
            text(title, style="body_medium", max_lines=2),
            spacing="xs", weight=1,
        ),
        _chevron(),
        click=navigate("tf/ticket", node=node.id, t=bid),
    )


def _blocked_at(b: dict, thread: list[dict]) -> tuple[float, int | None]:
    """블로커가 걸린 때: 엔진이 남긴 "블로커 X가 걸려…" 스레드 기록(그 기록의 seq도). 없으면 풀린 때, 그것도 없으면 맨 끝."""
    bid = str(b.get("blocker_id") or "")
    for e in thread:
        text_ = str(e.get("text", ""))
        if e.get("author") == "@engine" and "블로커" in text_ and re.search(rf"(?<![\w-]){re.escape(bid)}(?!\d)", text_):
            at = e.get("at")
            return (float(at) if isinstance(at, (int, float)) else 0.0), e.get("seq")
    return (float(b["resolved_at"]) if b.get("resolved_at") else float("inf")), None


def _blocker_entry(b: dict, at: float, card, chat: bool = False):
    """진행 스레드에 끼우는 블로커 항목 — 걸린 시각에, 카드(_blocker_row)를 누르면 그 티켓이 위에 쌓여 열린다.
    대화창 모양이면 다른 글과 같은 틀(_thread_item)로 — 점·들여쓰기 없이 같은 기준선에(LEADER-492)."""
    waiting = not b.get("resolved_at")
    label = "기다리는 티켓" if waiting else "기다린 티켓"
    if chat:
        return _thread_item(" · ".join(x for x in (label, at != float("inf") and _clock(at)) if x), _group(card))
    return row(
        column(_dot("idle" if waiting else "done"), padding=["xs", "none", "none", "none"]),
        column(
            row(
                text(label, style="label_medium", font_weight="semibold"),
                at != float("inf") and text(_clock(at), style="label_small", color="on_surface_variant"),
                spacing="sm", align="center",
            ),
            _group(card),
            spacing="xs", weight=1,
        ),
        spacing="md", width="fill", padding=["xs", "xs"],
    )


def _size(n) -> str:
    if not isinstance(n, int):
        return ""
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def _file_kind(a: dict) -> str:
    """파일 칩의 형식 한 마디: 이름의 확장자(PDF·ZIP…), 없으면 MIME 뒷부분."""
    ext = Path(str(a.get("name") or "")).suffix.lstrip(".")
    if ext and len(ext) <= 5:
        return ext.upper()
    mime = str(a.get("mime") or "")
    return mime.split("/", 1)[1].upper() if "/" in mime and mime != "application/octet-stream" else ""


def _attachment_nodes(ctx: UiContext, node: tf.Node, attachments: list[dict]) -> list:
    """첨부 목록(moonlet #45): 이미지는 미리보기, 그 밖(PDF·HTML·zip 등)은 파일 칩(이름·크기 — 줄 전체를 누르면 연다).
    여는 링크는 브라우저로 간다 — 브라우저가 보일 수 있으면 보이고, 아니면 받는다."""
    old_app = ctx.client_version < ATTACH_RENDERER
    out = []
    for a in attachments:
        ref = tf.ref_of(a)
        name = a.get("name") or ref[7:19]
        url = tf.attachment_link(ctx.app.state.settings.jwt_secret, ctx.user.id, node.id, ref)
        is_image = str(a.get("mime") or "").startswith("image/")
        out.append(column(
            not old_app and is_image and image(url, scale="fit", description=name, width="fill", radius="md", click=open_url(url)),
            row(
                icon("image" if is_image else "description", size="m", color="accent" if not is_image and not old_app else "outline"),
                column(
                    text(name, style="body_medium", font_weight="medium", max_lines=1),
                    text(" · ".join(x for x in (_size(a.get("size")), _file_kind(a)) if x), style="label_small",
                         color="on_surface_variant", max_lines=1),
                    spacing="none", weight=1,
                ),
                not old_app and button("열기", open_url(url), variant="text"),
                spacing="sm", align="center", width="fill",
            ),
            spacing="xs", padding=["sm", "md"], width="fill",
            click=None if old_app or is_image else open_url(url),
        ))
    if old_app and out:
        out.append(text("앱을 업데이트하면 첨부를 볼 수 있어요", style="body_small", color="on_surface_variant", padding=["none", "md", "sm", "md"]))
    return out


# ---- 상태 카드의 하위 티켓 사슬(LEADER-902, UX-237): 이 티켓 → … → 지금 여기를 한 세로선 위 단계로 ----
# 집주인: "블라킹 티켓이 하위 티켓인게 잘 눈에 안들어오고, 그것의 또 하위티켓은 계층구조가 너무 안보임. 인덴트로 해결하는건
# 티켓체인이 길면 이상해지니 해결책이 아니고…" → 시안 안 1(배송 추적식 세로 단계). 들여쓰기 없이 깊이는 아래로만 길어진다.
CHAIN_FOLD = 5  # 이 티켓 포함 단계가 이만큼이면 가운데를 접는다 — 4단계(약 72dp씩)까지는 360dp 첫 화면 절반 안(UX-237)


def _path(open_blockers, start: str, end: str) -> list[str] | None:
    """start에서 blocked_by를 따라 end까지의 최단 경로(둘 다 포함). 닿지 않으면 None."""
    prev, todo = {start: None}, [start]
    while todo:
        cur = todo.pop(0)
        if cur == end:
            out = []
            while cur is not None:
                out.append(cur)
                cur = prev[cur]
            return out[::-1]
        for b in open_blockers(cur):
            if b not in prev:
                prev[b] = cur
                todo.append(b)
    return None


def _rail(dot, last: bool):
    """단계 왼쪽 레일: 점 + 아래 단계로 이어지는 세로선(끝 단계는 선 없음, 점이 없으면 선만). 선은 Row 안 height fill(렌더러 29부터 이어짐)."""
    return column(
        dot and column(dot, padding=["xs", "none", "none", "none"]),
        not last and column(width=2, height="fill", bg="line_strong"),
        align="center", width=20, height="fill",
    )


def _chain_part(ctx: UiContext, node: tf.Node, t: dict, names: dict[str, str], waiting: list, board: dict,
                step: dict | None) -> tuple[str, object]:
    """(머리 풀이, 단계 목록 노드). 끝 단계는 _step의 id — 홈·모듈 '지금 하는 일'·흐름 줄과 같은 계산이라 뜻이 어긋나지 않는다.
    경로는 board의 blocked_by로만 잇는다(tf show를 더 부르지 않는다). 끝 단계가 board에 없으면 [이 티켓, 첫 안 끝난 블로커]."""
    index = {x["id"]: x for m in board["modules"] for k in OPEN + ("blocked",) for x in m[k]}
    index.update({x["id"]: x for x in board["inbox"]})
    wids = [str(b.get("blocker_id")) for b in waiting]

    def open_blockers(tid: str) -> list[str]:
        if tid == t["id"]:
            return wids  # 이 티켓은 show의 안 끝난 블로커가 기준(다른 노드의 블로커도 있다)
        return [b for b in index.get(tid, {}).get("blocked_by") or [] if b in index]

    end = step["id"] if step and step["id"] != t["id"] and step["id"] in index else None
    path = (end and _path(open_blockers, t["id"], end)) or [t["id"], wids[0]]
    info = {}
    for tid in path[1:]:
        if tid in index:
            info[tid] = index[tid]
        else:  # 다른 노드의 티켓 등 board에 없는 블로커 하나만
            try:
                s = _cli(ctx).show(node, tid)
            except tf.TfError:
                s = {}
            info[tid] = {"id": tid, "to": s.get("to_addr", ""), "status": s.get("status") or "todo", "title": _title_of(s) if s else tid,
                         "progress": s.get("progress"), "progress_at": s.get("progress_at"), "updated_at": s.get("updated_at")}
    on_path = set(path)
    branches = [[b for b in open_blockers(tid) if b not in on_path] for tid in path[:-1]]
    seen: set[str] = set()
    branches = [[b for b in bs if not (b in seen or seen.add(b))] for bs in branches]

    last = info[path[-1]]
    human = last.get("to") in HUMAN_ADDRS
    stalled = step["stalled"] if end and step else None
    tone = "human" if human else "blocked" if stalled else "live" if last.get("status") == "doing" else "idle"

    def who_of(x: dict) -> str:
        return _who(names, x.get("to", ""))

    def head_line(x: dict, here: bool):
        pill = _pill("내 답 기다림", "human") if x.get("to") in HUMAN_ADDRS else _status_pill(x.get("status") or "todo")
        return row(
            here and text("지금 여기 ·", style="label_small", color=f"status_{tone}_text", font_weight="semibold", max_lines=1),
            text(f"{x['id']} · {who_of(x)}", style="label_small", color="on_surface_variant", max_lines=1),
            pill, spacing="xs", align="center", wrap=True,
        )

    rows = []
    for i, tid in enumerate(path):
        is_last = i == len(path) - 1
        if i == 0:
            when = _ago(t.get("progress_at"))
            content = [
                text(f"이 티켓 · {_who(names, t['to_addr'])}", style="label_small", color="on_surface_variant", max_lines=1),
                t.get("progress") and text(" · ".join(x for x in (f"{_who(names, t['to_addr'])} 메모", md.plain(t["progress"]), when) if x),
                                           style="body_small", color="on_surface_variant", max_lines=2),
            ]
            dot = box(width=10, height=10, radius="full", border="text_muted")
        else:
            x = info[tid]
            auto = x.get("to") == "@await"  # 명령(`await: bash …`)은 사람에게 뜻이 없어 무엇을 하는지만(DV-1152)
            content = [head_line(x, is_last), not auto and text(_title_of(x), style="body_medium", max_lines=1)]
            if is_last:
                when = _ago(x.get("progress_at") or x.get("updated_at"))
                line = ("자동 대기 중 · 조건이 맞으면 저절로 이어져요" if auto
                        else md.plain(x["progress"]) if x.get("progress") else None)
                content.append(line and text(line + (f" · {when}" if when else ""), style="body_small", color="on_surface_variant", max_lines=2))
                content.append(stalled and text(stalled, style="body_small", color="status_blocked_text", max_lines=2))
            dot = _dot(tone) if is_last else _dot("idle")
        # 단계 사이 고정 글("↓ 이걸 기다려요 · 외 N건")은 늘 같아 뜻이 없어 뺐다(LEADER-1013) — 다른 갈래는 맨 아래 접힌 줄에
        rows.append(row(
            _rail(dot, is_last),
            column(*content, spacing="xs", weight=1, padding=["none", "none", "md", "none"]),
            i and _chevron(),
            spacing="md", align="top", width="fill",
            click=navigate("tf/ticket", node=node.id, t=tid) if i else None,
        ))
    if len(rows) >= CHAIN_FOLD:  # 이 티켓 + 끝에서 두 단계(지금 여기와 그것을 기다리는 단계)만 펼쳐 둔다
        middle = rows[1:-2]
        fold = f"… {len(middle)}단계 더"
        # 접힌 줄도 세로선 위에(렌더러 18 head) — 글은 단계 글과 같은 세로줄에. 모르는 앱은 title을 그린다
        head = row(_rail(None, False), text(fold, style="body_medium", color="text_muted", max_lines=1),
                   spacing="md", align="center", width="fill")
        rows = [rows[0], disclosure(fold, *middle, head=head), *rows[-2:]]
    others = [b for bs in branches for b in bs]
    if others:  # 다른 갈래는 깊이를 그리지 않고 한 줄씩 — 그 안쪽은 그 티켓 화면에서 같은 단계로 보인다
        rows.append(disclosure(f"다른 갈래 {len(others)}건", *[_blocker_row(ctx, node, {"blocker_id": b}, names) for b in others]))

    depth = len(path) - 1
    where = "바로 아래 하위 일에서" if depth == 1 else f"하위 일 {depth}단계 아래에서"
    who = who_of(last)
    say = (f"{where} 내 답을 기다려요" if human
           else f"{where} {who}{_josa(who, '이')} 움직이는 중이에요" if last.get("status") == "doing"
           else f"{where} {who} 차례를 기다려요")
    return say, column(*rows, spacing="none", padding=["none", "md", "md", "md"], width="fill")


def _state_card(ctx: UiContext, node: tf.Node, t: dict, names: dict[str, str], waiting: list, answerable: bool):
    """티켓 상세의 '상태' 카드(LEADER-894, DV-1152): 상태 알약 + 한 문장 풀이, 안 끝난 블로커가 있으면 그 아래 하위 티켓 사슬을
    한 세로선 위 단계로(LEADER-902 — 블로커 줄과 '그 아래에서 지금' 줄이 형제처럼 보이던 것을 바꿈). 같은 블로커를 한 번만 말한다
    (LEADER-496). 판정은 흐름 줄(_step_from)과 같은 기준 — 블로커가 남은 todo는 회색 '하위 일 기다림', 사슬이 정말 멈췄을 때
    (모듈 멈춤·엔진 꺼짐·사용량 한도, LEADER-879)만 빨강 '막힘'(LEADER-383). 블로커 없이 처리 중이면 progress가 '지금 하는 일'(LEADER-583)."""
    who = _who(names, t["to_addr"])
    status, sub, color, chain = t["status"], None, None, None
    is_open = status in OPEN
    human = t["to_addr"] in HUMAN_ADDRS
    step = None
    if is_open and (waiting or (not human and status != "doing")):
        board = _tf(_cli(ctx).board, node)
        entry = next((x for m in board["modules"] for k in OPEN + ("blocked",) for x in m[k] if x["id"] == t["id"]),
                     next((x for x in board["inbox"] if x["id"] == t["id"]), None))
        step = _step(board, entry, node) if entry else None
        if waiting:
            # 아직 기다리는 블로커는 열린 티켓이면 어느 상태든 여기 한 곳에만 있다(스레드에는 카드가 없으니 빼면 화면에서 사라진다)
            chain = _chain_part(ctx, node, t, names, waiting, board, step)
    if not is_open:
        when = _ago(t.get("updated_at"))
        pill, say = _status_pill(status), "방금 끝났어요" if when == "방금" else f"{when}에 끝났어요" if when else "끝났어요"
    elif human:
        pill, say = _pill("내 답 기다림", "human"), "맨 아래 답하기 칸에서 답해 주세요" if answerable else "사람의 답을 기다려요"
    elif status == "doing":
        pill = _status_pill("doing")
        if chain:
            say = chain[0]  # progress(메모)는 단계 목록의 '이 티켓' 줄로
        else:
            when = _ago(t.get("progress_at") or t.get("started_at") or t.get("updated_at"))
            say = md.plain(t["progress"]) if t.get("progress") else f"{who}{_josa(who, '이')} 처리하고 있어요"
            sub = "지금 하는 일" + (f" · {when}" if when else "")
    elif step and step["stalled"]:
        pill, say, color = _pill("막힘", "blocked"), step["stalled"], "status_blocked_text"
    elif chain:
        pill, say = _status_pill("blocked"), chain[0]
    else:
        pill, say = _status_pill("todo"), step["text"] if step else f"{who} 차례를 기다려요"
    head = row(
        pill,
        column(text(say, style="body_medium", color=color),
               sub and text(sub, style="label_small", color="on_surface_variant"), spacing="none", weight=1),
        spacing="sm", align="top", width="fill", padding=["md", "md"],
    )
    # 단계 목록은 머리 줄 아래에 구분선 없이 붙인다(UX-237)
    return _group(column(head, chain[1], spacing="none", width="fill") if chain else head)


def _ticket_title(t: dict) -> str:
    return _title_of(t)


def _is_legacy_body(body: str, data: dict) -> bool:
    """옛 티켓을 옮기며 data에서 만든 본문("**키**\n\n값…")인지. 그런 본문은 data를 한글 항목으로 다시 그린다."""
    # tf legacy_text의 두 형식: "**키**\n\n값"(여러 줄 값) · "- **키**: 값"(한 줄 값)
    m = re.match(r"\s*(?:-\s+)?\*\*([^*]+)\*\*(?::|\s*\n)", body)
    return bool(m and m.group(1).strip() in data)


def _choices(ctx: UiContext, node: tf.Node, t: dict) -> list[str]:
    """사람이 고를 수 있는 답. tf가 inbox 항목에 주는 choices(show에는 없다)를 쓰고, 없는 옛 tf면 대체 목록."""
    board = _tf(_cli(ctx).board, node)
    return _item_choices(next((i for i in board["inbox"] if i.get("id") == t["id"]), t))


_item_choices = tf.item_choices
_is_report = tf.is_report

RECOMMENDED = " (추천)"


def _choice_row(choice: str, options) -> dict:
    """답하기 칸의 선택지 한 줄(moonlet #220): 라벨 굵게 + data.options의 효과 한 줄, 누르면 바로 그 답.
    tf choices("A: 작게 (추천)")를 data.options 항목과 id·label로 맞춘다. 맞는 항목이 없으면(기각·보류 등) 라벨만."""
    label = choice[:-len(RECOMMENDED)] if choice.endswith(RECOMMENDED) else choice
    opt = next((o for o in options if isinstance(o, dict) and label in (
        str(o.get("id") or ""), str(o.get("label") or o.get("choice") or ""), f"{o.get('id')}: {o.get('label')}")), {}) if isinstance(options, list) else {}
    recommended = choice.endswith(RECOMMENDED) or opt.get("recommended") is True
    return column(
        row(text(label, style="title_small", font_weight="semibold"),
            recommended and text("· 추천", style="title_small", font_weight="semibold", color="accent"),
            spacing="xs", wrap=True),
        opt.get("effect") and text(md.inline(str(opt["effect"])), style="body_small", color="on_surface_variant"),
        spacing="xs", bg="surface", radius="md", padding="md", width="fill",
        border="accent" if recommended else None,
        click=call("answer", choice=choice),
    )


def _options_table(options) -> list:
    """결정 본문의 선택지 표(LEADER-920 안 B): "선택지 / 무엇이 달라지나", 추천 안은 굵게 + "· 추천". 고르는 버튼은 없다(답은 맨 아래 입력창)."""
    opts = [o for o in options if isinstance(o, dict) and o.get("label")] if isinstance(options, list) else []
    if not opts:
        return []

    def cell(v) -> str:
        return " ".join(str(v or "").replace("|", "/").split())

    lines = ["| 선택지 | 무엇이 달라지나 |", "|---|---|"]
    for o in opts:
        name = cell(f"{o['id']}: {o['label']}" if o.get("id") else o["label"])
        lines.append(f"| {name}{' · 추천' if o.get('recommended') is True else ''} | {cell(o.get('effect')) or '—'} |")
    return md.blocks("\n".join(lines))


def _answer_composer(tid: str, t: dict, data: dict, choices: list[str]) -> dict:
    """답하기 입력창(LEADER-920 안 B, composer style="answer"): 머리 "<번호>에 답하기" + 질문 · 칩(선택지 + 기각 + 보류, 추천만 강조) ·
    글 칸 · [+] 그림·동영상 · ↑ = 칩 없이 글·첨부만 보낸 답("다른 방향" 등, [tf.free_choice]) · X = 보통 입력창으로(결정은 열린 채)."""
    free = tf.free_choice(choices)
    question = str(data.get("question") or "").strip() if isinstance(data.get("question"), str) else ""
    return composer(
        "note", call("answer", free="1"), style="answer",
        label=f"{tid.split('.', 1)[-1]}에 답하기", question=md.plain(question.splitlines()[0]) if question else _title_of(t),
        choices=[{"label": c["label"], "recommended": c["recommended"] or None, "send": call("answer", choice=c["choice"])}
                 for c in tf.answer_chips(choices, free)],
        placeholder="덧붙일 말 · 다른 방향이면 여기에" if free == "다른 방향" else "덧붙일 말",
        attach=image_picker(ANSWER_FILES, label="그림·동영상 붙이기", max=tf.ANSWER_MAX_FILES, accept="media",
                            upload="upload", chunk=tf.ANSWER_CHUNK),
        dismiss=call("compose_plain"),
    )


ANSWER_FILES = "files"  # 답하기 입력창 첨부의 form 칸


def _griffin_button(ctx: UiContext, node: tf.Node, t: dict):
    """'이 지시를 낸 대화'(AR-32 4.5): 이 티켓의 trace 뿌리가 그리핀 대화에 이어져 있으면 그 대화를 여는 버튼.
    집주인만(그리핀은 집주인 전용) · 렌더러 12 앱만(다른 메뉴의 화면까지 여는 open_menu route) · 엔진이 꺼져 있으면 없음.
    루트 층 티켓이면 어느 인스턴스든(그리핀은 세션 레포의 tf로 보낸다, LEADER-688 — 전에는 cc_tf_node만이라 tftf 티켓엔 없었다)."""
    if not ctx.user.is_owner or ctx.client_version < LINK_RENDERER or not node.is_root:
        return None
    roots = {tf.trace_root(t.get("trace")), t.get("id")} - {None}
    try:
        links = [x for x in ctx.app.state.cc.tf_links() if x.get("root") in roots and x.get("node") == node.id]
    except (EngineOff, EngineError):
        return None
    if not links:
        return None
    # 이 티켓 자신의 연결이 trace 뿌리의 연결보다 먼저다 — 이어 받은 LEADER-616 대화에서 낸 LEADER-617은 뿌리가 616이라,
    # 뿌리 연결(이어 받음)을 고르면 '이어 얘기한 대화'로 잘못 보였다(LEADER-617).
    link = max(tf.pick_sessions(links).values(), key=lambda x: (x.get("root") == t.get("id"), x.get("session_status") != "closed",
                                                                x.get("session_updated_at") or 0))
    label = "이어 얘기한 대화" if link.get("origin") == "continue" else "이 지시를 낸 대화"
    return button(label, open_menu("admin.cc", "admin.cc/session", s=link["session_id"]), variant="text", icon="chat")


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
    # tf는 블로커를 {blocker_id, resolved_at, outcome}로 준다 — 풀린 것(resolved_at 있음)과 아직 기다리는 것을 나눈다.
    blockers = [b if isinstance(b, dict) else {"blocker_id": str(b)} for b in t.get("blockers") or []]
    waiting = [b for b in blockers if not b.get("resolved_at")]
    # 끝난 티켓은 run_id가 비므로 진행 스레드에 남은 실행 번호로 로그를 연다.
    runs = list(dict.fromkeys([t["run_id"]] if t.get("run_id") else []) | dict.fromkeys(
        m for e in t.get("thread") or [] for m in RUN_REF.findall(str(e.get("text", "")))
    ))[-3:]
    data = _ticket_data(t)
    raw_body = t.get("body")
    legacy = not isinstance(raw_body, str) or _is_legacy_body(raw_body, data)
    title = _title_of(t)
    choices = _choices(ctx, node, t) if answerable else []
    # 렌더러 30 앱: 답하는 곳은 맨 아래 답하기 입력창 하나(LEADER-920 안 B). 본문에는 고르는 버튼이 없고, 선택지는 표로 본문에 둔다
    answer_box = answerable and ctx.client_version >= ANSWER_RENDERER and (t["kind"] == "decision" or len(choices) > 1)
    # 답하기 입력창이 바닥에 고정돼 있으니 결정 본문은 접지 않는다 — 선택지 표·추천 근거가 잘리지 않게(moonlet #782)
    full_body = full or (answer_box and not legacy)
    collapsible = not full and ((not full_body and _is_long(raw_body)) or _is_long(data) or _is_long(t.get("result") or ""))
    plain = answer_box and ctx.params.get("plain") == "1"  # X로 보통 입력창으로 돌아옴 — "내 답 기다림" 알약을 누르면 다시
    # 선택지 줄이 있는 답하기 칸이 data.options를 대신 보여 주므로 본문에서는 뺀다(moonlet #220). 새 입력창은 칩만이라 표로 남긴다
    choice_rows = answerable and not answer_box and (t["kind"] == "decision" or len(choices) > 1)
    skip = "options" if choice_rows or answer_box else None
    if legacy:
        # 옛 형식: data의 항목들을 본문으로. 제목으로 쓴 첫 줄은 본문에서 빼고 나머지는 전부 보여 준다.
        body = dict(data)
        key = next((k for k in TITLE_KEYS if isinstance(body.get(k), str) and body[k].strip()), None)
        if key and md.plain(next(x for x in body[key].strip().splitlines() if x.strip())) == title.rstrip("…"):
            rest = body[key].strip().split("\n", 1)[1].strip() if "\n" in body[key].strip() else ""
            body = {**body, key: rest} if rest else {k: v for k, v in body.items() if k != key}
        sections = _body_nodes(body, full, skip)
    else:
        # tf #105: 본문은 마크다운, data는 기계용이라 링크·번호처럼 사람이 볼 만한 것만 덧붙인다
        sections = [column(*_value_nodes(raw_body, full_body), spacing="xs", padding=["md", "md"], width="fill")] if raw_body.strip() else []
        sections += _body_nodes({k: v for k, v in data.items() if k in DATA_KEYS}, full, skip)
    # 본문에 이미 선택지 표가 있으면 data 표를 또 붙이지 않는다(moonlet #782 — 표는 한 번만, UP-273)
    body_has_table = not legacy and any(b.get("t") == "table" for b in md.doc(raw_body))
    if answer_box and not body_has_table and (table := _options_table(data.get("options"))):
        sections.append(column(text(BODY_LABELS["options"], style="label_medium", color="primary", font_weight="semibold"), *table,
                               spacing="xs", padding=["md", "md"], width="fill"))
    thread = t.get("thread") or []
    # 렌더러 8 앱은 메신저 대화창 모양(LEADER-469): 말풍선 스레드 + 맨 아래 고정 입력 바(composer), 열면 최근 글(맨 아래)부터.
    # 키보드가 올라오면 앱이 입력 바를 키보드 위로 올리고 마지막 글을 따라 내린다(Composer.kt StickToBottom).
    chat = ctx.client_version >= COMPOSER_RENDERER
    entry_node = _thread_bubble if chat else _thread_entry
    # 아직 기다리는 블로커 카드는 상태 카드에만 — 스레드에는 엔진 원래 기록 한 줄을 그대로 둔다(같은 카드 두 번, DV-1152).
    # 끝난 블로커는 걸린 시각에 '기다린 티켓' 카드로 끼운다(엔진의 "블로커 X가 걸려…" 기록은 이 항목이 대신한다).
    placed = [(b, _blocker_row(ctx, node, b, names), *_blocked_at(b, thread)) for b in blockers if b.get("resolved_at")]
    replaced = {seq for *_, seq in placed if seq is not None}
    timeline = sorted(
        [(e["at"] if isinstance(e.get("at"), (int, float)) else 0.0, entry_node(e, names))
         for e in thread if e.get("seq") is None or e.get("seq") not in replaced]
        + [(at, _blocker_entry(b, at, card, chat)) for b, card, at, _ in placed],
        key=lambda x: x[0],
    )
    # 옛 tf(#143 전)는 name·mime이 비어 있어 해시 앞부분과 열기 링크만 보인다(받기는 attachment 명령이 있는 tf만)
    files = [a for a in t.get("attachments") or [] if isinstance(a, dict) and a.get("hash")]

    if answer_box:
        answer_card = None
    elif t["kind"] == "decision" or len(choices) > 1:
        must = [c for c in choices if c in NEEDS_COMMENT]
        hint = "코멘트(선택)" + (f" — {'·'.join(must)}{_josa(must[-1], '은')} 꼭 적어 주세요" if must else "")
        # 선택지마다 한 줄, 누르면 바로 답(moonlet #220 — 칩 고르고 "답 보내기" 두 번 누르던 것을 한 번으로)
        answer_card = answerable and column(
            text("답하기", style="title_small", font_weight="semibold"),
            text_field("note", placeholder=hint, multiline=True),
            *[_choice_row(c, data.get("options")) for c in choices],
            spacing="sm", bg="status_human_bg" if t["kind"] == "decision" else "surface", radius="lg", padding="lg", width="fill",
        )
    else:
        # 고를 게 "확인" 하나뿐인 보고(옛 tf)는 칩 없이 버튼으로
        answer_card = answerable and column(
            text_field("note", placeholder="코멘트(선택) — 달면 리더에게 피드백으로 가요", multiline=True),
            button("확인", call("answer", choice="확인"), icon="check", width="fill"),
            spacing="sm", bg="surface", radius="lg", padding="lg", width="fill",
        )

    # 제목을 누르면 번호 복사(moonlet #156 — 줄마다 붙던 복사 버튼 대신). 제목 없는 옛 티켓은 보낸 이 줄에. copy를 모르는 옛 앱에는 click 없음
    copy_id = copy(tid, f"{tid} 복사했어요") if ctx.client_version >= COPY_RENDERER else None
    # 드물게 쓰는 동작이라 작은 글자 버튼으로(LEADER-191). 대화창 모양에서는 스레드와 입력 바 사이가 아니라 티켓 정보 끝에
    griffin = _griffin_button(ctx, node, t)
    # 그리핀에서 이어 얘기하기(AR-32 4.6): 이 지시를 그 tf 폴더의 새 그리핀 대화로 잇는다(집주인 · 렌더러 12 · 루트 노드, LEADER-688)
    talk = (ctx.user.is_owner and not readonly and ctx.client_version >= LINK_RENDERER
            and node.is_root
            and button("그리핀에서 이어 얘기하기", call("griffin_continue"), variant="text", icon="chat"))
    # 한 줄에 하나씩, 모두 아이콘을 달아 글자 시작이 한 세로선에 서게(LEADER-492 — 줄바꿈 row라 화면 폭에 따라 1·2·1개로 갈려
    # 시작 위치가 들쭉날쭉했다)
    rare = (cancellable or runs or griffin or talk) and column(
        griffin, talk,
        *[button(f"로그 {r}", navigate("tf/log", node=node.id, run=r), variant="text", icon="terminal") for r in runs],
        cancellable and button("지시 취소", call("cancel", confirm="이 지시를 취소할까요?"), variant="text", icon="close"),
        spacing="none",
    )
    entries = [n for _, n in timeline]
    empty_thread = text("아직 기록이 없어요", style="body_small", color="on_surface_variant", padding=["none", "xs"])
    if chat:
        # 스레드가 화면의 주인공: 글 하나가 목록 한 줄(맨 아래 따라가기가 마지막 글 끝에 맞춘다), 답하기 칸은 질문처럼 맨 아래
        thread_part = [_section("진행 스레드", len(timeline)), *(entries or [empty_thread]), answer_card]
        tail, extra = [], {
            "composer": None if readonly else _answer_composer(tid, t, data, choices) if answer_box and not plain
            else composer("text", call("note"), placeholder="스레드에 글 달기"),
            "stick_bottom": True,
            # 열면 맨 위(제목·본문)부터 — 글을 달거나 맨 아래까지 내리면 그때부터 따라간다(LEADER-596). 모르는 앱은 맨 아래부터
            "start_top": True,
        }
    else:
        thread_part = [
            answer_card,
            _section("진행 스레드", len(timeline)),
            column(*entries, spacing="xs", width="fill") if entries else empty_thread,
            not readonly and row(
                text_field("text", placeholder="스레드에 글 달기", multiline=True, weight=1),
                icon_button("send", call("note"), description="글 달기"),
                spacing="xs", align="center", width="fill",
            ),
        ]
        rare, tail, extra = None, [rare], {}
    # 답을 기다리는 결정(렌더러 30): 머리 줄이 "내 답 기다림" 알약 + 우선순위, 내용·첨부가 상태보다 먼저 — 첫 화면에 제목·결정 본문과
    # 맨 아래 답하기 입력창이 함께 보이게(LEADER-920 안 B). 알약은 X로 닫은 답하기 입력창을 다시 연다.
    head_pill = (_pill("내 답 기다림", "human") | ({"click": call("compose_answer")} if plain else {})) if answer_box else _kind_pill(t["kind"])
    state = [_section("상태"), _state_card(ctx, node, t, names, waiting, answerable)]
    content = [
        sections and _section("내용"),
        _group(*sections),
        files and _section("첨부", len(files)),
        files and _group(*_attachment_nodes(ctx, node, files)),
    ]
    return screen(
        tid,
        column(
            # 상태 알약은 '상태' 카드로 옮겼다(DV-1152) — 머리에는 종류·우선순위만(답을 기다리는 결정은 위 head_pill)
            row(head_pill, _priority_pill(t["priority"]), spacing="xs", wrap=True),
            title and text(title, style="title_large" if len(title) <= 60 else "title_medium", font_weight="semibold",
                           max_lines=None if full else 3, click=copy_id),
            text(f"{_who(names, t['from_addr'])} → {_who(names, t['to_addr'])} · {_ago(t['created_at'])}", style="body_small", color="on_surface_variant",
                 click=None if title else copy_id),
            spacing="sm", padding=["none", "xs"],
        ),
        *(content if answer_box else []),
        # 상태 → 결과 → 내용: 저마다 이름표를 달아 무엇을 말하는 묶음인지 구분한다(LEADER-894 — "기다리는 티켓하고 본문하고 뭐가 뭔지")
        *state,
        # 끝난 티켓을 여는 이유가 결과라 상태 바로 아래
        t.get("result") and _section("결과"),
        t.get("result") and _group(column(*_value_nodes(t["result"], full), spacing="xs", padding=["md", "md"], width="fill")),
        *([] if answer_box else content),
        collapsible and button("전체 펼치기", call("expand"), variant="text"),
        rare,
        *thread_part,
        *tail,
        topics=[f"tf:{node.id}:{tid}"],
        **extra,
        # 상단 바 제목(번호)을 눌러도 번호 복사(moonlet #163). 모르는 옛 앱은 이 칸을 무시한다
        title_click=copy_id if ctx.client_version >= TITLE_CLICK_RENDERER else None,
        bg=GROUPED,
    )


@ui_action("tf/ticket", "expand")
def expand(ctx: UiContext) -> None:
    ctx.params["full"] = "1"


@ui_action("tf/ticket", "answer")
def answer(ctx: UiContext) -> list:
    """답하기. choice(칩·옛 카드) 또는 free=1(답하기 입력창 ↑ — 칩 없이 글·첨부만, "다른 방향" 등). 첨부(form files, 맡긴 id)는 모든 답에(LEADER-920)."""
    node = _writable(ctx)
    tid = ctx.params.get("t", "")
    choice = ctx.text("choice") or str(ctx.arg("choice", "") or "")
    files = _tf(tf.staged_files, ctx.form.get(ANSWER_FILES)) if isinstance(ctx.form.get(ANSWER_FILES), list) else []
    note = ctx.text("note")
    if not choice and ctx.arg("free"):
        choice = tf.free_choice(_choices(ctx, node, {"id": tid})) or ""
        if not choice:
            raise UiError("이 티켓은 글로 답할 수 없어요 — 위 칩 중 하나를 골라 주세요")
        if not note and not files:
            raise UiError("덧붙일 말을 적거나 그림·동영상을 붙여 주세요")
    if not choice:
        raise UiError("답을 골라 주세요")
    if choice in NEEDS_COMMENT and not note:
        if not files:
            raise UiError(f"'{choice}'{_josa(choice, '은')} 코멘트를 적어 주세요")
        note = "첨부 참고"  # 글 없이 그림만 보낸 다른 방향(tf는 코멘트가 있어야 받는다)
    _answered(_tf(_cli(ctx).answer, node, ctx.user, [(tid, choice, note)], files))
    ctx.invalidate("tf", f"tf:{node.id}", f"tf:{node.id}:{tid}")
    said = f"'{choice.removesuffix(tf.RECOMMENDED)}'로 답했어요" + (f"(첨부 {len(files)}개)" if files else "")
    # 남은 결정이 있으면 목록에 들르지 않고 바로 연다(moonlet #221). back() 뒤에 쌓아 뒤로 가면 목록으로 간다.
    # 순서는 tf/node 목록과 같은 inbox 순서. 못 읽으면 답은 이미 됐으니 지금처럼 목록으로만 돌아간다
    try:
        left = [t["id"] for t in _cli(ctx).board(node)["inbox"] if not _is_report(t) and t.get("id") != tid]
    except Exception:
        left = []
    if not left:
        return [toast(said), back()]
    return [toast(f"{said} · 남은 결정 {len(left)}건"), back(), navigate("tf/ticket", node=node.id, t=left[0])]


@ui_action("tf/ticket", "upload")
def upload(ctx: UiContext) -> list:
    """답하기 입력창 [+]가 고른 파일을 하나씩(큰 동영상은 조각으로) 맡긴다 → 명령 attached(앱이 그 자리에 id를 둔다)."""
    _writable(ctx)
    value = ctx.form.get(ANSWER_FILES)
    if not isinstance(value, list) or len(value) != 1:
        raise UiError("파일을 읽지 못했어요")
    got = _tf(tf.stage_item, value[0])
    return [{"type": "attached", "id": ANSWER_FILES, "file_id": got["file_id"], "name": got["name"]}]


@ui_action("tf/ticket", "compose_plain")
def compose_plain(ctx: UiContext) -> None:
    """답하기 입력창 X — 보통 입력창("스레드에 글 달기")으로. 결정은 열린 채, "내 답 기다림" 알약을 누르면 다시 답하기."""
    ctx.params["plain"] = "1"


@ui_action("tf/ticket", "compose_answer")
def compose_answer(ctx: UiContext) -> None:
    ctx.params.pop("plain", None)


@ui_action("tf/ticket", "griffin_continue")
def griffin_continue(ctx: UiContext) -> list:
    """[그리핀에서 이어 얘기하기](AR-32 4.6): 그 tf 인스턴스 폴더를 레포로(없으면 등록 — 엔진이 같은 검사를 한다) 새 그리핀 대화 화면을 열고,
    입력창에 티켓 링크만 채운다 — 묻지 않은 요약 턴을 돌리지 않는다(LEADER-618, 집주인 지시). 집주인이 보내면 그때 세션이 열리며
    이 티켓의 trace 뿌리를 잇는다(origin='continue') — 이후 보고·결정이 이 대화로 온다. 끝난 대화를 다시 여는 대신 이것을 쓴다(D1)."""
    node = _writable(ctx)
    if not ctx.user.is_owner or not node.is_root:
        raise UiError("그리핀은 집주인만, tf 인스턴스의 맨 위 층에서만 쓸 수 있어요")
    tid = ctx.params.get("t", "")
    t = _tf(_cli(ctx).show, node, tid)
    eng = ctx.app.state.cc
    try:
        repo = next((r for r in eng.repos() if Path(r["path"]).resolve() == Path(node.path).resolve()), None)
        if repo is None:
            repo = eng.add_repo(node.path, f"{node.instance} tf")
    except EngineOff:
        raise UiError("세션 엔진이 꺼져 있어요") from None
    except EngineError as e:
        raise UiError(e.detail) from None
    return [open_menu("admin.cc", "admin.cc/new", r=repo["id"], tf=tf.trace_root(t.get("trace")) or tid,
                      title=f"{tid} 이어 얘기하기: {_title_of(t)}", p=app_links.tf_ticket(node.id, tid))]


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
        text("우선순위 · P0 가장 급함 → P3 여유", style="label_medium", color="on_surface_variant"),
        chips("priority", list(PRIORITIES), "P2"),
        text_field("refs", label="참고 티켓(선택)", placeholder="UP-3, DV-12"),
        # 사진은 사진 선택기로 쉽게, 그 밖의 파일(PDF·문서·영상·zip 등)은 파일 선택기로(LEADER-469).
        # 파일 선택기(accept="any")를 모르는 옛 앱에는 사진 선택기가 하나 더 생기므로 사진만 둔다.
        row(
            image_picker("images", max=MAX_FILES, fallback=text("이 기기에서는 아직 사진·파일을 붙일 수 없어요(Android·데스크톱 앱 최신 버전에서 돼요)",
                                                                style="body_small", color="on_surface_variant")),
            ctx.client_version >= ANY_FILE_RENDERER and image_picker("files", label="파일 붙이기", max=MAX_FILES, accept="any"),
            spacing="sm", wrap=True,
        ),
        text(f"사진·파일 합쳐 {MAX_FILES}개, 하나에 {MAX_FILE_BYTES // 1024 // 1024}MB까지", style="label_small", color="on_surface_variant"),
        # 보내기는 상단 바에 둔다 — 본문 끝에 두면 지시를 쓰는 동안 키보드에 가린다(issue #217).
        actions=[icon_button("send", call("send"), description="보내기", color="accent")],
        topics=[f"tf:{node.id}:send"],
        max_width=FORM_WIDTH,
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
    files = _files([*_picked(ctx.form.get("images")), *_picked(ctx.form.get("files"))])
    # tf가 파일을 읽어 자기 저장소에 넣으므로 보내고 나면 지운다. 이름이 겹쳐도(사진 선택기는 고를 때마다 image-1부터) 칸을 나눠 그대로 둔다
    with tempfile.TemporaryDirectory(prefix="moonlet-tf-") as tmp:
        paths = []
        for i, (name, data) in enumerate(files, 1):
            path = Path(tmp) / str(i) / name
            path.parent.mkdir()
            path.write_bytes(data)
            paths.append(path)
        r = _tf(_cli(ctx).send, node, ctx.user, value[:8000], priority, refs, paths)
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"{r.get('id', '')}로 보냈어요" + (f"(첨부 {len(paths)}개)" if paths else "")), back()]


def _picked(value) -> list:
    if not value:
        return []
    if not isinstance(value, list):
        raise UiError("첨부를 읽지 못했어요")
    return value


def _file_name(value, i: int) -> str:
    """앱이 준 파일 이름 → 경로 조각이 아닌 이름만(tf도 이름만 남긴다). 비거나 '.'뿐이면 file-<i>."""
    name = re.sub(r"[\x00-\x1f/\\]", "_", str(value or "")).strip()[-120:]
    return name if name.strip(".") else f"file-{i}"


def _files(items: list) -> list[tuple[str, bytes]]:
    """image_picker 값 [{"name","mime","data"}] → (이름, 내용). 종류는 가리지 않고 개수·크기만 본다."""
    if len(items) > MAX_FILES:
        raise UiError(f"사진·파일은 합쳐 {MAX_FILES}개까지 붙일 수 있어요")
    out = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise UiError("첨부를 읽지 못했어요")
        try:
            data = base64.b64decode(str(item.get("data") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise UiError("첨부를 읽지 못했어요") from None
        if not data or len(data) > MAX_FILE_BYTES:
            raise UiError(f"첨부 하나는 {MAX_FILE_BYTES // 1024 // 1024}MB까지예요")
        out.append((_file_name(item.get("name"), i), data))
    return out


# ---- 접근 관리(집주인) ----


def _owner(ctx: UiContext) -> None:
    if not ctx.user.is_owner:
        raise UiError("집주인만 쓸 수 있어요")


# ---- 전체 설정: 모든 모듈의 에이전트·모델·노력 한꺼번에(집주인 지시 LEADER-883, UX-227·UP-252) ----
# 미리보기는 엔진 `module set-all --dry-run` 결과만 그린다 — 서버가 따로 계산하지 않는다(엔진이 거절할 값을 보여 주지 않게).
# 고른 값은 화면 param(b·m·e)에 둔다. 처음은 Claude Code · 기본 · 기본.


def _settings_node(ctx: UiContext) -> tf.Node:
    if not ctx.user.is_owner:
        raise UiError("전체 설정은 집주인만 바꿀 수 있어요")
    return _writable(ctx)


def _layer_backends(ctx: UiContext, node: tf.Node, board: dict) -> dict:
    """에이전트마다 고를 목록(엔진 표라 모듈마다 같다) — 에이전트 모듈 하나의 module show에서. Leader부터 본다."""
    for m in sorted(board["modules"], key=lambda m: m["address"] != board.get("leader")):
        if not tf.MODULE_ADDR.match(m["address"]):
            continue
        try:
            b = (_cli(ctx).module(node, m["address"]).get("model_choices") or {}).get("backends")
        except tf.TfError:
            continue
        if isinstance(b, dict) and b:
            return b
    raise UiError("이 tf 엔진은 모든 모듈 바꾸기를 아직 몰라요")


def _settings_pick(ctx: UiContext, backends: dict) -> tuple[str, str, str]:
    b = ctx.params.get("b") or "claude"
    b = b if b in backends else next(iter(backends))
    m, e = ctx.params.get("m", ""), ctx.params.get("e", "")
    return b, m, e if e in (_efforts_of(backends[b], m) or ()) else ""


@ui_screen("tf/settings")
def settings_screen(ctx: UiContext) -> dict:
    node = _settings_node(ctx)
    board = _tf(_cli(ctx).board, node)
    names = _remember(node, board)
    backends = _layer_backends(ctx, node, board)
    b, m, e = _settings_pick(ctx, backends)
    choice = backends[b]
    err, plan = choice.get("error") and f"{_agent_label(b)}: {choice['error']}", None
    if not err:
        try:
            plan = _cli(ctx).set_all(node, ctx.user, b, m, e, dry_run=True)
        except tf.TfError as x:  # 어느 모듈이 이 값을 못 받는다(엔진이 이유에 모듈 이름을 적는다)
            err = str(x)
    changed, unchanged, skipped = (plan or {}).get("changed") or [], (plan or {}).get("unchanged") or [], (plan or {}).get("skipped") or []
    n = len(changed)
    rows = []
    for c in changed:
        kept = c.get("kept_by_kind") or []
        line = _kept_line({k["kind"]: k["model"] for k in kept if k.get("model")},
                          {k["kind"]: k["backend"] for k in kept if k.get("backend")})
        rows.append(_row_item(column(
            text(_who(names, "/" + c["module"]), style="title_small"),
            text(f"{_conf_label(c.get('before') or {}, backends)} → {_conf_label(c.get('after') or {}, backends)}", style="body_small"),
            line and text(line, style="body_small", color="text_muted"),
            spacing="none", weight=1)))
    same = [_row_item(text(_who(names, "/" + x), style="title_small", weight=1)) for x in unchanged] + [
        _row_item(column(text(_who(names, "/" + x), style="title_small"),
                         text("스크립트라 빠져요", style="body_small", color="text_muted"), spacing="none", weight=1))
        for x in skipped]
    return screen(
        f"{node.instance} 전체 설정",
        _section("에이전트"),
        _agent_chips(backends, b, action=call("preview")),
        err and text(err, style="body_small", color="error", padding=["none", "xs"]),
        card(_pick_row(b, choice, m, e), padding="none", spacing="none"),
        plan and column(
            text(f"{n + len(unchanged)}개 중 {n}개 모듈이 바뀌어요", style="title_small"),
            skipped and text(f"스크립트 모듈 {len(skipped)}개는 빠져요", style="body_small", color="on_surface_variant"),
            spacing="xs", bg="surface", radius="lg", padding="lg", width="fill",
        ),
        plan and n and button(f"{n}개 모듈 바꾸기", call("apply_all", confirm=f"{n}개 모듈의 에이전트·모델·노력을 바꿀까요? 다음 실행부터 적용돼요."),
                              width="fill"),
        plan and not n and text("모두 이미 이 설정이에요", style="body_medium", color="on_surface_variant", padding=["none", "xs"]),
        rows and _section("바뀌는 모듈", n),
        _group(*rows),
        same and _section("그대로인 모듈"),
        _group(*same),
        topics=[f"tf:{node.id}"],
        bg=GROUPED,
    )


def _pick_row(b: str, choice: dict, m: str, e: str):
    """모델 · 노력 줄(그리핀 예약 편집 pick_row와 같은 꼴 — [확인]이 preview로 화면을 다시 그린다)."""
    from .cc_schedule import pick_row
    return pick_row("모델 · 노력", _choice_label(m, e, choice), "chat", "모델 · 노력", *_model_effort_body(b, choice, m, e))


@ui_action("tf/settings", "preview")
def settings_preview(ctx: UiContext) -> None:
    """에이전트 칩·모델 · 노력 [확인]: 고른 값을 param에 두고 다시 그린다(미리보기가 바뀐다). 에이전트가 바뀌면 모델·노력은 기본으로."""
    _settings_node(ctx)
    b = ctx.text("backend", ctx.params.get("b") or "claude")
    if b != (ctx.params.get("b") or "claude"):
        ctx.params.update(b=b, m="", e="")
    else:
        ctx.params.update(m=ctx.text("model", ctx.params.get("m", "")), e=ctx.text("effort", ctx.params.get("e", "")))


@ui_action("tf/settings", "apply_all")
def settings_apply(ctx: UiContext) -> list:
    node = _settings_node(ctx)
    backends = _layer_backends(ctx, node, _tf(_cli(ctx).board, node))
    b, m, e = _settings_pick(ctx, backends)
    if err := backends[b].get("error"):
        raise UiError(f"이 Mac에서 쓸 수 없는 에이전트예요: {err}")
    r = _tf(_cli(ctx).set_all, node, ctx.user, b, m, e, dry_run=False)
    n = len(r.get("changed") or [])
    if not n:
        return [toast("바뀐 곳이 없어요")]
    ctx.invalidate("tf", f"tf:{node.id}")
    return [toast(f"{n}개 모듈을 바꿨어요 · 다음 실행부터 적용돼요"), reload()]


@ui_screen("tf/access")
def access_screen(ctx: UiContext) -> dict:
    _owner(ctx)
    instances = sorted({n.instance for n in tf.load_nodes(ctx.app.state.settings)})
    # tf 화면에서 들어오면 그 tf 체크만(LEADER-662). instance 없이 오는 옛 경로는 전부 보인다
    only = str(ctx.params.get("instance", ""))
    if only:
        instances = [i for i in instances if i == only]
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
                    spacing="sm", wrap=True,
                ),
                spacing="xs",
                variant="outlined",
            )
        )
    return screen(
        f"{only} 접근 관리" if only else "TF 접근 관리",
        text("고른 tf만 그 사람의 TF 메뉴에 보여요. 하위 tf도 함께 보이고, 받은 tf가 없으면 메뉴가 사라져요.",
             style="body_small", color="on_surface_variant"),
        *cards,
        not instances and _empty("이 맥에 등록된 tf가 없어요"),
        instances and not cards and _empty("초대된 사람이 없어요", "person"),
        topics=["tf:access"],
        bg=GROUPED,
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
