"""把 agent 要執行的一行 shell 指令拆成逐段的 (程式, 參數)，給 git 相關的 PreToolUse 守衛用（只用標準函式庫）。

守衛只問「這行指令會不會執行某個 git／wt／gh 子指令」，所以只做到能回答這件事的程度：
- 依 `;`、`&&`、`||`、`|`、`&`、換行與括號分段；`#` 註解、重導向與它的目標不算參數。
- 拆開前綴：`VAR=值`、保留字（`then`、`do`、`{`…），以及 `_PREFIXES` 裡「後面接著另一個指令」的程式
  （`env`、`sudo`、`timeout`、`xargs`…）；`find -exec` 取出它要跑的指令。
- 遞迴展開 `bash -c '…'`、`eval`、`trap`、`$(…)`、反引號、`<(…)`，以及經 heredoc、`<<<` 或管線餵給 shell 的文字。
- `$((…))` 一律當成命令替換來掃：算術裡掃出來的「指令」不會是 git，寧可多看。
- heredoc 的內文是資料，不是指令；結束字未加引號時，內文裡的 `$(…)` 與反引號會執行，照樣展開。
  位移（`1<<2`、`a[1<<n]=…`）長得像 heredoc，所以要「結束字含字母，且後面真的有那一行」才算；不成立時
  之後各行照指令解析——判錯的方向是多擋，不是漏看。
- `Command.plain`、`Command.after` 記下字面寫成的 git 指令與 `&&` 串接，供守衛判斷哪些步驟一定先成功。

守衛防的是順手寫出的危險指令，不是刻意繞過：變數展開、shell 別名、腳本檔的內容與迴圈的執行次數都看不到。

本檔由 repo 的 `scripts/sync.py` 複製成各技能的 `scripts/_shell_cmd.py`；
技能執行期只匯入自己目錄內的副本，不匯入 repo 根。
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace

SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_SHELL_WITH_VALUE = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_KEYWORDS = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "coproc"})
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")
_SPACED_SUBSCRIPT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\[[^\]\n$`]*\]\+?=")  # `a[ 0 ]=值`：下標裡的空白不分詞

# git 的全域選項裡，值可以寫成下一個參數的（2026-12-22 以 git 2.56.1 的 `man git` 與 git.c 核對）
_GIT_GLOBAL_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source"})
# `git push` 裡值可以寫成下一個參數的選項，供 `split_options` 用（同日以 `git push -h` 核對）
PUSH_VALUES = {
    "short_values": "o",
    "long_values": ("--repo", "--push-option", "--receive-pack", "--exec", "--recurse-submodules"),
}


@dataclass(frozen=True)
class _Prefix:
    """後面接著另一個指令的程式。"""

    values: str = ""  # 值可以寫成下一個參數的短選項；macOS（BSD）與 GNU 版取聯集
    operands: int = 0  # 指令之前的運算元個數，如 `timeout 5 git …`
    modes: frozenset[str] = frozenset()  # 指令之前可有可無的子指令


_PREFIXES = {
    "builtin": _Prefix(),
    "caffeinate": _Prefix("tw"),
    "command": _Prefix(),
    "doas": _Prefix("Cu"),
    "env": _Prefix("uCP"),
    "exec": _Prefix("a"),
    "gtimeout": _Prefix("ks", operands=1),
    "nice": _Prefix("n"),
    "nohup": _Prefix(),
    "rtk": _Prefix(modes=frozenset({"bypass", "proxy", "err", "summary", "test"})),
    "setsid": _Prefix(),
    "stdbuf": _Prefix("eio"),
    "sudo": _Prefix("CDghpRrTtUu"),
    "time": _Prefix("fo"),
    "timeout": _Prefix("ks", operands=1),
    "xargs": _Prefix("adEIJLnPRSs"),
}
_PREFIX_LONG_VALUES = frozenset(
    {
        "--adjustment", "--arg-file", "--chdir", "--chroot", "--close-from", "--command-timeout", "--delimiter",
        "--error", "--group", "--host", "--input", "--kill-after", "--max-args", "--max-chars", "--max-procs",
        "--other-user", "--output", "--process-slot-var", "--prompt", "--role", "--signal", "--type", "--unset", "--user",
    }
)  # fmt: skip
_FIND_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})

_MAX_DEPTH = 8  # 巢狀展開的上限，只防病態輸入
# `<<`、`<<-` 與結束字：可混用引號與反斜線
_HEREDOC = re.compile(r"""<<(-?)[ \t]*((?:\\.|'[^'\n]*'|"[^"\n]*"|[^\s;&|<>()'"\\])+)""")
_REDIRECT = re.compile(r"&>>?|[<>]+[&|]?")
_SEPARATOR = re.compile(r";;&|;;|;&|&&|\|\||\|&|[;&|()]")
_ANSI_C = {"n": "\n", "t": "\t", "r": "\r"}
# PowerShell 與 cmd 的路徑用反斜線，POSIX 切分會把它當跳脫字元吃掉：磁碟代號、`.\`、`..\` 開頭的詞先換成 `/`
_WINDOWS_PATH = re.compile(r"""(?<![^\s="'(;&|])(?:[A-Za-z]:|\.\.?)\\[^\s;&|<>()"'`$]*""")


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


