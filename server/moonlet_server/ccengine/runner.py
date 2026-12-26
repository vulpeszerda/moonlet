"""세션·턴 실행(설계 6·7). 한 턴 = `claude -p` 자식 프로세스 하나.

- 세션당 한 턴. 도는 중 온 메시지는 쌓았다가 턴이 끝나면 빈 줄로 이어 붙여 다음 턴 하나로 보낸다(7.4).
  "답 끝"(답은 나왔고 하위 작업만 남음)에 온 메시지는 쌓지 않고 살아 있는 claude의 stdin에 바로 쓴다 —
  `--replay-user-messages` 되울림으로 어느 result가 그 메시지의 답인지 센다(AR-35 4.4, Ikran `send_user`).
- 동시에 도는 턴은 최대 `max_running`(3). 넘으면 queued.
- 중지·끝내기·엔진 종료 때 **먼저** `turn.abandoned`를 적고 프로세스 그룹을 끝낸다 — 남은 줄이 상태를 되살리지 못한다.
- 첫 레포 안 쓰기: 묻지 않는다(LEADER-604). strict 레포만 Ikran처럼 그 쓰기를 거절하고 프로세스를 끝낸 뒤
  worktree를 cwd로 같은 메시지를 `--resume <이름>`으로 다시 돌린다(Ikran `core/session/gate.py`·`turn.py`).
- 재시작으로 끊긴 세션의 다음 첫 턴 한 번만 안내를 붙이고, `--resume`이 빈손이면 새 이름으로 한 번 다시 돈다(6.3).
- 실행 환경은 Ikran과 같다(DV-436): 워커 컨텍스트·전용 스킬·여러 MCP는 `worker` 패키지가 매 턴 모으고,
  `ultracode`면 Workflow를 미리 허용한다. 하위 작업이 남아 있으면 첫 result에서 stdin을 닫지 않고 "답 끝"으로 둔다(AR-35):
  워크플로·서브에이전트는 끝날 때까지 읽고(Ikran `core/runner.py`), 백그라운드 명령은 답 뒤 `bg_limit`에 그 작업만 멈춘다. 스킬이 부르는 훅 API(파일 보내기·새 세션·예약·다른 세션 읽기)도 여기 있다.
- 닫기 = 보관(DV-437): 턴을 멈추고 `closed`로 둔다. 대화 기록은 그대로. 고르면 worktree를 지우되(브랜치는 남김)
  커밋 안 한 변경이 있으면 지우지 않는다. 다시 열면 다음 첫 턴에 안내를 붙여 `--resume`하고, 빈손이면(worktree를 지워
  작업 폴더가 바뀐 경우 등) 지난 대화를 맥락으로 붙여 새 대화로 이어 간다.
- 실행 상태의 주인은 이벤트 루프 스레드다(#574 4단계): 턴·대기열(pending·waiting)·Future(waiters)·Task·구독자 Queue·
  알림 메모(bg_notes 등)는 루프에서만 바꾼다 — 이것을 건드리는 HTTP endpoint는 `async def`다. 느린 git·파일 복사는
  `asyncio.to_thread`로 worker에 맡기되, worker 함수는 경로·값만 받아 결과를 돌려주고 실행 상태를 만지지 않는다.
  DB(Store)는 스레드 어디서나 쓸 수 있다(1단계 잠금). emit은 어느 스레드에서 불러도 루프가 seq 순서로 보낸다(_push).
- 그 worker 일은 Engine 밖에 있다: 작업 폴더 git(worktree·브랜치·strict)은 `workspace`, 올린·맡긴·보낸 파일 폴더와
  경로 검사는 `files`. 둘 다 세션 DB·실행 상태를 모르고 값만 받는다. Engine은 세션을 읽어 넘기고, 결과로 세션을 고치고 알림을 낸다.
"""

import asyncio
import collections
import contextlib
import json
import logging
import os
import re
import shlex
import signal
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePath

from .. import claude_token
from . import bang, cron, menus, preview, preview_mcp, profile, regen, rpsave, share_mcp, worker, workspace
from . import files as filestore
from . import screen as screenlink
from .backends import BACKENDS, Backend
from .config import EngineConfig
from .errors import EngineError
from .gate import needs_workspace_choice, tf_guards
from .livetrace import LiveTrace
from .nova_mcp import SERVER_NAME as NOVA_SERVER
from .nova_mcp import TOOLS as NOVA_TOOLS
from .parser import parse_line, tool_summary
from .profile import MCP_ENV, NOVA, READ_TOOLS, TF_TOOLS  # noqa: F401  (backends·시험이 runner에서 읽는 이름)
from .store import GRIFFIN, CommandTaken, Store
from .tflink import TICKET, TfDesk
from .workspace import _git_out, add_worktree, git_state, is_git_top, set_policy

log = logging.getLogger(__name__)

# 답 참조(서버 ui/links.answer, LEADER-754): 마크다운 링크 꼴 또는 맨 주소
ANSWER_REF = re.compile(r"\[([^\]\n]*)\]\(moonlet://griffin/(\d+)\?m=(\d+)\)|moonlet://griffin/(\d+)\?m=(\d+)")


def agent_refs(sid: int, text: str) -> str:
    """답 참조(앱 [인용], LEADER-754 — `[앞 12글자…](moonlet://griffin/<세션>?m=<seq>)`)를 에이전트가 알아볼 짧은 표시로 바꾼다.
    답 원문은 넣지 않는다(LEADER-762 "링크만 해야지 매번 원문을 넣냐"). 같은 대화면 맥락에서 그 라벨로 시작하는 답을 찾고,
    맥락에 없으면(다른 대화·요약으로 빠짐) 에이전트가 `moonlet-sessions`의 `read <대화> --answer <m>`으로 직접 읽는다."""
    def mark(m: re.Match) -> str:
        peer, seq = int(m[2] or m[4]), m[3] or m[5]
        where = "이 대화의 앞선 답" if peer == sid else f"다른 그리핀 대화(#{peer})의 답"
        label = f' "{m[1].strip()}"' if m[1] and m[1].strip() else ""
        return f"[인용: {where}{label} — 대화 #{peer} m={seq}]"
    return ANSWER_REF.sub(mark, text)


def expects_echo(prompt: str) -> bool:
    """`--replay-user-messages`가 이 메시지를 되울리나 — `/` 명령은 되울리지 않을 수 있다(Ikran `expects_echo`)."""
    return not prompt.lstrip().startswith("/")


SERVER_DIR = Path(__file__).resolve().parents[2]  # server/ — 훅·MCP 자식이 moonlet_server를 찾는 곳
STRIPPED_ENV_PREFIXES = ("CLAUDE", "ANTHROPIC")
SEEN_MAX = 40_000  # user 줄에 남기는 '보던 화면' 글 한도(서버 nova가 2만 자로 자른 것보다 넉넉히)
# 턴 끝 뒤 "다음에 칠 법한 말" 한 줄(`prompt_suggestion`)을 받는다 — 입력창 흐린 글(LEADER-973·UX-267 A안). claude argv에만
PROMPT_SUGGESTIONS = "--prompt-suggestions"
RECOVER_NOTE = "(Moonlet 안내) 이전 턴이 엔진 재시작으로 끊겼다. 하던 일을 확인하고 이어서 해라."
ECHO_LOST = "보낸 메시지가 처리됐는지 확인하지 못했어요 — 안 보이면 다시 보내 주세요"
# [지금 보내기]가 도는 답을 멈추고 보내는 backend(바로 넣기 `live_input`이 없음, #595·UX-190)의 대기 말풍선 옆 글·실패 글
NOW_STOP = "현재 응답을 멈추고 보내요"
NOW_STOPPING = "응답을 멈추는 중이에요. 끝나면 바로 보내요"
NOW_STOP_FAILED = "응답을 멈추지 못했어요. 메시지는 그대로 기다려요"
REOPENED = 2  # cc_sessions.recover_pending 값: 1 = 엔진 재시작으로 끊김, 2 = 보관함에서 다시 엶(DV-437)
REOPEN_NOTE = "(Moonlet 안내) 집주인이 보관했던 이 대화를 다시 열었다. 작업 폴더: {cwd}"
HISTORY_NOTE = "(Moonlet 안내) 이전 대화에 다시 붙지 못해 새 대화로 이어 간다. 아래는 지난 대화(집주인·Claude 글만, 오래된 것부터)다."
REGEN_NOTE = ("(Moonlet 안내) 집주인이 마지막 답을 다시 받으려고 새 대화로 이어 간다. 아래는 그 앞까지의 지난 대화"
              "(집주인·{who} 글만, 오래된 것부터)다. 맨 아래 질문에 새로 답해라.")
HISTORY_MAX = 12000  # 맥락으로 붙이는 지난 대화 글자 수(끝에서부터)
# git 레포 맨 위가 아닌 폴더의 세션(workspace "folder", LEADER-559): worktree·브랜치·PR 없이 폴더에 바로 쓴다
FOLDER_NOTE = ("(Moonlet 안내) 이 세션의 작업 폴더는 git 레포의 맨 위 폴더가 아니다. worktree·브랜치·PR 없이 이 폴더의 파일을 바로 고친다 — "
               "'Git 작업' 안내는 이 세션에 해당하지 않는다. 폴더 안에 따로 있는 git 레포(하위 폴더의 `.git`)는 고치기 전에 "
               "집주인에게 고쳐도 되는지 묻고, 그 레포 일은 그 레포를 등록한 세션에서 하기를 권한다.")
# `claude --effort`가 받는 값. ultracode = xhigh + 워크플로 자동 지휘(Ikran `types.EFFORT_LEVELS`와 같음)
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultracode")
SPAWN_PER_MIN = 10  # moonlet-spawn: 1분에 새 세션 몇 개까지(엔진 전체)
SCHEDULE_BACKENDS = [n for n, b in BACKENDS.items() if b.pick == "repo" and b.agent]  # 예약이 열 수 있는 에이전트(LEADER-701)
PEER_TEXT = 4000  # moonlet-sessions read: 글 하나 자르는 길이
OOC_HEAD = "[집주인 OOC 지시 — 캐릭터 대사 아님]"  # 롤플레이 OOC 지시(UX-371) — 모델에 넘길 때 지시 앞에 붙는 머리
OOC_SAID = "[집주인 대사]"  # 지시와 함께 온 대사의 머리
# 집주인이 쓰지 않은 `user` 줄(#820)의 origin → moonlet-sessions read의 who(그 밖은 "집주인")
ORIGIN_WHO = {"spawn": "새 세션 요청(Claude)", "schedule": "예약"}
TITLE_MAX = 40  # 세션 제목(새 세션·제목 바꾸기)
# 제목 점검(LEADER-774): 첫 턴과 5의 배수 턴에 이 안내를 글 뒤에 붙인다. 집주인이 앱에서 제목을 고친 세션은 붙이지 않는다
TITLE_EVERY = 5
TITLE_NOTE = ("(Moonlet 안내) 제목 점검: 이 세션을 대표하는 주제가 지금 제목 '{title}'과 달라졌다고 보이면 "
              "`moonlet-rename` 스킬로 짧게 고쳐라. 주제가 그대로면 제목을 건드리지 마라. 이 안내는 답에서 말하지 마라.")
OWNER_TITLE = "집주인이 제목을"  # rename(by="집주인이") 안내 줄의 앞머리 — 집주인이 정한 제목의 흔적


def title_check_turn(n: int) -> bool:
    """n번째 에이전트 턴(1부터)이 제목 점검 턴인가: 1, 5, 10, 15…"""
    return n == 1 or n % TITLE_EVERY == 0
CHOICE_MAX, CHOICE_LEN = 10, 200
UPLOAD_NOTE = "(Moonlet 안내) 집주인이 Moonlet 앱에서 파일을 올렸다. 아래 절대 경로에서 읽어라:"
_STDOUT_LIMIT = 10 * 1024 * 1024
KILL_GRACE = 5.0  # SIGTERM 뒤 CLI가 스스로 끝나길 기다리는 초 — 넘으면 SIGKILL
# griffin 밖 소속 세션(#571 3단계, docs/chat-core.md "하네스 계약")은 서버 플러그인이 준 하네스로 돈다. 권한·한도는 엔진이
# 그 소속의 에이전트 프로필(profile.py — tf_module·nova)로 고정한다: 도구는 프로필 tool_limit 안, 묻는 권한은 모두 거절, 격리.
NO_HARNESS = "모듈 설정을 받지 못해 답하지 못했어요. 다시 보내 주세요"


def mcp_servers(names: tuple[str, ...] = profile.PROFILES[profile.GRIFFIN].mcp) -> dict[str, dict]:
    """엔진 MCP 서버(기본 = 그리핀 프로필의 둘: 승인·선택지 `moonlet`와 tf 창구 `moonlet_tf`). claude는 `--mcp-config` 파일로,
    grok·Codex·OpenCode는 각자 설정 꼴로 받는다(DV-618 — 모든 에이전트 세션이 같은 도구를 쓴다)."""
    mods = {"moonlet": "permission_mcp", "moonlet_tf": "tf_mcp", "moonlet_news": "news_mcp", "moonlet_calc": "calc_mcp",
            "moonlet_stock": "stock_mcp", "moonlet_rp": "rp_mcp", "moonlet_ui": "ui_mcp", "moonlet_share": "share_mcp",
            "moonlet_people": "people_mcp", "moonlet_cooking": "cooking_mcp", "moonlet_files": "files_mcp",
            "moonlet_preview": "preview_mcp"}
    return {name: {"command": sys.executable, "args": ["-m", f"moonlet_server.ccengine.{mods[name]}"], "env": {"PYTHONPATH": str(SERVER_DIR)}}
            for name in names}


@dataclass
class Turn:
    id: int
    session_id: int
    proc: asyncio.subprocess.Process | None = None
    abandoned: bool = False
    promote: bool = False
    started: float = field(default_factory=time.time)
    text: str = ""
    todos: list = field(default_factory=list)
    tool: str | None = None
    subagents: int = 0
    context_tokens: int | None = None  # 마지막 본 대화 호출의 컨텍스트 토큰. 압축되면 비운다(다음 호출 값으로 다시)
    jobs: dict = field(default_factory=dict)  # task_id → Job: 시작했고 아직 안 끝난 하위 작업 — 남아 있으면 result에서 끝내지 않는다
    answered_at: float | None = None  # result가 왔는데 작업이 남은 때("답 끝", AR-35 4.1). 세션 상태는 running 그대로
    tool_labels: dict = field(default_factory=dict)  # tool_use_id → 도구 요약(작업 이름표)
    control_errors: dict = field(default_factory=dict)  # 거절된 제어 요청 request_id → 오류 글
    last_out: float = field(default_factory=time.time)  # 마지막으로 stdout 줄을 받은 때
    stopped_last: bool = False  # 마지막으로 끝난 작업이 엔진이 멈춘 것 — 진짜 claude는 그 뒤 result를 내지 않는다
    ended_jobs: set = field(default_factory=set)  # 끝 줄을 받은 task_id — 끝 줄이 둘(task_updated·task_notification) 와도 한 번만
    # stdin에 쓴 메시지 중 아직 되울림이 안 온 수(AR-35 4.4, Ikran `_unechoed`). 0이 아니면 그 result는 아직 그 메시지의 답이 아니다
    unechoed: int = 0
    echo_wait: float | None = None  # unechoed가 남은 채 result가 온 때 — echo_grace 지나면 되울림을 포기한다
    last_result: dict | None = None  # 마지막 result(되울림을 포기할 때 "답 끝"으로 넘길 답)
    stream_task: asyncio.Task | None = None  # HTTP 스트림으로 도는 backend(openrouter)의 받기 — 중지가 이것을 닫는다
    fork: tuple[str, str] | None = None  # [다시 받기]로 갈라 낼 (claude 대화 ID, 답 uuid) — 첫 실행에만(LEADER-641)
    effort: str | None = None  # 훅이 알려 준 이 턴의 실제 effort 단계 — 턴마다 한 번만 남긴다(LEADER-705)
    shell_tok: str | None = None  # bash: 셸에 넣은 명령의 끝 표지 토큰 — 있는 동안 [지금 보내기]가 그 명령의 입력에 넣는다(LEADER-739)
    shell: bool = False  # 에이전트 턴이 아니라 `!` 명령(bang.py, LEADER-740) — 중지는 backend가 아니라 엔진이 프로세스를 끝낸다


@dataclass
class Job:
    """답 뒤에도 남을 수 있는 하위 작업 하나(AR-35 4.2). long이면 turn_timeout까지, 아니면 답 뒤 bg_limit까지 기다린다."""
    id: str
    kind: str  # bash · agent · workflow · other
    label: str
    long: bool
    started: float = field(default_factory=time.time)
    stopping: bool = False  # 멈추기를 보냈다 — 기한 감시가 다시 보내지 않는다
    why: str = ""  # 멈추는 까닭(알림 줄). 끝 줄이 오는 그 자리에서 알린다 — 턴 끝 줄보다 앞에 오게

    @property
    def what(self) -> str:
        return f"백그라운드 {JOB_WORDS[self.kind]} `{self.label}`"


# task_type → (종류, 끝까지 기다리나). 모르는 값은 짧은 쪽, task_type이 없으면 긴 쪽(CLI가 바뀌어도 워크플로가 잘리지 않게).
JOB_TYPES = {"local_bash": ("bash", False), "local_agent": ("agent", True), "remote_agent": ("agent", True),
             "local_workflow": ("workflow", True), None: ("other", True)}
JOB_WORDS = {"bash": "명령", "agent": "서브에이전트", "workflow": "워크플로", "other": "작업"}
BG_NOTE = "(Moonlet 안내) 지난 턴의 백그라운드 명령 `{label}`은 답 뒤 멈췄다."


def job_of(data: dict, labels: dict) -> Job:
    kind, long = JOB_TYPES.get(data.get("type"), ("other", False))
    label = labels.get(data.get("tool_use_id")) or (data.get("description") or "").strip() or "백그라운드 작업"
    return Job(data["id"], kind, label[:120], long)


def build_env(base: dict, extra: dict) -> dict:
    env = {k: v for k, v in base.items() if not k.startswith(STRIPPED_ENV_PREFIXES)}
    env.update(extra)
    return env


ELAPSED_SLOT = "{t}"  # status_tpl에서 경과 시간이 들어갈 자리(DV-1706) — 앱이 _elapsed와 같은 꼴로 채운다


def _elapsed(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60}분 {sec % 60}초" if sec >= 60 else f"{sec}초"


