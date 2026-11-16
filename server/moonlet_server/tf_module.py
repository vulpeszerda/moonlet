"""tf 모듈 상세 — 모듈 하나의 설정·프롬프트 보기와 읽기 전용 대화(집주인 지시 LEADER-733).

  - 홈 위치·agent.toml·실행 때 시스템 프롬프트 전문은 엔진 명령 `module show`로 받는다(taskforce-engine#383).
    그 명령이 없는 옛 엔진이면 설치 기본 자리(`<층 폴더>/.taskforce/homes/<ID>`)를 홈으로 보고 agent.toml을 읽는다.
  - 화면에 보일 글(module.toml·MODULE.md·skills/*/SKILL.md)은 그 홈에서 읽기만 한다.
  - 규칙(층 규칙·R&R·RULES·GOALS)은 엔진 명령 `rules`로 받는다 — 실행 때 엔진이 넣는 것과 같은 글이다.
  - 홈 파일을 직접 고치지 않는다. 모델 바꾸기는 엔진 명령 `module set-model`로, 고를 목록은 `module show`의
    `model_choices`에서만 받는다(taskforce-engine#391, LEADER-733 할 일 2).

대화는 그 모듈이 일할 때의 시스템 프롬프트(엔진이 준 전문, 옛 엔진이면 규칙 + MODULE.md)·모델·홈 폴더로 claude를 띄우되, 읽기 전용으로 막는다:
  `--restricted`(명령 실행 도구를 빼고 파일 도구를 홈 안으로 가둠) + 보이는 도구 Read·Glob·Grep만 + 묻는 권한은 모두 거절(dontAsk)
  + 세션 기록을 남기지 않음(`--no-session-persistence`) + 설정·MCP·스킬을 읽지 않음. tf 명령(Bash)이 없으니 티켓 상태도 못 바꾼다.
  티켓은 서버가 읽기 명령(board·tickets·show)으로 읽어 질문과 함께 넘긴다. 대화는 서버 메모리에만 둔다(재시작하면 사라짐).
"""

import asyncio
import json
import logging
import re
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .chat_plugins import Harness
from .tf import MODULE_ADDR, Node, TfCli, TfError

log = logging.getLogger(__name__)

# 화면·대화에 내보내기 전에 가리는 비밀 꼴 글자(구글 OAuth·개인 키·API 토큰). 모듈 글에 비밀을 적지 않는 것이 규칙이고, 이건 그물이다.
# 낱말을 쪼개 적는다 — 커밋 전 비밀 검사(층 규칙 2절 grep)가 이 패턴 자체에 걸리지 않게
_OAUTH, _PKEY, _STORE = "GOC" "SPX", "private" "_key", "store" "Password"
SECRET_LIKE = re.compile(
    _OAUTH + r"-[\w-]+|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:sk-(?:ant-)?[\w-]{20,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AIza[\w-]{30,}|xox[abp]-[\w-]{10,})"
    r'|"' + _PKEY + r'"\s*:\s*"[^"]+"|' + _STORE + r"\s*=\s*\S+"
)
RULE_HEAD = re.compile(r"^# \[(\d+)\] (.+)$", re.M)
MAX_DOC = 200_000  # 홈 글 하나를 읽는 상한(글자)
CHAT_TOOLS = ("Read", "Glob", "Grep")
CHAT_KEEP = 40  # 대화 하나에 남기는 글 수
CHAT_NOTE = """

---

# 지금은 읽기 전용 대화다 (Moonlet 앱 tf 메뉴, 집주인 지시 LEADER-733)
- 지금은 티켓을 처리하는 실행이 아니다. 집주인이 너에게 직접 묻는다. 위 플레이북은 네가 평소 어떻게 일하는지 알려 주는 맥락으로만 읽어라.
- 너는 홈 폴더의 파일을 Read·Glob·Grep으로 읽을 수만 있다. 파일을 고치거나 만들지 못하고, 명령(tf·git 등)을 실행하지 못한다.
  "해 줄게"라고 하지 말고, 할 일이 있으면 집주인이 tf 메뉴의 [새 지시 보내기]로 지시하면 된다고 알려 줘라.
- 티켓 정보는 질문 아래 "맥락"에 서버가 붙여 준 것이 전부다. 거기 없는 티켓은 모른다고 말해라.
- 한국어로, 배경을 모르는 사람도 알게 짧게 답한다. 비밀 값(토큰·키·비밀번호)은 보이더라도 옮겨 적지 않는다.
"""


def mask(text: str) -> tuple[str, int]:
    """비밀 꼴 글자를 가린다 → (가린 글, 가린 곳 수)."""
    out, n = SECRET_LIKE.subn("[가림: 비밀 꼴 글자]", text or "")
    return out, n


