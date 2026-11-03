"""Claude 계정 남은 사용량(AR-22, DV-262). tf board의 claude_quota 칸(tf issue #186)으로 창마다 한 줄을 만든다.

tf 홈(SDUI)과 전체메뉴 > Claude 화면(`/api/claude/status`)이 이 계산 하나를 같이 쓴다 — 글·색이 두 곳에서 같다.
"""

import time
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
# 보여 줄 창과 이름. 이 순서로 줄을 만든다(LEADER-402: 이번 5시간 세션과 이번 주를 따로)
WINDOWS = (("five_hour", "5시간 세션"), ("seven_day", "이번 주"))
# 남은 %에 따른 색(기존 status 톤): 50% 이상 여유(live), 20% 이상 주의(human), 그 아래·한도는 한도(blocked)
ROOMY, LOW = 50, 20


def hm(ts: float) -> str:
    """오늘이면 HH:MM, 내일이면 '내일 HH:MM', 그 밖은 MM/DD HH:MM(KST)."""
    when = datetime.fromtimestamp(ts, KST)
    days = (when.date() - datetime.now(KST).date()).days
    return when.strftime("%H:%M") if days == 0 else when.strftime("내일 %H:%M") if days == 1 else when.strftime("%m/%d %H:%M")


def tone_for(remaining: int) -> str:
    return "live" if remaining >= ROOMY else "human" if remaining >= LOW else "blocked"


def _num(v) -> float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _limited(key: str, name: str, again: float | None) -> dict:
    return {"window": key, "name": name, "remaining": 0, "resets_at": again, "tone": "blocked", "limited": True,
            "label": f"{name} 한도" + (f" — {hm(again)}에 다시 시작" if again else "")}  # UX-20과 같은 문구


def _line(key: str, name: str, w: dict, until: float | None, now: float) -> dict:
    resets = _num(w.get("resets_at"))
    # tf는 CLI가 알려 준 창만 덮어써서, 초기화 시각이 지난 창은 그 전 값(예: rejected)이 남는다 — 낡은 값으로 본다(Moonlet #143)
    if resets is not None and resets <= now:
        return {"window": key, "name": name, "remaining": None, "resets_at": resets, "tone": "idle", "label": f"{name} 초기화됨"}
    if w.get("status") == "rejected":
        return _limited(key, name, until or resets)
    tail = f" · {hm(resets)}에 초기화" if resets is not None else ""
    used = _num(w.get("utilization"))
    if used is None:  # 사용률이 안 오면 숫자가 빠졌다는 게 드러나게 — "여유"처럼 %를 감추는 글은 쓰지 않는다(LEADER-409)
        warn = w.get("status") == "allowed_warning"
        return {"window": key, "name": name, "remaining": None, "resets_at": resets, "tone": "human" if warn else "idle",
                "label": f"{name} {'곧 한도 · ' if warn else ''}%를 아직 못 받음{tail}"}
    pct = round(used * 100 if used <= 1 else used)  # 0~1 비율로 온다(설계), 백분율이 와도 그대로
    remaining = max(0, min(100, 100 - pct))
    return {"window": key, "name": name, "remaining": remaining, "resets_at": resets, "tone": tone_for(remaining),
            "label": f"{name} {remaining}% 남음{tail}"}


def quota_lines(boards: list[dict], now: float | None = None) -> dict | None:
    """{"lines": [창마다 {window, name, remaining, resets_at, tone, label}], "at": 기록 시각} — 칸이나 창이 없으면 None.
    같은 맥의 인스턴스는 같은 계정이라 기록 시각(at)이 가장 최근인 것 하나만 쓴다."""
    quotas = [b["claude_quota"] for b in boards if isinstance(b.get("claude_quota"), dict)]
    if not quotas:
        return None
    windows_of = lambda q: {w.get("type"): w for w in q.get("windows") or [] if isinstance(w, dict)}  # noqa: E731
    quota = max(quotas, key=lambda q: max((_num(w.get("at")) or 0 for w in windows_of(q).values()), default=0))
    windows = windows_of(quota)
    now = time.time() if now is None else now
    until = _num(quota.get("limited_until"))
    until = until if until is not None and until > now else None
    lines = [_line(key, name, windows[key], until, now) for key, name in WINDOWS if key in windows]
    if until and not any(l.get("limited") for l in lines):
        # 계정이 한도인데 걸린 창이 안 보이면 다시 시작 시각과 초기화 시각이 같은 창(없으면 5시간 창)을 한도로 그린다
        key = next((k for k, _ in WINDOWS if _num((windows.get(k) or {}).get("resets_at")) == until), WINDOWS[0][0])
        hit = _limited(key, dict(WINDOWS)[key], until)
        lines = [hit if l["window"] == key else l for l in lines] if any(l["window"] == key for l in lines) else [hit, *lines]
    if not lines:
        return None
    at = max((_num(w.get("at")) or 0 for w in windows.values()), default=0) or None
    return {"lines": lines, "at": at}


def read_quota(settings, cli) -> dict | None:
    """이 맥에서 도는 루트 tf들의 board로 quota_lines — 전체메뉴 > Claude 화면용(tf 홈은 이미 읽은 board를 넘긴다).
    board를 못 읽은 tf는 건너뛴다(사용량 때문에 로그인 화면이 실패하지 않게)."""
    from . import tf

    boards = []
    for node in tf.load_nodes(settings):
        if node.is_root and node.alive:
            try:
                boards.append(cli.board(node))
            except Exception:  # 시간 초과·형식 오류까지
                continue
    return quota_lines(boards)
