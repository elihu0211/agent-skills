"""來源文字的共用判讀：程式碼圍欄、行內程式碼、LaTeX 註解、顯示寬與行號、交叉引用與 include。

每一項都只有這一份寫法：哪些字算程式碼、哪些算錨點，各檢查的判定才不會彼此矛盾。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import NamedTuple

# 圍欄配對照 CommonMark，與 Mermaid 檢查共用同一份實作
from lint._mermaid_lint import fences


def blank_fences(text: str, keep: Callable[[str], bool] | None = None) -> str:
    """把圍欄區塊（含圍欄行）換成空行，行數不變，行號照舊；`keep(info)` 為真的圍欄保留原文。"""
    lines = text.split("\n")
    for start, end, info in fences(lines):
        if keep is None or not keep(info):
            lines[start : end + 1] = [""] * (end + 1 - start)
    return "\n".join(lines)


def is_raw_latex(info: str) -> bool:
    """`.qmd` 的 raw LaTeX 圍欄（```{=latex}）：內容會原樣進 PDF，是正文而不是程式碼。"""
    return info.replace(" ", "").startswith("{=")


def raw_latex_only(text: str) -> str:
    """只留 raw LaTeX 圍欄的內容，其餘（含圍欄行）換成空行，行號照舊。"""
    lines = text.split("\n")
    out = [""] * len(lines)
    for start, end, info in fences(lines):
        if is_raw_latex(info):
            body_end = end if lines[end].lstrip().startswith(("```", "~~~")) else end + 1
            out[start + 1 : body_end] = lines[start + 1 : body_end]
    return "\n".join(out)


def close_brace(s: str, i: int, pair: str = "{}") -> int:
    """s[i] 是開括號；回傳配對的閉括號位置，找不到為 -1。反斜線轉義的（\\{、\\}）不算。"""
    depth, j = 0, i
    while j < len(s):
        if s[j] == "\\":
            j += 2
            continue
        if s[j] == pair[0]:
            depth += 1
        elif s[j] == pair[1]:
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return -1


def blank(text: str, pattern: re.Pattern[str]) -> str:
    """把符合 `pattern` 的地方換成等長空白（換行保留）：位置與行號照舊。"""
    return pattern.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


#: 行內程式碼（同一行裡成對的反引號）
INLINE_CODE = re.compile(r"`[^`\n]*`")


def mask_inline_code(text: str) -> str:
    """行內程式碼換成等長空白：位置與行號照舊，裡面的寫法不被當成正文。"""
    return INLINE_CODE.sub(lambda m: " " * len(m.group(0)), text)


#: LaTeX 註解：未轉義的 % 到行尾
LATEX_COMMENT = re.compile(r"(?<!\\)%[^\n]*")


def strip_latex_comments(text: str) -> str:
    return LATEX_COMMENT.sub("", text)


#: 以此為界把字元算成兩個顯示寬（CJK 全形起點）。
CJK_START = 0x2E80
#: 編號章節標題 `## N.`。
NUMBERED_SECTION = re.compile(r"^## (\d+)\.", re.MULTILINE)


def display_width(s: str) -> int:
    """顯示寬：CJK 全形算 2、其餘算 1。"""
    return sum(2 if ord(c) > CJK_START else 1 for c in s)


def squeeze(s: str) -> str:
    """比對標題用：空白不計。"""
    return re.sub(r"\s+", "", s)


def title_keys(title: str, code: str) -> set[str]:
    """指得到這個 `title` 的寫法：標題本身，或去掉開頭短代號（如 03-01-，樣式 `code`）的標題；空白不計。"""
    keys = {squeeze(title)}
    if m := re.match(rf"(?:{code})-", title, re.IGNORECASE):
        keys.add(squeeze(title[m.end() :]))
    return keys


def line_of(text: str, pos: int) -> int:
    """字元位置所在的行號（從 1 起）。"""
    return text.count("\n", 0, pos) + 1


#: LaTeX 交叉引用：\ref／\pageref／\cref／\Cref／\autoref。
CROSS_REF = re.compile(r"\\(?:page)?ref\{([^}]+)\}|\\[cC]ref\{([^}]+)\}|\\autoref\{([^}]+)\}")


def cross_refs(text: str) -> set[str]:
    """文字裡 LaTeX 交叉引用到的錨點；一個引數可帶多個以逗號分隔的錨點（\\cref{a,b}）。"""
    return {a.strip() for g in CROSS_REF.findall(text) for arg in g if arg for a in arg.split(",")}


def not_crossref(types: Iterable[str]) -> str:
    """接在 `@` 後面、排除交叉引用的樣式片段（給文獻鍵用）；`types` 見 settings.crossref_types。"""
    return rf"(?!(?:{'|'.join(map(re.escape, types))})-)"


def quarto_refs(text: str, types: Iterable[str]) -> set[str]:
    """文字裡的 Quarto 交叉引用（`@fig-x`、`[@sec-a; @sec-b]`）；行內程式碼裡的是寫法示範，不算。

    前面接字母數字的是 email，接 \\ 的是 LaTeX 指令。識別碼只取 ASCII，後面緊接的中文不算進去。
    """
    kinds = "|".join(map(re.escape, types))
    ref = re.compile(rf"(?<![\w\\@])@((?:{kinds})-[A-Za-z0-9_][A-Za-z0-9_:.-]*)")
    return {found.rstrip(".:-") for found in ref.findall(mask_inline_code(text))}


