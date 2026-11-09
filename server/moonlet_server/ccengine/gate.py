"""첫 쓰기 게이트·보호 경로 판단(설계 7.2, Ikran `core/gate.py`와 같은 뜻으로 새로 씀). 순수 함수만.

- 세션의 첫 "레포 안 쓰기"면 worktree/main을 묻는다(GATE). 한 번 정하면 다시 묻지 않는다.
- 쓰기 도구(Edit·Write·MultiEdit·NotebookEdit)는 경로로, Bash는 읽기 명령이 아니면 쓰기로 본다(애매하면 묻는 쪽).
- 보호 경로(`~/srv/moonlet/secrets`)를 건드리는 도구 입력은 거절한다(분명한 경우만 막는 그물).
"""

import os
import re
import shlex

WRITE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_READ_CMDS = frozenset({
    "ls", "cat", "pwd", "echo", "grep", "rg", "find", "head", "tail", "wc", "which", "file", "stat", "tree",
    "date", "whoami", "ps", "df", "du", "true", "test", "sort", "uniq", "diff", "less", "more",
})
_GIT_READ = frozenset({"status", "log", "diff", "show", "branch", "blame", "describe", "ls-files", "rev-parse", "remote", "config"})
_SEPARATORS = frozenset({"&&", "||", ";", "|", "&"})


def is_within(path: str, root: str) -> bool:
    root_n, path_n = os.path.normpath(root), os.path.normpath(path)
    return path_n == root_n or path_n.startswith(root_n + os.sep)


def bash_writes(command: str) -> bool:
    """읽기만 하는 명령이면 False. 나머지(쓰기·모르는 명령·파싱 불가·리다이렉트·치환)는 True."""
    cmd = command.strip()
    if not cmd:
        return False
    if any(m in cmd for m in ("$(", "`", "<(", ">(")):
        return True
    for line in cmd.split("\n"):
        if not line.strip():
            continue
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=";()<>&|")
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError:
            return True
        if any(">" in t for t in tokens):
            return True
        segment: list[str] = []
        for tok in [*tokens, ";"]:
            if tok not in _SEPARATORS:
                segment.append(tok)
                continue
            words = [w for w in segment if w != "<"]
            segment = []
            if not words:
                continue
            head = os.path.basename(words[0])
            if head == "git":
                if (words[1] if len(words) > 1 else "") not in _GIT_READ:
                    return True
            elif head == "sed":
                if any(w.startswith("-i") or w == "--in-place" for w in words[1:]):
                    return True
            elif head not in _READ_CMDS:
                return True
    return False


_TF_SHELL = re.compile(r"\btaskforce\b.*\bhuman\b.*\b(send|apply|answer)\b", re.S)
TF_SHELL_REASON = ("tf에 지시하거나 답할 때는 셸로 taskforce를 부르지 말고 mcp__moonlet_tf__send 도구를 써라"
                   "(보고·결정이 이 대화로 돌아온다). 결정 답은 mcp__moonlet_tf__answer로 카드를 띄워 집주인이 고른다.")


def tf_shell_send(command: str) -> bool:
    """옛 길(셸로 `taskforce human … send|apply|answer`)인가 — 엔진 tf 창구로 돌려보내는 그물(AR-32)."""
    return bool(_TF_SHELL.search(command or ""))


_TF_BINS = frozenset({"taskforce", "tf"})
_WRAPPERS = frozenset({"env", "sudo", "exec", "nohup", "command", "time", "nice", "xargs", "uvx"})
_SHELLS = frozenset({"bash", "sh", "zsh"})
READ_TOOLS = frozenset({"Read", "Grep", "Glob", "WebSearch", "WebFetch", "Task"})
ENGINE_MCP = ("mcp__moonlet__", "mcp__moonlet_tf__")  # 엔진 MCP 도구(claude 이름) — 일은 엔진 훅 API가 한다


