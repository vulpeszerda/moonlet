"""에이전트마다 남은 한도와 CLI 버전·업데이트('AI 사용량' 메뉴 admin.usage — 집주인 지시 LEADER-895·897, UX-236).

한도(5시간 세션·이번 주, 남은 %와 초기화 시각):
- Claude: claude_quota.read_quota 그대로 — tf 홈·Claude 로그인 화면과 같은 숫자. 로그인이 풀렸는지는 `claude auth status`.
- Codex: `~/.codex/auth.json`의 ChatGPT 로그인으로 `chatgpt.com/backend-api/wham/usage`(Codex CLI `/status`가 쓰는 비공개 API).
- Kimi Code: `~/.kimi-code/credentials/*.json` 토큰으로 `api.kimi.com/coding/v1/usages`(kimi CLI `/usage`와 같은 API).
  응답 모양은 CLI 코드에서만 봤다 — 모르는 모양이면 "받지 못함"으로 둔다.
토큰은 읽기만 한다. 새로 받기(refresh)는 하지 않는다(여기서 바꾸면 그 CLI 로그인이 풀릴 수 있다 — claude_quota와 같은 까닭).
토큰 원문은 이 파일 밖(로그·반환값)으로 나가지 않는다. 한도는 에이전트마다 claude_quota.USAGE_TTL초 기억한다.

버전·업데이트(Claude Code는 Homebrew cask, Codex·Kimi·OpenCode는 npm 전역, grok는 자체 내려받기):
명령은 절대 경로로 부른다 — launchd 서버의 PATH를 믿지 않는다. 최신 버전 조회(brew info·npm view)는 VERSION_TTL초 기억한다.
업데이트는 한 번에 하나(npm 전역 설치가 겹치지 않게)이고, 시험은 이 모듈의 경로 상수를 가짜 명령으로 바꿔서 한다.
"""

import json
import logging
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx

from . import claude_quota

log = logging.getLogger(__name__)

SESSION, WEEK = "5시간 세션", "이번 주"
CODEX_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
KIMI_USAGE_URL = "https://api.kimi.com/coding/v1/usages"
CODEX_HOME = Path.home() / ".codex"
KIMI_HOME = Path.home() / ".kimi-code"
LOGIN, OTHER = "login", "other"  # 한도를 못 받은 까닭: 로그인 만료·토큰 없음 / 그 밖(네트워크·모르는 응답)

BREW = "/opt/homebrew/bin/brew"
NPM = "/opt/homebrew/bin/npm"
NPM_ROOT = Path("/opt/homebrew/lib/node_modules")
CLAUDE = "/opt/homebrew/bin/claude"  # → Caskroom/claude-code@latest/<버전>/claude
CLAUDE_CASK = "claude-code@latest"
GROK = str(Path.home() / ".local/bin/grok")  # → ~/.grok/downloads/grok-<버전>-<기기>
# npm은 `#!/usr/bin/env node` 스크립트라 node가 PATH에 있어야 돈다
TOOL_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
VERSION_TTL = 600
UPDATE_TIMEOUT = 300
TAIL_LINES = 6

http_get = httpx.get  # 시험이 가짜 응답으로 바꾼다
_VERSION = re.compile(r"\d+(?:\.\d+)+")
_quota_cache: dict[str, tuple[float, dict]] = {}
_latest_cache: dict[str, tuple[float, str | None]] = {}
_failed: dict[str, str] = {}  # 마지막 업데이트가 실패한 에이전트 → 출력 끝부분(성공·다시 시도하면 지운다)
_lock = threading.Lock()
_updating = threading.Lock()


# ---- 한도 ----


def _num(v) -> float | None:
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _ts(v) -> float | None:
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return _num(v)
    return _num(v)


def window(name: str, used: float | None, resets_at: float | None, note: str | None = None) -> dict:
    """막대 한 줄. used = 쓴 %(0~100). remaining = 남은 %(모르면 None — 그때는 note가 까닭)."""
    remaining = None if used is None else max(0, min(100, 100 - round(used)))
    return {"name": name, "remaining": remaining, "resets_at": resets_at, "note": note}