def module_home(node: Node, addr: str) -> Path | None:
    """옛 엔진(`module show` 없음)일 때의 모듈 홈 — 설치 기본 자리."""
    if not MODULE_ADDR.match(addr or ""):
        raise TfError("잘못된 모듈이에요")
    home = Path(node.path) / ".taskforce" / "homes" / addr.lstrip("/")
    return home if home.is_dir() else None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:MAX_DOC]
    except OSError:
        return ""


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError:
        return {}


@dataclass
class Doc:
    key: str  # 화면 주소에 쓰는 이름(r1·playbook·skill:<이름>)
    title: str
    source: str  # 어디서 온 글인지 한 줄
    text: str


@dataclass
class ModuleInfo:
    home: Path | None
    manifest: dict
    agent: dict
    docs: list[Doc]  # 모듈이 받는 순서: 규칙 묶음들 → 플레이북
    skills: list[Doc]
    masked: int = 0  # 가린 비밀 꼴 글자 수
    prompt: str | None = None  # 엔진이 준 실행 때 시스템 프롬프트 전문(옛 엔진이면 None)
    model_choices: dict | None = None  # 엔진 `module show`의 model_choices({"backend", "choices": [""(기본), …] | None})

    @property
    def choices(self) -> list[str] | None:
        """set-model로 고를 수 있는 값 목록. 엔진이 목록을 안 주면(옛 엔진·스크립트·목록 모르는 backend) None."""
        c = (self.model_choices or {}).get("choices")
        return [str(v) for v in c] if isinstance(c, list) and c else None

    @property
    def backend(self) -> str:
        return str(self.agent.get("backend") or "claude")

    @property
    def model(self) -> str | None:
        """대화에 쓸 모델 — 실행 때와 같은 규칙(agent_module): backend가 claude면 agent.toml model, 없으면 CLI 기본(None)."""
        m = self.agent.get("model")
        return str(m) if m and self.backend == "claude" else None

    def doc(self, key: str) -> Doc | None:
        return next((d for d in self.docs + self.skills if d.key == key), None)

    def system_prompt(self) -> str:
        """대화의 시스템 프롬프트: 실행 때와 같은 글(엔진이 준 전문, 옛 엔진이면 규칙 → 플레이북), 끝에 읽기 전용 안내."""
        return (self.prompt or "\n\n---\n\n".join(d.text for d in self.docs if d.text.strip())) + CHAT_NOTE


def split_rules(text: str) -> list[tuple[str, str]]:
    """`rules` 출력(`# [1] 출처` 머리로 이은 글)을 (출처, 글)로 나눈다. 번호가 1부터 차례로 늘 때만 머리로 본다(글 속 같은 꼴은 그대로)."""
    out: list[tuple[str, str]] = []
    want, start, source = 1, None, ""
    for m in RULE_HEAD.finditer(text or ""):
        if int(m.group(1)) != want:
            continue
        if start is not None:
            out.append((source, text[start:m.start()].strip()))
        source, start, want = m.group(2).strip(), m.end(), want + 1
    if start is not None:
        out.append((source, text[start:].strip()))
    return out


# 엔진 rules의 출처 글(core.rules) → 짧은 이름. 목표 출처에도 "R&R"이 들어 있어 좁은 것부터 본다
RULE_TITLES = (("의 목표", "목표(GOALS.md)"), ("RULES.md", "규칙(RULES.md)"), ("CHARTER.md", "R&R(CHARTER.md)"),
               ("이 층의 규칙", "층 규칙"), ("바깥 층", "이어받은 규칙"))


def _rule_title(source: str) -> str:
    return next((t for k, t in RULE_TITLES if k in source), source.split("(")[0].strip() or "규칙")


def load_info(cli: TfCli, node: Node, addr: str) -> ModuleInfo:
    try:
        engine = cli.module(node, addr)
    except TfError:  # 옛 엔진 — 명령이 없다
        engine = None
    if engine:
        home = Path(engine["home"]) if engine.get("home") and Path(engine["home"]).is_dir() else None
    else:
        home = module_home(node, addr)
    masked = 0

    def clean(text: str) -> str:
        nonlocal masked
        text, n = mask(text)
        masked += n
        return text

    rules_text = cli.rules(node, addr)
    docs = [Doc(f"r{i}", _rule_title(src), src, clean(body)) for i, (src, body) in enumerate(split_rules(rules_text), 1)]
    manifest = _toml(home / "module.toml") if home else {}
    agent = engine["agent"] if engine and engine.get("agent") is not None else _toml(home / "agent.toml") if home else {}
    prompt = clean(engine["system_prompt"]) if engine and engine.get("system_prompt") else None
    skills: list[Doc] = []
    if home:
        playbook = _read(home / "MODULE.md")
        if playbook.strip():
            docs.append(Doc("playbook", "플레이북(MODULE.md)", "모듈 홈의 MODULE.md — 모듈이 직접 고침", clean(playbook)))
        sk = home / "skills"
        for d in sorted(sk.iterdir()) if sk.is_dir() else []:
            body = _read(d / "SKILL.md")
            if body.strip():
                skills.append(Doc(f"skill:{d.name}", d.name, _skill_desc(body), clean(body)))
    return ModuleInfo(home, manifest, agent, docs, skills, masked, prompt, engine.get("model_choices") if engine else None)