def tf_command(command: str) -> bool:
    """셸 명령이 taskforce·tf를 부르나(UP-193 B). 줄·`;|&`·`$(`로 나눈 조각마다 맨 앞 단어를 본다 —
    `VAR=값`·env·sudo·`uv run`을 건너뛰고, 경로가 붙어도(`.venv/bin/tf`) 잡는다. `bash -c "…"`는 안쪽도 본다.
    `python -m taskforce`도 잡는다. 파싱이 안 되면 공백으로 나눠 같은 규칙을 쓴다."""
    cmd = command or ""
    if re.search(r"-m\s+taskforce\b", cmd):
        return True
    for line in cmd.split("\n"):
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=";()<>&|")
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError:
            tokens = line.split()
        segment: list[str] = []
        for tok in [*tokens, ";"]:
            if tok not in _SEPARATORS and tok not in ("(", ")"):
                segment.append(tok.lstrip("$`"))
                continue
            words = [w for w in segment if w]
            segment = []
            while words and (words[0].startswith("-") or "=" in words[0] or os.path.basename(words[0]) in _WRAPPERS
                             or words[:2] == ["uv", "run"]):
                words = words[2:] if words[:2] == ["uv", "run"] else words[1:]
            if not words:
                continue
            head = os.path.basename(words[0])
            if head in _TF_BINS:
                return True
            if head in _SHELLS and "-c" in words[1:-1] and tf_command(words[words.index("-c", 1) + 1]):
                return True
    return False


def grok_cut(tool_name: str, tool_input: dict, protected: list[str], tf_state: str, who: str = "grok이") -> str | None:
    """grok·Codex·OpenCode 도구 호출을 뒤에서 보는 그물(UP-193 B·UP-199 A — 샌드박스 없이 지켜보다 끊기). 끊을 까닭 글, 아니면 None.
    - 비밀 폴더: 도구 입력 어디든 보이면(읽기도).
    - 셸로 taskforce·tf 부르기: tf 지시가 그리핀 창구(연결 표·`tf_ticket` 기록)를 거치지 않고 나가지 않게.
      claude는 셸 tf 지시를 돌기 전에 거절하지만(hook) 이 그물은 돈 뒤에 끊으므로 읽기도 막는다 — 창구 MCP(`moonlet_tf`)에 같은 읽기가 있다(DV-618).
    - tf 상태 폴더 쓰기: 쓰기 도구 · 쓰는 셸 명령 · 모르는 도구(에이전트 고유 이름)가 그 경로를 품으면. 엔진 MCP 도구는 엔진이 처리하므로 뺀다."""
    p = touches_protected(tool_input, protected)
    if p:
        return f"{who} 비밀 폴더 `{p}`를 건드리려 해서 이 턴을 끊었어요"
    cmd = tool_input.get("command") if tool_name == "Bash" else None
    if tool_name == "Bash" and not isinstance(cmd, str):
        cmd = " ".join(_strings(tool_input))
    if cmd is not None and tf_command(cmd):
        return f"{who} 셸로 tf(taskforce)를 부르려 해서 이 턴을 끊었어요 — tf 일은 tf 창구 도구(moonlet_tf send·show·inbox·answer)로 해요"
    if touches_protected(tool_input, [tf_state]):
        writes = bash_writes(cmd) if cmd is not None else not (tool_name in READ_TOOLS or tool_name.startswith(ENGINE_MCP))
        if writes:
            return f"{who} tf 상태 폴더 `{os.path.normpath(os.path.expanduser(tf_state))}`에 쓰려 해서 이 턴을 끊었어요"
    return None


def needs_workspace_choice(tool_name: str, tool_input: dict, repo_path: str, workspace: str) -> bool:
    """이 도구 호출이 아직 정하지 않은 세션의 첫 레포 안 쓰기인가."""
    if workspace != "none":
        return False
    if tool_name in WRITE_TOOLS:
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        if not isinstance(path, str) or not path:
            return True
        resolved = path if os.path.isabs(path) else os.path.join(repo_path, path)
        return is_within(os.path.realpath(resolved), os.path.realpath(repo_path))
    if tool_name == "Bash":
        return bash_writes(str(tool_input.get("command", "")))
    return False


def touches_protected(tool_input: dict, protected: list[str]) -> str | None:
    """도구 입력 글 어디든 보호 경로가 보이면 그 경로를 돌려준다."""
    blob = " ".join(_strings(tool_input))
    home = os.path.expanduser("~")
    for p in protected:
        p = os.path.normpath(os.path.expanduser(p))
        forms = {p}
        if is_within(p, home):
            forms.add(os.path.relpath(p, home))  # ~/…, $HOME/…, 홈에서 상대 경로 모두 이 꼬리를 품는다
        if any(f in blob for f in forms):
            return p
    return None


def _strings(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for x in v.values() for s in _strings(x)]
    if isinstance(v, list):
        return [s for x in v for s in _strings(x)]
    return []