def commands(line: str, *, aliases: Mapping[str, str] | None = None) -> list[Command]:
    """這行指令裡會被執行的每一段簡單指令（含展開出來的巢狀指令）。

    `aliases` 是 git 別名（名稱 → 定義）。用到別名時原指令與展開結果都列出，所以與內建子指令同名的別名
    （git 自己會忽略）不會蓋掉原指令。
    """
    line = _WINDOWS_PATH.sub(lambda m: m[0].replace("\\", "/"), line.replace("\r\n", "\n"))
    return list(_run(_Scanner(line).scan(), 0, aliases or {}))


def split_options(
    args: Iterable[str], *, short_values: str = "", long_values: Iterable[str] = (), short_attached: str = ""
) -> tuple[list[tuple[str, str | None]], list[str]]:
    """把參數分成選項與運算元，選項正規化成 `(-x 或 --name, 值)`。

    `-abc` 拆成 `-a`、`-b`、`-c`；遇到 `short_values` 裡的字母時，叢集剩下的字或下一個參數是它的值。
    `short_attached` 裡的字母值可省略（如 `commit -u[模式]`）：只吃叢集剩下的字，不吃下一個參數。
    `long_values` 裡的長選項（含 git 接受的縮寫）可寫成 `--name=值` 或 `--name 值`；其他長選項只有 `=` 形式帶值。
    `--` 之後全部是運算元。訊息、路徑這類值因此不會被誤認成旗標（例如 `commit -m "-n"`）。
    """
    longs = tuple(long_values)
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
            elif any(full.startswith(name) for full in longs):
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


# ---- 由分段組出指令 ---------------------------------------------------------


@dataclass
class _Segment:
    words: list[str] = field(default_factory=list)
    op: str = ""  # 結束這一段的分段符號
    stdin: list[str] = field(default_factory=list)  # heredoc 內文與 `<<<` 的字串
    unquoted_heredoc: bool = False


@dataclass
class _Script:
    segments: list[_Segment]
    nested: list[_Script]  # `$(…)`、反引號與 `<(…)` 的內容


def _run(script: _Script, depth: int, aliases: Mapping[str, str]) -> Iterator[Command]:
    if depth > _MAX_DEPTH:
        return
    between: list[str] = []  # 上一段與這一段之間的分段符號
    chain: list[Command | None] = []
    previous: Command | None = None
    unreliable = False  # 上一段在管線裡或 `||` 之後：後面的指令執行時，不代表它成功過
    upstream: _Segment | None = None
    for seg in script.segments:
        if seg.words:
            piped = _piped_text(upstream) if upstream and between[:1] in (["|"], ["|&"]) else []
            found = list(_unwrap(seg.words, [*seg.stdin, *piped], depth, aliases))
            if between:
                # `&&` 之後可以換行再寫下一段
                if between[0] == "&&" and all(op == "\n" for op in between[1:]):
                    if not unreliable:
                        chain.append(previous)
                else:
                    chain = []
            unreliable = between[:1] in (["|"], ["|&"], ["||"])
            plain = depth == 0 and _is_plain_git(seg.words)
            after = tuple(chain) if depth == 0 else ()
            found = [
                # 字面的 git 段落裡，第一個是原指令，其餘是別名展開出來的
                replace(
                    c, plain=plain and i == 0, after=after, unquoted_heredoc=c.unquoted_heredoc or seg.unquoted_heredoc
                )
                for i, c in enumerate(found)
            ]
            yield from found
            previous = found[0] if len(found) == 1 else None
            upstream = seg
            between = []
        between.append(seg.op)
    for inner in script.nested:
        yield from _run(inner, depth + 1, aliases)


def _piped_text(seg: _Segment) -> list[str]:
    """這一段會寫進管線、而且看得到內容的文字：`cat <<EOF`、`echo '…'`、`printf '…'`。"""
    for i, word in enumerate(seg.words):
        if _basename(word) in {"echo", "printf"}:
            return [" ".join(seg.words[i + 1 :])]
        if not _is_leading(word):
            break
    return seg.stdin


