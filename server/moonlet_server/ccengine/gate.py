"""첫 쓰기 게이트·보호 경로 판단(설계 7.2, Ikran `core/gate.py`와 같은 뜻으로 새로 씀). 순수 함수만.

- 세션의 첫 "레포 안 쓰기"면 worktree/main을 묻는다(GATE). 한 번 정하면 다시 묻지 않는다.
- 쓰기 도구(Edit·Write·MultiEdit·NotebookEdit)는 경로로, Bash는 읽기 명령이 아니면 쓰기로 본다(애매하면 묻는 쪽).
- 보호 경로(`~/srv/moonlet/secrets`)를 경로로 쓰는 도구 입력은 거절한다(분명한 경우만 막는 그물 — 글 속 단어는 두고, DV-633).
"""

import os
import re
import shlex

WRITE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_READ_CMDS = frozenset({
    "cd", "ls", "cat", "pwd", "echo", "grep", "rg", "find", "head", "tail", "wc", "which", "file", "stat", "tree",
    "date", "whoami", "ps", "df", "du", "true", "test", "sort", "uniq", "diff", "less", "more",
})
_GIT_READ = frozenset({"status", "log", "diff", "show", "branch", "blame", "describe", "ls-files", "rev-parse", "remote", "config"})
_SEPARATORS = frozenset({"&&", "||", ";", "|", "&"})
# 셸 제어 단어는 명령이 아니다 — 건너뛰고 뒤 단어로 본다. `for x in …` 머리는 반복 목록이라 조각째 뺀다(DV-695).
_SHELL_KEYWORDS = frozenset({"do", "done", "then", "else", "elif", "if", "fi", "while", "until", "!", "{", "}"})
_LOOP_HEADS = frozenset({"for", "select"})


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
            tokens = _drop_null_redirects(list(lex))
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
            while words and words[0] in _SHELL_KEYWORDS:
                words = words[1:]
            if not words or words[0] in _LOOP_HEADS:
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


def _drop_null_redirects(tokens: list[str]) -> list[str]:
    """파일에 안 쓰는 리다이렉트(`2>/dev/null`·`2>&1`·`&>/dev/null`)를 뺀다 — 남은 `>`는 쓰기(LEADER-663)."""
    out, i = [], 0
    while i < len(tokens):
        t, nxt = tokens[i], tokens[i + 1] if i + 1 < len(tokens) else ""
        if ">" in t and set(t) <= set("<>&|") and (nxt == "/dev/null" or (t.endswith("&") and nxt.isdigit())):
            if out and out[-1].isdigit():
                out.pop()
            i += 2
            continue
        out.append(t)
        i += 1
    return out


_TF_SHELL =re.compile(r"\btaskforce\b.*\bhuman\b.*\b(send|apply|answer)\b", re.S)
TF_SHELL_REASON = ("moonlet tf에 지시하거나 답할 때는 셸로 taskforce를 부르지 말고 mcp__moonlet_tf__send 도구를 써라"
                   "(보고·결정이 이 대화로 돌아온다). 결정 답은 mcp__moonlet_tf__answer로 카드를 띄워 집주인이 고른다.")


def tf_shell_send(command: str) -> bool:
    """옛 길(셸로 `taskforce human … send|apply|answer`)인가 — 엔진 tf 창구로 돌려보내는 그물(AR-32)."""
    return bool(_TF_SHELL.search(command or ""))


def tf_guards(guard: str, repo: str, cwd: str) -> list[str]:
    """셸 tf 지시를 막을 폴더: moonlet tf 폴더(guard), 그리고 그 레포를 worktree로 연 세션이면 그 worktree(cwd)."""
    return [guard, cwd] if repo and cwd and is_within(os.path.realpath(repo), os.path.realpath(guard)) else [guard]


def tf_targets(command: str, cwd: str, guards: list[str]) -> bool:
    """셸 tf 명령이 지키는 인스턴스(guards — moonlet tf 폴더)를 겨누나: 그 폴더 안에서 돌거나, 명령에 그 폴더 경로가 나온다
    (`~/…`·절대 경로·cwd 기준 상대 경로). 다른 인스턴스(tftf 등)를 부르는 셸 tf는 막지 않는다(집주인 지시 LEADER-688).
    cwd를 모르면 겨눈 곳을 가릴 수 없어 막는 쪽(True)."""
    roots = [os.path.realpath(os.path.expanduser(g)) for g in guards if g]
    if not cwd or any(is_within(os.path.realpath(cwd), r) for r in roots):
        return True
    if touches_protected({"command": command}, roots, "Bash"):
        return True
    return any(
        is_within(os.path.realpath(os.path.join(cwd, w)), r)
        for w in _words(_drop_quoted_text(command)) if w.startswith(".") or "/" in w for r in roots)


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


