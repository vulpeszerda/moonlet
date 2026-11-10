"""Bash 명령이 읽기만 하나 — 그리핀 감시·첫 쓰기 게이트가 쓰는 판정(issue #479). 순수 함수만.

규칙은 "읽기 목록에 있는 명령만 읽기, 나머지(모르는 명령·파싱 불가)는 쓰기"다(DV-729 — 기본값은 그대로).
신고마다 한 꼴씩 넓히지 않게, 셸 문법(리다이렉트·반복문·case·서브셸·조건·대입·함수·명령 치환·here-doc)은
여기서 한 번에 알아보고 안쪽 명령마다 같은 규칙으로 본다. 읽기 목록에 있어도 쓰는 옵션(`find -delete` 등)은 쓰기다.
"""

import os
import re

_READ_CMDS = frozenset({
    "cd", "ls", "cat", "pwd", "echo", "printf", "grep", "rg", "find", "head", "tail", "wc", "which", "file", "stat",
    "tree", "date", "whoami", "ps", "df", "du", "true", "false", "test", "[", "[[", "((", ":", "sort", "uniq", "diff",
    "less", "more", "jq", "cut", "tr", "readlink", "realpath", "basename", "dirname", "sleep",
    "export", "local", "declare", "typeset", "readonly", "unset", "read", "shift", "set",
})
_GIT_READ = frozenset({"status", "log", "diff", "show", "branch", "blame", "describe", "ls-files", "rev-parse", "remote",
                       "config"})