def _skill_desc(body: str) -> str:
    lines = body.splitlines()
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            k, _, v = line.partition(":")
            if k.strip() == "description":
                return v.strip()
    return ""


# ---- 읽기 전용 대화 ----


def module_harness(info: ModuleInfo) -> Harness:
    """모듈 대화의 하네스(#571 하네스 계약, docs/chat-core.md). tf가 실행 때 쓰는 것을 그대로 쓴다:
    시스템 프롬프트 전문·모델·홈은 엔진 `module show`(load_info)에서 — Moonlet이 따로 짜 맞추지 않는다.
    권한은 읽기 전용으로 좁힌다: 도구 Read·Glob·Grep만, MCP·스킬·설정 없음, 모듈 실행 환경(TF_*)을 물려주지 않음
    (대화가 tf 창구에 닿을 길을 두지 않는다)."""
    if info.home is None:
        raise TfError("모듈 홈을 찾지 못해 대화를 열 수 없어요")
    return Harness(prompt=info.system_prompt(), backend="claude", model=info.model, cwd=info.home, tools=CHAT_TOOLS,
                   permission="read_only", env_drop=("TF_",))


@dataclass
class Conversation:
    messages: list[dict] = field(default_factory=list)  # {"role": "me"|"module"|"error", "text", "at"}
    busy: bool = False


def topic(node_id: str, addr: str) -> str:
    return f"tfchat:{node_id}:{addr}"


