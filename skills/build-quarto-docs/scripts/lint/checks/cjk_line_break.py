"""原始檔在兩個中文字中間換行，XeLaTeX 的 PDF 就多出一個空白。

xeCJK 本來會忽略中文字之間的空白，但 Quarto 的 LaTeX 範本以 `space` 選項載入它（`CJKspace=true`），行末
換行於是成為看得見的空格。何時看得見是以實際編譯量寬度得到的（XeLaTeX、xeCJK，2026-12-22）：

- 換行兩側都是漢字、假名、全形英數或 `／` → 多一格。
- 任一側緊鄰全形標點 → 標點吃掉空白，不多。
- 另一側是英數或行內程式碼、數學式 → 補上的間距與原本的中西文間距同寬，看不出來。
- 隔著粗體、斜體或連結的邊界時，標點不再吃得掉：`**結束。**` 換行接中文、中文換行接 `[《篇名》](x.qmd)` 都多一格。

LuaLaTeX（LuaTeX-ja）會吃掉行末空白，不在此列。
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path

from lint.files import body_start, read_text
from lint.library import documents, sources
from lint.project import label
from lint.result import Finding, Result
from lint.settings import config
from lint.text import HTML_COMMENT, LATEX_COMMENT, blank, blank_fences, raw_latex_only

NAME = "cjk-line-break"
STAGE = "source"
HINT = (
    "  把兩行接成一行，或改在全形標點之後換行；raw LaTeX 裡也可以在行尾加 %。\n"
    "  專案的 LaTeX 前置已設 \\xeCJKsetup{CJKspace=false} 時，在該庫的 doc-lint.skip 寫明略過。"
)

#: 換行會印出空白的字：漢字、假名、注音、全形英數與全形斜線
CJK_LETTER = re.compile("[\u3040-\u30ff\u3105-\u312f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff0f-\uff19\uff21-\uff3a\uff41-\uff5a\U00020000-\U0003ffff]")
#: 全形標點：直接相鄰時吃掉空白
CJK_PUNCT = re.compile("[\u3000-\u303f\uff01-\uff0e\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65]")

# ---- Markdown ----

DISPLAY_MATH = re.compile(r"(?<!\\)\$\$.*?(?<!\\)\$\$", re.DOTALL)
#: 整塊都不是一般段落：管線表、格線表、簡易表的分隔線，以及行區塊
TABLE_LINE = re.compile(r"^\s*(?:\||\+[-=+]|[-=:+|][-=:+| \t]*-[-=:+| \t]*$)", re.MULTILINE)
QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)+")
#: 另起區塊的行首（清單、標題、定義、註腳、fenced div、短代碼）
NEW_BLOCK = re.compile(r"^[ \t]*(?:[-+*][ \t]|\d{1,9}[.)][ \t]|\(@[\w-]*\)|#{1,6}[ \t]|[:~][ \t]|\[\^[^\]]*\]:|:::|\{\{<)")
#: 自成一塊、下一行不會接上來的行
CLOSED_LINE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]|:::|\{\{<)")
#: 行尾的連結、帶屬性的 span 與註腳
TAIL_LINK = re.compile(r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\](?:\([^()]*(?:\([^()]*\)[^()]*)*\)|\{[^{}]*\})$")
TAIL_NOTE = re.compile(r"\[\^[^\]]*\]$|\^\[[^\]]*\]$")
TAIL_MARK = re.compile(r"(?:\*+|_+|~~|`+)$")
HEAD_MARK = re.compile(r"^(?:\*+|_+|~~|`+)")
HEAD_LINK = re.compile(r"^\[(?=(?:[^\[\]]|\[[^\[\]]*\])*\](?:\(|\{))")


def _ends_open(line: str) -> bool:
    """行尾這一側換行後看得見空白：最後一個字是中文，或隔著粗體、連結邊界的全形標點。"""
    s, wrapped = line.rstrip(), False
    while True:
        if m := TAIL_NOTE.search(s):
            s, wrapped = s[: m.start()], True
        elif m := TAIL_LINK.search(s):
            s, wrapped = s[: m.start()] + m.group(1), True
        elif m := TAIL_MARK.search(s):
            s, wrapped = s[: m.start()], True
        else:
            break
    last = s[-1:]
    return bool(CJK_LETTER.match(last) or (wrapped and CJK_PUNCT.match(last)))


def _starts_open(line: str) -> bool:
    """行首這一側：第一個字是中文，或是以全形標點開頭的連結（連結擋住標點，吃不掉空白）。"""
    s, linked = line.lstrip(), False
    while m := HEAD_MARK.match(s) or HEAD_LINK.match(s):
        linked = linked or m.group(0) == "["
        s = s[m.end() :]
    first = s[:1]
    return bool(CJK_LETTER.match(first) or (linked and CJK_PUNCT.match(first)))


def _markdown_breaks(text: str) -> list[tuple[int, str, str]]:
    """正文裡印得出空白的換行：（行號, 上一行, 下一行）。圍欄、註解、數學區塊與表格不算。"""
    start = body_start(text)
    prose = re.sub(r"[^\n]", " ", text[:start]) + text[start:]
    prose = blank(blank(blank_fences(prose), HTML_COMMENT), DISPLAY_MATH)
    lines = prose.split("\n")
    found, block_start = [], 0
    for i, line in enumerate([*lines, ""]):
        if line.strip():
            continue
        block = lines[block_start:i]
        if not TABLE_LINE.search("\n".join(block)):
            for n, (first, second) in enumerate(itertools.pairwise(block), block_start + 1):
                first, second = QUOTE.sub("", first), QUOTE.sub("", second)
                hard = first.endswith(("\\", "  "))
                if hard or CLOSED_LINE.match(first) or NEW_BLOCK.match(second):
                    continue
                if _ends_open(first) and _starts_open(second):
                    found.append((n, first, second))
        block_start = i + 1
    return found


# ---- raw LaTeX ----

VERBATIM = re.compile(r"\\begin\{(verbatim\*?|Verbatim|lstlisting|minted)\}.*?\\end\{\1\}", re.DOTALL)
FONT = r"\\(?:textbf|textit|textsf|textrm|emph|underline|uline)\{"
TAIL_COMMAND = re.compile(rf"(?:{FONT}|\\href\{{[^{{}}]*\}}\{{)([^{{}}]*)\}}$")
HEAD_FONT = re.compile(rf"^(?:{FONT})+")
HEAD_HREF = re.compile(r"^\\href\{[^{}]*\}\{")


def _latex_ends_open(line: str) -> bool:
    if m := TAIL_COMMAND.search(line):
        last = m.group(1)[-1:]
        return bool(CJK_LETTER.match(last) or CJK_PUNCT.match(last))
    return bool(CJK_LETTER.match(line[-1:]))


def _latex_starts_open(line: str) -> bool:
    if m := HEAD_HREF.match(line):
        first = line[m.end() : m.end() + 1]
        return bool(CJK_LETTER.match(first) or CJK_PUNCT.match(first))
    return bool(CJK_LETTER.match(HEAD_FONT.sub("", line)[:1]))


def _latex_breaks(text: str) -> list[tuple[int, str, str]]:
    """raw LaTeX 圍欄裡印得出空白的換行。行尾有 % 的不算；整行註解不隔開前後兩行，空行才是分段。"""
    found: list[tuple[int, str, str]] = []
    previous: tuple[int, str] | None = None
    for n, line in enumerate(blank(raw_latex_only(text), VERBATIM).split("\n"), 1):
        if line.lstrip().startswith("%"):
            continue
        comment = LATEX_COMMENT.search(line)
        code = (line[: comment.start()] if comment else line).strip()
        if previous and code and _latex_ends_open(previous[1]) and _latex_starts_open(code):
            found.append((previous[0], previous[1], code))
        previous = (n, code) if code and not comment else None
    return found


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    engine = config(root).pdf_engine
    if engine != "xelatex":
        res.skipped = f"只有 XeLaTeX 會把行末換行印成空白；本庫的 PDF 引擎是 {engine or '（不出 LaTeX PDF）'}"
        return res
    files = sorted(set(sources(root)).union(*documents(root).values()))
    for path in files:
        text = read_text(path)
        res.findings += [
            Finding(f"兩個中文字之間換行，PDF 多出空白：…{first.rstrip()[-10:]}｜{second.lstrip()[:10]}…", path, n)
            for n, first, second in sorted(_markdown_breaks(text) + _latex_breaks(text))
        ]
    res.summary = f"{len(files)} 份沒有會印出空白的中文斷行"
    return res
