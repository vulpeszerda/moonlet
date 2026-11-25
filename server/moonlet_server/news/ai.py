"""브리핑 회차의 AI 호출 — 집주인 Claude 구독으로(UP-284 B: Anthropic API 키·SDK를 두지 않는다).

`claude -p --output-format json`을 한 번 띄워 답 하나를 받는다. 서버가 이미 같은 `claude`(설정 `claude_bin`)로
로그인 상태를 보고 로그인을 대신하므로(claude_login.py), launchd 서버 환경에서 그대로 찾을 수 있다.
세션 엔진(ccengine)을 거치지 않는 까닭: 엔진은 사람이 보는 대화(세션·스트리밍·권한 카드)를 위한 것이고,
회차 호출은 도구 없이 글 하나를 넣고 JSON 하나를 받는 일이라 세션·기록이 필요 없다.

- 도구 없음(`--tools ""`), 사용자 설정·MCP·슬래시 명령을 읽지 않음, 세션을 디스크에 남기지 않음, 빈 임시 폴더에서 돈다.
- 물려받은 env의 `ANTHROPIC_*`는 뺀다 — API 키가 있으면 구독 대신 키로 과금되기 때문이다.
- 쓴 토큰·호출 수는 `usage`에 단계별로 모아 회차 기록(`news_runs`)에 남긴다.
- 구독 한도에 걸리면 `AiError(kind="limit")` — 회차는 실패로 남고, 풀리는 시각(`resets_at`)을 알면 스케줄러가 한 번 다시 만든다(LEADER-1101).
  그 시각을 오류 글에서 읽는 일은 이 호출 클래스가 한다(에이전트마다 글이 다르다). 못 읽으면 None — 다시 만들지 않는다.
"""

import json
import os
import re
import shlex
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

LIMIT_WORDS = re.compile(r"usage limit|rate limit|limit reached|out of extra usage|hit your (?:[\w-]+ )?limit|5-hour limit|overloaded", re.I)
# 실제 글(운영 2026-11-24·25): "You've hit your 5-hour limit · resets 1:30pm (Asia/Seoul) · out of usage credits"
# 주간 한도는 날짜가 붙는다(2026-10-31): "You've hit your weekly limit · resets Nov 2 at 7pm (Asia/Seoul)"
RESETS = re.compile(r"resets (?:(?P<mon>[A-Z][a-z]{2}) (?P<day>\d{1,2}) at )?(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?(?P<half>am|pm) \((?P<zone>[\w/+-]+)\)")


class AiError(Exception):
    """resets_at = 구독 한도가 풀리는 시각(시간대 없는 UTC). 모르면 None."""

    def __init__(self, message: str, kind: str = "ai", resets_at: datetime | None = None):
        super().__init__(message)
        self.kind = kind
        self.resets_at = resets_at


def parse_json_answer(text: str):
    """답 글에서 JSON 하나를 꺼낸다(```json 울타리·앞뒤 말이 붙어도)."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            pass
    raise AiError(f"AI 답이 JSON이 아닙니다: {text[:200]}")


class Tally:
    """단계별 호출 수·토큰 합(여러 스레드에서 더한다)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.stages: dict[str, dict] = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                                                            "cache_read": 0, "cache_write": 0, "ms": 0})

    def add(self, stage: str, usage: dict, ms: int) -> None:
        with self._lock:
            s = self.stages[stage]
            s["calls"] += 1
            s["input_tokens"] += int(usage.get("input_tokens") or 0)
            s["output_tokens"] += int(usage.get("output_tokens") or 0)
            s["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
            s["cache_write"] += int(usage.get("cache_creation_input_tokens") or 0)
            s["ms"] += ms

    @property
    def calls(self) -> int:
        return sum(s["calls"] for s in self.stages.values())

    @property
    def input_tokens(self) -> int:
        return sum(s["input_tokens"] + s["cache_read"] + s["cache_write"] for s in self.stages.values())

    @property
    def output_tokens(self) -> int:
        return sum(s["output_tokens"] for s in self.stages.values())

    def as_dict(self) -> dict:
        return {k: dict(v) for k, v in self.stages.items()}


class ClaudeCli:
    """`ask(stage, model, system, prompt) -> dict`. 같은 꼴의 가짜(시험)로 바꿔 끼운다."""

    def __init__(self, claude_bin: str = "claude", config_dir: str = "", timeout: float = 420.0):
        self.claude_bin = claude_bin
        self.config_dir = config_dir
        self.timeout = timeout
        self.tally = Tally()

    def argv(self, model: str, system: str) -> list[str]:
        return [*shlex.split(self.claude_bin), "-p", "--output-format", "json", "--model", model,
                "--system-prompt", system, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence"]

    def env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        if self.config_dir:
            env["CLAUDE_CONFIG_DIR"] = self.config_dir
        return env

    @staticmethod
    def resets_at(text: str, now: datetime | None = None) -> datetime | None:
        """오류 글의 풀리는 시각(시간대 없는 UTC). 꼴이 다르면 None."""
        m = RESETS.search(text)
        if m is None:
            return None
        try:
            zone = ZoneInfo(m["zone"])
            here = (now or datetime.now(UTC)).astimezone(zone)
            at = here.replace(hour=int(m["hour"]) % 12 + (12 if m["half"] == "pm" else 0), minute=int(m["min"] or 0), second=0, microsecond=0)
            soon = here - timedelta(minutes=10)  # 막 풀린 시각이 적혀 와도 내일로 보지 않는다
            if m["mon"]:
                at = at.replace(month=datetime.strptime(m["mon"], "%b").month, day=int(m["day"]))
                if at < soon - timedelta(days=180):  # 12월에 적힌 1월
                    at = at.replace(year=at.year + 1)
            elif at < soon:
                at += timedelta(days=1)
        except (ValueError, KeyError, OSError):  # 없는 시간대·날짜
            return None
        return at.astimezone(UTC).replace(tzinfo=None)

    def _error(self, message: str, text: str) -> AiError:
        if LIMIT_WORDS.search(text):
            return AiError(message, "limit", self.resets_at(text))
        return AiError(message)

    def ask(self, stage: str, model: str, system: str, prompt: str):
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="moonlet-news-") as cwd:
            try:
                done = subprocess.run(self.argv(model, system), input=prompt.encode(), capture_output=True, cwd=cwd,
                                      env=self.env(), timeout=self.timeout)
            except subprocess.TimeoutExpired:
                raise AiError(f"{stage}: claude가 {int(self.timeout)}초 안에 답하지 않았습니다")
            except OSError as e:
                raise AiError(f"{stage}: claude 실행 실패: {e}")
        ms = int((time.monotonic() - t0) * 1000)
        out = done.stdout.decode(errors="replace")
        try:
            result = json.loads(out)
        except ValueError:
            msg = (out or done.stderr.decode(errors="replace")).strip()[-400:]
            raise self._error(f"{stage}: claude 출력을 읽지 못함(exit {done.returncode}): {msg}", msg)
        self.tally.add(stage, result.get("usage") or {}, ms)
        text = str(result.get("result") or "")
        if done.returncode != 0 or result.get("is_error"):
            raise self._error(f"{stage}: {text[:400] or result.get('subtype')}", text)
        return parse_json_answer(text)