def _parse(text: str, depth: int, aliases: Mapping[str, str]) -> Iterator[Command]:
    return _run(_Scanner(text).scan(), depth, aliases)


def _unwrap(words: list[str], stdin: list[str], depth: int, aliases: Mapping[str, str]) -> Iterator[Command]:
    """拆掉前綴，必要時遞迴到 `bash -c`／`eval` 的字串裡。"""
    i = 0
    while i < len(words):
        if _is_leading(words[i]):
            i += 1
            continue
        if words[i] == "function":
            i += 2  # 後面是函式名稱
            continue
        name = _basename(words[i])
        rest = words[i + 1 :]
        if name == "command" and rest and re.fullmatch(r"-p*[vV]+", rest[0]):
            return  # `command -v git` 只查路徑，不執行
        if name == "env" and (split := _env_split_string(rest)) is not None:
            yield from _parse(split, depth + 1, aliases)
            return
        if prefix := _PREFIXES.get(name):
            i += 1 + _prefix_length(rest, prefix)
            continue
        if name == "eval":
            yield from _parse(" ".join(rest), depth + 1, aliases)
            return
        if name == "trap":
            yield from _parse(next((w for w in rest if w != "--"), ""), depth + 1, aliases)
            return
        if name in SHELLS:
            script = _shell_c_argument(rest)
            for text in stdin if script is None else [script]:
                yield from _parse(text, depth + 1, aliases)
            if script is not None:
                return
        if name == "find":
            for at in (k for k, w in enumerate(rest) if w in _FIND_EXEC):
                yield from _unwrap([w for w in rest[at + 1 :] if w not in {";", "+"}], [], depth, aliases)
        if name == "git":
            yield from _git(rest, depth, aliases)
            return
        yield Command(name, tuple(rest))
        return


def _is_leading(word: str) -> bool:
    """保留字或 `VAR=值`：後面仍是指令的開頭。"""
    return word in _KEYWORDS or bool(_ASSIGNMENT.match(word))


def _basename(word: str) -> str:
    return posixpath.basename(word.replace("\\", "/")).removesuffix(".exe")


def _is_plain_git(words: list[str]) -> bool:
    """這段是不是字面的 `git`，且全域選項只有 `-C <目錄>`。"""
    if words[:1] != ["git"]:
        return False
    i = 1
    while words[i : i + 1] == ["-C"]:
        i += 2
    return i < len(words) and not words[i].startswith("-")


def _prefix_length(rest: list[str], prefix: _Prefix) -> int:
    """前綴程式之後要跳過幾個詞（選項、VAR=值、運算元）才到它要跑的指令。"""
    i = 0
    while i < len(rest) and rest[i].startswith("-") and rest[i] != "-":
        tok = rest[i]
        i += 1
        if tok == "--":
            break
        if tok.startswith("--"):
            i += tok in _PREFIX_LONG_VALUES
        else:
            takes = next((k for k, ch in enumerate(tok) if ch in prefix.values), None)
            i += takes == len(tok) - 1  # 值沒有緊接在選項後面，就是下一個詞
    i += prefix.operands
    if rest[i : i + 1] and rest[i] in prefix.modes:
        i += 1
    return i


def _env_split_string(rest: list[str]) -> str | None:
    """`env -S '指令 …' 參數…`：字串與後面的參數併成一行指令；沒有 `-S` 時回傳 None。"""
    for i, tok in enumerate(rest[: _prefix_length(rest, _PREFIXES["env"]) + 1]):
        for flag in ("--split-string=", "--split-string", "-S"):
            if tok.startswith(flag):
                return " ".join([tok.removeprefix(flag), *rest[i + 1 :]])
    return None


def _shell_c_argument(rest: list[str]) -> str | None:
    """`bash -c 'script' …` 的 script；沒有 `-c` 時回傳 None（執行腳本檔，內容看不到）。"""
    wants_script = False
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _SHELL_WITH_VALUE:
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


def _git(rest: list[str], depth: int, aliases: Mapping[str, str]) -> Iterator[Command]:
    cwd: str | None = None
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in _GIT_GLOBAL_WITH_VALUE:
            if tok == "-C" and i + 1 < len(rest):
                # 指令裡的路徑一律用 / 接：Windows 的反斜線在 `commands` 已經換掉
                cwd = posixpath.join(cwd, rest[i + 1]) if cwd else rest[i + 1]
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            break
    args = rest[i:]
    yield Command("git", tuple(args), cwd)
    alias = aliases.get(args[0]) if args else None
    if not alias or depth >= _MAX_DEPTH:
        return
    # `!` 開頭的別名是 shell 指令；其餘是 git 的參數，可以再指向別的別名
    line = alias[1:] if alias.startswith("!") else f"git {alias}"
    for found in _parse(line, depth + 1, aliases):
        inner = posixpath.join(cwd, found.cwd) if cwd and found.cwd else cwd or found.cwd
        yield replace(found, args=(*found.args, *args[1:]), cwd=inner)


