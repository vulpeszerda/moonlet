"""openrouter backend: OpenRouter chat/completions를 SSE로 받아 한 턴을 돈다(AR-33, AR-34 4.6).

이크란 `core/openrouter_{client,history,compact,catalog,runner}.py`와 같은 동작을 엔진 위에 쓴다:
- 키는 `cfg.openrouter_key_file`에서 매 호출 읽는다. 값은 이벤트·로그·오류 글 어디에도 쓰지 않는다.
- 대화 기록은 `<data>/openrouter/<세션id>.json`(OpenAI 챗 형식, 원자적 쓰기). 시스템 프롬프트는 저장하지 않는다.
- 요청 추정 토큰이 한도의 0.7을 넘으면 앞부분을 같은 모델로 요약해 system 메시지 하나로 접는다(최근 몫 0.57).
- 오류·빈 답은 기록에 붙이지 않는다. 중지하면 그때까지 받은 글을 답으로 남긴다.
- 동시 실행 자리(sem)를 쓰지 않는다 — HTTP 요청 하나라 Claude 사용량·맥 부하와 상관없다.
"""

import asyncio
import base64
import contextlib
import json
import logging
import mimetypes
import os
import time
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

Message = dict
CATALOG_EVERY = 6 * 60 * 60
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}

# ── 압축(이크란 openrouter_compact 그대로) ──
COMPACT_TRIGGER = 0.7
RECENT_BUDGET = 0.57
SUMMARY_PREFIX = "다음은 이 스레드의 이전 대화 요약입니다(맥락 유지용):\n\n"
_SUMMARIZER_SYSTEM = (
    "You compress a conversation into a faithful, self-contained summary that lets "
    "it continue seamlessly. Preserve ALL concrete facts, characters, relationships, "
    "plot/scene state, user preferences, decisions, and any explicit content — do "
    "NOT sanitize, omit, or soften anything. Write in the conversation's language."
)
_SUMMARIZE_INSTRUCTION = (
    "\n\n---\n위 대화를 이어가기 위해 필요한 모든 맥락을 요약해줘. "
    "인물·설정·전개·수위·사용자 지시를 그대로 보존하되, 군더더기 없이 간결하게 "
    "(핵심만, 대략 수백 단어 이내로) 정리해."
)


def estimate_tokens(text: str) -> int:
    """한글·한자·가나 1자 = 1토큰, 나머지 4자 = 1토큰, +1(과대추정 쪽)."""
    cjk = sum(1 for c in text if "가" <= c <= "힣" or "一" <= c <= "鿿" or "぀" <= c <= "ヿ")
    return cjk + (len(text) - cjk) // 4 + 1


def _msg_tokens(m: Message) -> int:
    return estimate_tokens(_text_of(m.get("content", ""))) + 4


def _text_of(content) -> str:
    if isinstance(content, list):  # 이미지 조각이 섞인 user 메시지 — 글만 센다
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return str(content)


def total_tokens(system: str, prior: list[Message], prompt: str) -> int:
    return estimate_tokens(system) + sum(_msg_tokens(m) for m in prior) + estimate_tokens(prompt) + 8


def partition_recent(prior: list[Message], keep_tokens: int) -> tuple[list[Message], list[Message]]:
    """최근부터 keep_tokens 안의 것을 원문으로 남긴다. 최소 1개."""
    recent, used = [], 0
    for m in reversed(prior):
        t = _msg_tokens(m)
        if recent and used + t > keep_tokens:
            break
        recent.append(m)
        used += t
    recent.reverse()
    return prior[: len(prior) - len(recent)], recent


