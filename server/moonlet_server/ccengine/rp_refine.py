"""롤플레이 grok 답의 한국어 문체 다듬기(집주인 지시 LEADER-1234, 결정 UP-373 가 "빠른 모델로 매 답 다듬기").

grok 답에 "덧붙인 말이 조금 시큰했다"처럼 추상명사를 주어로 세운 번역투가 남는다. 지침·본보기로는 줄지 않아(DV-5944)
답이 끝나면 빠른 모델(grok-4.7-build-fast · low)을 도구·기억 없이 한 번 더 불러 문체만 고친 글로 바꾼다
(DV-5950 운영 밖 실측: 번역투 20 → 3, 대사·사실 변화 없음, 답마다 약 +28초·+$0.04).

원문을 그대로 쓰는 경우(답이 안 오는 일이 없게):
- 호출이 실패·시간 초과·빈 글.
- 따옴표 안 대사·`*…*` 표시·문단 수가 하나라도 달라짐, 길이가 크게 달라짐(설명을 덧붙이거나 줄여 버림).
롤플레이 메뉴 세션의 grok 답에만 쓴다 — 그리핀 대화와 다른 backend에는 걸지 않는다(rp_clean과 같은 경계).
"""

import asyncio
import contextlib
import json
import os
import re
import shlex
import signal
import tempfile
import time
from typing import Callable

MODEL, EFFORT = "grok-4.7-build-fast", "low"
TIMEOUT = 90.0  # 실측 15~57초(DV-5950). 넘으면 원문
MIN_LEN = 40  # 이보다 짧은 답(한두 마디)은 다듬지 않는다
LEN_RATIO = (0.7, 1.4)  # 다듬은 글 길이 / 원문 길이가 이 밖이면 원문

INSTR = """아래 [원문]은 한국어 소설식 롤플레이 답이다. 한국어 문체만 다듬어라.
- 말·한마디·심술·농담처럼 추상명사를 주어로 세워 움직이게 한 비유는 사람을 주어로 바꿔 쓴다. 예: "덧붙인 말이 조금 시큰했다" → "서하는 덧붙이면서 코끝이 조금 시큰했다".
- 따옴표("…") 안 대사는 한 글자도 바꾸지 않는다. 일어난 일·사실·순서도 바꾸지 않는다. 문단 수와 *…* 표시도 그대로 둔다.
- 고칠 데가 없는 문장은 그대로 둔다.
다듬은 글만 출력하라. 설명·머리말·따옴표 블록을 붙이지 마라.

[원문]
"""

QUOTE = re.compile(r'"[^"\n]*"|“[^”\n]*”')
ACTION = re.compile(r"\*[^*\n]+\*")


def build_argv(grok_bin: str, text: str) -> list[str]:
    return [*shlex.split(grok_bin), "--single=" + INSTR + text, "--output-format", "streaming-messages-json",
            "--no-memory", "--tools", "", "--disable-web-search", "--no-subagents", "--no-plan",
            "--model", MODEL, "--reasoning-effort", EFFORT]


def parse(stdout: str) -> tuple[str, float | None]:
    """grok 출력 줄 → (다듬은 글, 비용). result 줄의 글이 없으면 assistant 글을 잇는다."""
    res, texts = {}, []
    for ln in stdout.splitlines():
        with contextlib.suppress(ValueError):
            m = json.loads(ln)
            if not isinstance(m, dict):
                continue
            if m.get("type") == "result":
                res = m
            elif m.get("type") == "assistant":
                texts += [c.get("text", "") for c in (m.get("message") or {}).get("content") or []
                          if isinstance(c, dict) and c.get("type") == "text"]
    out = res.get("result") if isinstance(res.get("result"), str) and res.get("result") else "".join(texts)
    cost = res.get("total_cost_usd")
    return out.strip(), cost if isinstance(cost, (int, float)) else None


def paras(text: str) -> int:
    return len([p for p in text.split("\n\n") if p.strip()])


def reject(before: str, after: str) -> str:
    """다듬은 글을 못 쓰는 까닭("" = 써도 됨). 대사·행동 표시·문단 수는 원문과 같아야 한다."""
    if not after:
        return "빈 글"
    if QUOTE.findall(before) != QUOTE.findall(after):
        return "대사가 바뀜"
    if len(ACTION.findall(before)) != len(ACTION.findall(after)):
        return "*…* 표시 수가 바뀜"
    if paras(before) != paras(after):
        return "문단 수가 바뀜"
    ratio = len(after) / max(1, len(before))
    if not LEN_RATIO[0] <= ratio <= LEN_RATIO[1]:
        return f"길이가 {ratio:.2f}배로 바뀜"
    return ""


async def refine(grok_bin: str, text: str, env: dict, stopped: Callable[[], bool] = lambda: False,
                 timeout: float | None = None) -> tuple[str, dict]:
    """(보여 줄 글, 기록 칸). 기록 칸: ok·ms·cost_usd(있으면)·why(원문을 쓴 까닭)."""
    t0 = time.monotonic()
    timeout = TIMEOUT if timeout is None else timeout

    def info(ok: bool, why: str = "", cost: float | None = None) -> dict:
        return {"ok": ok, "ms": int((time.monotonic() - t0) * 1000), **({"why": why} if why else {}),
                **({"cost_usd": cost} if cost is not None else {}), "model": MODEL, "effort": EFFORT}

    if len(text.strip()) < MIN_LEN:
        return text, info(False, "짧은 답")
    with tempfile.TemporaryDirectory(prefix="rp-refine-") as d:  # 빈 폴더 — 레포·스킬·설정을 읽지 않게
        try:
            proc = await asyncio.create_subprocess_exec(
                *build_argv(grok_bin, text), cwd=d, env=env, start_new_session=True,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError as e:
            return text, info(False, f"띄우지 못함: {e}")
        task = asyncio.ensure_future(proc.communicate())
        why = ""
        while not task.done():
            if stopped():
                why = "멈춤"
            elif time.monotonic() - t0 > timeout:
                why = f"{int(timeout)}초 넘음"
            if why:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)
                with contextlib.suppress(Exception):
                    await task
                return text, info(False, why)
            await asyncio.wait({task}, timeout=0.5)
        out, err = task.result()
    after, cost = parse(out.decode("utf-8", "replace"))
    if proc.returncode:
        return text, info(False, f"코드 {proc.returncode}: {err.decode('utf-8', 'replace').strip()[-160:]}", cost)
    why = reject(text, after)
    return (text, info(False, why, cost)) if why else (after, info(True, cost=cost))