# ---- 詞法切分 ---------------------------------------------------------------


class _Scanner:
    """POSIX shell 的詞法切分，只保留守衛用得到的部分。

    `nested` 為真時從 `(` 之後開始掃，到配對的 `)` 為止（`$(…)`、`<(…)`）；掃完後 `pos` 是結尾之後的位置。
    巢狀內容用同一個掃描器，所以引號、註解與 heredoc 在裡外的規則一致。
    """

    def __init__(self, text: str, pos: int = 0, *, nested: bool = False, level: int = 0) -> None:
        self.text = text
        self.pos = pos
        self.nested = nested
        self.level = level
        self.script = _Script([], [])
        self.seg = _Segment()
        self.word: list[str] | None = None  # None：目前不在詞裡
        self.quoted = False  # 目前的詞有沒有引號或反斜線
        self.target = ""  # 下一個詞是重導向的目標（"<<<" 時是餵給標準輸入的字串）
        self.cases = 0  # 還沒遇到 `esac` 的 `case`：樣式後面的 `)` 不是結尾
        self.heredocs: list[tuple[re.Pattern[str], bool, _Segment]] = []  # (結束行, 結束字有沒有引號, 所屬分段)

    def scan(self) -> _Script:
        text, n = self.text, len(self.text)
        parens = 0
        while self.pos < n:
            c = text[self.pos]
            if c == "\\":
                if text.startswith("\n", self.pos + 1):
                    self.pos += 2  # 續行
                else:
                    self.add(text[self.pos + 1 : self.pos + 2], 2, quoted=True)
            elif c == "'":
                end = self.find("'", self.pos + 1)
                self.add(text[self.pos + 1 : end], end + 1 - self.pos, quoted=True)
            elif text.startswith("$'", self.pos):
                self.ansi_c_quote()
            elif c == '"' or text.startswith('$"', self.pos):
                self.double_quote()
            elif self.substitution(("$(", "<(", ">(", "`")):
                pass
            elif c == "#" and self.word is None:
                self.pos = self.find("\n", self.pos)
            elif c in " \t\r":
                self.end_word()
                self.pos += 1
            elif c == "\n":
                self.end_segment("\n")
                self.pos += 1
                self.heredoc_bodies()
            elif c == "<" and self.heredoc():
                pass
            elif c in "<>" or text.startswith("&>", self.pos):
                self.redirect()
            elif c in ";&|()":
                self.end_word()
                if c == ")" and self.nested and parens == 0 and not self.cases:
                    self.pos += 1
                    break
                parens = max(0, parens + {"(": 1, ")": -1}.get(c, 0))
                op = _SEPARATOR.match(text, self.pos).group()  # type: ignore[union-attr]
                self.end_segment(op)
                self.pos += len(op)
            elif self.word is None and (m := _SPACED_SUBSCRIPT.match(text, self.pos)):
                self.add(m.group(), len(m.group()))
            else:
                self.add(c, 1)
        self.end_segment("")
        return self.script

    def find(self, what: str, start: int) -> int:
        at = self.text.find(what, start)
        return len(self.text) if at == -1 else at

    def add(self, chars: str, width: int, *, quoted: bool = False) -> None:
        if self.word is None:
            self.word = []
        self.word.append(chars)
        self.quoted |= quoted
        self.pos += width

    def end_word(self) -> None:
        if self.word is None:
            return
        value = "".join(self.word)
        if self.target == "<<<":
            self.seg.stdin.append(value)
        elif not self.target:
            if value in {"case", "esac"} and all(map(_is_leading, self.seg.words)):
                self.cases = max(0, self.cases + (1 if value == "case" else -1))
            self.seg.words.append(value)
        self.word, self.quoted, self.target = None, False, ""

    def end_segment(self, op: str) -> None:
        self.end_word()
        self.target = ""
        self.seg.op = op
        self.script.segments.append(self.seg)
        self.seg = _Segment()

    def ansi_c_quote(self) -> None:
        """`$'…'`：反斜線可以跳脫單引號，所以不能當成一般單引號找結尾。"""
        self.add("", 2, quoted=True)
        while self.pos < len(self.text) and self.text[self.pos] != "'":
            if self.text[self.pos] == "\\":
                ch = self.text[self.pos + 1 : self.pos + 2]
                self.add(_ANSI_C.get(ch, ch), 2)
            else:
                self.add(self.text[self.pos], 1)
        self.pos += 1

    def double_quote(self) -> None:
        self.add("", 2 if self.text[self.pos] == "$" else 1, quoted=True)
        while self.pos < len(self.text) and self.text[self.pos] != '"':
            if self.text[self.pos] == "\\" and self.text[self.pos + 1 : self.pos + 2] in set('$`"\\\n'):
                ch = self.text[self.pos + 1]
                self.add("" if ch == "\n" else ch, 2)
            elif not self.substitution(("$(", "`")):
                self.add(self.text[self.pos], 1)
        self.pos += 1

    def substitution(self, openers: tuple[str, ...]) -> bool:
        """目前位置是命令替換或行程替換時，把內容掃成巢狀指令、原文接到目前的詞，回傳 True。"""
        opener = next((o for o in openers if self.text.startswith(o, self.pos)), None)
        if opener is None or self.level >= _MAX_DEPTH:
            return False
        if opener == "`":
            end = self.pos + 1
            while end < len(self.text) and self.text[end] != "`":
                end += 2 if self.text[end] == "\\" else 1
            body = re.sub(r"\\([\\`$])", r"\1", self.text[self.pos + 1 : end])
            self.script.nested.append(_Scanner(body, level=self.level + 1).scan())
            end += 1
        else:
            inner = _Scanner(self.text, self.pos + len(opener), nested=True, level=self.level + 1)
            self.script.nested.append(inner.scan())
            end = inner.pos
        self.add(self.text[self.pos : end], end - self.pos)
        return True

    def redirect(self) -> None:
        if self.word is not None and not self.quoted and "".join(self.word).isdigit():
            self.word = None  # 緊貼在前面的檔案描述子（`2>`）不是參數
        self.end_word()
        op = "<<<" if self.text.startswith("<<<", self.pos) else _REDIRECT.match(self.text, self.pos).group()  # type: ignore[union-attr]
        self.pos += len(op)
        # `>&2`、`2>&-` 的目標是描述子，已經緊接在後面；其餘一律吃掉下一個詞
        if op.endswith("&") and (fd := re.compile(r"[0-9]+-?|-").match(self.text, self.pos)):
            self.pos = fd.end()
        else:
            self.target = op

    def heredoc(self) -> bool:
        """目前位置是 heredoc 時記下它的結束行並回傳 True；是位移或找不到結束行時當成一般文字。"""
        if self.text.startswith("<<<", self.pos):
            return False
        m = _HEREDOC.match(self.text, self.pos)
        if m is None:
            return False
        delim = re.sub(r"""\\(.)|['"]""", r"\1", m.group(2))
        quoted = delim != m.group(2)
        # 命令替換裡的結束字可以緊接 `)`（`EOF)`）
        tail = r"(?=\n|\Z|[ \t]*\))" if self.nested else r"(?=\n|\Z)"
        tabs = r"\t*" if m.group(1) else ""
        end = re.compile(rf"^{tabs}{re.escape(delim)}{tail}", re.MULTILINE)
        eol = self.find("\n", m.end())
        if not (quoted or re.search(r"[^\W\d]", delim)) or not end.search(self.text, eol):
            # 真的漏寫結束行時，shell 把剩下的全部當內文：其中的命令替換照樣執行，不受撇號影響
            self.script.nested.extend(_heredoc_substitutions(self.text[eol:], self.level + 1))
            self.add("<<", 2)
            return True
        self.end_word()
        self.heredocs.append((end, quoted, self.seg))
        self.seg.unquoted_heredoc |= not quoted
        self.pos = m.end()
        return True

    def heredoc_bodies(self) -> None:
        for end, quoted, seg in self.heredocs:
            m = end.search(self.text, self.pos)
            if m is None:
                continue
            body = self.text[self.pos : m.start()]
            seg.stdin.append(body)
            if not quoted:
                self.script.nested.extend(_heredoc_substitutions(body, self.level))
            self.pos = m.end() + self.text.startswith("\n", m.end())
        self.heredocs = []


def _heredoc_substitutions(body: str, level: int) -> list[_Script]:
    """未加引號的 heredoc 內文裡會執行的指令。引號在內文裡沒有作用，只有反斜線能跳脫。"""
    scanner = _Scanner(body, level=level)
    while scanner.pos < len(body):
        if body[scanner.pos] == "\\":
            scanner.pos += 2
        elif not scanner.substitution(("$(", "`")):
            scanner.pos += 1
    return scanner.script.nested