def grok_cut(tool_name: str, tool_input: dict, protected: list[str], tf_state: str, who: str = "grok이",
             cwd: str = "", repo: str = "") -> str | None:
    """grok·Codex·OpenCode 도구 호출을 뒤에서 보는 그물(UP-193 B·UP-199 A — 샌드박스 없이 지켜보다 끊기). 끊을 까닭 글, 아니면 None.
    - 비밀 폴더: 도구 입력이 그 경로를 경로로 쓰면(읽기도, 글 내용 칸은 빼고 — DV-633).
    - 셸로 taskforce·tf 부르기: tf 지시가 그리핀 창구(연결 표·`tf_ticket` 기록)를 거치지 않고 나가지 않게.
      claude는 셸 tf 지시를 돌기 전에 거절하지만(hook) 이 그물은 돈 뒤에 끊으므로 읽기도 막는다 — 창구 MCP(`moonlet_tf`)에 같은 읽기가 있다(DV-618).
      tf 상태 폴더의 인스턴스(moonlet tf)를 겨눌 때만 — 다른 인스턴스는 막지 않는다(`tf_targets`, LEADER-688). cwd: 도구가 도는 폴더, repo: 세션 레포.
    - tf 상태 폴더 쓰기: 쓰기 도구 · 쓰는 셸 명령 · 모르는 도구(에이전트 고유 이름)가 그 경로를 품으면. 엔진 MCP 도구는 엔진이 처리하므로 뺀다."""
    p = touches_protected(tool_input, protected, tool_name)
    if p:
        return f"{who} 비밀 폴더 `{p}`를 건드리려 해서 이 턴을 끊었어요"
    cmd = tool_input.get("command") if tool_name == "Bash" else None
    if tool_name == "Bash" and not isinstance(cmd, str):
        cmd = " ".join(_strings(tool_input))
    guard = os.path.dirname(os.path.normpath(os.path.expanduser(tf_state)))
    if cmd is not None and tf_command(cmd) and tf_targets(cmd, cwd, tf_guards(guard, repo, cwd)):
        return f"{who} 셸로 tf(taskforce)를 부르려 해서 이 턴을 끊었어요 — tf 일은 tf 창구 도구(moonlet_tf send·show·inbox·answer·cancel)로 해요"
    if touches_protected(tool_input, [tf_state], tool_name):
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


# 글 내용 칸 — 경로로 쓰이지 않으니 여기 보이는 단어는 접근이 아니다(DV-633). Glob의 pattern은 경로라 본다.
_TEXT_KEYS = frozenset({
    "old_string", "new_string", "content", "new_source", "body", "title", "text", "message",
    "description", "prompt", "query", "summary", "reason", "pattern",
})
_GREP_CMDS = frozenset({"grep", "egrep", "fgrep", "rg", "ag"})
_TEXT_FLAGS = frozenset({"-m", "--message", "--grep", "-S", "-G", "-e", "--regexp"})  # 다음 낱말이 글·패턴인 옵션


def touches_protected(tool_input: dict, protected: list[str], tool_name: str = "") -> str | None:
    """도구 입력이 보호 경로를 경로로 쓰면 그 경로를 돌려준다(DV-633 — 글 속 단어만으로는 막지 않는다).
    - 글 내용 칸(`_TEXT_KEYS`)은 보지 않는다. 나머지 칸(file_path·path·command 등)만 본다.
    - 절대 경로·`~/`·`$HOME/` 꼴은 그 칸 어디에 있든 잡는다(`python -c "open('…')"`도).
    - 홈 기준 상대 경로는 셸 낱말이 그것이거나 그 아래일 때만 잡는다(`cat <상대>/x`). 빈칸 낀 글·grep 패턴은 빼고 본다."""
    values = [_drop_quoted_text(v) for v in _path_strings(tool_input, "glob" in tool_name.lower())]
    if not values:
        return None
    words = [w for v in values for w in _words(v)]
    home = os.path.expanduser("~")
    for p in protected:
        p = os.path.normpath(os.path.expanduser(p))
        forms = [re.escape(p)]
        rel = os.path.relpath(p, home) if is_within(p, home) and p != home else None
        if rel:
            forms += ["~/" + re.escape(rel), r"\$\{?HOME\}?/" + re.escape(rel)]
        anchored = re.compile(r"(?<![\w.-])(?:" + "|".join(forms) + r")(?![\w.-])")
        if any(anchored.search(v) for v in values):
            return p
        if rel and any(w == rel or w.startswith(rel + "/") for w in words):
            return p
    return None


