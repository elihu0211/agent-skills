"""沒被解析的 Markdown：記號原樣印進 PDF，render 照樣成功。

兩種來路：

1. raw LaTeX 圍欄（```{=latex}）裡寫了 Markdown 的連結或粗體。圍欄內容原樣交給 LaTeX，Markdown 一概不解析。
2. 正文裡 pandoc 不認的寫法：清單或標題前少空行（整段接成一行）、`**` 沒有成對解析、行內程式碼或數學式沒收尾、
   散文裡寫數學模式才有意義的千分位 `1{,}234`（大括號照印）。這些只有解析器說得準，故讀 pandoc 的 AST，
   不用樣式猜；要用 Quarto 內附的 pandoc（或 PATH 上的），兩者都沒有時只查第一種。

故意要印出記號時照 Markdown 寫跳脫（`\\*\\*`、`\\$`、`` \\` ``），跳脫過的不算。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lint.files import Blocked, body_start, read_text
from lint.library import documents, sources
from lint.project import label
from lint.result import Finding, Result
from lint.text import (
    HTML_COMMENT,
    INLINE_CODE,
    blank,
    blank_fences,
    line_of,
    raw_latex_only,
    strip_latex_comments,
)
from lint.tools import pandoc_command, run_tool

NAME = "unparsed-markdown"
STAGE = "source"
HINT = (
    "  raw LaTeX 圍欄裡改用 LaTeX 寫法：[文字](路徑) → \\href{路徑}{文字}，**粗體** → \\textbf{粗體}。\n"
    "  清單與標題前空一行；段首接 LaTeX 指令時寫成 `\\noindent`{=latex}**粗體**。\n"
    "  正文的千分位直接寫 1,234（{,} 只用在 $…$ 裡）；故意印出記號就加反斜線跳脫。"
)

#: LaTeX 裡記號另有意義或原樣照印的地方：數學式、逐字環境與指令。查 Markdown 記號前先遮掉
LATEX_LITERAL = re.compile(
    r"\\begin\{(verbatim\*?|Verbatim|lstlisting|minted|equation\*?|align\*?|gather\*?|multline\*?|displaymath|math)\}.*?\\end\{\1\}"
    r"|(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$[^$\n]*?(?<!\\)\$|\\\[.*?\\\]|\\\(.*?\\\)"
    r"|\\verb\*?(\W).*?\2|\\(?:texttt|url|nolinkurl|path|lstinline)\{(?:[^{}]|\{[^{}]*\})*\}",
    re.DOTALL,
)
#: 目標看得出是連結的 `[文字](目標)`。TikZ 的 `[選項](節點名)` 目標沒有這些特徵
RAW_LINK = re.compile(
    r"\]\((?:https?://|mailto:|\.{1,2}/|#[^\W\d]|[^()\s{}\\]*\.(?:qmd|md|pdf|html|png|jpe?g|svg)(?:#[^()\s]*)?\))"
)
RAW_BOLD = re.compile(r"(?<![*\\])\*\*(?=[^\s*\\}/])(?:[^*\n]|\n(?![ \t]*\n))*?(?<=[^\s*\\{/])\*\*(?!\*)")

#: 反斜線跳脫的記號。解析前換成私有區字元：它們是故意要印的，AST 裡卻和沒解析的記號長得一樣
ESCAPED = re.compile(r"\\\\|\\([$*`\[\]()#.+\-{}_])")
ESCAPE_MARK = "\ue000"
#: 段落中途出現、本該另起區塊的開頭：清單記號、標題
BLOCK_MARK = re.compile(r"[-+*]|\d{1,2}[.)]|#{1,6}")
STARS = re.compile(r"(?<!\*)\*\*(?!\*)")
THOUSANDS = re.compile(r"\d\{,\}\d")
#: 金額的 $（$100、NT$ 300）不是數學式
CURRENCY = re.compile(r"(?:NT|US|HK)\$|\$(?=\d)")
MATH_SPAN = re.compile(r"(?<!\\)\$[^$\n]+\$")


def _raw_findings(path: Path, text: str) -> list[Finding]:
    """raw LaTeX 圍欄裡的 Markdown 連結與粗體。"""
    body = blank(strip_latex_comments(raw_latex_only(text)), LATEX_LITERAL)
    found = [
        Finding("raw LaTeX 圍欄裡的 Markdown 連結不解析，會原樣印出", path, line_of(body, m.start()))
        for m in RAW_LINK.finditer(body)
    ]
    found += [
        Finding(f"raw LaTeX 圍欄裡的 Markdown 粗體不解析，會原樣印出：{m.group(0)[:30]}", path, line_of(body, m.start()))
        for m in RAW_BOLD.finditer(body)
    ]
    return sorted(found, key=lambda f: f.line)


def _paragraphs(node: object) -> Iterator[list[dict]]:
    """AST 裡每一段行內內容（段落、清單項、表格儲存格、標題），照文件順序。"""
    if isinstance(node, dict):
        kind = node.get("t")
        if kind in ("Para", "Plain"):
            yield node["c"]
        elif kind == "Header":
            yield node["c"][2]
        else:
            yield from _paragraphs(node.get("c"))
    elif isinstance(node, list):
        for child in node:
            yield from _paragraphs(child)


def _tokens(inlines: list) -> Iterator[tuple[str, str]]:
    """行內內容攤平成（種類, 文字）；粗體、連結等容器拆開，行內程式碼與數學式只留位置。"""
    for node in inlines:
        if not isinstance(node, dict):
            if isinstance(node, list):
                yield from _tokens(node)
            continue
        kind, content = node.get("t"), node.get("c")
        if kind == "Str":
            yield "str", content
        elif kind in ("Space", "SoftBreak"):
            yield kind, " "
        elif kind in ("Code", "Math", "RawInline"):
            yield kind, ""
        elif kind in ("Link", "Image", "Span", "Quoted", "Cite"):
            yield from _tokens(content[1])
        elif isinstance(content, list):
            yield from _tokens(content)


class _Locator:
    """AST 不帶行號：拿解析出的字回原始碼找。段落照文件順序走，從上一個找到的位置往下找。"""

    def __init__(self, source: str) -> None:
        start = body_start(source)
        head = re.sub(r"[^\n]", " ", source[:start])
        #: 找反引號用；找其他記號時連行內程式碼與數學式一起遮掉，免得先撞到它們裡面的同樣字串
        self.with_code = blank(blank_fences(head + source[start:]), HTML_COMMENT)
        self.prose = blank(blank(self.with_code, INLINE_CODE), MATH_SPAN)
        self.cursor = 0

    def line(self, pattern: str, *, code: bool = False) -> int | None:
        text = self.with_code if code else self.prose
        rx = re.compile(pattern, re.MULTILINE)
        m = rx.search(text, self.cursor) or rx.search(text)
        if not m:
            return None
        self.cursor = m.start() + 1
        return line_of(text, m.start())

    def around(self, word: str, mark: re.Match[str], *, code: bool = False) -> int | None:
        """`word` 裡 `mark` 那個記號在第幾行：先連同前後幾個字找，引號等字元被解析器換掉時只找記號。"""
        near = word[max(0, mark.start() - 4) : mark.end() + 4]
        return self.line(re.escape(near), code=code) or self.line(re.escape(mark.group(0)), code=code)


def _excerpt(tokens: list[tuple[str, str]], at: int) -> str:
    return "".join(text or "…" for _, text in tokens[max(0, at - 4) : at + 8]).replace(ESCAPE_MARK, "")[:40]


def _paragraph_findings(path: Path, inlines: list, locator: _Locator) -> list[Finding]:
    """一段裡每一種問題只報第一處：一份清單擠成一段時逐項都報只是雜訊。"""
    tokens = list(_tokens(inlines))
    out: list[Finding] = []
    reported: set[str] = set()

    def report(key: str, message: str, at: int, line: int | None) -> None:
        reported.add(key)
        out.append(Finding(f"{message}：…{_excerpt(tokens, at)}…", path, line))

    for i, (kind, word) in enumerate(tokens):
        if kind == "SoftBreak" and i + 2 < len(tokens) and tokens[i + 2][0] == "Space":
            mark_kind, mark = tokens[i + 1]
            if mark_kind == "str" and BLOCK_MARK.fullmatch(mark):
                heading = mark.startswith("#")
                key = "heading" if heading else "list"
                if key not in reported:
                    what = "標題前少空行，# 原樣印在段落裡" if heading else "清單前少空行，整段接成一行"
                    report(key, what, i, locator.line(rf"^[ \t>]*{re.escape(mark)}[ \t]"))
        if kind != "str":
            continue
        for key, rx, message, code in (
            ("bold", STARS, "** 沒有解析成粗體，會原樣印出", False),
            ("link", re.compile(r"\]\("), "連結沒有解析，](…) 會原樣印出", False),
            ("tick", re.compile("`"), "反引號原樣印出（行內程式碼沒收尾）", True),
            ("thousands", THOUSANDS, "散文裡的千分位 {,} 原樣印出大括號", False),
        ):
            if key not in reported and (m := rx.search(word)):
                report(key, message, i, locator.around(word, m, code=code))

    dollars = [i for i, (kind, word) in enumerate(tokens) if kind == "str" for _ in range(CURRENCY.sub("", word).count("$"))]
    if len(dollars) >= 2:  # 單一個 $ 多半是單位符號；沒解析的數學式一定成對
        report("math", "數學式沒有解析，$ 原樣印出（$ 內側不可有空白）", dollars[0], locator.line(r"(?<!\\)\$", code=True))
    return out


def _prose_findings(path: Path, text: str, pandoc: list[str]) -> list[Finding]:
    masked = ESCAPED.sub(lambda m: m.group(0) if m.group(1) is None else ESCAPE_MARK, text)
    try:
        ast = json.loads(run_tool([*pandoc, "-f", "markdown", "-t", "json"], stdin=masked))
    except Blocked as e:
        raise Blocked(f"{path.name}: {e}") from e
    locator = _Locator(masked)
    return [f for inlines in _paragraphs(ast["blocks"]) for f in _paragraph_findings(path, inlines, locator)]


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    # 會印進 PDF 的來源：庫裡的 .qmd，加上被它們 include 的 .md
    files = sorted(set(sources(root)).union(*documents(root).values()))
    texts = {path: read_text(path) for path in files}
    pandoc = pandoc_command()
    with ThreadPoolExecutor(max_workers=8) as pool:
        prose = list(pool.map(lambda p: _prose_findings(p, texts[p], pandoc), files)) if pandoc else [[] for _ in files]
    for path, found in zip(files, prose, strict=True):
        res.findings += sorted(_raw_findings(path, texts[path]) + found, key=lambda f: f.line or 0)
    if pandoc is None and not res.findings:
        res.skipped = "這台機器沒有 Quarto 或 pandoc，正文沒有檢查（raw LaTeX 圍欄查過、沒有問題）；執行 doctor.py 看裝法"
    res.summary = f"{len(files)} 份沒有原樣印出的 Markdown 記號"
    return res
