"""브리핑 기사 모음 AI — 집주인이 고른 에이전트·모델·노력(LEADER-1101 6, 결정 UP-340 C). 저장 `<data>/news/ai.json`.

꼴: {"all": {agent, model, effort}, "stages": {단계: {agent, model, effort}}} — 빈 글 = 기본. 단계 값이 있으면 그 셋, 없으면 all.
- 파일이 없으면 기본(Claude 구독, 구성 파일 `models`)이다. 배포·재시작·화면 열기로는 만들지 않는다 — 집주인이 고를 때만 쓴다(update).
- 노바 구성 쓰기(ccengine/newsconf.py)가 다루는 config.json과 따로 둔다(서로 덮지 않게, load_config는 모르는 칸을 버린다).
- 깨졌거나 모르는 에이전트면 기본으로 돌고 경고만 남긴다(회차를 멈추지 않는다).
"""

import json
import logging
import os
import re
import threading
from pathlib import Path

from .config import config_path

log = logging.getLogger(__name__)

# 고를 수 있는 에이전트(UP-341 B). 도구를 모두 막은 것을 확인한 것만 둔다(docs/chat-core.md "브리핑 기사 모음 백엔드").
AGENTS = {"claude": "Claude Code", "codex": "Codex", "kimi": "Kimi Code", "grok": "grok", "openrouter": "OpenRouter"}
STAGES = {"cluster": "묶기", "rank": "순위", "write": "카드 글", "translate": "번역"}
GROK_EFFORTS = ("low", "medium")  # 기본(high)은 540초에도 안 끝난다(DV-1857). medium은 카드 글 332초
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")  # `claude -p --effort` 값(ultracode는 아니다)
DEFAULT = {"agent": "claude", "model": "", "effort": ""}
_LOCK = threading.Lock()
SAFE = re.compile(r"(?!-)[\w./:@+\[\]-]{1,200}")  # 명령줄 값으로 들어간다


def ai_path(settings) -> Path:
    return config_path(settings).with_name("ai.json")


def fresh(agent: str) -> dict:
    """그 에이전트의 처음 값 — 모델·노력 기본, grok은 노력 낮음."""
    return {"agent": agent, "model": "", "effort": GROK_EFFORTS[0] if agent == "grok" else ""}


def _value(raw, where: str) -> dict:
    """저장본의 값 하나를 쓸 수 있는 꼴로. 모르는 에이전트·꼴이면 기본."""
    if not isinstance(raw, dict) or raw.get("agent") not in AGENTS:
        log.warning("브리핑 기사 모음 AI 값을 알 수 없어 기본으로 돕니다(%s)", where)
        return dict(DEFAULT)
    out = {"agent": raw["agent"]}
    for k in ("model", "effort"):
        v = raw.get(k) or ""
        if v and not (isinstance(v, str) and SAFE.fullmatch(v)):
            log.warning("브리핑 기사 모음 AI의 %s 값을 알 수 없어 기본으로 돕니다(%s)", k, where)
            v = ""
        out[k] = v
    if out["agent"] == "grok" and out["effort"] not in GROK_EFFORTS:
        out["effort"] = GROK_EFFORTS[0]
    return out


def load(path: Path) -> dict:
    """{"all": 값, "stages": {단계: 값}}. 파일을 쓰지 않는다."""
    empty = {"all": dict(DEFAULT), "stages": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        log.warning("브리핑 기사 모음 AI 파일을 읽지 못해 기본으로 돕니다: %s", path)
        return empty
    if not isinstance(raw, dict):
        log.warning("브리핑 기사 모음 AI 파일의 꼴이 달라 기본으로 돕니다: %s", path)
        return empty
    stages = raw.get("stages") if isinstance(raw.get("stages"), dict) else {}
    return {"all": _value(raw["all"], "전체") if "all" in raw else dict(DEFAULT),
            "stages": {k: _value(stages[k], k) for k in STAGES if k in stages}}


def update(path: Path, stage: str | None, value: dict | None) -> dict:
    """stage(None = 전체)의 값을 바꿔 저장한다. 단계에 None이면 "전체와 같이". 바뀐 뒤의 값을 돌려준다."""
    with _LOCK:
        conf = load(path)
        if stage is None:
            conf["all"] = dict(value)
        elif value is None:
            conf["stages"].pop(stage, None)
        else:
            conf["stages"][stage] = dict(value)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(conf, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    return conf


def of(conf: dict, stage: str | None) -> dict:
    """그 단계(None = 전체)가 쓰는 값."""
    return conf["stages"].get(stage) or conf["all"]


def claude_model(models: dict, stage: str) -> str:
    """Claude에서 모델이 기본일 때 그 단계의 모델(구성 파일 models — 번역은 translate 없으면 write)."""
    return models.get(stage) or (models.get("write") if stage == "translate" else None) or "sonnet"


def resolve_all(conf: dict, models: dict | None) -> dict[str, dict]:
    """단계 → 실제로 부를 {agent, model, effort}. Claude 기본 모델은 구성 파일 것으로 푼다."""
    out = {}
    for stage in STAGES:
        v = dict(of(conf, stage))
        if v["agent"] == "claude" and not v["model"]:
            v["model"] = claude_model(models or {}, stage)
        out[stage] = v
    return out


def in_use(conf: dict) -> dict[str, list[str]]:
    """지금 값으로 쓰는 에이전트 → 그 단계들."""
    out: dict[str, list[str]] = {}
    for stage in STAGES:
        out.setdefault(of(conf, stage)["agent"], []).append(stage)
    return out