def quota(windows: list[dict] | None = None, fail: str | None = None) -> dict:
    return {"windows": windows or [], "fail": fail}


def claude(settings, cli, logged_in: bool | None) -> dict:
    """tf 홈과 같은 계산(claude_quota.read_quota). logged_in이 False면(`claude auth status`) 로그인 만료."""
    if logged_in is False:
        return quota(fail=LOGIN)
    q = claude_quota.read_quota(settings, cli)
    if not q:
        return quota(fail=OTHER)
    out = []
    for line in q["lines"]:
        if line["remaining"] is None:  # 초기화 시각이 지났거나 %가 안 옴 — 숫자를 지어내지 않는다(LEADER-409)
            note = "초기화됨" if line["label"].endswith("초기화됨") else "%를 아직 못 받음"
            out.append(window(line["name"], None, line["resets_at"], note))
        else:
            out.append(window(line["name"], 100 - line["remaining"], line["resets_at"]))
    return quota(out)


def parse_codex(body, now: float) -> dict | None:
    """wham/usage 응답: rate_limit.primary_window(5시간)·secondary_window(주) — used_percent(0~100)·reset_at(초)·reset_after_seconds."""
    rl = body.get("rate_limit") if isinstance(body, dict) else None
    if not isinstance(rl, dict):
        return None
    out = []
    for k, name in (("primary_window", SESSION), ("secondary_window", WEEK)):
        w = rl.get(k)
        used = _num(w.get("used_percent")) if isinstance(w, dict) else None
        if used is None:
            continue
        resets = _num(w.get("reset_at"))
        if resets is None and (after := _num(w.get("reset_after_seconds"))) is not None:
            resets = now + after
        out.append(window(name, used, resets))
    return quota(out) if out else None


def parse_kimi(body) -> dict | None:
    """usages 응답: usages.limit_5h·limit_7d — used_ratio(0~1)·reset_time(ISO). 직접 본 적이 없어 이 모양이 아니면 None."""
    usages = body.get("usages") if isinstance(body, dict) else None
    if not isinstance(usages, dict):
        return None
    out = []
    for k, name in (("limit_5h", SESSION), ("limit_7d", WEEK)):
        w = usages.get(k)
        ratio = _num(w.get("used_ratio")) if isinstance(w, dict) else None
        if ratio is None or not 0 <= ratio <= 1:
            continue
        out.append(window(name, ratio * 100, _ts(w.get("reset_time"))))
    return quota(out) if out else None


def _get(url: str, token: str, what: str, **headers) -> tuple[int, object]:
    """(HTTP 상태, JSON). 예외는 종류만 남긴다 — 메시지에 토큰이 섞일 수 있다."""
    try:
        r = http_get(url, timeout=5, headers={"Authorization": f"Bearer {token}", "Accept": "application/json", **headers})
    except Exception as e:
        log.warning("%s 한도 조회 실패: %s", what, type(e).__name__)
        return 0, None
    if r.status_code != 200:
        log.warning("%s 한도 조회 실패: HTTP %s", what, r.status_code)
        return r.status_code, None
    try:
        return 200, r.json()
    except ValueError:
        return 200, None


def _fail_of(status: int) -> str:
    return LOGIN if status in (401, 403) else OTHER


def codex(home: Path | None = None) -> dict:
    try:
        tokens = json.loads(((home or CODEX_HOME) / "auth.json").read_text()).get("tokens") or {}
    except (OSError, ValueError, AttributeError):
        tokens = {}
    if not isinstance(tokens, dict) or not isinstance(tokens.get("access_token"), str):
        return quota(fail=LOGIN)
    extra = {"User-Agent": "codex_cli_rs"}
    if isinstance(tokens.get("account_id"), str):
        extra["ChatGPT-Account-Id"] = tokens["account_id"]
    status, body = _get(CODEX_USAGE_URL, tokens["access_token"], "Codex", **extra)
    if status != 200:
        return quota(fail=_fail_of(status))
    return parse_codex(body, time.time()) or quota(fail=OTHER)


