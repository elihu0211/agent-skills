"""表格欄型：文字欄一律 X，純 tabular 不裝長文字，hsize 係數配平，l/c/r 欄總寬有上限、不寫 \\newline。

這些缺陷都不會讓 render 失敗——LaTeX 認為它忠實照做了——只會把某一欄壓成一個
字寬逐字直排、讓內容直接印到紙外，或讓想分兩行的字接成一行（l/c/r 欄裡的 \\newline 沒有作用）。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from lint import thresholds
from lint.files import read_text
from lint.library import sources
from lint.project import label
from lint.result import Finding, Result
from lint.text import (
    blank,
    blank_fences,
    close_brace,
    display_width,
    is_raw_latex,
    line_of,
    strip_latex_comments,
)

NAME = "table-columns"
STAGE = "source"
HINT = (
    "  表格欄型：p{Ncm} → >{\\raggedright\\arraybackslash}X；\n"
    "  hsize 係數等比縮放使總和等於 X 欄數（例：2 欄用 0.72 + 1.28）；\n"
    "  純 tabular 裝長文字 → 改 tabularx + X 欄；\n"
    "  l/c/r 欄（不換行）內容太寬會把 X 欄擠成逐字直排 → 改為 X 欄並以 hsize 分配寬度。\n"
    "  l/c/r 欄裡的 \\newline 沒有作用 → 該欄改 X，或把那一格寫成 \\shortstack{上\\\\下}。"
)

#: 表格系列環境與它在欄型之前的必填引數個數（tabular*／tabularx／xltabular 先有寬度）；可選的 [位置] 穿插其間
TABULAR_ENVS = re.compile(r"\\begin\{(tabular\*?|tabularx|xltabular|longtable)\}")
WIDTH_FIRST = {"tabular*", "tabularx", "xltabular"}
MULTICOLUMN = re.compile(r"\\multicolumn\{\s*(\d*)[^{}]*\}\{")
#: 可選的 [位置] 引數（\begin{tabular}[t]{…}、\begin{xltabular}[c]{…}{…}）
OPT = r"(?:\s*\[[^\]]*\])?"
PLAIN_TABULAR = re.compile(rf"\\begin\{{tabular\}}{OPT}\{{([^}}]*)\}}(.*?)\\end\{{tabular\}}", re.DOTALL)
RULES = re.compile(r"\\(?:top|mid|bottom)rule")
TABLE_BEGIN = re.compile(rf"\\begin\{{(tabularx|xltabular)\}}{OPT}\{{[^}}]*\}}{OPT}\{{")
XTABLE = re.compile(rf"\\begin\{{(?:xltabular|tabularx)\}}{OPT}\{{[^}}]*\}}{OPT}\{{(.*?)\}}\s*\n", re.DOTALL)
REPEAT = re.compile(r"\*\{(\d+)\}\{")
HSIZE = re.compile(r"\\hsize=([\d.]+)\\hsize")


NEWLINE = re.compile(r"\\newline(?![A-Za-z])")
#: 儲存格與列的分界
CELL_END = re.compile(r"\\\\|\\tabularnewline(?![A-Za-z])|(?<!\\)&")
#: 裡面自己排段落、\newline 有作用的盒子
BOXED_ENV = re.compile(r"\\begin\{(minipage|tabular\*?|tabularx|xltabular|longtable)\}.*?\\end\{\1\}", re.DOTALL)
BOXED_COMMAND = re.compile(r"\\(parbox|footnote)(?![A-Za-z])")
BOX = re.compile(r"\\(?:parbox|footnote)(?![A-Za-z])|\\begin\{(?:minipage|tabular)")


#: 直排的儲存格（\rotatebox{90}{…}）在欄寬上只佔一行高，不是它的字長
ROTATED = re.compile(r"\\rotatebox(?:\[[^\]]*\])?\{[^{}]*\}\{(?:[^{}]|\{[^{}]*\})*\}")
#: 表格前的字級命令（比例在門檻 font-size-ratio）
SIZE_CMD = re.compile(r"\\([a-z]+)\b")


def _clean(cell: str) -> str:
    cell = ROTATED.sub("x", cell)
    return re.sub(r"\\[a-zA-Z]+\s?|[{}$]", "", cell).strip()


def _size_ratio(text: str, begin: int, sizes: dict[str, float]) -> float:
    """表格開頭之前、同一段 raw LaTeX 裡最後一個字級命令的字寬比例；沒有就是 1。"""
    start = max(text.rfind("```", 0, begin), text.rfind("\\end{", 0, begin), 0)
    found = [c for c in SIZE_CMD.findall(text, start, begin) if c in sizes]
    return sizes[found[-1]] if found else 1.0


def _expand_repeats(spec: str) -> str:
    """展開 *{n}{...}。不展開的話 '*{4}{>{\\hsize=1.211\\hsize}X}' 只算一個 X、
    一個係數，恰好配平而放行——實際是 5 欄、係數和 5.633。"""
    for _ in range(8):
        m = REPEAT.search(spec)
        if not m:
            break
        i = m.end() - 1
        depth = 0
        for j in range(i, len(spec)):
            if spec[j] == "{":
                depth += 1
            elif spec[j] == "}":
                depth -= 1
                if depth == 0:
                    break
        else:
            break
        spec = spec[: m.start()] + spec[i + 1 : j] * int(m.group(1)) + spec[j + 1 :]
    return spec


def _columns(spec: str, *, strict: bool = False) -> list[str] | None:
    """欄型字母序列（l c r X；p/m/b 記為 p）。略過 >{…}、<{…}、@{…}、!{…} 這類裝飾。

    `strict` 時遇到認不得的字母（自訂欄型）回 None：不知道那一欄換不換行，也數不準後面是第幾欄。
    """
    spec = _expand_repeats(spec)
    cols: list[str] = []
    i = 0
    while i < len(spec):
        c = spec[i]
        braced = i + 1 < len(spec) and spec[i + 1] == "{"
        if c in "><@!" and braced:
            i = close_brace(spec, i + 1) + 1
            continue
        if c in "pmb" and braced:
            cols.append("p")
            i = close_brace(spec, i + 1) + 1
            continue
        if c in "lcrX":
            cols.append(c)
        elif strict and c != "|" and not c.isspace():
            return None
        i += 1
    return cols


def _skip_optional(text: str, i: int) -> int:
    """跳過 i 起的空白與可選的 [..] 引數，回傳下一個字元的位置。"""
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i < len(text) and text[i] == "[":
            j = text.find("]", i)
            if j < 0:
                return i
            i = j + 1
            continue
        return i


def _tables(text: str) -> list[tuple[int, str, str, int]]:
    """表格系列環境：（起點, 環境名, 欄型引數, 內文起點）。"""
    tables = []
    for m in TABULAR_ENVS.finditer(text):
        i = m.end()
        for _ in range(2 if m.group(1) in WIDTH_FIRST else 1):
            i = _skip_optional(text, i)
            if i >= len(text) or text[i] != "{":
                break
            close = close_brace(text, i)
            if close < 0:
                break
            arg, i = text[i + 1 : close], close + 1
        else:
            tables.append((m.start(), m.group(1), arg, i))
    return tables


def _column_specs(text: str) -> list[tuple[int, str]]:
    """（位置, 欄型規格）：表格系列環境的欄型引數，以及 \\multicolumn 的欄型引數。"""
    specs = [(start, spec) for start, _env, spec, _body in _tables(text)]
    for m in MULTICOLUMN.finditer(text):
        close = close_brace(text, m.end() - 1)
        if close >= 0:
            specs.append((m.start(), text[m.end() : close]))
    return specs


def _bare_width(cols: list[str], body: str) -> int:
    """l/c/r 欄各欄最寬儲存格的顯示寬合計。含 \\multicolumn 或欄數對不上的列略過。"""
    widths = [0] * len(cols)
    for row in RULES.sub("", body).split("\\\\"):
        if "&" not in row or "\\multicolumn" in row:
            continue
        cells = row.split("&")
        if len(cells) != len(cols):
            continue
        for k, cell in enumerate(cells):
            # \newline 只在盒子（\parbox 等）裡有作用，寬度取最長的一行；直接寫在 l/c/r 儲存格裡的接成一行
            lines = NEWLINE.split(cell) if BOX.search(cell) else [NEWLINE.sub("", cell)]
            widths[k] = max(widths[k], *(display_width(_clean(line)) for line in lines))
    return sum(w for c, w in zip(cols, widths, strict=True) if c in "lcr")


def _env_end(text: str, env: str, i: int) -> int:
    """i 起、同名環境配對的 \\end 的位置，找不到為 -1。"""
    depth = 1
    for m in re.finditer(rf"\\(begin|end)\{{{re.escape(env)}\}}", text[i:]):
        depth += 1 if m.group(1) == "begin" else -1
        if depth == 0:
            return i + m.start()
    return -1


def _mask_boxes(body: str) -> str:
    """自己排段落的盒子（巢狀表格、minipage、\\parbox、\\footnote）換成空白：裡面的 & 與 \\newline 是它自己的。"""
    body = blank(body, BOXED_ENV)
    for m in BOXED_COMMAND.finditer(body):
        i = _skip_optional(body, m.end())
        for _ in range(2 if m.group(1) == "parbox" else 1):
            if i >= len(body) or body[i] != "{" or (end := close_brace(body, i)) < 0:
                break
            i = _skip_optional(body, end + 1)
        body = body[: m.start()] + re.sub(r"[^\n]", " ", body[m.start() : i]) + body[i:]
    return body


def _rows(body: str) -> Iterator[list[tuple[int, str]]]:
    """表格內文逐列的儲存格：（在內文的位置, 內容）。"""
    row, last = [], 0
    for m in CELL_END.finditer(body):
        row.append((last, body[last : m.start()]))
        last = m.end()
        if m.group(0) != "&":
            yield row
            row = []
    yield [*row, (last, body[last:])]


def _dead_newlines(text: str, path: Path, res: Result) -> None:
    """l/c/r 儲存格裡的 \\newline：LaTeX 不報錯，兩段字就接在一起印。"""
    for _start, env, spec, begin in _tables(text):
        cols = _columns(spec, strict=True)
        end = _env_end(text, env, begin)
        if cols is None or end < 0:
            continue
        for row in _rows(_mask_boxes(text[begin:end])):
            column = 0
            for offset, cell in row:
                kind, span = cols[column] if column < len(cols) else None, 1
                if (m := MULTICOLUMN.search(cell)) and (close := close_brace(cell, m.end() - 1)) >= 0:
                    own = _columns(cell[m.end() : close], strict=True)
                    kind, span = own[0] if own else None, int(m.group(1) or 1)
                column += span
                if kind in ("l", "c", "r") and "\\caption" not in cell and (found := NEWLINE.search(cell)):
                    line = line_of(text, begin + offset + found.start())
                    res.findings.append(Finding(f"{kind} 欄裡的 \\newline 沒有作用，前後的字接成一行", path, line))


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    n = 0
    limits = thresholds.of(root, NAME)
    for path in sources(root):
        text = strip_latex_comments(blank_fences(read_text(path), is_raw_latex))
        n += 1
        _check(text, path, res, limits)
    res.summary = f"{n} 份無 p{{}} 欄、係數平衡、l/c/r 欄不擠壓 X 欄"
    return res


def _fixed_width(text: str, path: Path, res: Result) -> None:
    """固定寬度欄（p／m／b，寬度寫成 3cm 或 .3\\linewidth 都算）：只在欄型規格裡找，不在正文與數學式裡誤判。"""
    for pos, spec in _column_specs(text):
        if "p" in _columns(spec):
            res.findings.append(Finding("p{固定寬度} 欄，文字較長時會溢出", path, line_of(text, pos)))


def _check(text: str, path: Path, res: Result, limits: dict) -> None:
    """一份來源檔的欄寬問題：固定寬度欄、純 tabular 長字、hsize 係數和、l/c/r 欄擠壓 X 欄。"""
    _fixed_width(text, path, res)
    _dead_newlines(text, path, res)

    for m in PLAIN_TABULAR.finditer(text):
        # 先剝掉 rule 再切列。若改以「該段含 rule 就跳過」排除，\midrule 會黏
        # 在第一列資料上使該列被整個略過，單列表格因此永遠命中不到。
        body = RULES.sub("", m.group(2))
        rows = [r for r in body.split("\\\\") if "&" in r]
        if not rows:
            continue
        mx = max((display_width(_clean(c)) for r in rows for c in r.split("&")), default=0)
        if mx > limits["plain-cell-max"]:
            res.findings.append(
                Finding(f"純 tabular 的儲存格達 {mx} 顯示寬，而 l/c/r 欄不換行", path, line_of(text, m.start()))
            )

    for m in XTABLE.finditer(text):
        spec = _expand_repeats(m.group(1))
        hs = [float(x) for x in HSIZE.findall(spec)]
        nx = spec.count("X")
        if not hs:
            continue
        total = sum(hs) + (nx - len(hs))
        if abs(total - nx) > limits["hsize-tolerance"]:
            res.findings.append(
                Finding(f"{nx} 個 X 欄，但 hsize 係數和為 {total:.2f}（應為 {nx}）", path, line_of(text, m.start()))
            )
    for m in TABLE_BEGIN.finditer(text):
        spec_open = m.end() - 1
        spec_close = close_brace(text, spec_open)
        if spec_close < 0:
            continue
        cols = _columns(text[spec_open + 1 : spec_close])
        if "X" not in cols or not any(c in "lcr" for c in cols):
            continue
        end = text.find("\\end{" + m.group(1) + "}", spec_close)
        if end < 0:
            continue
        ratio = _size_ratio(text, m.start(), limits["font-size-ratio"])
        bare = round(_bare_width(cols, text[spec_close + 1 : end]) * ratio)
        if bare > limits["bare-columns-max"]:
            res.findings.append(
                Finding(
                    f"l/c/r 欄（不換行）的內容合計 {bare} 顯示寬（已依表格字級換算），超過 {limits['bare-columns-max']}，X 欄會被擠成逐字直排",
                    path,
                    line_of(text, m.start()),
                )
            )


