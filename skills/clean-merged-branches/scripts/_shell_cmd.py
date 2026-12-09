"""把 agent 要執行的一行 shell 指令拆成逐段的 (程式, 參數)，給 git 相關的 PreToolUse 守衛用（只用標準函式庫）。

守衛只問「這行指令會不會執行某個 git／wt 子指令」，所以這裡只做到能回答這件事的程度：
- 依 `;`、`&&`、`||`、`|`、`&`、換行與括號分段；`#` 註解、重導向與它的目標不算參數。
- 拆開前綴：`VAR=值`、`env [選項] [VAR=值]…`、`command`、`exec`、`nohup`、`time`，
  以及 `if`／`then`／`do`／`{` 這類保留字。
- 遞迴展開 `bash -c '…'`、`sh -c`、`eval …`，以及不在單引號裡的 `$(…)` 與反引號。
- heredoc 的內文是資料，不是指令；只有餵給 shell 直譯器（如 `bash <<EOF`）時才當指令解析。
  `$(…)` 裡的 heredoc 內文與註解同樣略過，其中的引號、括號不影響找結尾。
- 算術 `((…))`、`$((…))` 裡的 `<<` 是位移，不是 heredoc；其中的 `$(…)` 仍展開。
- git 的全域選項（`-C`、`-c`、`--git-dir` 等）略過，`Command.args` 從子指令開始；`-C` 的目錄另存 `cwd`。

這不是完整的 shell 解析器：變數展開、別名、函式與 `cd` 之後的目錄都看不到。

本檔由 repo 的 `scripts/sync.py` 複製成各技能的 `scripts/_shell_cmd.py`；
技能執行期只匯入自己目錄內的副本，不匯入 repo 根。
"""

from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass

SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_SEPARATORS = frozenset({";", ";;", "&", "&&", "|", "||", "|&", "(", ")", "\n"})
_KEYWORDS = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# git 全域選項裡，值可以寫成下一個參數的（git 2.54 的 git.c；`--super-prefix` 已移除，舊版仍接受）
_GIT_GLOBAL_WITH_VALUE = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source"}
)
_MAX_DEPTH = 4
# `<<` 之後的結束字：可混用引號與反斜線
_HEREDOC_DELIMITER = re.compile(r"""-?[ \t]*((?:\\.|'[^'\n]*'|"[^"\n]*"|[^\s;&|<>()'"\\])+)""")


@dataclass(frozen=True)
class Command:
    program: str  # 程式的 basename，例如 git、wt
    args: tuple[str, ...]  # git 已去掉全域選項，從子指令開始
    cwd: str | None = None  # git `-C` 累積出的目錄（相對於下指令處）；沒有 `-C` 時為 None
    unquoted_heredoc: bool = False  # 這段指令是否含未加引號的 heredoc（例如 `<<EOF`）


@dataclass
class _Lexed:
    words: list[str | None]  # None 是分段符號
    nested: list[str]  # 要另外解析的指令文字：$(…)、反引號、餵給 shell 的 heredoc
    unquoted_heredoc_segments: set[int]  # 含未加引號 heredoc 的分段索引（依 None 分段）


def commands(line: str) -> list[Command]:
    """這行指令裡會被執行的每一段簡單指令（含展開出來的巢狀指令）。"""
    return list(_commands(line, 0))


def split_options(
    args: Iterable[str], *, short_values: str = "", long_values: Iterable[str] = (), short_attached: str = ""
) -> tuple[list[tuple[str, str | None]], list[str]]:
    """把參數分成選項與運算元，選項正規化成 `(-x 或 --name, 值)`。

    `-abc` 拆成 `-a`、`-b`、`-c`；遇到 `short_values` 裡的字母時，叢集剩下的字或下一個參數是它的值。
    `short_attached` 裡的字母值可省略（如 `commit -u[模式]`）：只吃叢集剩下的字，不吃下一個參數。
    `long_values` 裡的長選項可寫成 `--name=值` 或 `--name 值`；其他長選項只有 `=` 形式帶值。
    `--` 之後全部是運算元。訊息、路徑這類值因此不會被誤認成旗標（例如 `commit -m "-n"`）。
    """
    longs = frozenset(long_values)
    options: list[tuple[str, str | None]] = []
    operands: list[str] = []
    it = iter(args)
    for tok in it:
        if tok == "--":
            operands.extend(it)
            break
        if tok.startswith("--"):
            name, eq, value = tok.partition("=")
            if eq:
                options.append((name, value))
            elif name in longs:
                options.append((name, next(it, None)))
            else:
                options.append((name, None))
        elif tok.startswith("-") and len(tok) > 1:
            cluster = tok[1:]
            for i, ch in enumerate(cluster):
                if ch in short_values:
                    rest = cluster[i + 1 :]
                    options.append((f"-{ch}", rest if rest else next(it, None)))
                    break
                if ch in short_attached:
                    options.append((f"-{ch}", cluster[i + 1 :] or None))
                    break
                options.append((f"-{ch}", None))
        else:
            operands.append(tok)
    return options, operands