def kimi(home: Path | None = None) -> dict:
    creds = []
    for f in (home or KIMI_HOME).glob("credentials/*.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("access_token"), str):
            creds.append(d)
    if not creds:
        return quota(fail=LOGIN)
    best = max(creds, key=lambda d: _num(d.get("expires_at")) or 0)
    expires = _num(best.get("expires_at"))
    if expires is not None and (expires / 1000 if expires > 1e12 else expires) <= time.time():
        return quota(fail=LOGIN)
    status, body = _get(KIMI_USAGE_URL, best["access_token"], "Kimi")
    if status != 200:
        return quota(fail=_fail_of(status))
    return parse_kimi(body) or quota(fail=OTHER)


def _cached(key: str, fn, keep: bool = True) -> dict:
    """keep이면 USAGE_TTL초 기억한다. 한 에이전트가 깨져도 화면은 그린다."""
    now = time.time()
    with _lock:
        hit = _quota_cache.get(key)
        if keep and hit and now - hit[0] < claude_quota.USAGE_TTL:
            return hit[1]
    try:
        value = fn()
    except Exception as e:
        log.warning("%s 한도 계산 실패: %s", key, type(e).__name__)
        value = quota(fail=OTHER)
    if keep:
        with _lock:
            _quota_cache[key] = (now, value)
    return value


# ---- 버전 ----


@dataclass(frozen=True)
class Cli:
    key: str  # 그리핀 엔진 backend 이름과 같다(도는 턴을 셀 때)
    name: str
    npm: str | None = None  # npm 전역 패키지 이름. 없으면 claude(brew cask)·grok(자체 명령)


CLIS: tuple[Cli, ...] = (
    Cli("claude", "Claude Code"),
    Cli("codex", "Codex", npm="@openai/codex"),
    Cli("kimi", "Kimi Code", npm="@moonshot-ai/kimi-code"),
    Cli("opencode", "OpenCode", npm="opencode-ai"),
    Cli("grok", "grok"),
)
CLI_BY_KEY = {c.key: c for c in CLIS}


def _run(argv: list[str], timeout: float, brew_update: bool = False) -> tuple[int, str]:
    env = {**os.environ, "PATH": TOOL_PATH}
    if not brew_update:  # 조회(brew info)는 탭을 새로 받지 않는다. 업그레이드는 받아야 새 버전을 안다
        env["HOMEBREW_NO_AUTO_UPDATE"] = "1"
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return -1, f"{timeout:.0f}초 안에 끝나지 않았어요"
    except OSError as e:
        return -1, f"실행하지 못했어요: {type(e).__name__}"
    return done.returncode, (done.stdout + done.stderr).decode(errors="replace")


def _version_in(text: str) -> str | None:
    m = _VERSION.search(text or "")
    return m.group(0) if m else None


def current(c: Cli) -> str | None:
    """설치된 버전 — 명령을 돌리지 않고 파일에서 읽는다(화면을 열 때마다 CLI 다섯 개를 띄우지 않게)."""
    if c.npm:
        try:
            return json.loads((NPM_ROOT / c.npm / "package.json").read_text()).get("version")
        except (OSError, ValueError, AttributeError):
            return None
    link = Path(CLAUDE if c.key == "claude" else GROK)
    if not link.exists():
        return None
    real = link.resolve()
    # claude: …/claude-code@latest/2.1.281/claude · grok: …/downloads/grok-1.0.88-macos-aarch64
    return _version_in(real.parent.name if c.key == "claude" else real.name)


def _fetch_latest(c: Cli) -> str | None:
    if c.npm:
        code, out = _run([NPM, "view", c.npm, "version"], 30)
        return _version_in(out) if code == 0 else None
    if c.key == "claude":
        code, out = _run([BREW, "info", "--json=v2", "--cask", CLAUDE_CASK], 30)
        try:
            return (json.loads(out)["casks"][0] or {}).get("version") if code == 0 else None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            return None
    return None  # grok: 최신을 알려 주는 명령이 없다 — `grok update`가 스스로 찾는다


def latest(c: Cli) -> str | None:
    now = time.time()
    with _lock:
        hit = _latest_cache.get(c.key)
        if hit and now - hit[0] < VERSION_TTL:
            return hit[1]
    value = _fetch_latest(c)
    with _lock:
        _latest_cache[c.key] = (now, value)
    return value


def _newer(a: str, b: str) -> bool:
    """b가 a보다 새 버전인가(숫자 마디로 견줌)."""
    parts = lambda v: tuple(int(x) for x in _VERSION.search(v).group(0).split("."))  # noqa: E731
    try:
        return parts(b) > parts(a)
    except (AttributeError, ValueError):
        return a != b


def version(c: Cli) -> dict:
    """{key, name, current, latest, state}. state: new(새 버전 있음)·latest(최신)·unknown(최신을 모름 — 버튼은 둔다)·missing(안 깔림)."""
    now_v = current(c)
    new_v = latest(c) if now_v else None
    if not now_v:
        state = "missing"
    elif new_v is None:
        state = "unknown"
    else:
        state = "new" if _newer(now_v, new_v) else "latest"
    return {"key": c.key, "name": c.name, "current": now_v, "latest": new_v, "state": state, "failed": _failed.get(c.key)}


# ---- 업데이트 ----


def update_argv(c: Cli) -> list[str]:
    if c.npm:
        return [NPM, "install", "-g", f"{c.npm}@latest"]
    if c.key == "claude":
        return [BREW, "upgrade", "--cask", CLAUDE_CASK]
    return [GROK, "update"]


class Busy(Exception):
    """다른 업데이트가 도는 중."""


def update(c: Cli) -> tuple[bool, str]:
    """맥에서 그 CLI를 업데이트한다. (성공, 새 버전 또는 출력 끝부분). 실패한 출력은 화면이 그 카드에 보이게 남긴다."""
    if not _updating.acquire(blocking=False):
        raise Busy
    try:
        code, out = _run(update_argv(c), UPDATE_TIMEOUT, brew_update=True)
        with _lock:
            _latest_cache.pop(c.key, None)
        if code == 0:
            _failed.pop(c.key, None)
            return True, current(c) or ""
        lines = [line for line in out.strip().splitlines() if line.strip()]
        tail = "\n".join(lines[-TAIL_LINES:]) or f"종료 코드 {code}"
        _failed[c.key] = tail
        log.warning("%s 업데이트 실패: 종료 코드 %s", c.key, code)
        return False, tail
    finally:
        _updating.release()


# ---- 모으기 ----


def read_all(settings, cli, claude_logged_in) -> dict:
    """한 화면에 그릴 것을 나란히 모은다(한 곳이 5초 걸려도 화면이 몇 배로 늘지 않게).
    claude_logged_in: 부르면 Claude 로그인 여부(True·False, 모르면 None)를 돌려주는 함수.
    → {"quota": {claude, codex, kimi}, "versions": {key: version}}"""
    jobs = {
        # Claude는 여기서 기억하지 않는다 — 로그인하고 돌아오면 바로 막대가 보이게. 조회 값은 claude_quota가 기억한다
        "q:claude": lambda: _cached("claude", lambda: claude(settings, cli, claude_logged_in()), keep=False),
        "q:codex": lambda: _cached("codex", codex),
        "q:kimi": lambda: _cached("kimi", kimi),
        **{f"v:{c.key}": (lambda c=c: version(c)) for c in CLIS},
    }
    with ThreadPoolExecutor(len(jobs)) as pool:
        futures = {k: pool.submit(fn) for k, fn in jobs.items()}
        done = {k: f.result() for k, f in futures.items()}
    return {"quota": {k[2:]: v for k, v in done.items() if k.startswith("q:")},
            "versions": {k[2:]: v for k, v in done.items() if k.startswith("v:")}}


def forget() -> None:
    """[새로고침]: 기억해 둔 한도·최신 버전을 버린다. Claude는 claude_quota 쪽 기억도."""
    with _lock:
        _quota_cache.clear()
        _latest_cache.clear()
    with claude_quota._cache_lock:
        claude_quota._cache["at"] = 0.0
