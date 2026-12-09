"""把 agent 要執行的一行 shell 指令拆成逐段的 (程式, 參數)，給 git 相關的 PreToolUse 守衛用（只用標準函式庫）。

守衛只問「這行指令會不會執行某個 git／wt 子指令」，所以這裡只做到能回答這件事的程度：
- 依 `;`、`&&`、`||`、`|`、`&`、換行與括號分段；`#` 註解、重導向與它的目標不算參數。
- 拆開前綴：`VAR=值`、`env [選項] [VAR=值]…`、`command`、`exec`、`nohup`、`time`，
  以及 `if`／`then`／`do`／`{` 這類保留字。
- 遞迴展開 `bash -c '…'`、`sh -c`、`eval …`，以及不在單引號裡的 `$(…)` 與反引號。
- heredoc 的內文是資料，不是指令；只有餵給 shell 直譯器（如 `bash <<EOF`）時才當指令解析。
  `$(…)` 裡的 heredoc 內文與註解同樣略過，其中的引號、括號不影響找結尾。
  結束字未加引號時，內文裡的 `$(…)` 與反引號會執行，照樣展開。
- 算術 `((…))`、`$((…))`、`$[…]`，以及 `${…}`、陣列下標 `a[…]=`、陣列字面值 `a=(…)` 裡的 `<<`
  不是 heredoc；其中的 `$(…)` 仍展開。
- `Command.plain`、`Command.after` 記下字面寫成的 git 指令與 `&&` 串接，供守衛判斷哪些步驟一定先成功。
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
from dataclasses import dataclass, field, replace

SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_SEPARATORS = frozenset({";", ";;", "&", "&&", "|", "||", "|&", "(", ")", "\n"})
_KEYWORDS = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"})
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SUBSCRIPT = re.compile(r"(?<![\w$])[A-Za-z_][A-Za-z0-9_]*\[")  # `a[…]` 的開頭
_COMPOUND = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[.*\])?\+?=")  # 後面緊接 `(` 就是陣列字面值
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
    # 最外層、字面寫成 `git [-C 目錄]… 子指令`：沒有前綴、保留字、其他全域選項，也不是展開出來的
    plain: bool = field(default=False, compare=False)
    # 以 `&&` 串在這段之前的最外層指令（由左到右）：它們全都執行成功，這段才會執行。
    # 一段展開成多個指令時記 None。只保證寫得出來的部分，看不出的情形一律不列。
    after: tuple[Command | None, ...] = field(default=(), compare=False)


@dataclass
class _Lexed:
    words: list[str | None]  # None 是分段符號
    nested: list[str]  # 要另外解析的指令文字：$(…)、反引號、餵給 shell 的 heredoc
    unquoted_heredoc_segments: set[int]  # 含未加引號 heredoc 的分段索引（依 None 分段）
    operators: list[str]  # 依序對應 words 裡每個 None 的分段符號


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


def has_option(options: list[tuple[str, str | None]], *wanted: str) -> bool:
    """`split_options` 的結果裡有沒有其中任一個選項。

    git 接受長選項的縮寫（`--no-verif`、`--forc`）；含糊的縮寫 git 自己會拒絕，守衛擋下也無妨。
    """
    return any(
        name == full or (name.startswith("--") and full.startswith(name)) for name, _ in options for full in wanted
    )


def _commands(text: str, depth: int) -> Iterable[Command]:
    if depth > _MAX_DEPTH or not text.strip():
        return
    lexed = _lex(text)
    segment: list[str] = []
    seg_idx = 0
    operators = iter(lexed.operators)
    between: list[str] = []  # 上一段與這一段之間的分段符號
    chain: list[Command | None] = []
    previous: Command | None = None
    unreliable = False  # 上一段在管線裡或 `||` 之後：後面的指令執行時，不代表它成功過
    for word in [*lexed.words, None]:
        if word is not None:
            segment.append(word)
            continue
        if segment:
            found = list(_unwrap(segment, depth, unquoted_heredoc=seg_idx in lexed.unquoted_heredoc_segments))
            if between:
                # `&&` 之後可以換行再寫下一段
                if between[0] == "&&" and all(op == "\n" for op in between[1:]):
                    if not unreliable:
                        chain.append(previous)
                else:
                    chain = []
            unreliable = between[:1] in (["|"], ["|&"], ["||"])
            plain = depth == 0 and _is_plain_git(segment)
            found = [replace(c, plain=plain, after=tuple(chain) if depth == 0 else ()) for c in found]
            yield from found
            previous = found[0] if len(found) == 1 else None
            between = []
        segment = []
        seg_idx += 1
        if (op := next(operators, None)) is not None:
            between.append(op)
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


def _is_plain_git(words: list[str]) -> bool:
    """這段是不是字面的 `git`，且全域選項只有 `-C <目錄>`。"""
    if words[:1] != ["git"]:
        return False
    i = 1
    while words[i : i + 1] == ["-C"]:
        i += 2
    return i < len(words) and not words[i].startswith("-")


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
    operators: list[str] = []
    seg_idx = 0
    pending_heredocs: list[tuple[str, bool, bool, bool]] = []  # (結束字, 去掉前導 tab, 餵給 shell, 加引號)
    word: list[str] = []
    in_word = False
    word_quoted = False
    skip_next_word = False  # 重導向的目標
    heredoc_next: tuple[bool, bool] | None = None  # 下一個詞是 heredoc 結束字
    literal_end = 0  # 這個位置之前在算術、`${…}`、下標或陣列字面值裡，`<`、`>` 不是重導向
    subscript_end = 0  # 這個位置之前在 `a[…]` 裡，空白不分詞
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

    def at_command_start() -> bool:
        """目前這一段是否只有指定與保留字（下一個詞在指令位置）。"""
        for w in reversed(words):
            if w is None:
                break
            if not (_ASSIGNMENT.match(w) or w in _KEYWORDS):
                return False
        return True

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
            pending_heredocs.append((value, strip_tabs, feeds_shell, was_quoted))
            if not was_quoted:
                unquoted_heredoc_segments.add(seg_idx)
            heredoc_next = None
        elif skip_next_word:
            skip_next_word = False
        else:
            words.append(value)

    def read_heredoc_bodies(pos: int) -> int:
        while pending_heredocs:
            delim, strip_tabs, feeds_shell, quoted = pending_heredocs.pop(0)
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
            if not quoted:
                nested.extend(_heredoc_substitutions("\n".join(body)))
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
        if c == "$" and text.startswith(("${", "$["), i):
            literal_end = max(literal_end, _expansion_end(text, i))
        if c == "[" and in_word and not word_quoted and _NAME.fullmatch("".join(word)) and at_command_start():
            end = _group_end(text, i + 1, "[", "]")
            literal_end = max(literal_end, end)
            subscript_end = max(subscript_end, end)
        if c == "#" and not in_word:
            eol = text.find("\n", i)
            i = n if eol == -1 else eol
            continue
        if c in " \t\r" and i >= subscript_end:
            end_word()
            i += 1
            continue
        if c == "\n":
            end_word()
            words.append(None)
            operators.append("\n")
            seg_idx += 1
            i = read_heredoc_bodies(i + 1)
            continue
        if c in "<>" and i >= literal_end:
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
            if c == "(" and in_word and _COMPOUND.fullmatch("".join(word)):
                literal_end = max(literal_end, _group_end(text, i + 1, "(", ")", comments=True))
            end_word()
            if text.startswith("((", i):
                literal_end = max(literal_end, _arithmetic_end(text, i))
            if c == "&" and text.startswith("&>", i):
                skip_next_word = True
                i += 3 if text.startswith("&>>", i) else 2
                continue
            j = i + 1
            if c in ";&|" and j < n and text[j] in ";&|" and text[i : j + 1] in {";;", "&&", "||", "|&", ";&"}:
                j += 1
            words.append(None)
            operators.append(text[i:j])
            seg_idx += 1
            i = j
            continue
        word.append(c)
        in_word = True
        i += 1
    end_word()
    return _Lexed(words, nested, unquoted_heredoc_segments, operators)


def _heredoc_substitutions(body: str) -> list[str]:
    """未加引號的 heredoc 內文裡會執行的指令文字。引號在內文裡沒有作用，只有反斜線能跳脫。"""
    found: list[str] = []
    i = 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
        elif body.startswith("$((", i) and _arithmetic_end(body, i + 1) > i + 1:
            i += 3  # 算術本身不是指令，繼續找裡面的 `$(…)`
        elif body.startswith("$(", i):
            end = _match_paren(body, i + 1)
            found.append(body[i + 2 : end])
            i = end + 1
        elif body[i] == "`":
            end = _match_backtick(body, i)
            found.append(body[i + 1 : end])
            i = end + 1
        else:
            i += 1
    return found


def _skip_double_quote(text: str, i: int) -> int:
    """`text[i]` 是 `"`；回傳結尾引號之後的位置。"""
    n = len(text)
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
    return i + 1


def _group_end(text: str, i: int, opener: str, closer: str, *, comments: bool = False) -> int:
    """`i` 在開頭的括號之後；回傳配對的 `closer` 之後的位置，找不到時回傳 0。

    `opener` 再次出現才加深一層（`${` 裡單獨的 `{` 不算）。
    """
    depth = 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "'":
            end = text.find("'", i + 1)
            i = n if end == -1 else end + 1
        elif c == '"':
            i = _skip_double_quote(text, i)
        elif c == "`":
            i = _match_backtick(text, i) + 1
        elif text.startswith("$((", i) and (end := _arithmetic_end(text, i + 1)) > i + 1:
            i = end
        elif text.startswith("$(", i):
            i = _match_paren(text, i + 1) + 1
        elif comments and c == "#" and text[i - 1] in " \t\n(":
            eol = text.find("\n", i)
            i = n if eol == -1 else eol
        elif text.startswith(opener, i):
            depth += 1
            i += len(opener)
        else:
            i += 1
            if c == closer:
                depth -= 1
                if depth == 0:
                    return i
    return 0


def _expansion_end(text: str, i: int) -> int:
    """`text[i:]` 以 `${` 或 `$[` 開頭：回傳結尾之後的位置，沒有配對時回傳 0。"""
    if text.startswith("${", i):
        return _group_end(text, i + 2, "${", "}")
    return _group_end(text, i + 2, "[", "]")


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
            i = _skip_double_quote(text, i)
            continue
        if c == "#" and text[i - 1] in " \t\n;&|(":
            eol = text.find("\n", i)
            i = n if eol == -1 else eol
            continue
        if i > open_at and text.startswith("((", i) and (end := _arithmetic_end(text, i)) > i:
            i = end  # 裡面的 `<<` 是位移，不是 heredoc
            continue
        if text.startswith(("${", "$["), i) and (end := _expansion_end(text, i)):
            i = end
            continue
        if (
            (m := _SUBSCRIPT.match(text, i))
            and text[:i].rstrip(" \t").endswith(("(", ";", "&", "|", "\n", "{"))
            and (end := _group_end(text, m.end(), "[", "]"))
        ):
            i = end
            continue
        if c == "(" and text[i - 1] == "=" and (end := _group_end(text, i + 1, "(", ")", comments=True)):
            i = end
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
    j = i + 1
    n = len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        # 引號與 `${…}` 裡的括號不算
        if c == "'" and (end := text.find("'", j + 1)) != -1:
            j = end + 1
            continue
        if c == '"' and (end := _skip_double_quote(text, j)) <= n:
            j = end
            continue
        if text.startswith("${", j) and (end := _group_end(text, j + 2, "${", "}")):
            j = end
            continue
        depth += {"(": 1, ")": -1}.get(c, 0)
        if depth == 0:
            return j + 2 if text.startswith(")", j + 1) else i
        j += 1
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