def _commands(text: str, depth: int) -> Iterable[Command]:
    if depth > _MAX_DEPTH or not text.strip():
        return
    lexed = _lex(text)
    segment: list[str] = []
    seg_idx = 0
    for word in [*lexed.words, None]:
        if word is not None:
            segment.append(word)
            continue
        if segment:
            yield from _unwrap(segment, depth, unquoted_heredoc=seg_idx in lexed.unquoted_heredoc_segments)
        segment = []
        seg_idx += 1
    for inner in lexed.nested:
        yield from _commands(inner, depth + 1)


def _unwrap(words: list[str], depth: int, *, unquoted_heredoc: bool = False) -> Iterable[Command]:
    """拆掉前綴，必要時遞迴到 `bash -c`／`eval` 的字串裡。"""
    i = 0
    while i < len(words):
        w = words[i]
        if w in _KEYWORDS or _ASSIGNMENT.match(w):
            i += 1
            continue
        name = os.path.basename(w)
        rest = words[i + 1 :]
        if name == "env":
            i += 1 + _env_prefix(rest)
            continue
        if name == "command":
            opts, _ = _leading_options(rest)
            if {"-v", "-V"} & set(opts):
                return  # `command -v git` 只查路徑，不執行
            i += 1 + len(opts)
            continue
        if name == "exec":
            i += 1 + _skip_options(rest, with_value={"-a"})
            continue
        if name in {"nohup", "time"}:
            i += 1 + _skip_options(rest, with_value=set())
            continue
        if name == "eval":
            yield from _commands(" ".join(rest), depth + 1)
            return
        if name in SHELLS:
            script = _shell_c_argument(rest)
            if script is not None:
                yield from _commands(script, depth + 1)
                return
        if name == "git":
            yield _git_command(rest, unquoted_heredoc=unquoted_heredoc)
            return
        yield Command(name, tuple(rest), unquoted_heredoc=unquoted_heredoc)
        return


def _leading_options(rest: list[str]) -> tuple[list[str], list[str]]:
    opts: list[str] = []
    for tok in rest:
        if tok == "--" or not tok.startswith("-") or tok == "-":
            break
        opts.append(tok)
    return opts, rest[len(opts) :]


def _skip_options(rest: list[str], *, with_value: set[str]) -> int:
    i = 0
    while i < len(rest) and rest[i].startswith("-") and rest[i] != "-":
        if rest[i] == "--":
            return i + 1
        i += 2 if rest[i] in with_value else 1
    return i


def _env_prefix(rest: list[str]) -> int:
    """`env` 之後要跳過幾個詞（選項與 VAR=值）；`-S` 的字串併回後面一起解析太罕見，視為一般值。"""
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in {"-u", "--unset", "-C", "--chdir", "-P", "-S", "--split-string"}:
            i += 2
        elif tok == "--":
            i += 1
            break
        elif tok.startswith("-") or _ASSIGNMENT.match(tok):
            i += 1
        else:
            break
    while i < len(rest) and _ASSIGNMENT.match(rest[i]):
        i += 1
    return i


def _shell_c_argument(rest: list[str]) -> str | None:
    """`bash -c 'script' …` 的 script；沒有 `-c` 時回傳 None（執行腳本檔，內容看不到）。"""
    wants_script = False
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in {"-o", "+o", "-O", "+O"}:
            i += 2
            continue
        if wants_script and not tok.startswith("-"):
            return tok
        if tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]:
            wants_script = True
        elif not tok.startswith(("-", "+")):
            return None
        i += 1
    return None


def _git_command(rest: list[str], *, unquoted_heredoc: bool = False) -> Command:
    cwd: str | None = None
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _GIT_GLOBAL_WITH_VALUE:
            if tok == "-C" and i + 1 < len(rest):
                # 指令是 POSIX shell 語法（Windows 上的 agent 也經 Git Bash 執行），路徑一律用 / 接
                cwd = posixpath.join(cwd, rest[i + 1]) if cwd else rest[i + 1]
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            break
    return Command("git", tuple(rest[i:]), cwd, unquoted_heredoc=unquoted_heredoc)