# 명령 자리에서만 셸 예약어 — 건너뛰고 뒤 단어로 본다(DV-695)
_RESERVED = frozenset({"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "time"})
_META = frozenset(" \t\n;&|()<>")
_OPS = (";;&", ";;", ";&", "&&", "||", "|&", ";", "&", "|", "(", ")")
_REDIRECT = re.compile(r"\d*(?:&>>|&>|>>|>\||>&|>|<<<|<<-|<<|<>|<&|<)")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?\+?=")


class _Writes(Exception):
    """쓰기(또는 알아볼 수 없음)를 찾음 — 더 볼 것 없이 True."""


def bash_writes(command: str) -> bool:
    """읽기만 하는 명령이면 False. 나머지(쓰기·모르는 명령·파싱 불가·파일 리다이렉트)는 True."""
    try:
        _check(command or "", 0)
    except _Writes:
        return True
    return False


def _check(src: str, depth: int) -> None:
    """명령 목록 하나를 훑어 쓰는 단순 명령이 있으면 _Writes."""
    if depth > 8:
        raise _Writes
    toks = [*_tokens(src, depth), ("op", "\n")]
    funcs: set[str] = set()   # 이 명령 안에서 정의한 함수 — 몸통은 정의한 자리에서 봤다
    cases: list[str] = []     # 열린 case마다 "head"(case … in) · "pat"(a|b) ) · "body"
    seg: list[str] = []
    loop_head = False         # for·select 머리: 다음 구분자까지 반복 목록(치환은 낱말을 읽을 때 봤다)
    i = 0
    while i < len(toks):
        kind, v = toks[i]
        i += 1
        state = cases[-1] if cases else None
        if state == "head":
            if kind == "w" and v == "in":
                cases[-1] = "pat"
            continue
        if state == "pat":
            if kind == "w" and v == "esac":
                cases.pop()
            elif (kind, v) == ("op", ")"):
                cases[-1] = "body"
            continue
        if kind == "w":
            if loop_head:
                continue
            if not seg:
                if v in _RESERVED:
                    continue
                if v in ("for", "select"):
                    loop_head = True
                    continue
                if v == "case":
                    cases.append("head")
                    continue
                if v == "esac" and state == "body":
                    cases.pop()
                    continue
                if v == "function" and i < len(toks) and toks[i][0] == "w":
                    funcs.add(toks[i][1])
                    i += 3 if toks[i + 1:i + 3] == [("op", "("), ("op", ")")] else 1
                    continue
            seg.append(v)
            continue
        if v == "(" and seg:  # `f() { … }` 말고 낱말 뒤 `(`는 문법 오류
            if len(seg) == 1 and toks[i:i + 1] == [("op", ")")]:
                funcs.add(seg[0])
                seg, i = [], i + 1
                continue
            raise _Writes
        if seg and _simple_writes(seg, funcs):
            raise _Writes
        seg, loop_head = [], False
        if v in (";;", ";&", ";;&"):
            if state != "body":
                raise _Writes
            cases[-1] = "pat"


def _simple_writes(words: list[str], funcs: set[str]) -> bool:
    while words and _ASSIGN.match(words[0]):  # `X=값 명령` · 대입만 있는 명령
        words = words[1:]
    if not words or words[0] in funcs:
        return False
    head, args = os.path.basename(words[0]), words[1:]
    if head in _ARG_WRITES:
        return _ARG_WRITES[head](args)
    return head not in _READ_CMDS


# ── 읽기 목록에 있어도 쓰는 옵션(issue #479 2절) ──

def _find_writes(args: list[str]) -> bool:
    return any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fls") or a.startswith("-fprint") for a in args)


def _sort_writes(args: list[str]) -> bool:
    # `-o 파일`(`-ro 파일`처럼 묶여도), `--output`, 다른 프로그램을 돌리는 `--compress-program`
    return any(a.startswith(("--output", "--compress-program")) or (re.match(r"-[^-]", a) and "o" in a) for a in args)


def _tree_writes(args: list[str]) -> bool:
    return any(a.startswith(("-o", "--output")) or a == "-R" for a in args)  # -R은 폴더마다 00Tree.html을 쓴다


def _uniq_writes(args: list[str]) -> bool:
    pos, i = [], 0
    while i < len(args):
        a = args[i]
        i += 2 if a in ("-f", "-s", "-w") else 1
        if a == "-" or not a.startswith("-"):
            pos.append(a)
    return len(pos) > 1  # `uniq 입력 출력`은 출력 파일에 쓴다


def _rg_writes(args: list[str]) -> bool:
    return any(a.startswith("--pre") for a in args)  # 파일마다 다른 프로그램을 돌린다


_SED_FLAGS = frozenset("nErsuz")
_SED_LONG = frozenset({"--quiet", "--silent", "--regexp-extended", "--separate", "--unbuffered", "--null-data",
                       "--posix", "--debug", "--sandbox"})


def _sed_writes(args: list[str]) -> bool:
    """`-i`·`-f 스크립트파일`(내용을 모른다)·모르는 옵션, 또는 스크립트 안의 쓰기 명령이면 쓰기(issue #482)."""
    scripts, pos, i = [], [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            pos += args[i:]
            break
        if a.startswith("--expression"):
            if "=" in a:
                scripts.append(a.split("=", 1)[1])
            elif i < len(args):
                scripts.append(args[i])
                i += 1
            else:
                return True
        elif a.startswith("--line-length="):
            pass
        elif a.startswith("--"):
            if a not in _SED_LONG:
                return True  # --in-place·--file 등
        elif a.startswith("-") and len(a) > 1:
            for k, c in enumerate(a[1:], 2):
                if c == "e":
                    if a[k:]:
                        scripts.append(a[k:])
                    elif i < len(args):
                        scripts.append(args[i])
                        i += 1
                    else:
                        return True
                    break
                if c == "l":
                    i += 0 if a[k:] else 1
                    break
                if c not in _SED_FLAGS:
                    return True  # -i·-f 등
        else:
            pos.append(a)
    if not scripts:
        if not pos:
            return True
        scripts = [pos[0]]
    return _sed_script_writes("\n".join(scripts))


def _sed_script_writes(s: str) -> bool:
    """sed 스크립트에 `w`·`W`·`e` 명령이나 `s///w`·`s///e`가 있으면 True. 알아볼 수 없어도 True."""
    n, i = len(s), 0

    def delimited(j: int, d: str, regex: bool) -> int:
        """구분자 d로 끝나는 칸 하나를 건너뛰고 그 다음 자리. 정규식이면 `[…]` 안의 d는 글자다."""
        while j < n and s[j] != d:
            if s[j] == "\\":
                j += 1
            elif regex and s[j] == "[":
                k = j + 1 + (s[j + 1:j + 2] == "^")
                k += s[k:k + 1] == "]"
                while k < n and s[k] != "]":
                    k = s.find(":]", k + 2) + 2 if s.startswith("[:", k) and ":]" in s[k + 2:] else k + 1
                j = k
            j += 1
        if j >= n:
            raise _Writes
        return j + 1

    def address(j: int) -> int:
        if j < n and s[j] == "/":
            j = delimited(j + 1, "/", True)
        elif j < n and s[j] == "\\" and j + 1 < n:
            j = delimited(j + 2, s[j + 1], True)
        else:
            while j < n and (s[j].isdigit() or s[j] in "$~+"):
                j += 1
        while j < n and s[j] in "IM":
            j += 1
        return j

    def to_line_end(j: int) -> int:
        k = s.find("\n", j)
        return n if k < 0 else k

    try:
        while i < n:
            if s[i] in " \t\n;{}":
                i += 1
                continue
            if s[i] == "#":
                i = to_line_end(i)
                continue
            i = address(i)
            if i < n and s[i] == ",":
                i = address(i + 1)
            while i < n and s[i] in " \t!":
                i += 1
            if i >= n:
                return True
            c, i = s[i], i + 1
            if c in "wWe":
                return True
            if c == "{":  # 묶음 — 뒤에 바로 명령이 온다
                continue
            if c in "=dDgGhHnNpPxzF}":
                pass
            elif c in "qQlL":
                while i < n and (s[i].isdigit() or s[i] in " \t"):
                    i += 1
            elif c in ":btTv":  # 이름표 — `;`나 줄 끝까지
                while i < n and s[i] not in ";\n":
                    i += 1
            elif c in "rR":  # 읽을 파일 이름 — 줄 끝까지
                i = to_line_end(i)
            elif c in "aic":  # 덧붙일 글 — `\`로 끝나는 줄은 다음 줄로 이어진다
                while True:
                    i = to_line_end(i)
                    if i >= n or (len(s[:i]) - len(s[:i].rstrip("\\"))) % 2 == 0:
                        break
                    i += 1
            elif c in "sy":
                if i >= n or s[i] in "\\\n":
                    return True
                d = s[i]
                i = delimited(delimited(i + 1, d, c == "s"), d, False)
                while c == "s" and i < n and s[i] not in ";\n}# \t":
                    if s[i] in "we":
                        return True
                    if s[i] not in "gpiImM0123456789":
                        return True
                    i += 1
            else:
                return True
            while i < n and s[i] in " \t":
                i += 1
            if i < n and s[i] not in ";\n}#":
                return True
    except _Writes:
        return True
    return False


def _xargs_writes(args: list[str]) -> bool:
    """`xargs [옵션] 명령 …` — 뒤 명령을 같은 규칙으로 본다. 명령이 없으면 echo."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        i += 1
        if a == "--":
            break
        if a in ("-I", "-n", "-P", "-d", "-L", "-s", "-E", "-a") or a in (
                "--max-args", "--max-procs", "--delimiter", "--arg-file", "--max-lines", "--max-chars", "--eof"):
            i += 1
    return _simple_writes(args[i:], set())


_BRANCH_VALUE = frozenset({"--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--sort", "--format"})
_BRANCH_LONG = frozenset({"--all", "--remotes", "--verbose", "--quiet", "--show-current", "--color", "--no-color",
                          "--column", "--no-column", "--ignore-case", "--omit-empty", "--abbrev", "--no-abbrev"})


def _git_branch_writes(args: list[str]) -> bool:
    """목록 보기만 읽기. `-d`·`-D`·`-m`·`-c`·`-u`·`-f`·`-t`나, `--list` 없이 이름을 주면(새 가지) 쓰기."""
    listing, names, i = False, [], 0
    while i < len(args):
        a = args[i]
        i += 1
        key = a.split("=", 1)[0]
        if a in ("-l", "--list") or key in _BRANCH_VALUE:
            listing = True
            i += 1 if a in _BRANCH_VALUE else 0
        elif a.startswith("--"):
            if key not in _BRANCH_LONG:
                return True
        elif a.startswith("-") and len(a) > 1:
            if set(a[1:]) - set("avrlq"):
                return True
            listing = listing or "l" in a
        else:
            names.append(a)
    return bool(names) and not listing


_CONFIG_READ = frozenset({"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool",
                          "--list", "-l"})
_CONFIG_WRITE = frozenset({"--add", "--unset", "--unset-all", "--replace-all", "--rename-section", "--remove-section",
                           "-e", "--edit"})


def _git_config_writes(args: list[str]) -> bool:
    """`git config 키`·`--get`·`--list`·`get`·`list`는 읽기. 값을 넣는 꼴(`키 값`·`set`·`--add` …)은 쓰기."""
    read, pos, i = False, [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in _CONFIG_WRITE:
            return True
        if a in _CONFIG_READ:
            read = True
        elif a in ("-f", "--file", "--blob", "--type", "--default"):
            i += 1
        elif not a.startswith("-"):
            pos.append(a)
    if pos and pos[0] in ("get", "list"):
        return False
    if pos and pos[0] in ("set", "unset", "rename-section", "remove-section", "edit"):
        return True
    return not read and len(pos) > 1


def _git_remote_writes(args: list[str]) -> bool:
    pos = [a for a in args if not a.startswith("-")]
    return bool(pos) and pos[0] not in ("show", "get-url")


def _git_writes(args: list[str]) -> bool:
    i = 0
    while i < len(args) and args[i].startswith("-"):  # 전역 옵션 — `-c`(설정 덮어쓰기)처럼 모르는 것은 쓰기
        a = args[i]
        if a == "-C":
            i += 2
        elif a in ("--no-pager", "-P", "--no-optional-locks") or a.startswith(("--git-dir=", "--work-tree=")):
            i += 1
        else:
            return True
    if i >= len(args):
        return False
    sub, rest = args[i], args[i + 1:]
    if any(a.startswith("--output") for a in rest):  # `git diff/log/show --output=파일`
        return True
    sub_check = {"branch": _git_branch_writes, "config": _git_config_writes, "remote": _git_remote_writes}.get(sub)
    return sub_check(rest) if sub_check else sub not in _GIT_READ


_ARG_WRITES = {
    "find": _find_writes, "sort": _sort_writes, "tree": _tree_writes, "uniq": _uniq_writes, "rg": _rg_writes,
    "sed": _sed_writes, "xargs": _xargs_writes, "git": _git_writes,
}


# ── 낱말·연산자로 나누기 ──

def _tokens(src: str, depth: int) -> list[tuple[str, str]]:
    """("w", 낱말) · ("op", 연산자) 목록. 리다이렉트는 판정하고 뺀다(파일에 쓰면 _Writes). 치환 안쪽은 _check로 본다."""
    out: list[tuple[str, str]] = []
    heredocs: list[tuple[str, bool, bool]] = []
    in_test = False  # [[ … ]] 안의 < > && || ( )는 비교·묶음이지 리다이렉트·구분자가 아니다
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "\\" and src.startswith("\n", i + 1):
            i += 2
        elif c in " \t":
            i += 1
        elif c == "\n":
            out.append(("op", "\n"))
            i += 1
            for h in heredocs:
                i = _skip_heredoc(src, i, *h)
            heredocs = []
        elif c == "#":
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif in_test and c in "<>&|()":
            j = i
            while j < n and src[j] in "<>&|()":
                j += 1
            out.append(("w", src[i:j]))
            i = j
        elif src.startswith(("<(", ">("), i):  # 프로세스 치환 — >(…)는 출력을 그 명령에 넘긴다
            if c == ">":
                raise _Writes
            j = _close_paren(src, i + 2)
            _check(src[i + 2:j], depth + 1)
            out.append(("w", "\0"))
            i = j + 1
        elif src.startswith("((", i) and _at_command(out) and _arith_end(src, i + 2) > 0:
            i = _arith_end(src, i + 2)
            out.append(("w", "(("))
        elif m := _REDIRECT.match(src, i):
            op = m.group().lstrip("0123456789")
            i = m.end()
            while i < n and src[i] in " \t":
                i += 1
            target, raw, i = _word(src, i, depth)
            if not raw:
                raise _Writes
            if op in ("<<", "<<-"):
                heredocs.append((target, any(q in raw for q in "'\"\\"), op == "<<-"))
            elif ">" in op and not (target == "/dev/null" or (op.endswith("&") and (target.isdigit() or target == "-"))):
                raise _Writes  # 파일에 쓰는 리다이렉트(`2>/dev/null`·`2>&1`은 아니다, LEADER-663)
        else:
            op = next((o for o in _OPS if src.startswith(o, i)), None)
            if op:
                out.append(("op", op))
                i += len(op)
                continue
            w, raw, i = _word(src, i, depth)
            out.append(("w", w))
            if raw == "[[":
                in_test = True
            elif raw == "]]":
                in_test = False
    if heredocs:
        raise _Writes
    return out


def _at_command(out: list[tuple[str, str]]) -> bool:
    return not out or out[-1][0] == "op" or out[-1][1] in _RESERVED or out[-1][1] in ("for", "select")


def _arith_end(src: str, j: int) -> int:
    """`(( … ))` 산술의 끝 다음 자리. 괄호가 섞이거나 치환이 있으면 0(서브셸 둘로 보거나 쓰기로 본다)."""
    k = src.find("))", j)
    body = src[j:k]
    return k + 2 if k >= 0 and not set(body) & set("()`") else 0


def _word(src: str, i: int, depth: int) -> tuple[str, str, int]:
    """낱말 하나 — (따옴표를 벗긴 값, 원문, 끝 자리). 치환 `$( )`·백틱은 안쪽을 같은 규칙으로 본다."""
    start, n, val = i, len(src), []
    while i < n and src[i] not in _META:
        c = src[i]
        if c == "\\":
            if src.startswith("\n", i + 1):
                i += 2
                continue
            val.append(src[i + 1:i + 2])
            i += 2
        elif c == "'":
            j = src.find("'", i + 1)
            if j < 0:
                raise _Writes
            val.append(src[i + 1:j])
            i = j + 1
        elif c == '"':
            i += 1
            while True:
                if i >= n:
                    raise _Writes
                c = src[i]
                if c == '"':
                    i += 1
                    break
                if c == "\\":
                    val.append(src[i + 1:i + 2])
                    i += 2
                elif c in "$`":
                    s, i = _expansion(src, i, depth)
                    val.append(s)
                else:
                    val.append(c)
                    i += 1
        elif c in "$`":
            s, i = _expansion(src, i, depth)
            val.append(s)
        else:
            val.append(c)
            i += 1
    return "".join(val), src[start:i], i


def _expansion(src: str, i: int, depth: int) -> tuple[str, int]:
    if src[i] == "`":
        j = i + 1
        while j < len(src) and src[j] != "`":
            j += 2 if src[j] == "\\" else 1
        if j >= len(src):
            raise _Writes
        _check(re.sub(r"\\([`\\$])", r"\1", src[i + 1:j]), depth + 1)
        return "\0", j + 1
    if src.startswith("$((", i):
        j = src.find("))", i + 3)
        if j < 0 or "$(" in src[i + 3:j] or "`" in src[i + 3:j]:
            raise _Writes
        return "\0", j + 2
    if src.startswith("$(", i):
        j = _close_paren(src, i + 2)
        _check(src[i + 2:j], depth + 1)
        return "\0", j + 1
    if src.startswith("${", i):
        j = src.find("}", i + 2)
        if j < 0 or "$(" in src[i + 2:j] or "`" in src[i + 2:j]:
            raise _Writes
        return src[i:j + 1], j + 1
    return "$", i + 1


def _close_paren(src: str, j: int) -> int:
    """`(` 다음 자리 j부터 짝 맞는 `)`의 자리. 따옴표 안은 건너뛴다. 못 찾으면 _Writes."""
    depth, n = 1, len(src)
    while j < n:
        c = src[j]
        if c == "\\":
            j += 2
            continue
        if c in "'\"":
            k = j + 1
            while k < n and src[k] != c:
                k += 2 if c == '"' and src[k] == "\\" else 1
            if k >= n:
                raise _Writes
            j = k + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise _Writes


def _skip_heredoc(src: str, i: int, delim: str, quoted: bool, strip: bool) -> int:
    """here-doc 본문을 건너뛴다(글이지 명령이 아니다). 따옴표 없는 본문 안의 치환은 알아보지 않고 쓰기로 본다."""
    n = len(src)
    while i < n:
        j = src.find("\n", i)
        end = n if j < 0 else j
        line, i = src[i:end], end + 1
        if (line.lstrip("\t") if strip else line) == delim:
            return i
        if not quoted and ("$(" in line or "`" in line):
            raise _Writes
    return n
