"""表格欄型：文字欄一律 X，純 tabular 不裝長文字，hsize 係數配平，l/c/r 欄總寬有上限。

四種缺陷都不會讓 render 失敗——LaTeX 認為它忠實照做了——只會把某一欄壓成一個
字寬逐字直排，或讓內容直接印到紙外。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint import thresholds
from lint.finding import (
    Finding,
    Result,
    blank_fences,
    display_width,
    is_raw_latex,
    label,
    line_of,
    read_text,
    sources,
)

NAME = "table-columns"
STAGE = "source"
HINT = (
    "  表格欄型：p{Ncm} → >{\\raggedright\\arraybackslash}X；\n"
    "  hsize 係數等比縮放使總和等於 X 欄數（例：2 欄用 0.72 + 1.28）；\n"
    "  純 tabular 裝長文字 → 改 tabularx + X 欄；\n"
    "  l/c/r 欄（不換行）內容太寬會把 X 欄擠成逐字直排 → 改為 X 欄並以 hsize 分配寬度。"
)

#: 表格系列環境與它在欄型之前的必填引數個數（tabular*／tabularx／xltabular 先有寬度）；可選的 [位置] 穿插其間
TABULAR_ENVS = re.compile(r"\\begin\{(tabular\*?|tabularx|xltabular|longtable)\}")
WIDTH_FIRST = {"tabular*", "tabularx", "xltabular"}
MULTICOLUMN = re.compile(r"\\multicolumn\{[^{}]*\}\{")
#: 可選的 [位置] 引數（\begin{tabular}[t]{…}、\begin{xltabular}[c]{…}{…}）
OPT = r"(?:\s*\[[^\]]*\])?"
PLAIN_TABULAR = re.compile(rf"\\begin\{{tabular\}}{OPT}\{{([^}}]*)\}}(.*?)\\end\{{tabular\}}", re.DOTALL)
RULES = re.compile(r"\\(?:top|mid|bottom)rule")
TABLE_BEGIN = re.compile(rf"\\begin\{{(tabularx|xltabular)\}}{OPT}\{{[^}}]*\}}{OPT}\{{")
XTABLE = re.compile(rf"\\begin\{{(?:xltabular|tabularx)\}}{OPT}\{{[^}}]*\}}{OPT}\{{(.*?)\}}\s*\n", re.DOTALL)
REPEAT = re.compile(r"\*\{(\d+)\}\{")
HSIZE = re.compile(r"\\hsize=([\d.]+)\\hsize")
_LATEX_COMMENT = re.compile(r"(?<!\\)%[^\n]*")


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


def _close(s: str, i: int) -> int:
    """s[i] 為 '{'；回傳與之配對的 '}' 的位置，找不到為 -1。"""
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return j
    return -1


def _columns(spec: str) -> list[str]:
    """欄型字母序列（l c r X；p/m/b 記為 p）。略過 >{…}、<{…}、@{…}、!{…} 這類裝飾。"""
    spec = _expand_repeats(spec)
    cols: list[str] = []
    i = 0
    while i < len(spec):
        c = spec[i]
        braced = i + 1 < len(spec) and spec[i + 1] == "{"
        if c in "><@!" and braced:
            i = _close(spec, i + 1) + 1
            continue
        if c in "pmb" and braced:
            cols.append("p")
            i = _close(spec, i + 1) + 1
            continue
        if c in "lcrX":
            cols.append(c)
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


def _column_specs(text: str) -> list[tuple[int, str]]:
    """（位置, 欄型規格）：表格系列環境的欄型引數，以及 \\multicolumn 的欄型引數。"""
    specs = []
    for m in TABULAR_ENVS.finditer(text):
        i = m.end()
        for _ in range(2 if m.group(1) in WIDTH_FIRST else 1):
            i = _skip_optional(text, i)
            if i >= len(text) or text[i] != "{":
                break
            close = _close(text, i)
            if close < 0:
                break
            arg, i = text[i + 1 : close], close + 1
        else:
            specs.append((m.start(), arg))
    for m in MULTICOLUMN.finditer(text):
        close = _close(text, m.end() - 1)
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
            # 儲存格裡以 \newline 疊成多行的（如幾個提交雜湊），寬度取最長的一行
            lines = re.split(r"\\newline\b", cell)
            widths[k] = max(widths[k], *(display_width(_clean(line)) for line in lines))
    return sum(w for c, w in zip(cols, widths, strict=True) if c in "lcr")


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    n = 0
    limits = thresholds.of(root, NAME)
    for path in sources(root):
        raw = read_text(path)
        text = blank_fences(raw, is_raw_latex) if path.suffix == ".qmd" else raw
        text = _LATEX_COMMENT.sub("", text)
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
        spec_close = _close(text, spec_open)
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