def _lex(text: str) -> _Lexed:
    """POSIX shell 的詞法切分，只保留守衛用得到的部分。"""
    words: list[str | None] = []
    nested: list[str] = []
    unquoted_heredoc_segments: set[int] = set()
    seg_idx = 0
    pending_heredocs: list[tuple[str, bool, bool]] = []  # (結束字, 去掉前導 tab, 餵給 shell)
    word: list[str] = []
    in_word = False
    word_quoted = False
    skip_next_word = False  # 重導向的目標
    heredoc_next: tuple[bool, bool] | None = None  # 下一個詞是 heredoc 結束字
    arithmetic_end = 0  # 這個位置之前在算術 `((…))` 裡，`<`、`>` 是運算子
    n = len(text)
    i = 0

    def segment_program() -> str:
        start = len(words)
        while start > 0 and words[start - 1] is not None:
            start -= 1
        for w in words[start:]:
            if w and not _ASSIGNMENT.match(w) and w not in _KEYWORDS and os.path.basename(w) != "env":
                return os.path.basename(w)
        return ""

    def end_word() -> None:
        nonlocal in_word, word_quoted, skip_next_word, heredoc_next
        if not in_word:
            return
        value = "".join(word)
        word.clear()
        in_word = False
        was_quoted = word_quoted
        word_quoted = False
        if heredoc_next is not None:
            strip_tabs, feeds_shell = heredoc_next
            pending_heredocs.append((value, strip_tabs, feeds_shell))
            if not was_quoted:
                unquoted_heredoc_segments.add(seg_idx)
            heredoc_next = None
        elif skip_next_word:
            skip_next_word = False
        else:
            words.append(value)

    def read_heredoc_bodies(pos: int) -> int:
        while pending_heredocs:
            delim, strip_tabs, feeds_shell = pending_heredocs.pop(0)
            body: list[str] = []
            while pos <= n:
                eol = text.find("\n", pos)
                end = n if eol == -1 else eol
                line = text[pos:end]
                pos = end + 1
                if (line.lstrip("\t") if strip_tabs else line) == delim:
                    break
                body.append(line)
                if eol == -1:
                    break
            if feeds_shell:
                nested.append("\n".join(body))
        return pos

    while i < n:
        c = text[i]
        if c == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2  # 續行
                continue
            word.append(text[i + 1] if i + 1 < n else "")
            in_word = True
            word_quoted = True
            i += 2
            continue
        if c == "'":
            end = text.find("'", i + 1)
            end = n if end == -1 else end
            word.append(text[i + 1 : end])
            in_word = True
            word_quoted = True
            i = end + 1
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                ch = text[i]
                if ch == "\\" and i + 1 < n and text[i + 1] in '$`"\\\n':
                    if text[i + 1] != "\n":
                        word.append(text[i + 1])
                    i += 2
                    continue
                if ch == "$" and text.startswith("$(", i) and not text.startswith("$((", i):
                    end = _match_paren(text, i + 1)
                    nested.append(text[i + 2 : end])
                    word.append(text[i : end + 1])
                    i = end + 1
                    continue
                if ch == "`":
                    end = _match_backtick(text, i)
                    nested.append(text[i + 1 : end])
                    word.append(text[i : end + 1])
                    i = end + 1
                    continue
                word.append(ch)
                i += 1
            in_word = True
            word_quoted = True
            i += 1
            continue
        if c == "$" and text.startswith("$(", i) and not text.startswith("$((", i):
            end = _match_paren(text, i + 1)
            nested.append(text[i + 2 : end])
            word.append(text[i : end + 1])
            in_word = True
            i = end + 1
            continue
        if c == "`":
            end = _match_backtick(text, i)
            nested.append(text[i + 1 : end])
            word.append(text[i : end + 1])
            in_word = True
            i = end + 1
            continue
        if c == "#" and not in_word:
            eol = text.find("\n", i)
            i = n if eol == -1 else eol
            continue
        if c in " \t\r":
            end_word()
            i += 1
            continue
        if c == "\n":
            end_word()
            words.append(None)
            seg_idx += 1
            i = read_heredoc_bodies(i + 1)
            continue
        if c in "<>" and i >= arithmetic_end:
            # 緊貼在前面的檔案描述子（`2>`）不是參數
            if in_word and "".join(word).isdigit():
                word.clear()
                in_word = False
            end_word()
            if text.startswith("<<<", i):
                skip_next_word = True
                i += 3
            elif text.startswith("<<", i):
                strip = text.startswith("<<-", i)
                heredoc_next = (strip, segment_program() in SHELLS)
                i += 3 if strip else 2
            else:
                j = i + 1
                while j < n and text[j] in "<>&|":
                    j += 1
                op = text[i:j]
                # `>&2`、`2>&1` 的目標是描述子；`<>`、`>|` 等一律吃掉下一個詞
                skip_next_word = True
                if op.endswith("&") and j < n and (text[j].isdigit() or text[j] == "-"):
                    k = j
                    while k < n and (text[k].isdigit() or text[k] == "-"):
                        k += 1
                    j = k
                    skip_next_word = False
                i = j
            continue
        if c in ";&|()":
            end_word()
            if text.startswith("((", i):
                arithmetic_end = max(arithmetic_end, _arithmetic_end(text, i))
            if c == "&" and text.startswith("&>", i):
                skip_next_word = True
                i += 3 if text.startswith("&>>", i) else 2
                continue
            j = i + 1
            if c in ";&|" and j < n and text[j] in ";&|" and text[i : j + 1] in {";;", "&&", "||", "|&", ";&"}:
                j += 1
            words.append(None)
            seg_idx += 1
            i = j
            continue
        word.append(c)
        in_word = True
        i += 1
    end_word()
    return _Lexed(words, nested, unquoted_heredoc_segments)