_QUOTED = r"""(?P<q>"(?:[^"\\]|\\.)*"|'[^']*')"""
_TEXT_ARG = re.compile(r"(?<!\S)(?:--body|--title|--message|--notes|-m)(?:=|\s+)" + _QUOTED)
_GH_TEXT_ARG = re.compile(r"(?<!\S)-[bt]\s+" + _QUOTED)
_HEREDOC = re.compile(r"""^"\$\(cat <<-?(['"])(\w+)\1\n(.*)\n\2\n?\)"$""", re.S)


def _quiet_heredoc(q: str) -> bool:
    """`"$(cat <<'EOF' … EOF)"` — 펼치지 않는 heredoc 하나만 있어 안에서 명령이 돌지 않나(끝 줄이 본문에 또 나오면 아님)."""
    m = _HEREDOC.match(q)
    return bool(m) and m.group(2) not in m.group(3).split("\n")


def _drop_quoted_text(value: str) -> str:
    """셸 명령에서 글 옵션(`--body "…"`·`-m '…'`, gh면 `-b`·`-t`도)의 따옴표 값을 뺀다 — issue 본문에 적은 경로는 접근이 아니다(LEADER-663).
    값 안에 `$(`·`` ` ``가 있으면(명령이 돈다) 그대로 둔다. 예외: `_quiet_heredoc`."""
    def drop(m: re.Match) -> str:
        q = m.group("q")
        if q[0] == '"' and ("$(" in q or "`" in q) and not _quiet_heredoc(q):  # 작은따옴표 안은 펼치지 않는다
            return m.group(0)
        return m.group(0)[: m.start("q") - m.start()] + "''"
    value = _TEXT_ARG.sub(drop, value)
    return _GH_TEXT_ARG.sub(drop, value) if re.search(r"(?<![\w.-])gh\s", value) else value


def _path_strings(v, glob: bool, key: str = "") -> list[str]:
    """글 내용 칸을 뺀 문자열 값들."""
    if key in _TEXT_KEYS and not (glob and key == "pattern"):
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for k, x in v.items() for s in _path_strings(x, glob, str(k))]
    if isinstance(v, list):
        return [s for x in v for s in _path_strings(x, glob, key)]
    return []


def _words(value: str) -> list[str]:
    """셸 낱말로 나눠 경로일 수 있는 것만(빈칸 낀 낱말·grep/rg 패턴·`-m`·`--grep` 값 빼고, `a=b`는 b, 앞 `./`는 뗌)."""
    out: list[str] = []
    for line in value.split("\n"):
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=";()<>&|")
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError:
            tokens = line.split()
        segment: list[str] = []
        for tok in [*tokens, ";"]:
            if tok not in _SEPARATORS and tok not in ("(", ")"):
                segment.append(tok)
                continue
            if segment and os.path.basename(segment[0]) in _GREP_CMDS and not any(
                    w in _TEXT_FLAGS or w in ("-f", "--file") for w in segment):
                segment = segment[:1] + _drop_first_positional(segment[1:])
            segment = [w for i, w in enumerate(segment)
                       if not (i and segment[i - 1] in _TEXT_FLAGS) and w.split("=", 1)[0] not in _TEXT_FLAGS]
            for w in segment:
                w = w.split("=", 1)[1] if "=" in w and not w.startswith(("/", "~", ".")) else w
                while w.startswith("./"):
                    w = w[2:]
                if w and not any(c.isspace() for c in w):
                    out.append(w)
            segment = []
    return out


def _drop_first_positional(words: list[str]) -> list[str]:
    for i, w in enumerate(words):
        if not w.startswith("-"):
            return words[:i] + words[i + 1:]
    return words


def _strings(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for x in v.values() for s in _strings(x)]
    if isinstance(v, list):
        return [s for x in v for s in _strings(x)]
    return []