#: LaTeX 錨點 \label{x}
LABEL = re.compile(r"\\label\{([^}]+)\}")
#: Pandoc 屬性裡的識別碼：`{#sec-x}`、`{#fig-x width="80%"}`、`{.callout-note #nte-x}`
ATTR_ID = re.compile(r"\{(?:[^{}\n]*\s)?#([A-Za-z][\w:.-]*)(?=[\s}])")
#: 可執行程式碼區塊的標籤選項：`#| label: fig-x`、`#| lst-label: lst-x`（// 與 -- 是其他語言的註解）
CELL_LABEL = re.compile(r"^\s*(?:#|//|--|%%)\|\s*(?:lst-)?label:\s*[\"']?([A-Za-z][\w:.-]*)", re.MULTILINE)


def anchors(text: str) -> set[str]:
    """文字裡可被引用的錨點：\\label{}、Pandoc 屬性 `{#id}`，以及程式碼區塊的 `{#id}` 與 `#| label:`。

    程式碼區塊裡其餘的字是程式，不算錨點；raw LaTeX 區塊會原樣進 PDF，裡面的 \\label 算。
    """
    prose = blank_fences(text, is_raw_latex)
    found = set(LABEL.findall(prose)) | set(ATTR_ID.findall(prose))
    lines = text.split("\n")
    for start, end, info in fences(lines):
        if is_raw_latex(info):
            continue
        found |= set(ATTR_ID.findall(info))
        found |= set(CELL_LABEL.findall("\n".join(lines[start + 1 : end])))
    return found


# include 的判讀照 Quarto 1.11.9 的原始碼（processMarkdownIncludes、isBlockShortcode），並以實際編譯核對（2026-12-22）。

#: 會展開的 include：單獨成行，`{{<` 之後與 `>}}` 之前各有空白；目標可加引號
INCLUDE_LINE = re.compile(
    r"""^\s*\{\{< include(?![A-Za-z0-9_])\s*(?:"([^"]+)"|'([^']+)'|([^"'\s]+)).* >\}\}\s*$"""
)
#: 任何寫法的 include 短代碼；`{{{< … >}}}` 是 Quarto 用來示範的寫法，不算
ANY_INCLUDE = re.compile(r"(?<!\{)\{\{<\s*include(?![A-Za-z0-9_]).*?(?:>\}\}|$)")
#: 關掉短代碼的圍欄；屬性只能有這一個，寫成 `{.markdown shortcodes=false}` 沒有作用
NO_SHORTCODES = re.compile(r"```\s*\{\s*shortcodes\s*=\s*false\s*\}")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
#: 行內程式碼的完整寫法：幾個反引號開頭就幾個收尾。只能用在 Markdown：raw LaTeX 的 ``…'' 是引號
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")


class Include(NamedTuple):
    line: int
    target: str
    #: 同一行 include 之後的字。行尾是另一個短代碼時 Quarto 仍當成單獨成行，只展開 include，這些字全丟掉
    lost: str


def includes(text: str, *, nested: bool = False) -> list[Include]:
    """會展開的 include。

    Quarto 逐行找，不看那一行在哪裡：程式碼圍欄與多行 HTML 註解裡單獨成行的照樣展開。只有主檔裡
    `{shortcodes=false}` 的圍欄例外；`nested` 是把 `text` 當片段讀，片段裡的這種圍欄沒有作用。
    """
    lines = text.split("\n")
    if not nested and NO_SHORTCODES.search(text):
        for start, end, _info in fences(lines):
            if NO_SHORTCODES.search("\n".join(lines[start : end + 1])):
                lines[start : end + 1] = [""] * (end + 1 - start)
    return [
        Include(n, next(filter(None, m.groups())), line.split(">}}", 1)[1].strip())
        for n, line in enumerate(lines, 1)
        if "{{<" in line and (m := INCLUDE_LINE.match(line))
    ]


def inert_includes(text: str) -> list[tuple[int, str]]:
    """正文裡不會展開的 include：（行號, 原文）。Quarto 把短代碼原文印進文件，在清單與引言裡連警告都沒有。

    行內程式碼、程式碼圍欄與註解裡的是示範或已停用，不算；raw LaTeX 圍欄原樣進 PDF，算正文。
    """
    written = text.split("\n")
    if not any("{{<" in line and ANY_INCLUDE.search(line) and not INCLUDE_LINE.match(line) for line in written):
        return []  # 多數檔案到這裡就結束，不必遮罩全文

    kept = blank_fences(text, is_raw_latex)
    lines, prose = kept.split("\n"), blank(kept, CODE_SPAN).split("\n")
    for start, end, _info in fences(lines):
        prose[start + 1 : end] = [strip_latex_comments(line) for line in lines[start + 1 : end]]
    shown_lines = blank("\n".join(prose), HTML_COMMENT).split("\n")
    return [
        (n, m.group(0).strip())
        for n, (line, shown) in enumerate(zip(written, shown_lines, strict=True), 1)
        if not INCLUDE_LINE.match(line)
        for m in ANY_INCLUDE.finditer(shown)
    ]