def _match_paren(text: str, open_at: int) -> int:
    """`text[open_at]` 是 `(`；回傳對應 `)` 的位置（找不到時是字串尾）。

    heredoc 內文與註解是資料：裡面的撇號若被當成引號，會一路吃到字串尾，後面的指令就看不到了。
    """
    depth = 0
    i = open_at
    n = len(text)
    heredocs: list[tuple[str, bool]] = []  # (結束字, 去掉前導 tab)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            end = text.find("'", i + 1)
            i = n if end == -1 else end + 1
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    i += 2
                elif text.startswith("$(", i) and not text.startswith("$((", i):
                    i = _match_paren(text, i + 1) + 1
                elif text[i] == "`":
                    i = _match_backtick(text, i) + 1
                else:
                    i += 1
            i += 1
            continue
        if c == "#" and text[i - 1] in " \t\n;&|(":
            eol = text.find("\n", i)
            i = n if eol == -1 else eol
            continue
        if i > open_at and text.startswith("((", i) and (end := _arithmetic_end(text, i)) > i:
            i = end  # 裡面的 `<<` 是位移，不是 heredoc
            continue
        if text.startswith("<<<", i):
            i += 3
            continue
        if text.startswith("<<", i) and (m := _HEREDOC_DELIMITER.match(text, i + 2)):
            heredocs.append((re.sub(r"""\\(.)|['"]""", r"\1", m.group(1)), text.startswith("<<-", i)))
            i = m.end()
            continue
        if c == "\n" and heredocs:
            i = _skip_heredocs(text, i + 1, heredocs)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def _arithmetic_end(text: str, i: int) -> int:
    """`text[i:]` 以 `((` 開頭：是算術時回傳結尾 `))` 之後的位置，否則回傳 `i`。

    內層括號收合後沒有緊接 `)`（如 `((a); b)`）是巢狀子 shell，裡面的 heredoc 照常解析。
    """
    depth = 0
    for j in range(i + 1, len(text)):
        depth += {"(": 1, ")": -1}.get(text[j], 0)
        if depth == 0:
            return j + 2 if text.startswith(")", j + 1) else i
    return i


def _skip_heredocs(text: str, pos: int, heredocs: list[tuple[str, bool]]) -> int:
    """從 `pos` 起略過各 heredoc 的內文，回傳之後的位置。命令替換裡的結束字可以緊接 `)`（`EOF)`）。"""
    n = len(text)
    while heredocs:
        delim, strip_tabs = heredocs.pop(0)
        while pos < n:
            eol = text.find("\n", pos)
            end = n if eol == -1 else eol
            line = text[pos:end]
            body = line.lstrip("\t") if strip_tabs else line
            if body.startswith(delim) and body[len(delim) :].lstrip().startswith(")"):
                heredocs.clear()
                return pos + len(line) - len(body) + len(delim)
            pos = end + 1
            if body == delim:
                break
    return pos


def _match_backtick(text: str, open_at: int) -> int:
    i = open_at + 1
    n = len(text)
    while i < n and text[i] != "`":
        i += 2 if text[i] == "\\" else 1
    return min(i, n)