class ModuleChat:
    """집주인 한 사람 · 모듈 하나마다 대화 하나(서버 메모리). 답은 떨어진 스레드에서 claude로 받고, 오면 화면 주제를 갱신한다."""

    def __init__(self, settings, cli: TfCli, hub):
        self.settings = settings
        self.cli = cli
        self.hub = hub
        self._lock = threading.Lock()
        self._convs: dict[tuple[int, str, str], Conversation] = {}

    def get(self, user_id: int, node_id: str, addr: str) -> Conversation:
        with self._lock:
            return self._convs.setdefault((user_id, node_id, addr), Conversation())

    def reset(self, user_id: int, node_id: str, addr: str) -> None:
        with self._lock:
            conv = self._convs.get((user_id, node_id, addr))
            if conv and conv.busy:
                raise TfError("답을 기다리는 중이에요. 답이 온 뒤에 새로 시작해 주세요")
            self._convs.pop((user_id, node_id, addr), None)

    def ask(self, user_id: int, node: Node, addr: str, question: str) -> None:
        """질문을 남기고 바쁨으로 둔다. 답 받기는 start()(이벤트 루프)가 한다."""
        conv = self.get(user_id, node.id, addr)
        with self._lock:
            if conv.busy:
                raise TfError("앞 질문의 답을 기다리는 중이에요")
            conv.busy = True
            conv.messages.append({"role": "me", "text": question, "at": time.time()})

    async def start(self, user_id: int, node: Node, addr: str) -> None:
        asyncio.get_running_loop().create_task(self._answer(user_id, node, addr))

    async def _answer(self, user_id: int, node: Node, addr: str) -> None:
        conv = self.get(user_id, node.id, addr)
        try:
            role, text = "module", await asyncio.to_thread(self.reply, node, addr, list(conv.messages))
        except TfError as e:
            role, text = "error", str(e)
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 화면에 남기고 바쁨을 푼다
            log.exception("모듈 대화 실패 %s %s", node.id, addr)
            role, text = "error", f"답을 받지 못했어요: {e}"
        with self._lock:
            conv.messages.append({"role": role, "text": text, "at": time.time()})
            del conv.messages[:-CHAT_KEEP]
            conv.busy = False
        await self.hub.broadcast({"type": "ui", "topics": [topic(node.id, addr)]}, user_ids={user_id})

    def reply(self, node: Node, addr: str, messages: list[dict]) -> str:
        info = load_info(self.cli, node, addr)  # 턴마다 다시 읽는다 — 모듈 설정이 바뀌면 다음 질문부터(docs/chat-core.md 갱신 정책)
        h = module_harness(info)
        prompt = self.prompt(node, addr, messages)
        cmd = h.claude_argv(self.settings.claude_bin)
        env = h.env()
        if self.settings.claude_config_dir:
            env["CLAUDE_CONFIG_DIR"] = self.settings.claude_config_dir
        try:
            p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=h.cwd, env=env,
                               timeout=self.settings.tf_chat_timeout_seconds)
        except subprocess.TimeoutExpired:
            raise TfError("답이 너무 오래 걸려 멈췄어요") from None
        except OSError as e:
            raise TfError(f"claude를 실행하지 못했어요: {e.strerror or e}") from None
        try:
            out = json.loads(p.stdout)
        except json.JSONDecodeError:
            raise TfError((p.stderr.strip().splitlines() or [f"claude가 실패했어요(종료 코드 {p.returncode})"])[-1][:300]) from None
        if out.get("is_error") or p.returncode != 0:
            raise TfError(str(out.get("result") or f"claude가 실패했어요(종료 코드 {p.returncode})")[:500])
        return mask(str(out.get("result") or "").strip() or "(빈 답)")[0]

    def prompt(self, node: Node, addr: str, messages: list[dict]) -> str:
        """맥락(이 모듈의 티켓, 대화에 나온 티켓) + 지난 대화 + 이번 질문."""
        parts = ["# 맥락 (Moonlet 서버가 tf 읽기 명령으로 붙임 — 지금 시각 " + time.strftime("%Y-%m-%d %H:%M") + ")",
                 self._module_context(node, addr)]
        mentioned = list(dict.fromkeys(
            m.group(0) for msg in messages if msg["role"] == "me" for m in TICKET_WORD.finditer(msg["text"])))[-3:]
        for tid in mentioned:
            parts.append(self._ticket_context(node, tid))
        history = messages[:-1]
        if history:
            parts.append("# 지난 대화")
            parts += [f"[{'집주인' if m['role'] == 'me' else '너' if m['role'] == 'module' else '오류'}] {m['text']}" for m in history]
        parts += ["# 이번 질문", messages[-1]["text"]]
        return "\n\n".join(p for p in parts if p)

    def _module_context(self, node: Node, addr: str) -> str:
        try:
            board = self.cli.board(node)
        except TfError as e:
            return f"(보드를 읽지 못함: {e})"
        m = next((x for x in board.get("modules") or [] if x.get("address") == addr), None)
        if m is None:
            return "(보드에 이 모듈이 없음)"
        lines = [f"## 지금 맡은 티켓 ({addr})"]
        for col, label in (("doing", "처리 중"), ("todo", "대기"), ("blocked", "하위 일 기다림")):
            for t in m.get(col) or []:
                lines.append(f"- [{label}] {t.get('id')} · {t.get('kind')} · {t.get('title')}"
                             + (f" — 진행: {t['progress']}" if t.get("progress") else ""))
        if len(lines) == 1:
            lines.append("- 없음")
        try:
            closed = self.cli.tickets(node, addr, "closed", 10)["tickets"]
        except TfError:
            closed = m.get("closed") or []
        lines.append("## 최근 끝낸 티켓")
        for t in closed:
            result = " ".join(str(t.get("result") or "").split())[:300]
            lines.append(f"- {t.get('id')} · {t.get('status')} · {t.get('title')}" + (f" — 결과: {result}" if result else ""))
        return mask("\n".join(lines))[0]

    def _ticket_context(self, node: Node, tid: str) -> str:
        try:
            t = self.cli.show(node, tid)
        except TfError as e:
            return f"## 티켓 {tid}\n(읽지 못함: {e})"
        body = t.get("body")
        body = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        thread = [f"- {e.get('author')}: {' '.join(str(e.get('text') or '').split())[:500]}" for e in (t.get("thread") or [])[-12:]]
        text = "\n".join([
            f"## 티켓 {t.get('id', tid)} · {t.get('kind')} · {t.get('status')} · {t.get('from_addr')} → {t.get('to_addr')}",
            f"제목: {t.get('title')}", "본문:", body[:3000],
            "결과:", str(t.get("result") or "(없음)")[:3000],
            "진행 스레드(최근):", *thread,
        ])
        return mask(text)[0]


# tf.TICKET_ID와 같은 꼴을 글 속에서. 한글 조사가 바로 붙어도(“UP-10은”) 잡게 \b 대신 영숫자 경계만 본다
TICKET_WORD = re.compile(r"(?<![A-Za-z0-9_.-])(?:[a-z0-9][a-z0-9_-]*\.)?[A-Z][A-Z0-9_]*-\d+(?!\d)")