class Engine:
    def __init__(self, cfg: EngineConfig, store: Store, hook_token: str):
        self.cfg, self.store, self.hook_token = cfg, store, hook_token
        self.sem = asyncio.Semaphore(cfg.max_running)
        self.pending: dict[int, list[str]] = {}
        self.pending_files: dict[int, list[Path]] = {}  # 쌓인 메시지에 붙은 올린 파일(글이 아닌 첨부를 보는 backend용)
        # 답하는 중에 집주인이 보낸 메시지(LEADER-656): 대화에 넣지 않고 입력창 위 대기 말풍선으로 둔다.
        # 그 턴이 끝나면(_release) 대화에 넣고 다음 턴으로, [지금 보내기](send_now)면 도는 claude에 바로. 메모리만
        self.waiting: dict[int, list[dict]] = {}
        self._waiting_id = 0
        self.bg_notes: dict[int, list[str]] = {}  # 프로세스를 끝내 멈춘 백그라운드 명령 — 다음 턴 앞에 한 번 알린다(메모리만)
        self.shell_notes: dict[int, list[str]] = {}  # `!` 명령 결과(bang.note) — 다음 에이전트 턴 앞에 한 번 붙인다(메모리만)
        # 마지막 턴 뒤 claude가 보낸 입력어 추천(LEADER-973) — 보내기·새 턴에 지운다. 메모리만(엔진을 다시 켜면 없음)
        self.suggestions: dict[int, str] = {}
        self.forks: dict[int, tuple[str, str]] = {}  # [다시 받기]: 다음 턴이 갈라 낼 (claude 대화 ID, 답 uuid)(LEADER-641, 메모리만)
        # griffin 밖 소속 세션의 하네스(#571 3단계) — 서버가 메시지마다 다시 싣는다(메모리만, 엔진을 다시 켜면 다음 메시지가 채운다)
        self.harnesses: dict[int, dict] = {}
        self._scopes: dict[int, str] = {}  # 세션 → 소속(이벤트 줄에 싣는다. 소속은 만든 뒤 바뀌지 않는다)
        self._menus: dict[int, str] = {}  # 세션 → 보일 메뉴(menus.py — 레포는 만든 뒤 바뀌지 않는다)
        self.tasks: dict[int, asyncio.Task] = {}
        self.turns: dict[int, Turn] = {}
        self.waiters: dict[int, asyncio.Future] = {}
        self.gate_locks: dict[int, asyncio.Lock] = {}
        self._kill_tasks: set[asyncio.Task] = set()  # `_kill_soon`의 뒷일(#1137)
        self.subscribers: set[asyncio.Queue] = set()
        self._held = threading.local()  # _atomic 안에서 commit 뒤로 미룬 발행 줄(.lines, 스레드마다)
        self._out: collections.deque[dict] = collections.deque()  # 구독자에게 갈 줄 — 루프 스레드가 앞에서부터 보낸다(_push)
        self._loop_thread: int | None = None
        self._live_sent: dict[int, float] = {}
        self._live_rev = 0
        self.live_trace = LiveTrace(cfg.data_dir)  # 답 흘림 디버그 기록(LEADER-878)
        self.closing = False
        self.settings_file = cfg.data_dir / "hooks.json"
        self.mcp_file = cfg.data_dir / "mcp.json"
        self.tf_mcp_file = cfg.data_dir / "tf_mcp.json"  # moonlet_tf 서버(AR-32, LEADER-484) — 승인 서버와 따로
        self.nova_mcp_file = cfg.data_dir / "nova_mcp.json"  # moonlet_nova 서버(노바 읽기 도구, LEADER-889) — nova 소속 대화에만
        self.news_mcp_file = cfg.data_dir / "news_mcp.json"  # moonlet_news 서버(브리핑 구성 쓰기, AR-52 4절) — 노바 브리핑 홈에만
        self.calc_mcp_file = cfg.data_dir / "calc_mcp.json"  # moonlet_calc 서버(부동산 계산기, LEADER-1047) — 노바 계산기 대상에만
        self.stock_mcp_file = cfg.data_dir / "stock_mcp.json"  # moonlet_stock 서버(주식 읽기·초안, LEADER-1141) — 노바 주식 대상에만
        self.rp_mcp_file = cfg.data_dir / "rp_mcp.json"  # moonlet_rp 서버(롤플레이 설정, LEADER-1210) — 노바 롤플레이 대상에만
        self.ui_mcp_file = cfg.data_dir / "ui_mcp.json"  # moonlet_ui 서버(답 꾸미기 검사 check_ui, LEADER-1014) — 모든 소속
        self.share_mcp_file = cfg.data_dir / "share_mcp.json"  # moonlet_share 서버(노바 파일 보내기, LEADER-1304) — 집주인 노바 대화에만
        self.people_mcp_file = cfg.data_dir / "people_mcp.json"  # moonlet_people 서버(생일·기념일 목록, LEADER-1344) — 노바 생일·기념일 대상에만
        self.cooking_mcp_file = cfg.data_dir / "cooking_mcp.json"  # moonlet_cooking 서버(레시피북·장보기, LEADER-1358) — 노바 요리 대상에만
        self.files_mcp_file = cfg.data_dir / "files_mcp.json"  # moonlet_files 서버(파일 노바 쓰기, LEADER-1361) — 노바 파일 대상에만
        self.preview_mcp_file = cfg.data_dir / "preview_mcp.json"  # moonlet_preview 서버(미리보기 등록, LEADER-1472) — 그리핀 세션에만
        # 미리보기 목록(메모리만, preview.py) — 관문(__main__이 preview_port에 띄움)과 서버 API가 함께 본다
        self.previews = preview.Previews(cfg.preview_domain, {cfg.port, cfg.preview_port}, emit=self._preview_note)
        self._preview_task: asyncio.Task | None = None
        self.tf = TfDesk(self)
        self.files = filestore.FileStore(cfg.data_dir)  # 올린·맡긴·보낸 파일 폴더(#574 4단계)
        self._spawned: collections.deque[float] = collections.deque()
        self._peer_lines: dict[int, tuple[int | None, set]] = {}  # 세션 → (턴, 그 턴에 남긴 '다른 세션 읽기' 줄 키) — 턴당 한 번(UX-307)
        self._scheduler: asyncio.Task | None = None
        self.loop: asyncio.AbstractEventLoop | None = None

    # ── 켜기·끄기 ──
    def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._loop_thread = threading.get_ident()
        self.cfg.data_dir.mkdir(parents=True, exist_ok=True)
        py = shlex.quote(sys.executable)
        pp = shlex.quote(str(SERVER_DIR))
        settings = {
            "autoCompactEnabled": True,  # Ikran과 같음: 긴 세션이 압축 없이 커지지 않게
            "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
                {"type": "command", "command": f"PYTHONPATH={pp} {py} -m moonlet_server.ccengine.hook", "timeout": 660},
            ]}],
                # 턴 끝마다 실제 effort 단계를 알린다 — 도구를 안 쓴 턴도(LEADER-708). 막지 않는다(출력 없음)
                "Stop": [{"hooks": [
                    {"type": "command", "command": f"PYTHONPATH={pp} {py} -m moonlet_server.ccengine.hook stop", "timeout": 10},
                ]}]},
        }
        servers = self.engine_servers(("moonlet", "moonlet_tf", NOVA_SERVER, "moonlet_news", "moonlet_calc", "moonlet_stock", "moonlet_rp", "moonlet_ui",
                                       "moonlet_share", "moonlet_people", "moonlet_cooking", "moonlet_files", "moonlet_preview"))
        self.settings_file.write_text(json.dumps(settings, ensure_ascii=False, indent=1))
        for name in servers:
            self._mcp_file(name).write_text(json.dumps({"mcpServers": {name: servers[name]}}, ensure_ascii=False, indent=1))
        for sid in self.store.recover():
            self.emit(sid, None, "notice", {"text": "엔진이 다시 시작돼 이 턴이 끊겼어요. 다음 메시지를 보내면 이어서 해요."})
        self._scheduler = self.loop.create_task(self._schedule_loop())
        self._preview_task = self.loop.create_task(self.previews.loop())
        for b in BACKENDS.values():
            if hasattr(b, "boot"):
                self.loop.create_task(b.boot(self))
        self.tf.rebatch()

    async def shutdown(self) -> None:
        self.closing = True  # 세션 상태를 그대로 둬서 다음에 켤 때 recover()가 interrupted로 바꾼다
        if self._scheduler is not None:
            self._scheduler.cancel()
        if self._preview_task is not None:
            self._preview_task.cancel()
        self.tf.shutdown()
        for sid in list(self.waiting):
            self._drop_waiting(sid, "엔진이 다시 시작돼")
        for turn in list(self.turns.values()):
            turn.abandoned = True
            await self._kill(turn)
        for fut in self.waiters.values():
            if not fut.done():
                fut.set_result(None)
        tasks = list(self.tasks.values())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ── 이벤트 내보내기 ──
    def emit(self, sid: int, turn_id: int | None, kind: str, data: dict) -> dict:
        """저장하고 구독자에게 보낸다. 저장과 보내기를 DB 잠금 하나 안에서 해 seq 순서대로 나간다
        (스트림은 이미 보낸 seq 이하를 버려서, 순서가 뒤집히면 줄을 잃는다). `_atomic` 안이면 commit 뒤에 보낸다."""
        with self.store.lock:
            ev = self.store.add_event(sid, turn_id, kind, data)
            held = getattr(self._held, "lines", None)
            if held is None:
                self._push(self.event_line(ev))
            else:
                held.append(self.event_line(ev))
        return ev

    def scope_of(self, sid: int) -> str:
        """세션의 소속(표 9, 줄이 없으면 griffin). 처음 한 번만 DB에서 읽는다."""
        if sid not in self._scopes:
            s = self.store.session(sid)
            self._scopes[sid] = s["scope"] if s else GRIFFIN
        return self._scopes[sid]

    def menu_of(self, sid: int) -> str:
        """세션이 보일 메뉴(menus.py). 처음 한 번만 본다 — 레포 git 설정을 그 레포 폴더에서 한 번 읽는다(60초 기억)."""
        if sid not in self._menus:
            s = self.store.session(sid)
            repo = self.store.repo(s["repo_id"]) if s else None
            rp = frozenset({s["repo_id"]}) if repo and menus.is_rp_path(repo["path"]) else frozenset()
            self._menus[sid] = menus.menu_of(s, rp) if s else menus.GRIFFIN_MENU
        return self._menus[sid]

    def menu_filter(self, menu: str, scope: str | None) -> dict:
        """목록 API의 menu 값 → store.sessions 거르기 인자. griffin 소속 목록에서만 거른다(노바·tf 모듈 대화는 제 소속으로 따로)."""
        if menu not in menus.MENUS:
            raise EngineError("bad_menu", f"menu는 {'·'.join(menus.MENUS)} 중 하나예요", 400)
        if menu == menus.ALL or scope != GRIFFIN:
            return {}
        rp = menus.rp_repos(self.store)
        return {"repos_in": rp} if menu == menus.ROLEPLAY else {"repos_out": rp}

    def event_line(self, ev: dict) -> dict:
        """구독자에게 보낼 이벤트 줄. griffin 밖 소속이면 scope를 싣는다 — 서버가 그리핀 알림·목록 갱신에서 뺀다(#571 3단계).
        롤플레이 세션이면 menu를 싣는다 — 서버가 그리핀 대신 롤플레이 목록 갱신·알림으로 보낸다(AR-64)."""
        sid = ev["session"]
        scope = self.scope_of(sid)
        menu = self.menu_of(sid) if scope == GRIFFIN else menus.GRIFFIN_MENU
        return {"type": "event", **ev, **({"scope": scope} if scope != GRIFFIN else {}),
                **({"menu": menu} if menu == menus.ROLEPLAY else {})}

    def scoped(self, s: dict) -> bool:
        """griffin 밖 소속 세션(서버 플러그인의 읽기 전용 하네스로 돈다)."""
        return (s.get("scope") or GRIFFIN) != GRIFFIN

    @contextlib.contextmanager
    def _atomic(self) -> Iterator[None]:
        """안의 DB 쓰기와 emit을 한 트랜잭션에(#574 2단계). 이벤트는 commit에 성공한 뒤에만 seq 순서대로 보내고,
        되돌리면 보내지 않는다. commit 뒤 보내기 전에 엔진이 꺼져도 줄은 DB에 있어, 다시 붙는 구독자가 `since`로 받는다.
        안에서 await·Git·외부 실행을 하지 않는다(Store.transaction과 같음). 겹쳐 부르면 바깥에 합쳐진다."""
        with self.store.lock:
            if getattr(self._held, "lines", None) is not None:
                with self.store.transaction():
                    yield
                return
            self._held.lines = lines = []
            try:
                with self.store.transaction():
                    yield
            finally:
                self._held.lines = None
            for line in lines:
                self._push(line)

    def _push(self, line: dict) -> None:
        """구독자 Queue는 이벤트 루프 것이다(#574 4단계) — asyncio.Queue를 다른 스레드에서 채우면 기다리는 스트림이 깨지
        않거나(ping까지 늦음) 상태가 깨진다. 줄은 한 줄(_out)에 seq 순서로 서고, 루프 스레드만 앞에서부터 꺼내 보낸다.
        다른 스레드(동기 endpoint·worker)에서 온 줄은 루프를 깨워 보내게 한다 — 그 사이 루프에서 바로 보내는 줄도
        같은 줄 뒤에 서므로 앞지르지 않는다. 루프가 없으면(엔진을 띄우지 않은 시험) 그 자리에서 보낸다."""
        self._out.append(line)
        if self.loop is None or threading.get_ident() == self._loop_thread:
            self._drain()
            return
        with contextlib.suppress(RuntimeError):  # 루프가 이미 닫힘(엔진 종료 뒤) — 받을 구독자도 없다
            self.loop.call_soon_threadsafe(self._drain)

    def _drain(self) -> None:
        while True:
            try:
                line = self._out.popleft()
            except IndexError:
                return
            for q in list(self.subscribers):
                q.put_nowait(line)

    def _live(self, sid: int, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._live_sent.get(sid, 0) < 0.5:
            return
        self._live_sent[sid] = now
        self._live_rev += 1
        self.live_trace.live(sid, self.turns.get(sid), self._live_rev)
        self._push({"type": "live", "session": sid, "rev": self._live_rev})

    def _state(self, sid: int, status: str, turn_id: int | None = None) -> None:
        with self._atomic():  # 상태만 바뀌고 state 줄이 빠지지 않게(#574)
            self.store.update_session(sid, status=status)
            self.emit(sid, turn_id, "state", {"status": status})
        if status == "running" and (t := self.turns.get(sid)) is not None and t.id == turn_id:
            self.live_trace.start(sid, t)  # 모든 backend가 턴을 세우고 바로 여기로 온다

    # ── 조회 ──
    def health(self) -> dict:
        running = len(self.turns)  # 답 끝 턴도 센다 — 작업이 진짜 돌고 있어 재시작하면 끊긴다
        queued = sum(1 for sid, t in self.tasks.items() if not t.done() and sid not in self.turns)
        background = sum(1 for t in self.turns.values() if t.answered_at is not None)
        return {"running": running, "queued": queued, "background": background}

    def live_frame(self, sid: int) -> dict | None:
        t = self.turns.get(sid)
        if t is None:
            return None
        now = time.time()
        # elapsed_s: 이 프레임을 만든 때의 경과 초 — 앱이 받은 뒤 제 시계로 1초마다 더해 그린다(DV-1706, 시계 차이 없음).
        # 글(elapsed·status)은 옛 앱이 그대로 그린다.
        jobs = [{"id": j.id, "kind": j.kind, "label": j.label, "elapsed": _elapsed(now - j.started),
                 "elapsed_s": int(now - j.started)} for j in t.jobs.values()]
        tick = {}
        if t.shell:
            status = bang.LIVE_STATUS
        elif t.answered_at is not None:
            status = f"답 끝 · 백그라운드 작업 {len(jobs)}개 실행 중"
        else:
            # 집주인 확인을 기다리는 동안·답을 쓰는 동안은 '생각 중'과 갈라 보인다(DV-480: 확인 카드 대기도 '생각 중'처럼 보였다)
            what = ("확인 기다리는 중" if self.store.open_asks(sid) else f"도구 {t.tool}" if t.tool
                    else "답 쓰는 중" if t.text else "생각 중")
            parts = [what, ELAPSED_SLOT]
            if t.subagents:
                parts.append(f"하위 작업 {t.subagents}")
            tpl = " · ".join(parts)
            status = tpl.replace(ELAPSED_SLOT, _elapsed(now - t.started), 1)
            tick = {"status_tpl": tpl, "elapsed_s": int(now - t.started)}
        return {"text": t.text, "todos": t.todos, "status": status, **tick, "answered": t.answered_at is not None, "jobs": jobs}

    def summary(self, s: dict) -> dict:
        return self.summaries([s])[0]

    def summaries(self, rows: list[dict], facts: dict[int, dict] | None = None) -> list[dict]:
        """세션 줄(store.sessions·session)들의 요약, 같은 순서로. DB 값은 store.summary_facts가 세션 수와 상관없이
        쿼리 몇 개로 한 번에 읽고(#574 3단계), 도는 턴·대기열 같은 메모리 상태는 여기서 붙인다(루프에서).
        facts: worker에서 미리 읽은 summary_facts(목록 API — DB 읽기는 루프 밖에서, 4단계)."""
        facts = self.summary_facts(rows) if facts is None else facts
        out = [self._summary(s, facts[s["id"]]) for s in rows]
        for x, s in zip(out, rows):  # 롤플레이 메뉴 세션(AR-64) — 서버가 그리핀 칸·글을 롤플레이 것으로 바꾼다. 레포 경로는 facts에 이미 있다
            rp = frozenset({s["repo_id"]}) if menus.is_rp_path(facts[s["id"]]["repo_path"]) else frozenset()
            self._menus[s["id"]] = menu = menus.menu_of(s, rp)
            if menu == menus.ROLEPLAY:
                x["menu"] = menus.ROLEPLAY
        return out

    def summary_facts(self, rows: list[dict]) -> dict[int, dict]:
        """요약에 쓸 DB 값만(실행 상태는 안 읽는다) — worker 스레드에서 불러도 된다."""
        usage = [s["id"] for s in rows if getattr(BACKENDS[s["backend"]], "usage", False)]
        return self.store.summary_facts([s["id"] for s in rows], usage)

    def _summary(self, s: dict, f: dict) -> dict:
        line = ""
        if f["text"] is not None:
            line = next((ln.strip() for ln in f["text"].get("text", "").splitlines() if ln.strip()), "")[:120]
        end = f["turn_end"] or {}
        turn = self.turns.get(s["id"])
        return {
            "id": s["id"], "repo_id": s["repo_id"], "repo_name": f["repo_name"], "repo_path": f["repo_path"],
            "title": s["title"], "status": s["status"], "workspace": s["workspace"], "worktree_path": s["worktree_path"],
            "branch": s["branch"], "model": s["model"], "effort": s["effort"], "last_line": line,
            "backend": s["backend"],
            "suggestion": self.suggestions.get(s["id"]),  # 입력창 흐린 글 — 보일지는 서버 화면이 정한다(cc_view)
            "pending": len(self.pending.get(s["id"], [])) + len(self.waiting.get(s["id"], [])),
            "answered": bool(turn and turn.answered_at is not None), "jobs": len(turn.jobs) if turn else 0,
            # 세션 목록에 보일 것(DV-432): 답을 기다리는 질문 수 · 마지막 턴의 컨텍스트(남은 %는 서버 화면이 계산)
            "asks": f["asks"],
            "context_tokens": end.get("context_tokens"), "context_window": end.get("context_window"),
            "created_at": s["created_at"], "updated_at": s["updated_at"],
            "schedule_id": f["schedule_id"],  # 이 세션을 연 예약(DV-544, 없으면 None)
            # 목록 아이콘(LEADER-581): 끝났는데 집주인이 아직 안 봄 · 마지막 턴이 에러로 끝남
            "unread": s.get("unread_at") is not None, "failed": end.get("status") == "error",
            "scope": s["scope"], "target": s["scope_target"],  # 소속(#571) — 서버 화면 데이터가 그 플러그인의 칸만 채운다
            **BACKENDS[s["backend"]].summary(self, s, f),
        }

    def _session(self, sid: int) -> dict:
        s = self.store.session(sid)
        if s is None:
            raise EngineError("not_found", "그런 세션이 없어요", 404)
        return s

    def backend(self, sid: int) -> Backend:
        return BACKENDS[self._session(sid)["backend"]]

    # ── 세션 조작 ──
    def create_session(self, repo_id: int, text: str, model: str | None, effort: str | None, title: str = "",
                       files: list[str] | None = None, tf_root: str | None = None, backend: str = "claude",
                       system_prompt: str | None = None, schedule_run: tuple[int, bool] | None = None,
                       git_top: bool | None = None, origin: str = "") -> dict:
        """files: stage()가 돌려준 맡긴 파일 id — 글 없이 파일만으로도 시작한다(DV-432).
        tf_root: tf 티켓에서 '이어 얘기하기'로 열 때 그 지시를 이 세션에 잇는다(AR-32 4.6, origin='continue').
        backend: 한 턴을 누가 도나(AR-34). tf 연결은 에이전트 세션 모두(DV-618 — 전에는 claude만, AR-34 4.8).
        schedule_run: 예약이 연 세션이면 (예약 번호, 손으로 돌림) — 실행 기록을 세션과 한 트랜잭션에 남긴다(#574 2단계).
        git_top: worker에서 미리 본 "레포가 git 맨 위인가"(None이면 여기서 git을 부른다). 새 worktree는 open_session으로."""
        if git_top is None:
            git_top = self.git_top_of(backend, repo_id)
        s = self._add_session(repo_id, text, model, effort, title, files, tf_root, backend, system_prompt, False,
                              schedule_run, git_top)
        return self._begin(s, text, files, tf_root, origin)

    async def open_session(self, repo_id: int, text: str, model: str | None, effort: str | None, title: str = "",
                           files: list[str] | None = None, tf_root: str | None = None, backend: str = "claude",
                           system_prompt: str | None = None, worktree: bool = False,
                           command: tuple[str, str] | None = None, scope: str = GRIFFIN, target: str = "",
                           harness: dict | None = None, context: str = "", origin: str = "") -> dict:
        """앱의 새 대화(POST /v1/sessions): create_session과 같되 git(맨 위인가·새 worktree)은 worker에서 돌려
        그동안 health·스트림이 멈추지 않는다(#574 4단계). worktree를 못 만들면 세션을 지우지 않고 레포 폴더에서(DV-608).
        command: (요청 ID, 내용 해시) — 같은 ID로 이미 연 세션이 있으면 새로 열지 않고 그 세션에 again을 붙여 돌려준다(#590).
        scope·target·harness·context: griffin 밖 소속 세션(#571 3단계) — _open_scoped."""
        if command and (done := self.command_result(*command)):
            return done
        if scope != GRIFFIN:
            return self._open_scoped(text, title, files, tf_root, backend, worktree, command, scope, target, harness, context,
                                     model, effort, origin)
        top = await asyncio.to_thread(self.git_top_of, backend, repo_id)
        try:  # git을 보는 동안 같은 ID가 먼저 세션을 열었으면 기록 줄이 겹쳐 이 세션은 되돌려진다
            s = self._add_session(repo_id, text, model, effort, title, files, tf_root, backend, system_prompt, worktree, None, top,
                                  command=(command[0], "open_session", command[1]) if command else None)
        except CommandTaken:
            return self.command_result(*command)
        if worktree:  # 첫 턴 전에 `moonlet/<세션 번호>` worktree를 만든다(DV-608)
            b, repo = BACKENDS[backend], self.store.repo(repo_id)
            dest, branch = self._worktree_plan(s["id"], repo)
            code, err = await asyncio.to_thread(add_worktree, repo["path"], dest, branch)
            if code:
                self.emit(s["id"], None, "notice", {"text": f"worktree를 만들지 못했어요: {err[:300]} — 레포 폴더에서 시작해요"})
            else:
                self.store.update_session(s["id"], workspace="worktree", worktree_path=str(dest), branch=branch)
                where = f"worktree `{dest}`(브랜치 `{branch}`)"
                note = f"{where}에서 시작해요" if b.name == "claude" else f"{b.label} 세션은 전용 작업 폴더에서 돌아요: {where}"
                self.emit(s["id"], None, "notice", {"text": note, "worktree": str(dest)})
        return self._begin(s, text, files, tf_root, origin)

    def _open_scoped(self, text: str, title: str, files: list[str] | None, tf_root: str | None, backend: str, worktree: bool,
                     command: tuple[str, str] | None, scope: str, target: str, harness: dict | None, context: str,
                     model: str | None = None, effort: str | None = None, origin: str = "") -> dict:
        """griffin 밖 소속 세션(#571 3단계): 레포 없이, 서버 플러그인이 준 하네스로 도는 claude 세션.
        origin "auto": 첫 메시지를 앱이 대신 보냈다(파일 노바 주간 정리안) — 대화 줄에 남기되 owner_said로 치지 않는다.
        소속과 하네스를 함께 받는다 — 소속만 붙이고 그리핀 하네스(승인 카드·MCP·스킬)로 도는 세션이 생기지 않게.
        첨부·worktree·tf 잇기는 받지 않는다(그 칸이 없는 소속, 화면만 숨기지 않고 여기서도 막는다).
        model·effort: 대화에서 고르는 프로필(노바, LEADER-934)만 받는다 — 없으면 하네스 기본 모델. tf 모듈 대화는 하네스 모델 그대로.
        backend: 프로필 backends 안(노바 = 도구 제한을 실행 전에 지키는 것만, #733). 하네스 기본 모델은 claude 모델이라 claude만 기본으로 쓴다."""
        p = profile.of(scope)
        allowed = p.backends or tuple(BACKENDS)
        if backend not in allowed or backend not in BACKENDS:
            raise EngineError("bad_backend", f"이 대화는 {'·'.join(BACKENDS[b].label for b in allowed if b in BACKENDS)}로만 돌아요", 400)
        if (files and not profile.nova_attach_allowed(scope, target)) or worktree or tf_root:  # 파일은 tf 노바만(UX-484)
            raise EngineError("bad_option", "이 대화는 파일·worktree·tf 잇기를 받지 않아요", 400)
        if not text.strip():
            raise EngineError("empty", "메시지를 적어 주세요", 400)
        h = self._check_harness(harness, scope, target)
        b = BACKENDS[backend]
        if p.switchable:
            for k, v in (("model", model), ("effort", effort)):
                if v and k not in b.options:
                    raise EngineError("bad_option", f"{b.label} 대화는 {k}를 받지 않아요", 400)
            picked = b.check(self, {"model": model or None, "effort": effort or None})
            model, effort = picked["model"] or (h["model"] if backend == "claude" else None), picked["effort"] or None
        else:
            model, effort = h["model"], None
        title = " ".join((title or text).split())[:TITLE_MAX]
        try:
            s = self.store.add_session(0, title, model, effort, backend, scope=scope, target=target,
                                       command=(command[0], "open_session", command[1]) if command else None)
        except CommandTaken:
            return self.command_result(*command)
        self._scopes[s["id"]] = scope
        self.harnesses[s["id"]] = h
        self.send_message(s["id"], text, files=files, context=context, origin=origin)
        return self.summary(self.store.session(s["id"]))

    def _check_harness(self, h: dict | None, scope: str, target: str = "") -> dict:
        """서버가 준 하네스를 그 소속·대상 프로필의 한도로 검사한다: 도구는 profile.limit 안(tf_module = READ_TOOLS,
        nova = READ_TOOLS + 노바 읽기 도구 NOVA_TOOLS, 그리고 노바면 tf 도구 TF_TOOLS(대상 무관, LEADER-1176),
        노바 브리핑 홈(NOVA_NEWS_TARGETS — 정확히 news)만 구성 쓰기 NEWS_TOOLS),
        실행 위치는 있는 절대 경로 폴더(배포 클론 밖)."""
        if not h:
            raise EngineError("no_harness", "이 대화는 하네스를 함께 보내야 해요", 400)
        tools = [t for t in h.get("tools") or [] if t]
        allowed = profile.of(scope).limit(scope, target)
        # 빈 목록 = 도구 없는 대화(브리핑 노바 팩, AR-52 4절 — 맥락은 서버가 프롬프트에 넣는다). 실은 도구만 한도로 본다(#772)
        if any(t not in allowed for t in tools):
            raise EngineError("bad_harness", f"이 대화의 도구는 {'·'.join(allowed)} 안에서만 돼요", 400)
        cwd = Path(str(h.get("cwd") or ""))
        if not cwd.is_absolute() or not cwd.is_dir():
            raise EngineError("bad_harness", "하네스의 실행 위치가 없는 폴더예요", 400)
        real = cwd.resolve()
        if any(real == r.resolve() or r.resolve() in real.parents for r in self.cfg.forbidden_roots):
            raise EngineError("bad_harness", "배포 클론 아래에서는 돌 수 없어요", 400)
        out = {"prompt": str(h.get("prompt") or ""), "model": h.get("model") or None, "cwd": str(real), "tools": tools}
        if scope == profile.NOVA and isinstance(sender := h.get("sender"), dict):  # 가족 대화의 사람(LEADER-1177, tflink가 쓴다)
            out["sender"] = {"id": int(sender["id"]), "name": " ".join(str(sender["name"]).split())[:60],
                             "menu": " ".join(str(sender["menu"]).split())[:30]}
        return out

    def command_result(self, key: str, digest: str) -> dict | None:
        """요청 ID의 명령이 연 세션 요약(again: True) — 기록이 없으면 None(아직 안 한 명령, #590).
        같은 ID에 다른 내용이면 409 command_conflict: 앞 결과로 조용히 바꿔 주지 않는다."""
        c = self.store.command(key)
        if c is None:
            return None
        if c["hash"] != digest:
            raise EngineError("command_conflict", "같은 요청 번호로 다른 내용이 왔어요. 새로 보내 주세요", 409)
        return {**self.summary(self._session(c["session_id"])), "again": True}

    def git_top_of(self, backend: str, repo_id: int) -> bool:
        """그 backend 세션이 git 레포 맨 위에서 도나 — git을 부르니 루프에서는 to_thread로. 레포 세션이 아니거나 레포가 없으면 False."""
        b = BACKENDS.get(backend)
        repo = self.store.repo(repo_id) if b is not None and b.pick == "repo" else None
        return repo is not None and is_git_top(repo["path"])

    def _add_session(self, repo_id: int, text: str, model: str | None, effort: str | None, title: str,
                     files: list[str] | None, tf_root: str | None, backend: str, system_prompt: str | None,
                     worktree: bool, schedule_run: tuple[int, bool] | None, git_top: bool,
                     command: tuple[str, str, str] | None = None) -> dict:
        """검사하고 세션 줄을 만든다(첫 메시지 전). git은 부르지 않는다 — git_top은 부른 쪽이 본 값."""
        b = BACKENDS.get(backend)
        if b is None:
            raise EngineError("bad_backend", f"backend는 {'·'.join(BACKENDS)} 중 하나예요", 400)
        if b.pick == "repo":
            if self.store.repo(repo_id) is None:
                raise EngineError("not_found", "등록한 레포가 아니에요", 404)
        else:
            repo_id = 0  # 레포 없는 세션(AUTOINCREMENT라 0인 레포는 없다)
        for k, v in (("effort", effort), ("system_prompt", system_prompt)):
            if v and k not in b.options:
                raise EngineError("bad_option", f"{b.label} 세션은 {k}를 받지 않아요", 400)
        model = b.check(self, {"model": model, "effort": effort})["model"]
        if tf_root and not TICKET.match(tf_root):
            raise EngineError("bad_ticket", "tf 티켓 번호가 아니에요", 400)
        if tf_root and not b.agent:
            raise EngineError("bad_backend", "tf 지시는 에이전트 세션(Claude Code·grok·Codex·OpenCode)에만 이을 수 있어요", 400)
        if not text.strip() and not files:
            raise EngineError("empty", "메시지를 적어 주세요", 400)
        git_top = b.pick == "repo" and git_top
        if worktree and (not b.agent or not git_top):
            raise EngineError("bad_option", "새 worktree에서 시작은 git 레포의 에이전트 세션(Claude Code·grok·Codex·OpenCode)만 돼요", 400)
        for f in files or []:
            self._staged_path(f)  # 세션을 만들기 전에 파일이 있는지 본다
        names = ", ".join(f.split("-", 1)[-1] for f in files or [])
        title = " ".join((title or text or names).split())[:TITLE_MAX]
        s = self.store.add_session(repo_id, title, model, effort, b.name, system_prompt or None, schedule_run=schedule_run,
                                   command=command)
        if b.pick == "repo" and not git_top:
            self.store.update_session(s["id"], workspace="folder")  # 묻지도 worktree를 만들지도 않는다(LEADER-559)
        return s

    def _begin(self, s: dict, text: str, files: list[str] | None, tf_root: str | None, origin: str = "") -> dict:
        """tf 지시를 잇고 첫 메시지를 보낸다 → 요약. origin: 집주인이 쓰지 않은 첫 메시지(spawn·schedule, #820)."""
        if tf_root:
            self.store.add_tf_link(s["id"], self.tf.node_id(s["id"]), tf_root, s["title"], "continue")  # 세션 레포의 tf(LEADER-688)
        self.send_message(s["id"], text, files, origin=origin)
        return self.summary(self.store.session(s["id"]))

    def send_message(self, sid: int, text: str, files: list[str] | None = None, cid: str | None = None,
                     harness: dict | None = None, context: str = "", origin: str = "", ooc: str = "") -> bool:
        """files: upload()가 돌려준 file_id. claude 턴에는 글 뒤에 그 절대 경로를 붙여 알린다(P3).
        origin: 집주인이 쓰지 않은 메시지(spawn·schedule이 연 세션의 첫 프롬프트) — 대화 줄 `user`에 `origin`을 남겨
        집주인 원문(owner_said 검사, #820)으로 치지 않는다. 앱 화면은 그대로다.
        cid: 앱이 만든 메시지 id(LEADER-775). 응답을 잃은 앱이 같은 cid로 다시 보내면 또 넣지 않고 앞의 결과를 돌려준다.
        대화 줄·대기 글에 함께 실어 앱이 띄워 둔 말풍선과 맞춘다.
        harness·context: griffin 밖 소속 세션(#571 3단계)만 — 이번 턴부터 쓸 하네스와, 질문 앞에 붙일 맥락(대화 줄에는 글만 남는다).
        그 세션은 파일·`!` 명령을 받지 않는다.
        ooc: 롤플레이 OOC 지시(UX-371) — 대사(text)와 따로 대화 줄에 남기고, 모델에는 OOC_HEAD 머리를 붙여 대사 앞에 나눠 넣는다
        (backend와 상관없이 같은 글). 지시만 와도 보낸다. 있으면 `!` 명령으로 보지 않는다."""
        s = self._session(sid)
        if s["status"] == "closed":
            raise EngineError("closed", "끝난 세션이에요", 409)
        ooc = (ooc or "").strip()
        self.suggestions.pop(sid, None)  # 보냈으니 앞 턴 추천은 끝 — 다음 턴 추천을 기다린다
        if self.scoped(s):
            if ooc:
                raise EngineError("bad_option", "이 대화는 OOC 지시를 받지 않아요", 400)
            return self._send_scoped(s, text, files, cid, harness, context, origin)
        if cid:
            if any(w["data"].get("cid") == cid for w in self.waiting.get(sid, [])):
                return True
            if any(e["data"].get("cid") == cid for e in self.store.events_of(sid, ("user",))):
                return False
        paths = [self._upload_path(sid, f) for f in files or []]
        if not text.strip() and not paths and not ooc:
            raise EngineError("empty", "메시지를 적어 주세요", 400)
        # `! 명령`(LEADER-740)은 에이전트에게 보내지 않고 엔진이 돌린다. 도는 턴이 있으면 보통 메시지처럼 줄 선다(답 끝 턴에도 끼우지 않는다)
        cmd = None if ooc else bang.command_of(s["backend"], text, paths)
        said = agent_refs(sid, text)
        if ooc:
            said = f"{OOC_HEAD}\n{ooc}" + (f"\n\n{OOC_SAID}\n{said}" if said.strip() else "")
        prompt = cmd if cmd is not None else BACKENDS[s["backend"]].message(said, paths)
        running = sid in self.tasks and not self.tasks[sid].done()
        busy = running and (cmd is not None or self._answered_turn(sid, prompt) is None)
        data = {"text": text, "queued": busy, **({"shell": True} if cmd is not None else {}), **({"cid": cid} if cid else {}),
                **({"origin": origin} if origin else {}), **({"ooc": ooc} if ooc else {})}
        if paths:
            data["files"] = [{"name": p.name.split("-", 1)[-1], "path": str(p)} for p in paths]
        if busy:  # 대화에 끼우지 않고 대기 말풍선으로(LEADER-656) — 턴이 끝나면 _release가 대화에 넣는다
            self._waiting_id += 1
            self.waiting.setdefault(sid, []).append({"id": self._waiting_id, "data": data, "prompt": prompt, "paths": paths})
            self._live(sid, force=True)
            return True
        self.emit(sid, None, "user", data)
        if cmd is not None:
            self.pending.setdefault(sid, []).append(cmd)
            self.tasks[sid] = asyncio.get_running_loop().create_task(self._consume(sid))
            return False
        return self.enqueue(sid, prompt, paths)

    def _send_scoped(self, s: dict, text: str, files: list[str] | None, cid: str | None, harness: dict | None, context: str,
                     origin: str = "") -> bool:
        """griffin 밖 소속 세션의 메시지: 하네스를 바꾸고(모델이 바뀌었으면 세션 모델도), 맥락을 붙인 글로 줄 선다.
        답하는 중이면 그리핀처럼 대기 말풍선으로(LEADER-656) — 맥락은 그 말풍선의 글과 함께 기다린다."""
        sid = s["id"]
        if files and not profile.nova_attach_allowed(s["scope"], s["scope_target"]):
            raise EngineError("bad_option", "이 대화는 파일을 받지 않아요", 400)
        if not text.strip():
            raise EngineError("empty", "메시지를 적어 주세요", 400)
        if cid:  # 같은 cid는 한 번만(send_message와 같다)
            if any(w["data"].get("cid") == cid for w in self.waiting.get(sid, [])):
                return True
            if any(e["data"].get("cid") == cid for e in self.store.events_of(sid, ("user",))):
                return False
        # tf 노바(UX-484): 올린 파일을 이 대화 폴더로 옮기고, 모델에는 경로 대신 file_id(= 업로드 폴더의 이름)만 알린다 —
        # 노바는 파일을 읽지 않고 tf send·answer의 files로 넘긴다(tflink._nova_files_error가 이 대화 업로드만 받는다)
        paths = [self._upload_path(sid, f) for f in files or []]
        if paths:
            text_for_model = text + "\n\n## 집주인이 이 메시지에 붙인 파일(tf에 보낼 때 files에 이 file_id를 넣는다)\n" + "\n".join(
                f"- file_id `{p.name}` — {p.name.split('-', 1)[-1]}" for p in paths)
        else:
            text_for_model = text
        if harness is not None:
            h = self._check_harness(harness, s["scope"], s["scope_target"])
            self.harnesses[sid] = h
            # 대화에서 모델을 고르는 프로필(노바)은 세션에 고른 값이 앞선다 — 하네스 기본 모델로 덮지 않는다(LEADER-934)
            if not profile.of(s["scope"]).switchable and h["model"] != s["model"]:
                self.store.update_session(sid, model=h["model"])
        prompt = f"{context}\n\n# 이번 질문\n{text_for_model}" if context.strip() else text_for_model
        running = sid in self.tasks and not self.tasks[sid].done()
        busy = running and self._answered_turn(sid, prompt) is None
        data = {"text": text, "queued": busy, **({"cid": cid} if cid else {}), **({"origin": origin} if origin else {})}
        if paths:  # 대화 줄 첨부 칩(그리핀 send_message와 같은 꼴)
            data["files"] = [{"name": p.name.split("-", 1)[-1], "path": str(p)} for p in paths]
        # 파일 노바: 붙인 맥락('보던 화면')을 남긴다 — 읽기의 why=pointed 근거(filesdesk, UX-435). 대화 줄에는 안 보인다
        if context.strip() and profile.files_allowed(s["scope"], s["scope_target"]):
            data["seen"] = context[:SEEN_MAX]
        if busy:
            self._waiting_id += 1
            self.waiting.setdefault(sid, []).append({"id": self._waiting_id, "data": data, "prompt": prompt, "paths": []})
            self._live(sid, force=True)
            return True
        self.emit(sid, None, "user", data)
        return self.enqueue(sid, prompt)

    def answer_text(self, sid: int, seq: int) -> str:
        """그 대화에서 seq(답 끝 이벤트) 앞, 마지막 내 말 뒤의 답 글(화면 답 복사 줄과 같은 글). [다시 받기]로 바뀐 옛 답은 없다 → ""."""
        evs = [e for e in regen.shown(self.store.events_of(sid, ("user", "text", "regen"))) if (e.get("seq") or 0) < seq]
        start = next((i + 1 for i in range(len(evs) - 1, -1, -1) if evs[i]["kind"] == "user"), 0)
        return "\n\n".join(t for e in evs[start:] if (t := (e["data"].get("text") or "").strip()))

    def waiting_of(self, sid: int) -> dict:
        """대기 말풍선(LEADER-656): items [{id, text, files(이름)}] · now = [지금 보내기]가 되나 · now_note = 버튼 옆 글(#595, UX-190).
        바로 넣는 backend(`live_input` — claude·bash)는 도는 턴에 지금 넣을 수 있을 때 now, 옆 글 없음.
        그 밖의 backend는 도는 에이전트 턴이 있으면 now("현재 응답을 멈추고 보내요"), 멈추는 중이면 now 없이 "멈추는 중" 글."""
        items = [{"id": w["id"], "text": w["data"]["text"], "files": [f["name"] for f in w["data"].get("files") or []],
                  **({"cid": w["data"]["cid"]} if w["data"].get("cid") else {}), **({"ooc": w["data"]["ooc"]} if w["data"].get("ooc") else {})}
                 for w in self.waiting.get(sid, [])]
        b = self.backend(sid)
        if hasattr(b, "live_input"):
            prompt = b.joiner.join(w["prompt"] for w in self.waiting.get(sid, []))
            return {"items": items, "now": bool(items) and self._now_turn(sid, prompt) is not None, "now_note": ""}
        turn = self._stop_turn(sid) if items else None
        note = "" if turn is None else NOW_STOPPING if turn.abandoned else NOW_STOP
        return {"items": items, "now": turn is not None and not turn.abandoned, "now_note": note}

    def _stop_turn(self, sid: int) -> Turn | None:
        """멈추고 보내기([지금 보내기], #595)가 멈출 도는 에이전트 턴 — `!` 명령이 돌거나 기다리면 없다(차례대로 간다, LEADER-740)."""
        turn = self.turns.get(sid)
        if turn is None or turn.shell or self._has_shell(sid):
            return None
        return turn

    def _has_shell(self, sid: int) -> bool:
        """기다리는 메시지에 `!` 명령이 있나 — 있으면 [지금 보내기]가 없다(명령을 도는 에이전트에 끼울 수 없다)."""
        return any(isinstance(w["prompt"], bang.Command) for w in self.waiting.get(sid, []))

    def _release(self, sid: int) -> None:
        """기다리던 메시지를 대화에 넣고 턴 대기열로 — 앞 턴이 끝나 다음 턴을 돌리기 직전."""
        for w in self.waiting.pop(sid, []):
            self.emit(sid, None, "user", w["data"])
            self.pending.setdefault(sid, []).append(w["prompt"])
            self.pending_files.setdefault(sid, []).extend(w["paths"])

    def _drop_waiting(self, sid: int, why: str) -> None:
        """기다리던 메시지를 보내지 않고 버린다(중지·엔진 재시작). 대화에 없던 글이라 알림 줄에 글을 옮겨 둔다 — 다시 보낼 수 있게."""
        items = self.waiting.pop(sid, [])
        if items:
            quoted = "\n".join(f"> {w['data']['text'] or '(파일만)'}" for w in items)
            self.emit(sid, None, "notice", {"text": f"{why} 보내지 않은 메시지 {len(items)}개를 취소했어요:\n{quoted}",
                                            "cancelled": len(items)})

    def cancel_waiting(self, sid: int, wid: int) -> dict:
        """대기 말풍선 [취소](LEADER-700): 그 메시지 하나를 보내지 않고 대기열에서 뺀다 — 턴이 끝나도 가지 않는다.
        대화에 없던 글이라 알림 줄은 남기지 않고, 글을 돌려줘 앱이 입력창에 되돌린다. 이미 갔거나 없으면 404."""
        items = self.waiting.get(sid) or []
        w = next((w for w in items if w["id"] == wid), None)
        if w is None:
            raise EngineError("not_found", "이미 보냈거나 없는 메시지예요", 404)
        items.remove(w)
        if not items:
            self.waiting.pop(sid, None)
        self._live(sid, force=True)
        return {"id": wid, "text": w["data"]["text"], "files": [f["name"] for f in w["data"].get("files") or []]}

    async def send_now(self, sid: int) -> None:
        """[지금 보내기](LEADER-656·739): 기다리던 메시지를 모두 대화에 넣고 도는 턴에 바로 넣는다(backend `put_input`).
        claude는 stdin — 지금 답 사이(도구 호출 사이)나 답 직후에 집어 들고(되울림), 그 메시지의 답까지 이 턴이 잇는다(AR-35 4.4의 세기 그대로).
        bash는 도는 명령의 입력에 한 줄씩. 지금 답은 멈추지 않는다. 아직 안 뜬 턴은 409 — 그때는 턴이 끝나면 저절로 간다.
        바로 넣을 길이 없는 backend는 지금 답을 멈추고(#595) 기다리던 메시지를 그대로 둔다 — `_consume`이 앞 턴을 정리한 뒤 `_release`로 보낸다."""
        items = self.waiting.get(sid)
        b = self.backend(sid)
        if not hasattr(b, "live_input"):
            await self._stop_then_send(sid, b)
            return
        if not items:
            raise EngineError("not_found", "기다리는 메시지가 없어요", 404)
        prompt = b.joiner.join(w["prompt"] for w in items)
        turn = self._now_turn(sid, prompt)
        if turn is None or not await b.put_input(self, turn, prompt):
            raise EngineError("not_now", "지금은 끼워 넣을 수 없어요. 이 답이 끝나면 바로 보내요", 409)
        for w in self.waiting.pop(sid, []):
            self.emit(sid, None, "user", w["data"])
        self._live(sid, force=True)

    async def _stop_then_send(self, sid: int, b: Backend) -> None:
        """멈추고 보내기(#595): 일반 중지(stop)와 같게 턴을 abandoned로 적고 backend `interrupt`를 부르되, 대기 메시지·pending은 버리지 않는다.
        이미 답이 끝났거나(대기 메시지는 저절로 감) 멈추는 중이면(두 번 누름) 아무것도 하지 않는다. 멈추지 못하면 되돌리고 오류."""
        turn = self._stop_turn(sid) if self.waiting.get(sid) else None
        if turn is None or turn.abandoned:
            return
        turn.abandoned = True  # 먼저 표시하고 멈춘다 — 남은 줄이 답을 되살리지 못한다
        self._live(sid, force=True)  # "멈추는 중" 글
        try:
            await b.interrupt(self, turn)
        except Exception:
            log.exception("세션 %s 멈추고 보내기 실패", sid)
            turn.abandoned = False
            self._live(sid, force=True)
            raise EngineError("stop_failed", NOW_STOP_FAILED, 500) from None
        self._expire_asks(sid)
        self.emit(sid, turn.id, "notice", {"text": "중지했어요"})

    def _now_turn(self, sid: int, prompt: str) -> Turn | None:
        """[지금 보내기]로 이 메시지를 지금 넣을 도는 턴 — 넣을 수 있는지는 backend `live_input`이 정한다(없으면 못 넣는 backend)."""
        turn, b = self.turns.get(sid), self.backend(sid)
        if turn is None or turn.abandoned or turn.promote or not hasattr(b, "live_input"):
            return None
        if turn.shell or self._has_shell(sid):  # `!` 명령이 돌거나 기다리면 끼울 데가 없다(LEADER-740) — 차례대로 간다
            return None
        return turn if b.live_input(self, turn, prompt) else None

    def _rewind_backend(self, sid: int, what: str, busy_check: bool = True) -> Backend:
        """[다시 받기]·[✎ 수정]처럼 대화를 되감는 동작이 되는 세션인가 — 아니면 그 이유로 EngineError, 되면 backend."""
        s = self._session(sid)
        if s["status"] == "closed":
            raise EngineError("closed", "끝난 세션이에요", 409)
        b = BACKENDS[s["backend"]]
        if self.scoped(s):  # 그리핀 밖 소속(#571 3단계) — 화면만 숨기지 않고 여기서도 막는다
            raise EngineError("bad_option", f"이 대화는 {what}가 안 돼요", 400)
        if not hasattr(b, "regen"):  # bash: 명령을 다시 돌리는 것이라 없다
            raise EngineError("bad_backend", f"{b.label} 세션은 {what}가 안 돼요", 400)
        if busy_check and ((sid in self.tasks and not self.tasks[sid].done()) or self.pending.get(sid) or self.waiting.get(sid)):
            raise EngineError("busy", f"답을 만드는 중이라 끝난 뒤에 {what}할 수 있어요", 409)
        return b

    def _regen_plan(self, sid: int) -> dict:
        """[다시 받기]를 할 수 없으면 그 이유로 EngineError, 되면 regen.plan."""
        b = self._rewind_backend(sid, "다시 받기")
        p = regen.plan(self.store.events_of(sid, ("user", "text", "turn_end", "regen")), fork=getattr(b, "regen_fork", False))
        if p is None:
            raise EngineError("no_regen", "다시 받을 답이 없어요", 409)
        return p

    def can_edit(self, sid: int) -> bool:
        """이 세션에 내 말 [✎ 수정](LEADER-1228)을 띄우나 — 그리핀 소속·되감는 backend·열린 세션. 답 만드는 중은 따로(앱이 흐리게)."""
        try:
            self._rewind_backend(sid, "수정", busy_check=False)
            return True
        except EngineError:
            return False

    def edit(self, sid: int, seq: int, text: str, files: list[str] | None = None, ooc: str = "", cid: str | None = None) -> dict:
        """내 말 [✎ 수정](LEADER-1228·UX-374, regen.plan_edit): 고른 내 말(seq)부터 뒤 대화(내 말·답 모두)를 지우고 고친 말로 새로 잇는다.
        [다시 받기]와 같은 되감기다 — backend `regen`이 그 말 앞 답 시점에서 잇게 하고(claude 갈라 냄, CLI는 새 대화 + 앞 대화 맥락,
        OpenRouter는 기록 되감기), 대화 기록은 지우지 않고 `regen` 표지로 가린다. 같은 턴으로 함께 갔던 앞 말들은 다시 보낸다.
        답 만드는 중이면 409. files: 새로 맡긴 id 또는 이미 이 세션에 올린 파일 이름(고르기 전 말의 첨부를 그대로 다시 붙임)."""
        if cid and any(e["data"].get("cid") == cid for e in self.store.events_of(sid, ("user",))):
            return {"ok": True, "fork": False}  # 응답을 잃은 앱이 같은 cid로 다시 보냄 — 이미 고쳐 보냈다(LEADER-775와 같다)
        b = self._rewind_backend(sid, "수정")
        ooc = (ooc or "").strip()
        paths = [self._upload_path(sid, f) for f in files or []]
        if not text.strip() and not paths and not ooc:
            raise EngineError("empty", "메시지를 적어 주세요", 400)
        p = regen.plan_edit(self.store.events_of(sid, ("user", "text", "turn_end", "regen")), seq, fork=getattr(b, "regen_fork", False))
        if p is None:
            raise EngineError("no_edit", "이 메시지는 고칠 수 없어요", 409)
        self.suggestions.pop(sid, None)
        context = b.regen(self, sid, p)  # 새 대화에 붙일 앞 대화 맥락(없으면 "")
        self._branch_done(sid)
        self.emit(sid, None, "regen", {"after": p["after"], "fork": p["at"], "edit": seq})
        data = {"text": text, "queued": False, **({"cid": cid} if cid else {}), **({"ooc": ooc} if ooc else {})}
        if paths:
            data["files"] = [{"name": x.name.split("-", 1)[-1], "path": str(x)} for x in paths]
        self.emit(sid, None, "user", data)
        prompt, sent = self._resend(sid, b, [*p["messages"], data])
        self.enqueue(sid, f"{context}\n\n{prompt}" if context else prompt, sent)
        return {"ok": True, "fork": bool(p["at"])}

    def _branch_done(self, sid: int) -> None:
        """갈라 낸 롤플레이(DV-14883)에서 첫 턴 전에 [다시 받기]·[✎ 수정]을 했다 — 그 맥락이 옮겨 적은 대화를 이미 담으니 표시를 거둔다."""
        if self._session(sid)["recover_pending"] == rpsave.BRANCHED:
            self.store.update_session(sid, recover_pending=0)

    def _resend(self, sid: int, b: Backend, messages: list[dict]) -> tuple[str, list[Path]]:
        """대화 줄 `user` data들 → 한 턴으로 다시 보낼 글과 붙일 파일(보내기와 같은 꼴 — OOC 지시 머리 포함)."""
        parts, paths = [], []
        for m in messages:
            ps = [x for f in m.get("files") or [] if f.get("path") and (x := Path(f["path"])).is_file()]
            said = agent_refs(sid, m.get("text") or "")
            if m.get("ooc"):
                said = f"{OOC_HEAD}\n{m['ooc']}" + (f"\n\n{OOC_SAID}\n{said}" if said.strip() else "")
            parts.append(b.message(said, ps))
            paths += ps
        return b.joiner.join(parts), paths

    def can_regenerate(self, sid: int) -> bool:
        try:
            self._regen_plan(sid)
            return True
        except EngineError:
            return False

    def regenerate(self, sid: int) -> dict:
        """[다시 받기](LEADER-641, regen.py): 마지막 질문을 다시 보낸다. 흐름은 모든 backend가 같고, 다음 턴을 어디서 이을지만
        backend의 `regen`이 정한다(LEADER-642 — claude는 앞 답에서 갈라 냄, CLI 에이전트는 새 대화 + 앞 대화 맥락, OpenRouter는 기록 되감기).
        옛 답은 지우지 않고 `regen` 표지로 가린다. 도는 중·줄 선 메시지가 있으면 409."""
        b = BACKENDS[self._session(sid)["backend"]]
        p = self._regen_plan(sid)
        context = b.regen(self, sid, p)  # 새 대화에 붙일 앞 대화 맥락(없으면 "")
        self._branch_done(sid)
        self.emit(sid, None, "regen", {"after": p["after"], "fork": p["at"]})
        prompt, paths = self._resend(sid, b, p["messages"])
        self.enqueue(sid, f"{context}\n\n{prompt}" if context else prompt, paths)
        return {"ok": True, "fork": bool(p["at"])}

    def enqueue(self, sid: int, prompt: str, paths: list[Path] | None = None) -> bool:
        """턴 대기열에 넣는다(말풍선 없이 — tf 깨우기도 이 길). 도는 턴이 있으면 끝난 뒤 이어 붙여 한 턴으로(7.4).
        답 끝인 턴이면 대기열 대신 그 프로세스 stdin에 바로 쓴다(AR-35 4.4) — 그러면 False(쌓지 않음)."""
        if (turn := self._answered_turn(sid, prompt)) is not None:
            self._inject(turn, prompt)
            return False
        busy = sid in self.tasks and not self.tasks[sid].done()
        self.pending.setdefault(sid, []).append(prompt)
        self.pending_files.setdefault(sid, []).extend(paths or [])
        if not busy:
            self.tasks[sid] = asyncio.get_running_loop().create_task(self._consume(sid))
        return busy

    async def stop(self, sid: int) -> None:
        b = self.backend(sid)
        self._drop_waiting(sid, "중지해")
        dropped = len(self.pending.pop(sid, []))
        self.pending_files.pop(sid, None)
        if dropped:
            self.emit(sid, None, "notice", {"text": f"보내지 않은 메시지 {dropped}개를 취소했어요", "cancelled": dropped})
        turn = self.turns.get(sid)
        if turn is not None:
            turn.abandoned = True  # 먼저 표시하고 죽인다
            if turn.shell:  # `!` 명령: 결과 줄이 "중지했어요"를 보인다
                await self._kill(turn)
                return
            self._expire_asks(sid)
            await b.interrupt(self, turn)
            self.emit(sid, turn.id, "notice", {"text": "중지했어요"})

    async def close(self, sid: int, remove_worktree: bool = False) -> dict:
        """보관(DV-437): 턴을 멈추고 closed로. remove_worktree면 worktree를 지운다 — 커밋 안 한 변경이 있으면 남긴다."""
        await self.stop(sid)
        task = self.tasks.get(sid)
        if task is not None and not task.done():
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(asyncio.shield(task), 10)
        await self.previews.close_session(sid)  # 미리보기를 닫고 그 개발 서버도 끈다(LEADER-1472 — nohup 서버는 세션을 닫아도 남는다)
        removed = remove_worktree and await self._remove_worktree(sid)
        self._state(sid, "closed")
        await self.backend(sid).teardown(self, sid)
        return {"worktree_removed": bool(removed)}

    def worktree_info(self, sid: int) -> dict:
        """보관 전 확인: worktree 경로·브랜치 · 커밋 안 한 변경(`git status --porcelain` 줄, changes_count None = 확인 못 함)
        · 레포 HEAD에 없는 커밋 수(ahead). worktree가 없으면 path None."""
        return workspace.worktree_status(*self._worktree_of(sid))

    def _worktree_of(self, sid: int) -> tuple[str | None, str, str | None]:
        """worktree_status에 넘길 값(worktree 경로 · 레포 폴더 · 브랜치)."""
        s = self._session(sid)
        return s["worktree_path"], (self.store.repo(s["repo_id"]) or {}).get("path") or "", s["branch"]

    async def _remove_worktree(self, sid: int) -> bool:
        path, repo_path, branch = self._worktree_of(sid)
        info = await asyncio.to_thread(workspace.worktree_status, path, repo_path, branch)
        if not info["path"]:
            return False
        if info["changes_count"] != 0:
            why = (f"커밋하지 않은 변경 {info['changes_count']}개가 있어" if info["changes_count"]
                   else "변경이 있는지 확인하지 못해")
            self.emit(sid, None, "notice", {"text": f"{why} worktree `{info['path']}`는 남겼어요"})
            return False
        code, err = await asyncio.to_thread(workspace.remove_worktree, repo_path or info["path"], info["path"])
        if code:
            self.emit(sid, None, "notice", {"text": f"worktree를 지우지 못해 남겼어요: {err[:200]}"})
            return False
        self.store.update_session(sid, workspace="none", worktree_path=None)  # branch 칸은 남긴다 — 다시 열면 그 브랜치로
        self.emit(sid, None, "notice", {"text": f"worktree를 지웠어요. 브랜치 `{info['branch']}`와 커밋은 남아 있어요"})
        return True

    def reopen(self, sid: int) -> dict:
        """보관함에서 다시 열기(DV-437). 다음 첫 턴에 안내를 붙여 --resume, 빈손이면 지난 대화를 맥락으로 새 대화."""
        s = self._session(sid)
        if s["status"] != "closed":
            raise EngineError("not_closed", "보관한 세션이 아니에요", 409)
        if s["worktree_path"] and not Path(s["worktree_path"]).is_dir():  # 바깥에서 지워졌으면 레포 폴더로
            self.store.update_session(sid, workspace="none", worktree_path=None)
            s = self.store.session(sid)
        self.store.update_session(sid, recover_pending=REOPENED)
        if self.scoped(s):  # 레포·worktree가 없는 소속 세션(#571)
            where = "이어서 물어봐요"
        elif s["worktree_path"]:
            where = f"worktree `{s['worktree_path']}`에서 이어 가요"
        elif s["workspace"] == "none" and s["branch"] and self._bound(s):  # grok 등: 대화가 그 worktree에 묶여 있어 다시 만든다
            where = f"다음 턴에 남겨 둔 브랜치 `{s['branch']}`로 worktree를 다시 만들어 이어 가요"
        elif s["workspace"] == "none" and s["branch"]:
            where = (f"worktree를 지운 세션이라 레포 폴더에서 이어 가요. 입력창 브랜치 칩의 [새 worktree 만들기]"
                     f"(strict 레포는 첫 파일 쓰기 때 저절로)로 남겨 둔 브랜치 `{s['branch']}`에 다시 붙여요")
        else:
            where = "레포 폴더에서 이어 가요"
        self.emit(sid, None, "notice", {"text": f"보관함에서 다시 열었어요. {where}", "reopened": True})
        self._state(sid, "idle")
        return self.summary(self.store.session(sid))

    def _history(self, sid: int, before: int | None = None, who: str = "Claude", note: str = "") -> str:
        """마지막으로 다시 연 자리 앞의 지난 대화(집주인·Claude 글) — 새 대화에 맥락으로 붙인다.
        before: [다시 받기](LEADER-642)가 다시 보낼 첫 질문 seq — 그 앞 대화 전부(다시 연 자리와 상관없이), who는 답한 backend 이름.
        note: 맥락 머리 글(없으면 다시 엶·다시 받기 글) — 갈라 낸 롤플레이(DV-14883)가 제 글을 준다."""
        evs = regen.shown(self.store.session_events(sid, None, 400))  # [다시 받기]로 바뀐 옛 답은 빼고
        if before is None:
            cut = max((i for i, e in enumerate(evs) if e["kind"] == "notice" and e["data"].get("reopened")), default=len(evs))
            evs, note = evs[:cut], note or HISTORY_NOTE
        else:
            evs, note = [e for e in evs if e["seq"] < before], note or REGEN_NOTE.format(who=who)
        lines = [f"[{'집주인' if e['kind'] == 'user' else who}] {agent_refs(sid, e['data']['text'].strip())}"
                 for e in evs if e["kind"] in ("user", "text") and (e["data"].get("text") or "").strip()]
        body = "\n\n".join(lines)[-HISTORY_MAX:]
        return f"{note}\n<지난 대화>\n{body}\n</지난 대화>" if body else ""

    # ── 파일 (P3) — 폴더·검사는 files.FileStore, 여기는 세션을 보고 넘기는 facade ──
    def uploads_dir(self, sid: int) -> Path:
        return self.files.uploads_dir(sid)

    def outbox_dir(self, sid: int) -> Path:
        return self.files.outbox_dir(sid)

    def upload(self, sid: int, name: str, data: bytes) -> dict:
        """집주인이 올린 파일을 세션 업로드 폴더에 둔다. 턴에는 send_message(files=)로 경로를 알린다."""
        s = self._session(sid)
        if s["status"] == "closed":
            raise EngineError("closed", "끝난 세션이에요", 409)
        if self.scoped(s):  # 첨부 칸이 없는 소속(#571 3단계)
            raise EngineError("bad_option", "이 대화는 파일을 받지 않아요", 400)
        return self.files.save(sid, name, data)

    def stage(self, name: str, data: bytes, size: int | None = None) -> dict:
        return self.files.stage(name, data, size)

    def append(self, file_id: str, data: bytes) -> dict:
        return self.files.append(file_id, data)

    def _staged_path(self, file_id: str) -> Path:
        return self.files.staged(file_id)

    def _upload_path(self, sid: int, file_id: str) -> Path:
        return self.files.take(sid, file_id)

    def file_path(self, sid: int, raw: str) -> Path:
        """세션 레포·worktree·업로드·보낸 파일 폴더 안의 파일만(files.readable). 상대 경로는 작업 폴더 기준."""
        s = self._session(sid)
        repo = self.store.repo(s["repo_id"]) or {}
        if self.scoped(s):  # 소속 세션(#571): 레포 대신 하네스 실행 위치(모듈 홈) — 대화가 읽은 파일을 집주인이 연다
            repo = {"path": (self.harnesses.get(sid) or {}).get("cwd")}
        # 홈 자체·~/srv·비밀 폴더를 레포로 쓰는 세션(#825 전에 등록됐거나 하네스 위치)은 그 레포 안 파일을 주지 않는다
        own = repo.get("path")
        if own and filestore.repo_refusal(Path(own).resolve(), self.cfg.repo_root, self.cfg.forbidden_roots, self.cfg.protected_dirs):
            own = None
        trusted = [self.uploads_dir(sid), self.outbox_dir(sid)]
        roots = [Path(r) for r in (own, s["worktree_path"]) if r] + trusted
        base = s["worktree_path"] if s["workspace"] == "worktree" and s["worktree_path"] else repo.get("path") or "/"
        return filestore.readable(roots, base, raw, self.cfg.protected_dirs, trusted)

    def rename(self, sid: int, title: str, by: str) -> dict:
        """제목 바꾸기(LEADER-581) — 앱 [⋮] '제목 바꾸기'와 세션 워커 스킬 moonlet-rename이 같이 쓴다.
        보관한 세션도 바꿀 수 있다. 대화에 안내 한 줄을 남긴다(이벤트라 목록·대화가 다시 그려진다)."""
        s = self._session(sid)
        title = " ".join(str(title or "").split())[:TITLE_MAX]
        if not title:
            raise EngineError("empty", "제목을 적어 주세요", 400)
        if title != s["title"]:
            self.store.set_title(sid, title)
            self.emit(sid, None, "notice", {"text": f"{by} 제목을 '{title}'(으)로 바꿨어요", "title": title})
        return self.summary(self.store.session(sid))

    def _owner_titled(self, sid: int) -> bool:
        """집주인이 앱에서 제목을 고친 적 있나 — 있으면 워커가 제목을 덮어쓰지 않는다(LEADER-774)."""
        return any(e["data"].get("title") and str(e["data"].get("text", "")).startswith(OWNER_TITLE)
                   for e in self.store.events_of(sid, ("notice",)))

    def _title_note(self, sid: int) -> str:
        """이번 에이전트 턴이 제목 점검 턴이면 붙일 안내, 아니면 "". 턴 수는 끝난 턴(turn_end) 수 + 1 — DB에 남아 재개·재시작에도 이어 센다."""
        n = len(self.store.events_of(sid, ("turn_end",))) + 1
        if not title_check_turn(n) or self._owner_titled(sid):
            return ""
        return TITLE_NOTE.format(title=self._session(sid)["title"])

    def set_options(self, sid: int, fields: dict) -> dict:
        """model·effort 바꾸기(P2). 빈 글은 기본값(옵션 안 붙임). 지금 도는 턴은 그대로, 다음 턴부터."""
        s = self._session(sid)
        if s["status"] == "closed":
            raise EngineError("closed", "끝난 세션이에요", 409)
        if self.scoped(s) and not profile.of(s["scope"]).switchable:  # tf 모듈 대화는 모듈 agent.toml 모델 그대로
            raise EngineError("bad_option", "이 대화는 모델을 바꿀 수 없어요", 400)
        b = BACKENDS[s["backend"]]
        for k in fields:
            if k not in b.options:
                raise EngineError("bad_option", f"{b.label} 세션은 {k}를 받지 않아요", 400)
        if fields.get("effort") and "model" not in fields and "model" in b.options:
            fields = {**fields, "model": s["model"]}  # 노력만 바꿔도 지금 모델이 받는 단계인지 본다(바뀌지 않으니 changed에 안 든다)
        fields = b.check(self, fields)  # 노력 단계는 backend마다 다르다(claude EFFORTS · Codex 모델 목록, DV-608)
        changed = {k: (v or None) for k, v in fields.items() if (v or None) != s[k]}
        if changed:
            cols = {k: v for k, v in changed.items() if k != "system_prompt"}
            self.store.update_session(sid, **cols)
            if "system_prompt" in changed:  # 세션 backend 표에 있다
                self.store.set_system_prompt(sid, changed["system_prompt"])
            s = self.store.session(sid)
            parts = [f"{k} {s[k] or '기본'}" for k in ("model", "effort") if k in b.options]
            if "system_prompt" in changed:
                parts.append("시스템 프롬프트 " + ("바꿈" if changed["system_prompt"] else "기본"))
            self.emit(sid, None, "notice", {"text": f"다음 턴부터 {' · '.join(parts)}(으)로 해요", "options": changed})
        return self.summary(s)

    def answer(self, ask_id: int, choice: str) -> dict:
        ask = self.store.ask(ask_id)
        if ask is None:
            raise EngineError("not_found", "그런 질문이 없어요", 404)
        if ask["status"] != "open":
            raise EngineError("closed", "이미 답했거나 시간이 지난 질문이에요", 409)
        allowed = ask["payload"].get("choices") or []
        if allowed and choice not in allowed and not ask["payload"].get("free"):
            raise EngineError("bad_choice", "고를 수 없는 답이에요", 400)
        self.store.close_ask(ask_id, "answered", choice)
        self.emit(ask["session_id"], ask["turn_id"], "answer", {"ask": ask_id, "choice": choice})
        fut = self.waiters.get(ask_id)
        if fut is not None and not fut.done():
            fut.set_result(choice)
        return self.store.ask(ask_id)

    def dismiss(self, ask_id: int) -> dict:
        """[X] 답하지 않음(issue #621): 10분 무응답과 같은 결과 — 선택지는 "답하지 않았다", 허락은 거부."""
        ask = self.store.ask(ask_id)
        if ask is None:
            raise EngineError("not_found", "그런 질문이 없어요", 404)
        if ask["status"] != "open":
            raise EngineError("closed", "이미 답했거나 시간이 지난 질문이에요", 409)
        self.store.close_ask(ask_id, "dismissed", None)
        self.emit(ask["session_id"], ask["turn_id"], "answer", {"ask": ask_id, "choice": None, "dismissed": True})
        fut = self.waiters.get(ask_id)
        if fut is not None and not fut.done():
            fut.set_result(None)
        return self.store.ask(ask_id)

    def _expire_asks(self, sid: int) -> None:
        for ask in self.store.open_asks(sid):
            self.store.close_ask(ask["id"], "expired", None)
            fut = self.waiters.get(ask["id"])
            if fut is not None and not fut.done():
                fut.set_result(None)

    # ── 턴 돌리기 ──
    async def _consume(self, sid: int) -> None:
        try:
            b = self.backend(sid)
            while self.pending.get(sid) or self.waiting.get(sid):
                self._release(sid)
                if (cmd := self._take_shell(sid)) is not None:  # `!` 명령은 자리 없이 바로, 줄 선 차례대로
                    await self._shell(sid, cmd)
                    continue
                if sid not in self.turns:
                    self._state(sid, "queued")
                # 동시 실행 자리는 맥에서 도는 코딩 에이전트만 쓴다(AR-34 4.1)
                async with self.sem if b.agent else contextlib.nullcontext():
                    self._release(sid)  # 앞 턴이 끝났다 — 대기 말풍선을 대화에 넣고 이번 턴에 싣는다
                    msgs = self.pending.pop(sid, [])
                    cut = next((i for i, m in enumerate(msgs) if isinstance(m, bang.Command)), len(msgs))
                    if msgs[cut:]:  # `!` 명령 앞 메시지까지만 이번 턴에 — 명령과 그 뒤는 다음 차례
                        self.pending[sid] = msgs[cut:]
                    msgs = msgs[:cut]
                    if not msgs:
                        continue
                    files = self.pending_files.pop(sid, [])
                    prompt = b.joiner.join(msgs)
                    if notes := self.shell_notes.pop(sid, None):  # 앞서 돌린 `!` 명령 결과를 이 턴 앞에(LEADER-740)
                        prompt = "\n\n".join([bang.NOTE, *notes, prompt])
                    # 스킬을 쓰는 코딩 에이전트만(claude·codex·grok·kimi·opencode) — 스킬이 없는 소속 세션(#571)은 빼고
                    if b.agent and self.scope_of(sid) == GRIFFIN and (note := self._title_note(sid)):
                        prompt = f"{prompt}\n\n{note}"
                    await b.run_turn(self, sid, prompt, files)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # 한 세션의 실패가 엔진을 멈추지 않게
            log.exception("세션 %s 턴 실패", sid)
            self.emit(sid, None, "notice", {"text": f"턴을 돌리지 못했어요: {e}"})
        finally:
            self.tasks.pop(sid, None)
            s = None if self.closing else self.store.session(sid)
            if s and s["status"] in ("running", "queued"):
                self._state(sid, "idle")

    def _take_shell(self, sid: int) -> "bang.Command | None":
        msgs = self.pending.get(sid) or []
        if msgs and isinstance(msgs[0], bang.Command):
            cmd = msgs.pop(0)
            if not msgs:
                self.pending.pop(sid, None)
            return cmd
        return None

    async def _shell(self, sid: int, cmd: str) -> None:
        """`! 명령` 하나(bang.py): 작업 폴더에서 돌리고 shell 이벤트를 남긴다. 결과는 다음 에이전트 턴 앞에 붙는다.
        턴 기록(cc_turns)은 남기되 turn_end는 내지 않는다 — 에이전트 답이 아니라 [복사]·[다시 받기]·푸시가 붙지 않는다."""
        s = self._session(sid)
        turn = Turn(self.store.add_turn(sid), sid, shell=True)
        self.turns[sid] = turn
        self.suggestions.pop(sid, None)
        self._state(sid, "running", turn.id)
        try:
            d = await bang.run(self, turn, cmd, self.workdir(s) or str(Path.home()), self.cfg.shell_timeout)
            self.store.end_turn(turn.id, "ok" if d["exit_code"] == 0 else d["status"] if d["status"] != "done" else "error",
                                duration_ms=d["duration_ms"], abandoned=turn.abandoned)
            if self.closing:
                return
            self.shell_notes.setdefault(sid, []).append(bang.note(d))
            self.emit(sid, turn.id, "shell", {k: v for k, v in d.items() if k not in ("stdout", "stderr")})
        finally:
            self.turns.pop(sid, None)
            if not self.closing:
                self._live(sid, force=True)

    async def _turn(self, sid: int, prompt: str) -> None:
        s = self._session(sid)
        recover = s["recover_pending"]
        if recover == REOPENED:
            repo = self.store.repo(s["repo_id"]) or {}
            prompt = f"{REOPEN_NOTE.format(cwd=s['worktree_path'] or repo.get('path', ''))}\n\n{prompt}"
        elif recover == rpsave.BRANCHED:  # 갈라 낸 롤플레이 첫 턴(DV-14883): 옮겨 적은 대화를 맥락으로 — [다시 받기]와 같은 꼴
            if context := rpsave.branch_context(self, sid):
                prompt = f"{context}\n\n{prompt}"
        elif recover:
            prompt = f"{RECOVER_NOTE}\n\n{prompt}"
        if notes := self.bg_notes.pop(sid, None):
            prompt = "\n".join([*notes, "", prompt])
        turn = Turn(self.store.add_turn(sid), sid)
        self.turns[sid] = turn
        self.suggestions.pop(sid, None)  # 새 턴 — 앞 턴 추천은 지운다(이 턴 뒤 추천이 다시 채운다)
        self._state(sid, "running", turn.id)
        resume = bool(s["started"])
        may_retry = bool(recover) and recover != rpsave.BRANCHED  # 갈라 낸 롤플레이는 붙을 앞 대화가 없다(새 대화로 시작)
        turn.fork = self.forks.pop(sid, None)
        try:
            while True:
                outcome = await self._drive(turn, prompt, resume, may_retry)
                turn.fork = None  # 갈라 내기는 첫 실행 한 번 — 그 뒤(worktree로 옮겨 다시 돌기 등)는 갈라 낸 새 대화를 잇는다
                if outcome == "promote":
                    await self._make_worktree(sid, turn.id)
                    turn.promote, turn.text, turn.tool = False, "", None
                    resume = bool(self.store.session(sid)["started"])
                    continue
                if outcome == "retry_fresh":
                    self.store.update_session(sid, claude_name=f"moonlet-{sid}-{turn.id}", started=0, claude_session_id=None)
                    history = self._history(sid) if recover == REOPENED else ""
                    if history:
                        prompt = f"{history}\n\n{prompt}"
                    self.emit(sid, turn.id, "notice", {"text": "이전 대화에 다시 붙지 못해 새 대화로 이어서 해요"
                                                       + (" — 지난 대화를 맥락으로 붙였어요" if history else "")})
                    resume, may_retry = False, False
                    continue
                break
            if outcome != "abandoned":
                self.store.update_session(sid, recover_pending=0)
        finally:
            self.turns.pop(sid, None)
            if not self.closing:
                self._live(sid, force=True)

    def _argv(self, s: dict, resume: bool, fork: tuple[str, str] | None = None) -> list[str]:
        """한 턴의 claude argv — 그리핀 프로필(profile.py)을 읽는다. 순서·덮어쓰기는 Ikran `ClaudeRunner.build_argv`와 같다(DV-436).
        매 턴 부르므로 사용자 파일이 바로 반영된다."""
        p = profile.PROFILES[GRIFFIN]
        argv = [
            *shlex.split(self.cfg.claude_bin), "-p",
            "--output-format", "stream-json", "--input-format", "stream-json",
            "--verbose", "--include-partial-messages",
            "--replay-user-messages",  # stdin에 쓴 메시지를 집어 들 때 되울린다 — 답 끝에 바로 넣은 메시지의 답 세기(AR-35 4.4)
            PROMPT_SUGGESTIONS,
            "--permission-mode", p.permission,
        ]
        allowed = list(p.tools)  # tf 보내기·답은 집주인이 대화에서 확인한 말(owner_said)이 있어야 나간다(LEADER-753·769)
        if s["model"]:
            argv += ["--model", s["model"]]
        elif resume or fork:
            # 이어 가는 대화에 --model이 없으면 CLI는 그 대화가 마지막에 쓴 모델을 지킨다 — 새 모델이 나와도 옛 모델에 머문다(DV-22220).
            argv += ["--model", "default"]
        if s["effort"]:
            argv += ["--effort", s["effort"]]
            if s["effort"] == "ultracode":
                # 헤드리스 -p에서는 Workflow가 "실행 전 검토" 확인에 걸려 조용히 안 돈다 — Workflow만 미리 허용한다.
                # 워크플로 안 하위 작업의 위험한 도구는 여전히 PreToolUse 훅·승인 MCP를 거친다.
                allowed.append("Workflow")
        argv += ["--allowedTools", ",".join(allowed), "--settings", str(self.settings_file)]
        w = self.cfg.worker
        for d in worker.plugin_dirs(w) if p.skills else []:
            argv += ["--plugin-dir", d]
        engine_mcp = [str(self._mcp_file(m)) for m in p.servers()]  # 엔진 것(승인·tf)이 늘 앞
        configs = engine_mcp + (worker.mcp_configs(self.mcp_file, w)[1:] if p.user_mcp else [])
        for m in configs:  # --strict-mcp-config 없음(isolated 아님): 레포 .mcp.json도 함께 붙는다
            argv += ["--mcp-config", m]
        argv += ["--permission-prompt-tool", "mcp__moonlet__approve",  # 그 도구의 서버를 등록한 뒤에 지정한다
                 "--append-system-prompt", profile.context(p, w) + (f"\n\n{FOLDER_NOTE}" if s.get("workspace") == "folder" else "")]
        if self.uploads_dir(s["id"]).is_dir():  # 올린 파일을 읽을 때 승인 카드가 뜨지 않게(작업 폴더 밖이라서)
            argv += ["--add-dir", str(self.uploads_dir(s["id"]))]
        if fork:  # [다시 받기]: 그 답까지만 이어 새 대화로 갈라 낸다(LEADER-641). 새 ID는 turn_start에서 이 세션에 잇는다
            argv += ["--resume", fork[0], "--resume-session-at", fork[1], "--fork-session"]
        else:
            argv += ["--resume", s["claude_name"]] if resume else ["--name", s["claude_name"]]
        return argv

    def _read_argv(self, s: dict, h: dict, resume: bool) -> list[str]:
        """griffin 밖 소속 세션(#571 3단계)의 한 턴 argv — 그 소속 프로필(profile.py)에 서버 하네스(프롬프트·모델·도구)를 채워 만든다.
        읽기 전용 권한은 엔진이 고정한다: `--restricted`(명령 실행 도구를 빼고 파일 도구를 실행 위치 안으로) · 보이는 CLI 도구는 READ_TOOLS 안 ·
        묻는 권한은 모두 거절(dontAsk) · 격리(설정·스킬·슬래시 명령·훅을 읽지 않음, --strict-mcp-config). 맥락은 공통 층 + 하네스 프롬프트.
        대화는 그리핀처럼 `--name`/`--resume`으로 이어 간다(지난 대화를 글로 붙이지 않는다).
        엔진 MCP는 프로필 mcp 중 하네스가 그 서버 도구를 실은 것만 붙인다(노바 = `moonlet_nova`, 그리핀 팩은 `moonlet_tf`도 —
        _check_harness가 소속·대상으로 허락). 모델·노력은 대화에서 고르는 프로필(노바)이면 세션 값(LEADER-934)."""
        p = profile.of(s.get("scope")).with_harness(h, s)
        builtin = [t for t in p.tools if t in READ_TOOLS + profile.WEB_TOOLS]  # 웹은 _check_harness가 주식 대상에만 허락한다
        argv = [
            *shlex.split(self.cfg.claude_bin), "-p",
            "--output-format", "stream-json", "--input-format", "stream-json",
            "--verbose", "--include-partial-messages", "--replay-user-messages", PROMPT_SUGGESTIONS,
            "--restricted", "--tools", ",".join(builtin),  # 빈 글 = 내장 도구 모두 끔(도구 없는 하네스, #772)
            *(["--allowedTools", ",".join(p.tools)] if p.tools else []),
            "--permission-mode", p.permission, "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
            "--append-system-prompt", profile.context(p, self.cfg.worker),
        ]
        for m in p.servers():
            argv += ["--mcp-config", str(self._mcp_file(m))]
        if p.model:
            argv += ["--model", p.model]
        if p.effort:
            argv += ["--effort", p.effort]
        return argv + (["--resume", s["claude_name"]] if resume else ["--name", s["claude_name"]])

    def _turn_env(self, p: profile.AgentProfile, sid: int, turn_id: int, extra: dict) -> dict:
        """한 턴 env: 물려받은 env(CLAUDE*·ANTHROPIC* 뺌) + 프로필 env 칸의 엔진 창구 값만. 격리 프로필은 물려받은
        엔진 창구(MOONLET_CC_*)·tf(TF_*) env를 먼저 뺀다 — 하네스 소속은 env 칸이 비어 하나도 받지 않는다."""
        base = dict(os.environ)
        if p.isolated:
            base = {k: v for k, v in base.items() if not k.startswith(profile.ISOLATED_ENV_DROP)}
        values = {"MOONLET_CC_URL": f"http://127.0.0.1:{self.cfg.port}", "MOONLET_CC_HOOK_TOKEN": self.hook_token,
                  "MOONLET_CC_SESSION": str(sid), "MOONLET_CC_TURN": str(turn_id), **extra}
        return build_env(base, {k: values[k] for k in p.env})

    def engine_servers(self, names: tuple[str, ...]) -> dict[str, dict]:
        """엔진 MCP 서버 이름 → 띄울 꼴({command, args, env}). claude는 start()가 쓴 `--mcp-config` 파일로,
        다른 백엔드는 각자 설정 꼴로 받는다(노바 턴은 프로필 servers()만 — #733)."""
        out = mcp_servers(tuple(n for n in names if n != NOVA_SERVER))
        if NOVA_SERVER in names:
            out[NOVA_SERVER] = {"command": sys.executable, "args": ["-m", "moonlet_server.ccengine.nova_mcp"],
                                "env": {"PYTHONPATH": str(SERVER_DIR), "MOONLET_NOVA_DB": str(self.cfg.data_dir / "engine.db")}}  # 경로만
        return {n: out[n] for n in names}

    def _mcp_file(self, server: str) -> Path:
        """엔진 MCP 서버 하나의 `--mcp-config` 파일(start()가 쓴다)."""
        return {"moonlet": self.mcp_file, "moonlet_tf": self.tf_mcp_file, NOVA_SERVER: self.nova_mcp_file,
                "moonlet_news": self.news_mcp_file, "moonlet_calc": self.calc_mcp_file,
                "moonlet_stock": self.stock_mcp_file, "moonlet_rp": self.rp_mcp_file, "moonlet_ui": self.ui_mcp_file,
                "moonlet_share": self.share_mcp_file, "moonlet_people": self.people_mcp_file,
                "moonlet_cooking": self.cooking_mcp_file, "moonlet_files": self.files_mcp_file,
                "moonlet_preview": self.preview_mcp_file}[server]

    async def _drive(self, turn: Turn, prompt: str, resume: bool, may_retry: bool) -> str:
        sid = turn.session_id
        s = self._session(sid)
        if self.scoped(s):  # 서버 플러그인의 읽기 전용 하네스
            h = self.harnesses.get(sid)
            if h is None:
                self._end(turn, {"status": "error", "error": NO_HARNESS})
                return "done"
            cwd, argv = h["cwd"], self._read_argv(s, h, resume)
            # 창구 env(MCP_ENV 넷)는 tf 도구를 실은 노바 턴에만 — 격리 프로필이라 물려받은 MOONLET_CC_*·TF_*는 먼저 빠진다
            env = self._turn_env(profile.of(s["scope"]).with_harness(h, s), sid, turn.id, {})
        else:
            repo = self.store.repo(s["repo_id"])
            cwd = s["worktree_path"] if s["workspace"] == "worktree" and s["worktree_path"] else repo["path"]
            env = self._turn_env(profile.PROFILES[GRIFFIN], sid, turn.id, {
                "MOONLET_CC_PROTECTED": os.pathsep.join(str(p) for p in self.cfg.protected_dirs),
                "MOONLET_CC_TOOL": str(worker.TOOL),  # 스킬이 부르는 CLI
                # 훅이 셸 tf 지시를 막는 폴더: moonlet tf와 그 레포의 worktree만(LEADER-688 — 다른 인스턴스는 막지 않는다)
                "MOONLET_CC_TF_GUARD": os.pathsep.join(tf_guards(str(self.cfg.tf_state_dir.parent), repo["path"], cwd)),
            })
            argv = self._argv(s, resume, turn.fork)
        # 물려받은 CLAUDE*는 위에서 모두 뺐다. 자동 실행용 1년 토큰만 파일에서 읽어 claude 턴에 넣는다(UP-379 가) — 없으면 키체인 사본
        env.update(claude_token.env(self.cfg.claude_token_file))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=cwd, env=env, start_new_session=True, limit=_STDOUT_LIMIT,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        except OSError as e:
            self._end(turn, {"status": "error", "error": f"claude를 띄우지 못했어요: {e}"})
            return "done"
        turn.proc = proc
        turn.jobs.clear()
        turn.ended_jobs.clear()
        turn.answered_at = None
        turn.unechoed, turn.echo_wait = (1 if expects_echo(prompt) else 0), None  # 첫 메시지도 되울림을 센다(Ikran)
        line = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": prompt}]}}
        # stdin은 열어 둔다: claude는 stdin이 닫히면 result 뒤에 끝나 백그라운드 워크플로도 같이 끊긴다.
        # 남은 하위 작업이 없고 쓴 메시지가 모두 되울린 result가 오면 그때 닫아 끝나게 한다(Ikran 워크플로 기다리기).
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            proc.stdin.write((json.dumps(line, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()
        stderr = bytearray()

        async def read_err():
            async for chunk in proc.stderr:
                if len(stderr) < 8000:
                    stderr.extend(chunk)

        err_task = asyncio.create_task(read_err())
        got_text, result = False, None

        async def read_out():
            nonlocal got_text, result
            async for raw in proc.stdout:
                turn.last_out = time.time()
                if turn.abandoned or turn.promote:
                    continue  # 버린 턴의 남은 줄은 저장하지 않는다
                for kind, data in parse_line(raw.decode("utf-8", "replace")):
                    if kind == "delta":
                        turn.text += data["text"]
                        self._live(sid)
                    elif kind == "subagent":
                        turn.subagents += 1
                        self._live(sid)
                    elif kind == "context":
                        turn.context_tokens = data["tokens"]
                    elif kind == "compacted":
                        turn.context_tokens = None
                    elif kind == "task":
                        if data["id"] in turn.ended_jobs:
                            continue  # 이미 끝난 작업의 둘째 끝 줄·늦은 진행 줄 — 표시를 지우거나 작업을 되살리지 않는다
                        if data["done"]:
                            turn.ended_jobs.add(data["id"])
                            job = turn.jobs.pop(data["id"], None)
                            turn.stopped_last = bool(job and job.stopping)
                            if job and job.why:
                                self.emit(sid, turn.id, "notice", {"text": f"{job.what}이 {job.why} 멈췄어요", "job": job.id})
                        elif data["id"] not in turn.jobs:
                            turn.jobs[data["id"]] = job_of(data, turn.tool_labels)
                        self._live(sid, force=turn.answered_at is not None)
                    elif kind == "control":
                        if not data["ok"]:
                            turn.control_errors[data["request_id"]] = data["error"] or "거절됨"
                    elif kind == "echo":
                        turn.unechoed, turn.echo_wait = max(0, turn.unechoed - 1), None
                    elif kind == "suggestion":  # 입력어 추천 — 대화 줄에 남기지 않고 마지막 하나만(LEADER-973)
                        self.suggestions[sid] = data["text"]
                        self._live(sid, force=True)
                    elif kind == "turn_end":
                        result = {**data, "context_tokens": turn.context_tokens}  # 워크플로가 끝나 다시 오면 그 result가 이긴다
                        turn.last_result = result
                        if turn.unechoed:  # 바로 넣은 메시지가 아직 안 집혔다 — 이 result는 그 앞의 몫(4.4)
                            turn.echo_wait = turn.echo_wait or time.time()
                        else:
                            self._settle(turn, result)
                    else:
                        if kind == "turn_start":
                            fields = {"started": 1, "claude_session_id": data.get("claude_session_id")}
                            if turn.fork and data.get("claude_session_id"):
                                fields["claude_name"] = data["claude_session_id"]  # 갈라 낸 새 대화 — 다음 턴부터 `--resume <새 ID>`
                            self.store.update_session(sid, **fields)
                            # 이 턴에 넘긴 --model("" = 기본) — init의 model은 그것이 풀린 실제 모델(LEADER-702)
                            data = {**data, "asked": s["model"] or ""}
                        elif kind == "text":
                            got_text, turn.text = True, ""
                        elif kind == "tool":
                            turn.tool = data["name"]
                            if data.get("id"):
                                turn.tool_labels[data["id"]] = data.get("summary") or data["name"]
                        elif kind == "tool_result":
                            turn.tool = None
                        elif kind == "todos":
                            turn.todos = data["items"]
                        self.emit(sid, turn.id, kind, data)

        timed_out = False
        remaining = max(1.0, self.cfg.turn_timeout - (time.time() - turn.started))
        watch = asyncio.create_task(self._watch_jobs(turn))
        try:
            await asyncio.wait_for(read_out(), remaining)
        except TimeoutError:
            timed_out = True
            await self._kill(turn)
        finally:
            watch.cancel()
        code = await proc.wait()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(err_task, 2)
        turn.proc = None

        if turn.abandoned:
            if not self.closing:
                self.store.end_turn(turn.id, "stopped", abandoned=True)
            return "abandoned"
        if turn.promote:
            return "promote"
        if timed_out:
            self._end(turn, {"status": "error", "error": f"턴이 {_elapsed(self.cfg.turn_timeout)}를 넘어 멈췄어요"})
            return "done"
        empty = not got_text and not (result and result.get("result"))
        if resume and may_retry and empty and not (result and result.get("status") == "error"):
            return "retry_fresh"
        if result is None:
            tail = stderr.decode("utf-8", "replace").strip()[-300:]
            result = {"status": "error", "error": tail or f"claude가 코드 {code}로 끝났어요"}
        self._end(turn, result)
        return "done"

    # ── 답 뒤 남은 작업 (AR-35) ──
    def busy(self, sid: int) -> bool:
        """그 세션이 claude를 쥐고 일하는 중인가 — 턴이 돌고, 답 끝이 아니거나 바로 넣은 메시지의 답을 기다린다(4.4).
        답 끝으로 백그라운드 작업만 남은 세션은 바쁘지 않다(tf 깨우기가 그 뒤에 밀리지 않게)."""
        if not (sid in self.tasks and not self.tasks[sid].done()):
            return False
        turn = self.turns.get(sid)
        return turn is None or turn.answered_at is None or turn.unechoed > 0

    def _answered_turn(self, sid: int, prompt: str) -> Turn | None:
        """이 메시지를 대기열 대신 바로 넣을 턴: claude 세션의 답 끝 턴이고 stdin이 열려 있다.
        `/` 메시지는 되울리지 않아(Ikran `expects_echo`) 그 답을 셀 수 없으니 대기열로 보낸다."""
        turn = self._live_stdin(sid, prompt)
        return turn if turn is not None and turn.answered_at is not None else None

    def _live_stdin(self, sid: int, prompt: str) -> Turn | None:
        """이 메시지를 지금 쓸 수 있는 도는 claude 턴(stdin이 열려 있음) — 답 끝이든 답하는 중이든([지금 보내기], LEADER-656)."""
        turn = self.turns.get(sid)
        if turn is None or turn.abandoned or turn.promote or not expects_echo(prompt):
            return None
        if self.backend(sid).name != "claude":
            return None
        stdin = turn.proc and turn.proc.stdin
        return turn if stdin and not stdin.is_closing() else None

    def _inject(self, turn: Turn, prompt: str) -> bool:
        """살아 있는 claude에 메시지를 한 줄 더 쓴다. 답 끝이었으면 턴은 다시 "생각 중"(답 끝 풀림) — 기한도 다음 답부터 다시 잰다.
        답하는 중이면 쓰던 글은 그대로 둔다. 못 썼으면 False."""
        line = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": prompt}]}}
        try:
            turn.proc.stdin.write((json.dumps(line, ensure_ascii=False) + "\n").encode())
        except (BrokenPipeError, ConnectionResetError):
            return False
        turn.unechoed += 1
        if turn.answered_at is not None:
            turn.answered_at = None
            turn.text, turn.tool = "", None
        self._live(turn.session_id, force=True)
        return True

    def _settle(self, turn: Turn, result: dict) -> None:
        """쓴 메시지가 모두 답을 받은 result: 남은 작업이 없으면 stdin을 닫아 끝나게, 있으면 "답 끝"."""
        if not turn.jobs:
            turn.proc.stdin.close()
        else:
            self._answered(turn, result)

    def _answered(self, turn: Turn, result: dict) -> None:
        """result가 왔는데 작업이 남았다 → "답 끝". 집주인이 보는 "답이 끝났다"는 `answered` 이벤트 하나(푸시도 이것)."""
        if turn.answered_at is not None:
            return
        turn.answered_at = time.time()
        jobs = [{"id": j.id, "kind": j.kind, "label": j.label} for j in turn.jobs.values()]
        self.emit(turn.session_id, turn.id, "answered", {"result": result.get("result") or "", "jobs": jobs})
        self._live(turn.session_id, force=True)

    async def _watch_jobs(self, turn: Turn) -> None:
        """답 뒤 짧은 작업(백그라운드 명령·모르는 종류)이 bg_limit을 넘으면 그 작업만 멈춘다(AR-35 4.2).
        답 앞에는 재지 않는다 — Claude가 그 명령을 기다리며 쓰는 중일 수 있다.
        답 끝인데 마지막 작업을 엔진이 멈췄고 stop_grace 동안 claude 줄도 없으면 stdin을 닫아 끝나게 한다 — 진짜 claude는
        멈춘 작업 뒤 새 result를 내지 않는다(DV-466 T0 실측: 끝 줄은 오는데 result가 없어 턴이 남았다).
        저절로 끝난 작업(워크플로 등)은 지금처럼 그 결과를 쓴 result를 기다린다.
        바로 넣은 메시지의 되울림이 result 뒤 echo_grace까지 안 오면 그 메시지는 포기하고 마지막 result로 정리한다(4.4)."""
        tick = min(1.0, max(0.1, min(self.cfg.bg_limit, self.cfg.echo_grace) / 4))
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(tick)
            now = time.time()
            stdin = turn.proc and turn.proc.stdin
            if turn.echo_wait and now - turn.echo_wait > self.cfg.echo_grace and stdin and not stdin.is_closing():
                turn.unechoed, turn.echo_wait = 0, None
                self.emit(turn.session_id, turn.id, "notice", {"text": ECHO_LOST})
                self._settle(turn, turn.last_result or {})
            if turn.answered_at is None:
                continue
            if (not turn.jobs and turn.stopped_last and stdin and not stdin.is_closing()
                    and now - turn.last_out > self.cfg.stop_grace):
                stdin.close()
            for j in list(turn.jobs.values()):
                if not j.long and not j.stopping and now >= max(turn.answered_at, j.started) + self.cfg.bg_limit:
                    j.stopping = True
                    loop.create_task(self._stop_job(turn, j, limit=True))

    def stop_job(self, sid: int, job_id: str) -> dict:
        """작업 줄의 [멈추기](AR-35 4.3): 그 작업만 멈춘다. 없는 작업 404, 도는 턴이 없으면 409.
        멈추기는 stop_grace까지 걸릴 수 있어 기다리지 않고 돌려준다 — 결과는 대화의 알림 줄로 나온다."""
        self._session(sid)
        turn = self.turns.get(sid)
        if turn is None or turn.abandoned or turn.proc is None:
            raise EngineError("no_turn", "지금 도는 턴이 없어요", 409)
        job = turn.jobs.get(job_id)
        if job is None:
            raise EngineError("not_found", "그런 작업이 없어요. 이미 끝났을 수 있어요", 404)
        if not job.stopping:
            asyncio.get_running_loop().create_task(self._stop_job(turn, job, limit=False))
        return {"ok": True, "label": job.label}

    async def _stop_job(self, turn: Turn, job: Job, limit: bool) -> dict:
        """backend에 그 작업만 멈추라고 하고 끝 줄을 stop_grace 기다린다. 안 멈추거나 거절되면,
        답이 이미 왔고 짧은 작업만 남았을 때만 프로세스를 끝낸다(답은 저장돼 있다). 긴 작업이 함께 남았으면 두고 알린다."""
        sid = turn.session_id
        job.stopping = True
        job.why = f"답 뒤 {_elapsed(self.cfg.bg_limit).replace(' 0초', '')}을 넘어" if limit else "집주인이 멈추라고 해"
        b = self.backend(sid)
        rid = await b.stop_job(self, turn, job.id) if hasattr(b, "stop_job") else None
        end = time.monotonic() + self.cfg.stop_grace
        while rid and job.id in turn.jobs and rid not in turn.control_errors and turn.proc and time.monotonic() < end:
            await asyncio.sleep(0.1)
        if job.id not in turn.jobs or turn.proc is None:
            return {"ok": True, "stopped": True, "killed": False}  # 알림은 끝 줄을 읽은 자리에서
        why, job.why = job.why, ""  # 아래에서 알리니 끝 줄이 늦게 와도 또 알리지 않는다
        rest = list(turn.jobs.values())
        if turn.answered_at is not None and not any(j.long for j in rest):
            self.bg_notes.setdefault(sid, []).extend(BG_NOTE.format(label=j.label) for j in rest)
            self.emit(sid, turn.id, "notice", {"job": job.id, "text":
                      f"{job.what}이 {why} 멈추지 않아 프로세스를 끝냈어요. 답은 남아 있어요"})
            await self._kill(turn)
            return {"ok": True, "stopped": True, "killed": True}
        self.emit(sid, turn.id, "notice", {"text": f"{job.what}만 멈추지 못했어요 — 전부 멈추려면 [중지]를 누르세요", "job": job.id})
        return {"ok": True, "stopped": False, "killed": False}

    def _end(self, turn: Turn, result: dict) -> None:
        with self._atomic():  # 턴 끝·안 읽음·turn_end 줄을 함께(#574)
            self.store.end_turn(turn.id, result.get("status", "error"), result.get("cost_usd"), result.get("duration_ms"))
            if result.get("status") != "error":  # 에러는 목록에 에러 아이콘으로 따로 보인다(LEADER-581)
                self.store.set_unread(turn.session_id)
            self.emit(turn.session_id, turn.id, "turn_end", result)

    async def _kill(self, turn: Turn, term: bool = True) -> None:
        proc = turn.proc
        if proc is None or proc.returncode is not None:
            return
        if term:  # False: `_kill_soon`이 이미 보냈다
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), KILL_GRACE)
        except TimeoutError:
            log.warning("세션 %s 턴 %s: SIGTERM 뒤 %s초 안에 안 끝나 SIGKILL", turn.session_id, turn.id, KILL_GRACE)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()

    def _kill_soon(self, turn: Turn) -> None:
        """[중지]·멈추고 보내기(#1137): SIGTERM은 지금 보내고, 끝나길 기다렸다 SIGKILL로 넘어가는 일은 뒷일로 돌려 바로 돌아온다.
        턴은 부르는 쪽이 먼저 abandoned로 적으니 남은 줄이 답을 되살리지 못하고, 다음 턴은 `_consume`이 이 턴을 정리한 뒤 간다."""
        proc = turn.proc
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGTERM)
        task = asyncio.get_running_loop().create_task(self._kill(turn, term=False))
        self._kill_tasks.add(task)  # 뒷일이 GC로 사라지지 않게 붙잡아 둔다
        task.add_done_callback(self._kill_tasks.discard)

    def learn_effort(self, sid: int, turn_id: int, effort: str | None) -> None:
        """훅(PreToolUse·Stop)이 알려 준 이 턴의 실제 effort 단계를 턴마다 한 번 남긴다 — init 줄에는 없다(LEADER-705).
        Stop 훅은 도구를 안 쓴 턴에도 온다(LEADER-708). 턴이 이미 끝났어도(Stop이 result 뒤에 닿음) 그 턴 몫으로 남긴다."""
        if not effort:
            return
        turn = self.turns.get(sid)
        if turn is not None and turn.id == turn_id:
            if turn.effort is not None:
                return
            turn.effort = effort
        elif (self.store.last_event(sid, "effort") or {}).get("turn") == turn_id:
            return
        s = self.store.session(sid)
        if s is None:
            return
        self.emit(sid, turn_id, "effort", {"level": effort, "asked": s.get("effort") or "", "model": s.get("model") or ""})

    # ── 첫 쓰기 게이트 (훅이 부른다, 설계 7.2) ──
    async def gate(self, sid: int, turn_id: int, tool_name: str, tool_input: dict, effort: str | None = None) -> tuple[str, str]:
        turn = self.turns.get(sid)
        if turn is None or turn.id != turn_id:
            return "allow", "no live turn"
        self.learn_effort(sid, turn_id, effort)
        lock = self.gate_locks.setdefault(sid, asyncio.Lock())
        async with lock:
            s = self.store.session(sid)
            repo = self.store.repo(s["repo_id"]) if s else None
            if turn.promote or turn.abandoned:
                return "deny", "이 턴은 끝나는 중이다."
            if repo is None or not needs_workspace_choice(tool_name, tool_input, repo["path"], s["workspace"]):
                return "allow", "auto-approve"
            # 묻지 않는다(LEADER-604): strict 레포만 worktree로 옮기고, 아니면 입력창 브랜치 칩에 보이는 그 브랜치에서 그대로
            if await _git_out(repo["path"], "config", "ikran.policy") != "strict":
                self.store.update_session(sid, workspace="main")
                self.emit(sid, turn.id, "state", {"status": "running", "workspace": "main"})
                return "allow", "레포 폴더 지금 브랜치에서 작업"
            turn.promote = True
            asyncio.get_running_loop().create_task(self._kill(turn))
            return "deny", "이 세션은 worktree로 옮겨 같은 요청을 다시 시작한다. 지금 이 쓰기는 하지 마라."

    async def _ask(self, turn: Turn, kind: str, payload: dict, timeout_note: str) -> str | None:
        """질문 카드를 띄우고 답을 기다린다. 시간이 지나거나 중지되면 None."""
        sid = turn.session_id
        ask = self.store.add_ask(sid, turn.id, kind, payload)
        fut = asyncio.get_running_loop().create_future()
        self.waiters[ask["id"]] = fut
        self.emit(sid, turn.id, "ask", {"ask": ask["id"], "kind": kind, **ask["payload"]})
        try:
            choice = await asyncio.wait_for(fut, self.cfg.ask_timeout)
        except TimeoutError:
            choice = None
        finally:
            self.waiters.pop(ask["id"], None)
        if choice is None and not turn.abandoned and self.store.ask(ask["id"])["status"] == "open":  # [X]로 닫았으면 알림 없이
            self.store.close_ask(ask["id"], "expired", None)
            self.emit(sid, turn.id, "notice", {"text": timeout_note})
        return choice

    # ── 보호 경로 승인·선택지 (승인 MCP가 부른다, 설계 7.3·7.5) ──
    def _askable(self, sid: int, turn_id: int) -> Turn | None:
        turn = self.turns.get(sid)
        return None if turn is None or turn.id != turn_id or turn.abandoned or turn.promote else turn

    async def permission(self, sid: int, turn_id: int, tool_name: str, tool_input: dict) -> dict:
        """[허용]/[거부]/[항상]. 물을 수 없거나 10분 안에 답이 없으면 거부(fail-closed, 집주인 결정 3)."""
        turn = self._askable(sid, turn_id)
        if turn is None:
            return {"behavior": "deny", "message": "지금 Moonlet 앱에 물을 수 없어 거부했다."}
        if tool_name == "Read" and screenlink.own_shot(screenlink.screens_dir(self.cfg.data_dir), sid, tool_input.get("file_path")):
            return {"behavior": "allow"}  # moonlet-screen이 이 세션에 둔 화면 사진 — 작업 폴더 밖이라 묻게 되지만 묻지 않는다
        rule = always_rule(tool_name, tool_input)
        if rule in json.loads(self.store.session(sid)["always_rules"] or "[]"):
            return {"behavior": "allow"}
        choice = await self._ask(turn, "permission", {
            "tool": tool_name, "summary": tool_summary(tool_name, tool_input), "choices": ["allow", "deny", "always"],
        }, "답이 없어 거부했어요")
        if choice == "always":
            rules = json.loads(self.store.session(sid)["always_rules"] or "[]")
            if rule not in rules:
                self.store.update_session(sid, always_rules=json.dumps([*rules, rule], ensure_ascii=False))
        if choice in ("allow", "always"):
            return {"behavior": "allow"}
        why = "집주인이 거부했다." if choice == "deny" else "Moonlet 앱에서 답이 없어 거부했다."
        return {"behavior": "deny", "message": f"{why} 이 도구 없이 할 방법을 찾거나, 왜 필요한지 집주인에게 글로 설명하라."}

    async def choice(self, sid: int, turn_id: int, question, options) -> dict:
        """선택지 카드. 스펙이 틀리면 EngineError(400) — MCP가 그 글을 도구 오류로 Claude에게 돌려준다."""
        err = choice_spec_error(question, options)
        if err:
            raise EngineError("bad_spec", err, 400)
        turn = self._askable(sid, turn_id)
        if turn is None:
            return {"answer": None, "message": "지금 Moonlet 앱에 물을 수 없다."}
        choice = await self._ask(turn, "choice", {
            "question": question.strip(), "choices": [o.strip() for o in options], "free": True,
        }, "답이 없어 선택지 질문을 닫았어요")
        if choice is None:
            return {"answer": None, "message": "집주인이 답하지 않았다. 답을 기다리지 말고 지금까지 한 것을 정리해 알려라."}
        return {"answer": choice}

    # ── 그리핀 스킬 (moonlet_cc.py가 훅 토큰으로 부른다, DV-436) ──
    def _live_turn(self, sid: int, turn_id: int) -> Turn:
        turn = self.turns.get(sid)
        if turn is None or turn.id != turn_id or turn.abandoned:
            raise EngineError("no_turn", "지금 도는 턴에서만 쓸 수 있어요", 409)
        return turn

    async def send_file(self, sid: int, turn_id: int, raw: str, name: str = "") -> dict:
        """moonlet-files: 파일을 세션 보낸 파일 폴더에 복사하고 `file` 이벤트(앱의 📎 줄 + [받기])를 낸다.
        복사(50MB까지)는 worker에서 — 자리(번호 붙은 이름)는 루프에서 먼저 잡아 함께 보낸 파일끼리 겹치지 않는다."""
        turn = self._live_turn(sid, turn_id)
        real = filestore.sendable(raw, self.cfg.protected_dirs)
        dest = self.files.outbox_slot(sid, name or real.name)
        await asyncio.to_thread(filestore.copy_out, real, dest)
        shown = dest.name.split("-", 1)[1]
        self.emit(sid, turn.id, "file", {"name": shown, "path": str(dest)})
        return {"ok": True, "name": shown, "path": str(dest)}

    async def share_file(self, sid: int, turn_id: int, op: str, args: dict) -> dict:
        """노바 save_file(share_mcp, LEADER-1304): 글 내용을 그 대화 보낸 파일 폴더에 쓰고 `file` 줄을 낸다 — send_file과 같은 줄·같은 [받기].
        노바 대화 · 이번 턴 하네스에 그 도구를 실음 · 가족 대화(sender) 아님일 때만. 거절·실패는 {ok: False, error}(노바가 그대로 전한다)."""
        self._live_turn(sid, turn_id)
        s = self._session(sid)
        h = self.harnesses.get(sid) or {}
        if s["scope"] != profile.NOVA or op not in share_mcp.OPS or f"mcp__{share_mcp.SERVER_NAME}__{op}" not in (h.get("tools") or []) \
                or h.get("sender"):
            return {"ok": False, "error": "이 대화는 파일을 보낼 수 없다"}
        name, content = str(args.get("name") or "").strip(), args.get("content")
        if not isinstance(content, str) or not content.strip():
            return {"ok": False, "error": "content에 파일 내용을 글로 넣어라"}
        data = content.encode("utf-8")
        if len(data) > share_mcp.CONTENT_MAX:
            return {"ok": False, "error": f"파일이 {share_mcp.CONTENT_MAX // 1024 // 1024}MB를 넘는다. 줄여서 다시 보내라"}
        name = PurePath(name or "report").name or "report"
        if PurePath(name).suffix.lower() not in share_mcp.EXTS:
            name += ".html"
        dest = self.files.outbox_slot(sid, name)
        try:
            await asyncio.to_thread(dest.write_bytes, data)
        except OSError as e:
            dest.unlink(missing_ok=True)
            return {"ok": False, "error": f"파일을 쓰지 못했다: {e}"}
        shown = dest.name.split("-", 1)[1]
        self.emit(sid, turn_id, "file", {"name": shown, "path": str(dest)})
        return {"ok": True, "name": shown, "bytes": len(data),
                "note": f"대화에 📎 {shown} 줄이 생겼다. 집주인에게 그 줄의 [받기]를 누르면 열린다고 알려라(링크 주소는 쓰지 마라)."}

    async def preview_tool(self, sid: int, turn_id: int, op: str, args: dict) -> dict:
        """그리핀 moonlet_preview(preview_mcp, LEADER-1472): 이 세션이 띄운 개발 서버 포트를 미리보기로 열기·닫기·목록.
        그리핀 세션의 도는 턴만. 포트 주인의 작업 폴더는 이 세션의 레포 폴더 또는 worktree 안이어야 한다(preview.Previews.open)."""
        self._live_turn(sid, turn_id)
        s = self._session(sid)
        if self.scoped(s) or op not in preview_mcp.OPS:
            return {"ok": False, "error": "이 대화는 미리보기를 열 수 없다"}
        if op == "list":
            return {"ok": True, "previews": [self.previews.view(p) for p in self.previews.of_session(sid)]}
        if op == "close":
            p = self.previews.items.get(str(args.get("id") or ""))
            if p is None or p.sid != sid:
                return {"ok": False, "error": "이 세션에 그런 미리보기가 없다(list로 id를 확인하라)"}
            self.previews.close(p.id, "그리핀이 닫았어요")
            return {"ok": True, "closed": p.id}
        repo = self.store.repo(s["repo_id"]) or {}
        roots = [r for r in (repo.get("path"), s.get("worktree_path")) if r]
        if not roots:
            return {"ok": False, "error": "이 세션에는 작업 폴더가 없어 미리보기를 열 수 없다"}
        out = await self.previews.open(sid, args.get("port"), str(args.get("title") or ""), roots)
        if out.get("ok"):
            out["note"] = ("집주인에게 'Moonlet 앱의 미리보기 화면에서 열 수 있어요'라고 알려라. 링크를 쓰려면 app_link를 그대로 써라"
                           "(url은 앱을 거쳐야 열린다). 공개 링크는 집주인만 앱에서 만든다.")
        return out

    def _preview_note(self, sid: int, text: str, data: dict) -> None:
        """미리보기 열림·닫힘을 그 세션 대화의 알림 줄로(PR-2가 data.preview로 [열기]를 단다). 세션이 없어졌으면 조용히 넘긴다."""
        if self.store.session(sid) is None:
            return
        self.emit(sid, None, "notice", {"text": text, **data})

    def hook_call(self, sid: int, turn_id: int | None, op: str, data: dict) -> None:
        """영향이 큰 훅 호출(새 세션·예약·알림·다른 세션 읽기)의 기록(#820): 엔진 로그 한 줄 + 그 세션의 `hook_call` 이벤트.
        `hook_call`은 대화 화면에 그리지 않는다(기록만) — 집주인에게 보이는 줄은 각 호출의 기존 `notice`다."""
        log.info("훅 호출 세션 %s 턴 %s: %s %s", sid, turn_id, op, json.dumps(data, ensure_ascii=False)[:500])
        self.emit(sid, turn_id, "hook_call", {"op": op, **data})

    def _peer_notice(self, sid: int, turn_id: int | None, key: tuple, text: str, data: dict) -> None:
        """다른 세션 목록·읽기(#820 후속, UX-307): 집주인이 언제 어느 세션을 읽었는지 보이게 회색 안내 줄 하나.
        같은 턴 안에서 같은 키(list · (대화, 세션) · (답, 세션))는 한 번만 — 다음 턴에 다시 부르면 다시 남는다."""
        turn, seen = self._peer_lines.get(sid, (None, set()))
        if turn != turn_id:
            turn, seen = turn_id, set()
            self._peer_lines[sid] = (turn, seen)
        if key in seen:
            return
        seen.add(key)
        self.emit(sid, turn_id, "notice", {"text": text, **data})

    async def spawn(self, sid: int, turn_id: int, prompt: str, title: str = "") -> dict:
        """moonlet-spawn: 같은 레포·같은 backend·model·effort로 새 세션을 열고 prompt로 돌린다(#466 — 전에는 늘 claude).
        엔진 전체 1분에 SPAWN_PER_MIN개."""
        turn = self._live_turn(sid, turn_id)
        if not prompt.strip():
            raise EngineError("empty", "프롬프트가 비었어요", 400)
        now = time.monotonic()
        while self._spawned and now - self._spawned[0] > 60:
            self._spawned.popleft()
        if len(self._spawned) >= SPAWN_PER_MIN:
            raise EngineError("rate_limited", f"새 세션은 1분에 {SPAWN_PER_MIN}개까지예요. 잠시 뒤 다시 하세요", 429)
        self._spawned.append(now)
        s = self._session(sid)
        new = await self.open_session(s["repo_id"], prompt, s["model"], s["effort"], title, backend=s["backend"], origin="spawn")
        self.hook_call(sid, turn.id, "spawn", {"session": new["id"], "title": new["title"]})
        self.emit(sid, turn.id, "notice", {"text": f"새 세션 #{new['id']}을 열었어요: {new['title']}", "spawned": new["id"]})
        return {"ok": True, "session": {"id": new["id"], "title": new["title"]}}

    def rename_self(self, sid: int, turn_id: int, title: str) -> dict:
        """moonlet-rename: 세션 워커가 자기 세션 제목만 바꾼다(지금 도는 턴에서만)."""
        self._live_turn(sid, turn_id)
        if self._owner_titled(sid):
            raise EngineError("owner_title", "집주인이 앱에서 정한 제목이라 바꾸지 않아요", 409)
        s = self.rename(sid, title, "Claude가")
        return {"ok": True, "session": {"id": s["id"], "title": s["title"]}}

    def notify_owner(self, sid: int, turn_id: int, title: str, text: str) -> dict:
        """moonlet-notify(DV-697): 집주인 앱에 알림 하나. 엔진은 대화에 안내 줄(`notice` + `push`)만 남기고,
        Moonlet 서버(CcWatcher)가 그 줄을 턴 끝 알림과 같은 길(집주인 안드로이드 기기 FCM)로 보낸다 — 누르면 이 세션이 열린다."""
        turn = self._live_turn(sid, turn_id)
        title, text = " ".join(title.split())[:60], text.strip()[:1000]
        if not text:
            raise EngineError("empty", "알림 내용을 주세요", 400)
        self.hook_call(sid, turn.id, "notify", {"title": title, "text": text})
        self.emit(sid, turn.id, "notice", {"text": f"집주인 앱에 알림을 보냈어요: {title + ' — ' if title else ''}{text}",
                                           "push": {"title": title, "body": text}})
        return {"ok": True, "to": "집주인 안드로이드 기기", "opens": f"이 세션(#{sid})"}

    async def screen(self, sid: int, turn_id: int, op: str, device: str = "", mode: str = "auto") -> dict:
        """moonlet-screen(LEADER-1029): 집주인 기기의 Moonlet 화면 사진 + 화면 정보를 서버에서 받아 파일로 둔다(ccengine/screen.py).
        그리핀 세션만 — 노바·모듈 대화(소속 세션)는 거절한다."""
        self._live_turn(sid, turn_id)
        if self.scoped(self._session(sid)):
            raise EngineError("griffin_only", "화면 보기는 그리핀 세션에서만 쓸 수 있어요", 403)
        url, token = self.cfg.rc_url, self.cfg.rc_token_file
        if op == "devices":
            return await asyncio.to_thread(screenlink.devices, url, token)
        if mode not in ("auto", "live", "last"):
            raise EngineError("bad_args", "mode는 auto|live|last예요", 400)
        out = await asyncio.to_thread(screenlink.fetch, url, token, screenlink.screens_dir(self.cfg.data_dir), sid, device, mode)
        screenlink.schedule_delete([out["image"], out["info"]])
        return out

    def schedule_op(self, sid: int, turn_id: int, op: str, body: dict) -> dict:
        """moonlet-schedule: add·list·remove. 예약은 부른 세션의 레포에 묶이고, 그 세션의 backend·model·effort를 이어받는다(#464)."""
        turn = self._live_turn(sid, turn_id)
        s = self._session(sid)
        if op == "list":
            return {"ok": True, "schedules": [_schedule_view(x) for x in self.store.schedules(s["repo_id"])]}
        if op == "add":
            name, prompt = str(body.get("name") or "").strip()[:60], str(body.get("prompt") or "").strip()
            if not name or not prompt:
                raise EngineError("empty", "이름과 프롬프트를 주세요", 400)
            once = body.get("at") or body.get("after")  # 한 번짜리(DV-697): cron 대신 시각 하나
            try:
                if once and body.get("cron"):
                    raise cron.CronError("--cron(반복)과 --in·--at(한 번) 중 하나만 주세요")
                once_at = cron.parse_once(str(body.get("at") or ""), str(body.get("after") or ""), datetime.now()).timestamp() if once else None
                expr = "" if once else cron.parse(str(body.get("cron") or "")).raw
            except cron.CronError as e:
                raise EngineError("bad_cron", str(e), 400) from None
            # --backend로 다른 에이전트를 고르면(LEADER-701) 모델은 --model, 노력은 그 에이전트 기본 — 이 세션 것은 그 에이전트에 안 맞을 수 있다
            other, model = str(body.get("backend") or "").strip(), str(body.get("model") or "").strip() or None
            if other and other != s["backend"]:
                agent = self.schedule_agent(other, model, None)
            elif model:
                agent = self.schedule_agent(s["backend"], model, s["effort"])
            else:  # 전처럼 이 세션 그대로(#464)
                agent = (s["backend"], s["model"], s["effort"])
            sc = _schedule_view(self.store.add_schedule(s["repo_id"], name, expr, prompt, agent[1], agent[2], sid, once_at, agent[0]))
            self.hook_call(sid, turn.id, "schedule_add", {"schedule": sc["id"], "name": name, "when": sc["when"], "prompt": prompt[:300]})
            self.emit(sid, turn.id, "notice", {"text": f"예약 #{sc['id']} 등록: {name} · {sc['when']} · 다음 {sc['next_run'] or '없음'}"})
            return {"ok": True, "schedule": sc}
        if op == "remove":
            sc = self.store.schedule(int(body.get("id") or 0))
            if sc is None or sc["repo_id"] != s["repo_id"]:
                raise EngineError("not_found", "이 레포에 그런 예약이 없어요", 404)
            self.store.delete_schedule(sc["id"])
            self.hook_call(sid, turn.id, "schedule_remove", {"schedule": sc["id"], "name": sc["name"]})
            self.emit(sid, turn.id, "notice", {"text": f"예약 #{sc['id']} 삭제: {sc['name']}"})
            return {"ok": True}
        raise EngineError("bad_op", "op는 add·list·remove 중 하나예요", 400)

    def peers(self, sid: int, turn_id: int, op: str, peer: int | None, limit: int, answer: int | None = None) -> dict:
        """moonlet-sessions: 세션 목록, 또는 한 세션의 최근 user·text 이벤트(읽기만).
        answer: 인용 표시(`[인용: … — 대화 #<id> m=<seq>]`, agent_refs)의 m — 그 답 하나를 자르지 않고 돌려준다(LEADER-762)."""
        self._live_turn(sid, turn_id)
        if op == "list":
            keep = ("id", "repo_name", "title", "status", "workspace", "branch", "last_line", "updated_at")
            self.hook_call(sid, turn_id, "sessions_list", {})
            rows = self.store.sessions(None, 30, **self.menu_filter(menus.GRIFFIN_MENU, GRIFFIN))  # 롤플레이 글은 개발 세션 목록에 섞지 않는다(AR-64)
            out = {"ok": True, "sessions": [{k: x[k] for k in keep} for x in self.summaries(rows)]}
            self._peer_notice(sid, turn_id, ("list",), "다른 세션 목록을 봤어요", {})
            return out
        if op == "read":
            s = self._session(int(peer or 0))
            # 롤플레이 대화는 롤플레이 세션만 읽는다 — rp turn이 자기 직전 턴을 읽는 길은 둔다(AR-64 3.4, AR-63 판단 2)
            if s["id"] != sid and self.menu_of(s["id"]) == menus.ROLEPLAY and self.menu_of(sid) != menus.ROLEPLAY:
                raise EngineError("forbidden", "롤플레이 대화는 다른 세션에서 읽을 수 없어요", 403)
            self.hook_call(sid, turn_id, "sessions_read", {"session": s["id"], **({"answer": answer} if answer is not None else {})})
            title = (s["title"] or "")[:40]
            if answer is not None:
                text = self.answer_text(s["id"], answer)
                if not text:
                    raise EngineError("not_found", "그 답이 없어요(지워졌거나 다시 받기로 바뀜)", 404)
                if s["id"] != sid:
                    self._peer_notice(sid, turn_id, ("answer", s["id"]), f"세션 #{s['id']}의 답 하나를 읽었어요: {title}", {"peer": s["id"]})
                return {"ok": True, "session": {"id": s["id"], "title": s["title"], "status": s["status"]},
                        "answer": {"m": answer, "text": text}}
            if s["id"] != sid:  # 자기 세션 읽기는 경계를 넘지 않아 줄을 남기지 않는다(UX-307)
                self._peer_notice(sid, turn_id, ("read", s["id"]), f"세션 #{s['id']} 대화를 읽었어요: {title}", {"peer": s["id"]})
            # [다시 받기]·[✎ 수정]으로 지운 대화는 빼고(LEADER-1228) — 롤플레이 rp turn이 이 길로 직전 대화를 읽는다
            evs = [e for e in regen.shown(self.store.session_events(s["id"], None, 200)) if e["kind"] in ("user", "text")]
            msgs = [{"seq": e["seq"], "at": e["at"],
                     "who": ORIGIN_WHO.get(e["data"].get("origin"), "집주인") if e["kind"] == "user" else "Claude",
                     "text": (e["data"].get("text") or "")[:PEER_TEXT],
                     # 롤플레이 OOC 지시(UX-371) — 대사와 따로. 디렉터(rp turn)가 "집주인 지시" 칸에 싣는다
                     **({"ooc": e["data"]["ooc"][:PEER_TEXT]} if e["kind"] == "user" and e["data"].get("ooc") else {})}
                    for e in evs[-max(1, min(limit, 50)):]]
            return {"ok": True, "session": {"id": s["id"], "title": s["title"], "status": s["status"]}, "messages": msgs}
        raise EngineError("bad_op", "op는 list·read 중 하나예요", 400)

    async def _schedule_loop(self) -> None:
        while True:
            now = datetime.now()
            await asyncio.sleep(60.5 - now.second - now.microsecond / 1e6)  # 매분 0.5초에
            try:
                tops = await asyncio.to_thread(self._schedule_tops)  # git은 worker에서(#574 4단계)
                self.run_due(datetime.now(), tops)
            except Exception:  # 예약 하나가 틀려도 다음 분은 돈다
                log.exception("예약 실행 실패")

    def _schedule_tops(self) -> dict[int, bool]:
        """예약이 걸린 레포마다 git 맨 위인가 — 세션을 열 때 루프에서 git을 부르지 않게 미리 본다(DB·git만, worker에서)."""
        repos = {sc["repo_id"] for sc in self.store.schedules()}
        return {r["id"]: is_git_top(r["path"]) for r in self.store.repos() if r["id"] in repos}

    def run_due(self, now: datetime, tops: dict[int, bool] | None = None) -> list[int]:
        """지금 분에 맞는 예약마다 새 세션을 연다. 같은 분에 두 번 돌지 않는다. 꺼져 있던 동안 지난 분은 건너뛴다.
        한 번짜리(DV-697)는 그 시각이 지난 첫 분에 한 번만 — 꺼져 있다 켜져도 늦게나마 한 번 돌고, 차례(last_run)를
        세션을 열기 전에 조건부로 가져가 재시작·겹친 호출에도 두 번 돌지 않는다. 세션을 못 열었으면(실패·그 사이 꺼짐)
        실행 기록이 없어 다음 분에 다시 연다(claim_once, #574 2단계). 주기 예약은 그 분을 놓치면 다음 차례에 돈다.
        예약 하나가 실패해도 나머지는 연다. 레포가 지워진 예약은 지운다. 연 세션 번호를 돌려준다.
        tops: _schedule_tops가 worker에서 본 값(없는 레포는 여기서 git을 부른다)."""
        minute = now.replace(second=0, microsecond=0)
        opened = []
        for sc in self.store.schedules():
            try:
                sid = self._run_if_due(sc, now, minute, (tops or {}).get(sc["repo_id"]))
            except Exception:
                log.exception("예약 #%s 실행 실패", sc["id"])
                continue
            if sid is not None:
                opened.append(sid)
        return opened

    def _run_if_due(self, sc: dict, now: datetime, minute: datetime, git_top: bool | None = None) -> int | None:
        if sc["once_at"] is not None:
            if sc["paused"] or sc["once_at"] > now.timestamp() or not self.store.claim_once(sc["id"], minute.timestamp()):
                return None
        else:
            try:
                due = cron.parse(sc["cron"]).matches(minute)
            except cron.CronError:
                return None
            if not due or sc["paused"] or (sc["last_run"] or 0) >= minute.timestamp():
                return None
            self.store.schedule_ran(sc["id"], minute.timestamp())
        if self.store.repo(sc["repo_id"]) is None:
            self.store.delete_schedule(sc["id"])
            return None
        return self._open_scheduled(sc, manual=False, git_top=git_top)

    def _open_scheduled(self, sc: dict, manual: bool, git_top: bool | None = None) -> int:
        return self.create_session(sc["repo_id"], sc["prompt"], sc["model"], sc["effort"], f"⏰ {sc['name']}",
                                   backend=sc["backend"], schedule_run=(sc["id"], manual), git_top=git_top,
                                   origin="schedule")["id"]

    # ── 앱 예약 화면(DV-544, 서버 토큰) — 스킬(schedule_op)과 같은 표를 쓴다 ──
    def _schedule(self, schedule_id: int) -> dict:
        sc = self.store.schedule(schedule_id)
        if sc is None:
            raise EngineError("not_found", "그런 예약이 없어요", 404)
        return sc

    def schedule_detail(self, sc: dict, runs: int = 5) -> dict:
        repo = self.store.repo(sc["repo_id"]) or {}
        return {**_schedule_view(sc), "repo_name": repo.get("name", ""), "runs": self.store.schedule_runs(sc["id"], runs)}

    def schedule_fields(self, body: dict, partial: bool) -> dict:
        """앱이 보낸 name·cron·prompt·model·effort 검사. partial이면 온 것만."""
        out: dict = {}
        for k in ("name", "prompt"):
            if k in body or not partial:
                v = str(body.get(k) or "").strip()
                if not v:
                    raise EngineError("empty", "이름과 프롬프트를 주세요", 400)
                out[k] = v[:60] if k == "name" else v
        if "cron" in body or not partial:
            out["cron"] = _cron_raw(body.get("cron"))
        for k in ("model", "effort", "backend"):
            if k in body or not partial:
                out[k] = str(body.get(k) or "").strip() or None
        return out

    def schedule_agent(self, backend: str | None, model: str | None, effort: str | None) -> tuple[str, str | None, str | None]:
        """예약이 열 세션의 에이전트·모델·노력 검사(LEADER-701 — 전에는 앱에서 만든 예약이 늘 claude).
        레포에서 도는 에이전트만: 레포가 없는 채팅(openrouter)·명령 하나씩인 bash는 예약 프롬프트를 받을 수 없다."""
        b = BACKENDS.get(backend or "claude")
        if b is None or b.pick != "repo" or not b.agent:
            raise EngineError("bad_backend", f"예약은 {'·'.join(SCHEDULE_BACKENDS)} 중 하나로 돌아요", 400)
        for k, v in (("model", model), ("effort", effort)):
            if v and k not in b.options:
                raise EngineError("bad_option", f"{b.label} 예약은 {k}를 받지 않아요", 400)
        return b.name, b.check(self, {"model": model, "effort": effort})["model"], effort

    def add_schedule_app(self, repo_id: int, body: dict) -> dict:
        if self.store.repo(repo_id) is None:
            raise EngineError("not_found", "등록한 레포가 아니에요", 404)
        f = self.schedule_fields(body, partial=False)
        backend, model, effort = self.schedule_agent(f["backend"], f["model"], f["effort"])
        sc = self.store.add_schedule(repo_id, f["name"], f["cron"], f["prompt"], model, effort, 0, backend=backend)
        return self.schedule_detail(sc)

    def update_schedule_app(self, schedule_id: int, body: dict) -> dict:
        sc = self._schedule(schedule_id)
        if sc["once_at"] is not None and "cron" in body:
            raise EngineError("once", "한 번짜리 예약은 주기를 바꿀 수 없어요. 지우고 새로 만들어 주세요", 400)
        f = self.schedule_fields(body, partial=True)
        if {"backend", "model", "effort"} & f.keys():  # 셋 중 하나만 와도 합친 모양을 검사한다(에이전트를 바꾸면 모델이 안 맞을 수 있다)
            f["backend"], f["model"], f["effort"] = self.schedule_agent(*(f[k] if k in f else sc[k] for k in ("backend", "model", "effort")))
        if "paused" in body:
            self.store.set_schedule_paused(schedule_id, bool(body["paused"]))
        self.store.update_schedule(schedule_id, **f)
        return self.schedule_detail(self._schedule(schedule_id))

    def run_schedule_now(self, schedule_id: int, git_top: bool | None = None) -> dict:
        """지금 한 번: 일시정지여도 돈다(집주인이 누른 것). 정해진 시각의 실행(last_run)은 건드리지 않는다."""
        sc = self._schedule(schedule_id)
        if self.store.repo(sc["repo_id"]) is None:
            raise EngineError("not_found", "예약의 레포가 목록에 없어요", 404)
        sid = self._open_scheduled(sc, manual=True, git_top=git_top)
        return {"session": self.summary(self.store.session(sid))}

    async def run_schedule(self, schedule_id: int) -> dict:
        """앱 [지금 한 번]: git(레포 맨 위인가)은 worker에서 보고, 세션은 루프에서 연다."""
        sc = self._schedule(schedule_id)
        top = await asyncio.to_thread(self.git_top_of, sc["backend"] or "claude", sc["repo_id"])
        return self.run_schedule_now(schedule_id, top)

    def workdir(self, s: dict) -> str:
        """턴을 돌리는 폴더: worktree가 있으면 그것, 아니면 레포(폴더) 자체."""
        if s["workspace"] == "worktree" and s["worktree_path"]:
            return s["worktree_path"]
        return (self.store.repo(s["repo_id"]) or {}).get("path", "")

    def _worktree_plan(self, sid: int, repo: dict) -> tuple[Path, str]:
        return workspace.worktree_plan(self.cfg.worktrees_dir, sid, repo)

    async def _make_worktree(self, sid: int, turn_id: int, always: str = "") -> None:
        """always: strict 레포라 새 대화를 worktree에서 시작하는 backend의 이름(첫 쓰기 게이트가 없는 grok·Codex·OpenCode).
        그때 안내는 '옮겨 이어서'가 아니라 'worktree에서 시작'으로 쓰고, 못 만들면 main으로 물러나지 않는다(부른 쪽이 턴을 멈춘다)."""
        s = self._session(sid)
        repo = self.store.repo(s["repo_id"])
        if not await asyncio.to_thread(is_git_top, repo["path"]):  # git 없는 폴더는 폴더에 바로(LEADER-559)
            self.store.update_session(sid, workspace="folder")
            return
        dest, branch = self._worktree_plan(sid, repo)
        again = await asyncio.to_thread(workspace.branch_exists, repo["path"], branch)  # 보관 때 남긴 브랜치로 다시(DV-437)
        code, err = await asyncio.to_thread(add_worktree, repo["path"], dest, branch)
        if code:
            if always:
                self.emit(sid, turn_id, "notice", {"text": f"worktree를 만들지 못했어요: {err[:200]}"})
                return
            self.store.update_session(sid, workspace="main")
            self.emit(sid, turn_id, "notice", {"text": f"worktree를 만들지 못해 main에서 이어서 해요: {err[:200]}"})
            return
        self.store.update_session(sid, workspace="worktree", worktree_path=str(dest), branch=branch)
        where = f"worktree `{dest}`(브랜치 `{branch}`)"
        if again:  # 보관했다 다시 열었거나 폴더가 지워졌을 때 — 남은 브랜치로 다시 붙인다
            text = f"{where}를 다시 붙여 이어서 해요"
        elif always:
            text = f"항상 worktree(strict) 레포라 {always} 세션은 {where}에서 시작해요"
        else:  # claude: strict 레포의 첫 쓰기 때 옮김(LEADER-604)
            text = f"{where}로 옮겨 이어서 해요"
        self.emit(sid, turn_id, "notice", {"text": text, "worktree": str(dest)})

    # ── 입력창 브랜치 칩(DV-608): 지금 브랜치 보기 · 새 worktree · 다른 로컬 브랜치로 전환 ──
    # git은 worker에서(to_thread) 돌고, 바쁜지(도는 턴)·알림 줄·다음 턴 메모는 루프에서 본다·쓴다(#574 4단계).
    async def repo_git(self, repo_id: int) -> dict:
        """새 세션 화면: 레포 폴더의 git 상태."""
        repo = self.store.repo(repo_id)
        if repo is None:
            raise EngineError("not_found", "등록한 레포가 아니에요", 404)
        state = await asyncio.to_thread(git_state, repo["path"])
        return {**state, "where": "repo", "busy": bool(self._busy_in(repo["path"]))}

    async def set_strict(self, repo_id: int, on: bool) -> dict:
        """레포 [항상 worktree에서 작업](LEADER-605). 따로 저장하지 않고 레포의 `git config ikran.policy`를 바로 쓴다 —
        셸에서 바꾼 값과 앱에서 바꾼 값이 같은 한 곳이라 맞출 일이 없다. 끄면 그 줄을 지운다(다른 값이었어도)."""
        repo = self.store.repo(repo_id)
        if repo is None:
            raise EngineError("not_found", "등록한 레포가 아니에요", 404)
        if not await asyncio.to_thread(is_git_top, repo["path"]):
            raise EngineError("not_git", "git 레포가 아니라 strict를 정할 수 없어요", 400)
        code, err = await asyncio.to_thread(set_policy, repo["path"], on)
        if code:
            raise EngineError("git_failed", f"설정을 바꾸지 못했어요: {err[:300]}", 409)
        return await self.repo_git(repo_id)

    async def session_git(self, sid: int) -> dict:
        """세션 화면: 그 세션이 도는 폴더(worktree 또는 레포)의 git 상태 + 지금 바꿀 수 있나."""
        s = self._session(sid)
        if BACKENDS[s["backend"]].pick != "repo":
            return {"git": False}
        path = self.workdir(s)
        state = await asyncio.to_thread(git_state, path) if path and Path(path).is_dir() else {"git": False}
        where = "worktree" if s["workspace"] == "worktree" and s["worktree_path"] else "repo"
        # 새 worktree: 레포 맨 위 폴더에서 · 아직 worktree가 아닐 때 · 다른 에이전트는 대화가 생기기 전만(처음 뜬 폴더에 묶인다, LEADER-623)
        bound = self._bound(s)
        can_worktree = not bound and where == "repo" and s["workspace"] != "folder" and bool(state.get("top"))
        return {**state, "where": where, "busy": self._git_busy(s), "can_worktree": can_worktree, "bound": bound, "repo_id": s["repo_id"]}

    @staticmethod
    def _bound(s: dict) -> bool:
        """작업 폴더를 옮기면 대화를 잃는 세션: claude 아닌 에이전트(grok·Codex·OpenCode)의 이미 생긴 대화. bash 등은 worktree가 없다."""
        b = BACKENDS[s["backend"]]
        return b.name != "claude" and (not b.agent or bool(s["claude_session_id"]))

    def _git_busy(self, s: dict) -> bool:
        return s["status"] in ("running", "queued") or (s["id"] in self.tasks and not self.tasks[s["id"]].done())

    def _busy_in(self, path: str, but: int | None = None) -> int | None:
        """그 폴더에서 턴이 도는 다른 세션 번호(레포 폴더 전환이 남의 턴 밑의 파일을 바꾸지 않게)."""
        for sid in list(self.tasks):
            s = self.store.session(sid)
            if s and sid != but and self._git_busy(s) and os.path.realpath(self.workdir(s)) == os.path.realpath(path):
                return sid
        return None

    async def git_op(self, sid: int, op: str, branch: str = "") -> dict:
        """세션 브랜치 칩의 [새 worktree 만들기]·[브랜치 전환]. 응답을 만드는 중이면 막는다(작업 폴더가 바뀌므로)."""
        s = self._session(sid)
        if s["status"] == "closed":
            raise EngineError("closed", "보관한 세션이에요", 409)
        if self._git_busy(s):
            raise EngineError("busy", "응답이 끝난 뒤에 바꿀 수 있어요", 409)
        if op == "worktree":
            return await self._manual_worktree(s)
        if op == "switch":
            in_wt = s["workspace"] == "worktree" and bool(s["worktree_path"])
            old = await self._switch(self.workdir(s), branch, in_wt, but=sid)
            if in_wt:
                self.store.update_session(sid, branch=branch)  # 보관 뒤 다시 만들 때도 이 브랜치로(DV-437)
            self._tell(s, f"작업 브랜치를 `{old}`에서 `{branch}`(으)로 바꿨어요",
                       f"(Moonlet 안내) 집주인이 작업 폴더의 브랜치를 `{old}`에서 `{branch}`(으)로 바꿨다. 지금 파일은 그 브랜치 것이다.")
            return self.summary(self.store.session(sid))
        raise EngineError("bad_op", "op는 worktree·switch 중 하나예요", 400)

    async def repo_switch(self, repo_id: int, branch: str) -> dict:
        """새 세션 화면의 [브랜치 전환]: 레포 폴더 자체의 브랜치를 바꾼다."""
        repo = self.store.repo(repo_id)
        if repo is None:
            raise EngineError("not_found", "등록한 레포가 아니에요", 404)
        await self._switch(repo["path"], branch, in_worktree=False)
        return await self.repo_git(repo_id)

    async def _switch(self, path: str, branch: str, in_worktree: bool, but: int | None = None) -> str:
        """로컬 브랜치로 전환하고 앞 브랜치 이름을 돌려준다. 바꿔도 되는지는 workspace.check_switch."""
        st = await asyncio.to_thread(git_state, path)
        workspace.check_switch(st, branch, in_worktree)
        if (other := self._busy_in(path, but)) is not None:  # 도는 턴은 루프가 안다
            raise EngineError("busy", f"세션 {other}이(가) 이 폴더에서 도는 중이라 바꾸지 않았어요", 409)
        code, err = await asyncio.to_thread(workspace.switch, path, branch)
        if code:
            raise EngineError("git_failed", f"브랜치를 바꾸지 못했어요: {err[:300]}", 409)
        return st["branch"] or st.get("head") or "HEAD"

    async def _manual_worktree(self, s: dict) -> dict:
        """[새 worktree 만들기]: 첫 쓰기 질문에서 worktree를 고른 것과 같은 자리·브랜치(`moonlet/<세션 번호>`). 다음 턴부터 그 폴더에서 돈다."""
        sid = s["id"]
        if not BACKENDS[s["backend"]].agent:
            raise EngineError("bad_backend", f"{BACKENDS[s['backend']].label} 세션은 worktree를 쓰지 않아요", 400)
        if self._bound(s):
            raise EngineError("bound", f"{BACKENDS[s['backend']].label} 대화는 처음 뜬 폴더에 묶여 있어 옮기지 않아요. 새 worktree는 새 대화에서 골라 주세요", 409)
        if s["workspace"] == "worktree" and s["worktree_path"] and Path(s["worktree_path"]).is_dir():
            raise EngineError("exists", f"이미 worktree `{s['worktree_path']}`에서 작업 중이에요", 409)
        repo = self.store.repo(s["repo_id"]) or {}
        if s["workspace"] == "folder" or not await asyncio.to_thread(is_git_top, repo.get("path", "")):
            raise EngineError("not_top", "git 레포 맨 위 폴더가 아니라 worktree를 만들지 않아요", 400)
        dest, branch = self._worktree_plan(sid, repo)
        code, err = await asyncio.to_thread(add_worktree, repo["path"], dest, branch)
        if code:
            raise EngineError("git_failed", f"worktree를 만들지 못했어요: {err[:300]}", 409)
        self.store.update_session(sid, workspace="worktree", worktree_path=str(dest), branch=branch)
        left = (await asyncio.to_thread(git_state, repo["path"])).get("changes")
        note = f" 레포 폴더의 커밋하지 않은 변경 {left}개는 옮기지 않았어요(그대로 남아 있어요)." if left else ""
        self._tell(s, f"worktree `{dest}`(브랜치 `{branch}`)를 만들었어요. 다음 턴부터 여기서 해요.{note}",
                   f"(Moonlet 안내) 집주인이 작업 폴더를 worktree `{dest}`(브랜치 `{branch}`)로 옮겼다. 이제부터 이 폴더에서 일해라.",
                   worktree=str(dest))
        return self.summary(self.store.session(sid))

    def _tell(self, s: dict, notice: str, note: str, **data) -> None:
        """대화에 알림 줄 + Claude Code 세션이면 다음 턴 앞에 한 번 알린다(작업 폴더·브랜치가 바뀐 것을 모르고 이어 가지 않게)."""
        self.emit(s["id"], None, "notice", {"text": notice, **data})
        if s["backend"] == "claude":
            self.bg_notes.setdefault(s["id"], []).append(note)


def _cron_raw(expr) -> str:
    try:
        return cron.parse(str(expr or "")).raw
    except cron.CronError as e:
        raise EngineError("bad_cron", str(e), 400) from None


def cron_preview(expr: str, n: int = 5) -> dict:
    """앱 예약 화면의 미리보기(DV-544): 사람이 읽는 주기 · 다음 n번(epoch) · 가장 짧은 간격 · 사용량 경고."""
    raw, now = _cron_raw(expr), datetime.now()
    gap = cron.min_gap_minutes(raw, now)
    return {"cron": raw, "when": cron.describe(raw), "next": [d.timestamp() for d in cron.upcoming(raw, now, max(1, min(n, 10)))],
            "min_gap": gap, "frequent": gap is not None and gap < cron.FREQUENT_MINUTES}


def _schedule_view(sc: dict) -> dict:
    """스킬 list·add 응답(문자열 시각)과 앱 화면(epoch·일시정지·model·effort)이 같이 쓴다. 한 번짜리는 once_at(epoch)이 있다."""
    once = sc.get("once_at")
    if once is not None:
        at = datetime.fromtimestamp(once)
        nxt, when = (None if sc["last_run"] else at), f"한 번 · {at:%Y-%m-%d %H:%M}" + (" · 끝남" if sc["last_run"] else "")
    else:
        nxt, when = cron.parse(sc["cron"]).next_after(datetime.now()), cron.describe(sc["cron"])
    return {"id": sc["id"], "name": sc["name"], "cron": sc["cron"], "when": when, "once_at": once,
            "prompt": sc["prompt"], "next_run": nxt.strftime("%Y-%m-%d %H:%M") if nxt else None,
            "last_run": datetime.fromtimestamp(sc["last_run"]).strftime("%Y-%m-%d %H:%M") if sc["last_run"] else None,
            "paused": bool(sc.get("paused")), "repo_id": sc["repo_id"], "model": sc["model"], "effort": sc["effort"],
            "backend": sc.get("backend") or "claude", "next_at": nxt.timestamp() if nxt else None}


def always_rule(tool_name: str, tool_input: dict) -> dict:
    """[항상]이 허용하는 범위: 같은 도구 + 같은 경로(MCP 도구는 도구 이름만, 경로가 없는 도구는 명령·주소까지)."""
    if tool_name.startswith("mcp__"):
        return {"tool": tool_name}
    for key in ("file_path", "notebook_path", "path", "command", "url"):
        if isinstance(tool_input.get(key), str) and tool_input[key]:
            return {"tool": tool_name, key: tool_input[key]}
    return {"tool": tool_name}


def choice_spec_error(question, options) -> str | None:
    """선택지 스펙 검사(설계 7.5): 선택지 1~10개, 질문·선택지 글은 200자까지. 맞으면 None."""
    if not isinstance(question, str) or not question.strip():
        return "question(질문 글)이 비어 있다"
    if len(question) > CHOICE_LEN:
        return f"question이 {CHOICE_LEN}자를 넘는다({len(question)}자)"
    if not isinstance(options, list) or not options:
        return "options(선택지)가 없다 — 1개 이상 줘라"
    if len(options) > CHOICE_MAX:
        return f"선택지가 {CHOICE_MAX}개를 넘는다({len(options)}개)"
    for i, o in enumerate(options, 1):
        if not isinstance(o, str) or not o.strip():
            return f"{i}번째 선택지가 빈 글이다"
        if len(o) > CHOICE_LEN:
            return f"{i}번째 선택지가 {CHOICE_LEN}자를 넘는다({len(o)}자)"
    if len({o.strip() for o in options}) != len(options):
        return "같은 선택지가 두 번 있다"
    return None


