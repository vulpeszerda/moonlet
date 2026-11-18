"""Claude 계정 사용량(AR-22, DV-262 — 숫자는 쓴 %, 100 = 다 씀, LEADER-916). tf board의 claude_quota 칸(tf issue #186)으로 창마다 한 줄을 만든다.

tf 홈(SDUI)과 전체메뉴 > Claude 화면(`/api/claude/status`)이 이 계산 하나를 같이 쓴다 — 글·색이 두 곳에서 같다.
CLI는 평소 사용률을 안 주므로(DV-284) %는 맥에 로그인된 Claude 계정 토큰으로 사용량 조회(oauth/usage, Claude Code
`/usage`가 쓰는 비공개 API)에서 받는다(UP-177). 조회가 안 되면 board 값만으로 그린다("%를 아직 못 받음").
"""

import getpass
import json
import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
KEYCHAIN_SERVICE = "Claude Code-credentials"  # claude_login과 같은 항목
USAGE_TTL = 60  # 성공·실패 모두 이만큼 다시 부르지 않는다(화면을 열 때마다 부르지 않게)
_cache: dict = {"at": 0.0, "value": None}
_cache_lock = threading.Lock()
# 보여 줄 창과 이름. 이 순서로 줄을 만든다(LEADER-402: 이번 5시간 세션과 이번 주를 따로)
WINDOWS = (("five_hour", "5시간 세션"), ("seven_day", "이번 주"))
# 쓴 %에 따른 색(기존 status 톤): 50% 이하 여유(live), 80% 이하 주의(human), 그 위·한도는 한도(blocked)
# — 남은 % 기준(50/20)이던 때와 같은 상태면 같은 색(LEADER-916)
ROOMY, FULL = 50, 80


def hm(ts: float) -> str:
    """오늘이면 HH:MM, 내일이면 '내일 HH:MM', 그 밖은 MM/DD HH:MM(KST)."""
    when = datetime.fromtimestamp(ts, KST)
    days = (when.date() - datetime.now(KST).date()).days
    return when.strftime("%H:%M") if days == 0 else when.strftime("내일 %H:%M") if days == 1 else when.strftime("%m/%d %H:%M")


def tone_for(used: int) -> str:
    return "live" if used <= ROOMY else "human" if used <= FULL else "blocked"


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
    pct = max(0, min(100, round(used * 100 if used <= 1 else used)))  # 0~1 비율로 온다(설계), 백분율이 와도 그대로
    return {"window": key, "name": name, "remaining": 100 - pct, "resets_at": resets, "tone": tone_for(pct),
            "label": f"{name} {pct}% 사용{tail}"}


def _merge(windows: dict, usage: dict, now: float) -> dict:
    """board 창에 조회한 사용률·초기화 시각을 덮는다. board 창의 상태(rejected 등)는 그 창이 아직 안 지났을 때만 남긴다."""
    merged = dict(windows)
    for key, u in usage.items():
        w = windows.get(key) or {}
        live = (_num(w.get("resets_at")) or 0) > now
        merged[key] = {"type": key, "status": w.get("status") if live else None, "utilization": u["utilization"],
                       "resets_at": u["resets_at"] or (w.get("resets_at") if live else None), "at": u["at"]}
    return merged


def quota_lines(boards: list[dict], now: float | None = None, usage: dict | None = None) -> dict | None:
    """{"lines": [창마다 {window, name, remaining, resets_at, tone, label}], "at": 기록 시각} — 칸이나 창이 없으면 None.
    같은 맥의 인스턴스는 같은 계정이라 기록 시각(at)이 가장 최근인 것 하나만 쓴다.
    usage(oauth_usage 결과)가 있으면 그 사용률을 쓴다 — board 칸이 없어도 줄을 그린다."""
    quotas = [b["claude_quota"] for b in boards if isinstance(b.get("claude_quota"), dict)]
    if not quotas and not usage:
        return None
    windows_of = lambda q: {w.get("type"): w for w in q.get("windows") or [] if isinstance(w, dict)}  # noqa: E731
    quota = max(quotas, key=lambda q: max((_num(w.get("at")) or 0 for w in windows_of(q).values()), default=0), default={})
    windows = windows_of(quota)
    now = time.time() if now is None else now
    if usage:
        windows = _merge(windows, usage, now)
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
    return quota_lines(boards, usage=oauth_usage())


# ---- 계정 토큰으로 사용량 조회(UP-177) ----
# 토큰 원문은 이 파일 밖으로 나가지 않는다 — 로그·에러·반환값 어디에도 넣지 않는다.


def _oauth_entries() -> list[dict]:
    """Claude Code가 로그인 정보를 두는 두 곳(맥 키체인, ~/.claude/.credentials.json)의 claudeAiOauth."""
    raws = []
    try:
        found = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", getpass.getuser(), "-w"],
                               capture_output=True, text=True, timeout=5)
        if found.returncode == 0:
            raws.append(found.stdout)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        raws.append((Path.home() / ".claude" / ".credentials.json").read_text())
    except OSError:
        pass
    entries = []
    for raw in raws:
        try:
            oauth = json.loads(raw).get("claudeAiOauth")
        except (ValueError, AttributeError):
            continue
        if isinstance(oauth, dict) and isinstance(oauth.get("accessToken"), str):
            entries.append(oauth)
    return entries


def read_token(now: float | None = None) -> str | None:
    """만료 전인 토큰 중 가장 늦게 만료되는 것. 만료됐으면 없음 — 새로 받기(refresh)는 하지 않는다
    (refresh 토큰이 바뀌면 Claude Code 로그인이 풀릴 수 있다. Claude Code가 돌면서 스스로 갱신한다)."""
    now = time.time() if now is None else now
    live = [e for e in _oauth_entries() if (_num(e.get("expiresAt")) or 0) / 1000 > now]
    return max(live, key=lambda e: e["expiresAt"])["accessToken"] if live else None


def _ts(v) -> float | None:
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v).timestamp()
        except ValueError:
            return None
    return _num(v)


def parse_usage(body, now: float) -> dict | None:
    """oauth/usage 응답 → {창: {utilization: 0~1, resets_at, at}}. 사용률(0~100 백분율)이 없는 창은 뺀다."""
    if not isinstance(body, dict):
        return None
    usage = {}
    for key, _ in WINDOWS:
        w = body.get(key)
        used = _num(w.get("utilization")) if isinstance(w, dict) else None
        if used is not None:
            usage[key] = {"utilization": max(0.0, min(100.0, used)) / 100, "resets_at": _ts(w.get("resets_at")), "at": now}
    return usage or None


def fetch_usage(now: float) -> dict | None:
    token = read_token(now)
    if not token:
        return None
    try:
        r = httpx.get(USAGE_URL, timeout=5, headers={
            "Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20", "Accept": "application/json"})
        if r.status_code != 200:
            log.warning("Claude 사용량 조회 실패: HTTP %s", r.status_code)
            return None
        return parse_usage(r.json(), now)
    except Exception as e:  # 네트워크·형식 오류 — 토큰이 섞일 수 있는 메시지는 남기지 않고 종류만
        log.warning("Claude 사용량 조회 실패: %s", type(e).__name__)
        return None


def oauth_usage() -> dict | None:
    """fetch_usage를 USAGE_TTL초 동안 기억해 둔 값. 실패하면 None(board 값만으로 그린다)."""
    now = time.time()
    with _cache_lock:
        if now - _cache["at"] < USAGE_TTL:
            return _cache["value"]
        _cache["at"], _cache["value"] = now, fetch_usage(now)
        return _cache["value"]