async def compact_if_needed(summarize, prior: list[Message], system: str, prompt: str, limit: int) -> tuple[list[Message], bool]:
    """필요하면 (접은 기록, True). 요약이 실패하거나 비면 접지 않는다 — 오류 한 번에 앞 대화를 잃지 않게."""
    if total_tokens(system, prior, prompt) <= int(limit * COMPACT_TRIGGER):
        return prior, False
    keep = int(limit * RECENT_BUDGET) - estimate_tokens(system)
    if keep <= 0:
        return prior, False
    old, recent = partition_recent(prior, keep)
    if not old:
        return prior, False
    rendered = "\n\n".join(f"[{m.get('role', '')}] {_text_of(m.get('content', ''))}" for m in old)
    try:
        summary = (await summarize([{"role": "system", "content": _SUMMARIZER_SYSTEM},
                                    {"role": "user", "content": rendered + _SUMMARIZE_INSTRUCTION}])).strip()
    except Exception:
        return prior, False
    if not summary:
        return prior, False
    return [{"role": "system", "content": SUMMARY_PREFIX + summary}, *recent], True


# ── 기록(이크란 openrouter_history 그대로) ──
class History:
    def __init__(self, root: Path):
        self.root = root

    def path(self, sid: int) -> Path:
        return self.root / f"{sid}.json"

    def load(self, sid: int) -> list[Message]:
        """없거나 깨졌으면 빈 기록. role·content 둘 다 있는 항목만."""
        try:
            data = json.loads(self.path(sid).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return []
        if not isinstance(data, list):
            return []
        return [{"role": str(m["role"]), "content": str(m["content"])}
                for m in data if isinstance(m, dict) and "role" in m and "content" in m]

    def append(self, sid: int, *messages: Message) -> None:
        if messages:
            self.replace(sid, [*self.load(sid), *messages])

    def replace(self, sid: int, messages: list[Message]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.path(sid)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)  # 원자적 — 반쪽 파일이 남지 않는다


# ── SSE(이크란 openrouter_client 그대로 + usage) ──
class StreamError(RuntimeError):
    pass


def parse_sse_data(data: str) -> tuple[list[str], dict | None]:
    """`data:` 한 줄 → (글 조각들, usage). 맨 위 `error` 칸이면 StreamError. JSON이 아니거나 dict가 아니면 버린다."""
    try:
        obj = json.loads(data)
    except json.JSONDecodeError:
        return [], None
    if not isinstance(obj, dict):
        return [], None
    err = obj.get("error")
    if err:
        raise StreamError(f"OpenRouter 스트림 오류: {err.get('message') if isinstance(err, dict) else err}")
    deltas = [c["delta"]["content"] for c in obj.get("choices") or []
              if isinstance(c, dict) and isinstance(c.get("delta"), dict) and c["delta"].get("content")]
    usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else None
    return deltas, usage


def read_key(path: Path) -> str:
    """매 호출 읽고 앞뒤 공백을 턴다. 없거나 비면 경로만 담은 오류(값은 쓰지 않는다)."""
    try:
        key = path.expanduser().read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise StreamError(f"OpenRouter 키 파일이 없어요: {path}") from None
    if not key:
        raise StreamError(f"OpenRouter 키 파일이 비었어요: {path}")
    return key


def resolve_model(model: str | None, default: str) -> str:
    """`vendor/model` 꼴만 받는다. 아니면 기본 모델(Claude 별칭 `opus`가 새어 들어 400이 나지 않게)."""
    return model if model and "/" in model else default


def parse_models(raw: dict) -> list[dict]:
    """`/models` 응답 → id 없는 것 버림 · name 없으면 id · id 소문자 순."""
    out = []
    for m in (raw.get("data") if isinstance(raw, dict) else None) or []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
        out.append({"id": str(m["id"]), "name": str(m.get("name") or m["id"]),
                    "context_length": m.get("context_length") if isinstance(m.get("context_length"), int) else None,
                    "vision": "image" in (arch.get("input_modalities") or [])})
    out.sort(key=lambda x: x["id"].lower())
    return out


def short_name(model: str) -> str:
    return model.split("/", 1)[-1] if model else ""


class OpenRouterBackend:
    name, label, pick, agent = "openrouter", "OpenRouter 채팅", "model", False
    options = ("model", "system_prompt")
    joiner = "\n\n"
    usage = True  # 요약에 비용·토큰 합(summary_facts)

    def __init__(self):
        self.transport: httpx.AsyncBaseTransport | None = None  # 시험이 가짜 OpenRouter를 끼운다
        self.models: list[dict] = []
        self.fetched_at = 0.0
        self._refreshing: asyncio.Task | None = None

    # ── 카탈로그 ──
    def _client(self, timeout: float | httpx.Timeout = 30) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport, timeout=timeout)

    async def refresh(self, engine) -> None:
        """공개 `/models`(키 없음). 실패하거나 빈 결과면 앞 캐시를 그대로 둔다."""
        self.fetched_at = time.time()
        try:
            async with self._client() as c:
                r = await c.get(f"{engine.cfg.openrouter_url}/models")
            parsed = parse_models(r.json()) if r.status_code == 200 else []
        except Exception as e:
            log.warning("OpenRouter 모델 목록을 받지 못함: %s", e)
            return
        if parsed:
            self.models = parsed

    async def catalog(self, engine, wait: float = 10) -> list[dict]:
        """처음 쓸 때와 6시간마다 받는다(그동안 다른 요청은 캐시를 쓴다)."""
        if time.time() - self.fetched_at > CATALOG_EVERY and (self._refreshing is None or self._refreshing.done()):
            self._refreshing = asyncio.get_running_loop().create_task(self.refresh(engine))
        if not self.models and self._refreshing is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(self._refreshing), wait)
        return self.models

    def info(self, model: str) -> dict | None:
        return next((m for m in self.models if m["id"] == model), None)

    def limit(self, engine, model: str) -> int:
        ctx = (self.info(model) or {}).get("context_length")
        return min(ctx, engine.cfg.openrouter_context_tokens) if ctx else engine.cfg.openrouter_context_tokens

    def search(self, engine, q: str, limit: int) -> dict:
        q = q.strip().lower()
        hits = [m for m in self.models if not q or q in m["id"].lower() or q in m["name"].lower()][:limit]
        default = engine.cfg.openrouter_default_model
        recent = [self.info(x) or {"id": x, "name": x, "context_length": None, "vision": False}
                  for x in engine.store.recent_models("openrouter", 5)]
        return {"default": self.info(default) or {"id": default, "name": default, "context_length": None, "vision": False},
                "recent": recent, "models": hits, "catalog": len(self.models)}

    # ── 백엔드 약속 ──
    def message(self, text: str, paths: list[Path]) -> str:
        return text  # 첨부는 턴에서 따로 본다(pending_files)

    def check(self, engine, fields: dict) -> dict:
        from ..runner import EngineError
        if fields.get("model"):
            m = fields["model"]
            if "/" not in m:
                return {**fields, "model": None}  # 기본 모델(이크란 _resolve_openrouter_model과 같음)
            if self.models and self.info(m) is None:  # 카탈로그를 받았으면 그 안의 id만(오타 방지)
                raise EngineError("bad_model", f"OpenRouter에 없는 모델이에요: {m}", 400)
        return fields

    def summary(self, engine, s: dict, f: dict) -> dict:
        return {"system_prompt": s["system_prompt"], "cost_usd": f["cost_usd"], "tokens": f["tokens"],
                "model_name": short_name(resolve_model(s["model"], engine.cfg.openrouter_default_model))}

    async def interrupt(self, engine, turn) -> None:
        task = turn.stream_task
        if task is not None and not task.done():
            task.cancel()  # 스트림이 멎어 다음 조각이 안 와도 바로 닫힌다

    async def teardown(self, engine, sid: int) -> None:
        pass  # 기록 파일은 남긴다(이벤트·worktree를 남기는 것과 같다)

    def history(self, engine) -> History:
        return History(engine.cfg.data_dir / "openrouter")

    def regen(self, engine, sid: int, p: dict) -> str:
        """[다시 받기](LEADER-642): 대화 기록이 엔진 파일이라 그대로 되감는다 — 끝의 질문·답 한 쌍을 빼면 다음 요청은 그 앞 대화 위에 같은 질문이다.
        답 없이 끝난 턴(오류·빈 답, 실패한 다시 받기 — LEADER-657)은 기록에 붙지 않았으니 되감지 않는다(앞 턴 한 쌍을 지우게 된다).
        [✎ 수정](LEADER-1228)은 지워질 답이 여럿일 수 있어, 기록 끝의 답들이 지워질 답(p["answers"])과 같을 때만 그 쌍들을 뺀다.
        다르면(긴 대화 요약으로 접힘 등) 기록을 비우고 그 앞 대화 글을 맥락으로 붙인다 — 지운 대화가 모델에 남지 않게."""
        hist = self.history(engine)
        msgs = hist.load(sid)
        answers = p.get("answers") or []
        n = len(answers)
        if not p["answered"] or n == 0:
            return ""
        tail = msgs[-2 * n:] if len(msgs) >= 2 * n else []
        if tail and all(m["role"] == ("user", "assistant")[i % 2] for i, m in enumerate(tail)) \
                and [m["content"].strip() for m in tail[1::2]] == answers:
            hist.replace(sid, msgs[:-2 * n])
            return ""
        if n == 1 and len(msgs) >= 2 and (msgs[-2]["role"], msgs[-1]["role"]) == ("user", "assistant"):
            hist.replace(sid, msgs[:-2])  # [다시 받기] 그대로 — 마지막 한 쌍(답 글이 기록과 조금 달라도)
            return ""
        hist.replace(sid, [])
        return engine._history(sid, before=p["first"], who=self.label)

    # ── 한 턴 ──
    def _attachments(self, engine, sid: int, files: list[Path], vision: bool, limit: int) -> tuple[list[str], list[dict], list[str]]:
        """(본문에 덧붙일 글, 이번 요청의 이미지 조각, 기록용 자리표시). 못 넣은 것은 알림 줄."""
        texts, images, marks = [], [], []
        for p in files:
            shown = p.name.split("-", 1)[-1]
            if p.suffix.lower() in IMAGE_EXTS:
                if not vision:
                    engine.emit(sid, None, "notice", {"text": f"이 모델은 이미지를 볼 수 없어 보내지 않았어요: {shown}"})
                    continue
                mime = mimetypes.guess_type(p.name)[0] or "image/png"
                url = f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"
                images.append({"type": "image_url", "image_url": {"url": url}})
                marks.append(f"[이미지 첨부: {shown}]")
                continue
            try:
                body = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                engine.emit(sid, None, "notice", {"text": f"글로 읽을 수 없는 파일이라 보내지 않았어요: {shown}"})
                continue
            if estimate_tokens(body) > limit // 4:
                engine.emit(sid, None, "notice", {"text": f"파일이 길어 넣지 못했어요: {shown}"})
                continue
            texts.append(f"📎 {shown}\n```\n{body}\n```")
        return texts, images, marks

    async def _stream(self, engine, key: str, model: str, messages: list[Message], on_delta=None) -> tuple[str, dict | None]:
        """chat/completions(stream). 글 조각마다 on_delta. (모은 글, 마지막 usage). HTTP 200이 아니면 본문 앞 500자로 오류."""
        payload = {"model": model, "messages": messages, "stream": True, "usage": {"include": True}}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        chunks, usage = [], None
        async with self._client(httpx.Timeout(300, connect=15)) as c:
            async with c.stream("POST", f"{engine.cfg.openrouter_url}/chat/completions", json=payload, headers=headers) as r:
                if r.status_code != 200:
                    body = (await r.aread()).decode("utf-8", "replace")[:500]
                    raise StreamError(f"OpenRouter HTTP {r.status_code}: {body}")
                async for line in r.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    deltas, u = parse_sse_data(data)
                    usage = u or usage
                    for d in deltas:
                        chunks.append(d)
                        if on_delta:
                            on_delta(d)
        return "".join(chunks), usage

    async def run_turn(self, engine, sid: int, prompt: str, files: list[Path]) -> None:
        from ..runner import Turn
        s = engine._session(sid)
        cfg = engine.cfg
        model = resolve_model(s["model"], cfg.openrouter_default_model)
        await self.catalog(engine)
        limit = self.limit(engine, model)
        texts, images, marks = self._attachments(engine, sid, files, bool((self.info(model) or {}).get("vision")), limit)
        user_text = "\n\n".join(x for x in (prompt, *texts) if x.strip())
        if not user_text and not images:
            engine.emit(sid, None, "notice", {"text": "보낼 글이나 파일이 없어 이번 메시지는 보내지 않았어요"})
            return
        record_text = "\n\n".join(x for x in (user_text, *marks) if x)

        turn = Turn(engine.store.add_turn(sid), sid)
        engine.turns[sid] = turn
        engine._state(sid, "running", turn.id)
        hist = self.history(engine)
        costs: list[float] = []
        try:
            try:
                key = read_key(cfg.openrouter_key_file)
            except StreamError as e:
                engine._end(turn, {"status": "error", "error": str(e), "model": model})
                return
            system = s["system_prompt"] or cfg.openrouter_system_prompt

            async def summarize(msgs):
                text, u = await self._stream(engine, key, model, msgs)
                if u and isinstance(u.get("cost"), (int, float)):
                    costs.append(float(u["cost"]))
                return text

            prior = hist.load(sid)
            prior, compacted = await compact_if_needed(summarize, prior, system, user_text, limit)
            if compacted:
                hist.replace(sid, prior)
                engine.emit(sid, turn.id, "notice", {"text": "긴 대화를 요약해 접었어요"})
            content = [{"type": "text", "text": user_text}, *images] if images else user_text
            messages = [{"role": "system", "content": system}, *prior, {"role": "user", "content": content}]

            def on_delta(d: str) -> None:
                if not turn.abandoned:
                    turn.text += d
                    engine._live(sid)

            if turn.abandoned:  # 요청 전에 멈춤(중지·멈추고 보내기, 요약하는 동안 등) — 스트림을 열지 않는다
                engine.store.end_turn(turn.id, "stopped", round(sum(costs), 6) if costs else None, abandoned=True)
                return
            turn.stream_task = asyncio.get_running_loop().create_task(self._stream(engine, key, model, messages, on_delta))
            usage, error = None, None
            remaining = max(1.0, cfg.turn_timeout - (time.time() - turn.started))
            try:
                _, usage = await asyncio.wait_for(asyncio.shield(turn.stream_task), remaining)
            except asyncio.CancelledError:
                if engine.closing or not turn.abandoned:
                    turn.stream_task.cancel()
                    raise
            except TimeoutError:
                turn.stream_task.cancel()
                error = f"턴이 {int(cfg.turn_timeout // 60)}분을 넘어 멈췄어요"
            except Exception as e:  # HTTP·스트림 오류·네트워크
                error = f"OpenRouter 호출 실패: {e}"

            answer = turn.text
            turn.text = ""
            if error:
                engine._end(turn, {"status": "error", "error": error.replace(key, "***"), "model": model})
                return  # 잘린 답이 정상처럼 남지 않게 기록에 붙이지 않는다
            if answer:
                engine.emit(sid, turn.id, "text", {"text": answer, "model": model})
                hist.append(sid, {"role": "user", "content": record_text}, {"role": "assistant", "content": answer})
            if usage and isinstance(usage.get("cost"), (int, float)):
                costs.append(float(usage["cost"]))
            cost = round(sum(costs), 6) if costs else None
            if turn.abandoned:  # 중지: 받은 데까지는 답으로 남기고 턴은 stopped
                engine.store.end_turn(turn.id, "stopped", cost, abandoned=True)
                return
            if not answer:
                engine.emit(sid, turn.id, "notice", {"text": "모델이 빈 답을 보냈어요"})
            engine.store.update_session(sid, recover_pending=0)
            engine._end(turn, {"status": "ok", "result": answer, "model": model, "usage": usage, "cost_usd": cost,
                               "duration_ms": int((time.time() - turn.started) * 1000)})
        finally:
            engine.turns.pop(sid, None)
            if not engine.closing:
                engine._live(sid, force=True)
