"""來源文字的共用判讀：程式碼圍欄、行內程式碼、LaTeX 註解、顯示寬與行號、交叉引用與 include。

每一項都只有這一份寫法：哪些字算程式碼、哪些算錨點，各檢查的判定才不會彼此矛盾。
"""

from __future__ import annotations

import re
from collections.abc import Callable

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


def line_of(text: str, pos: int) -> int:
    """字元位置所在的行號（從 1 起）。"""
    return text.count("\n", 0, pos) + 1


#: LaTeX 交叉引用：\ref／\pageref／\cref／\Cref／\autoref。
CROSS_REF = re.compile(r"\\(?:page)?ref\{([^}]+)\}|\\[cC]ref\{([^}]+)\}|\\autoref\{([^}]+)\}")


def cross_refs(text: str) -> set[str]:
    """文字裡 LaTeX 交叉引用到的錨點；一個引數可帶多個以逗號分隔的錨點（\\cref{a,b}）。"""
    return {a.strip() for g in CROSS_REF.findall(text) for arg in g if arg for a in arg.split(",")}


#: Quarto 的 include 短代碼
INCLUDE = re.compile(r"\{\{<\s*include\s+([^\s>]+)\s*>\}\}")


def includes(text: str) -> list[str]:
    """文字裡 include 的目標路徑。程式碼圍欄與行內程式碼裡的是示範，不算。"""
    shown = mask_inline_code(blank_fences(text))
    return [m.group(1).strip("\"'") for m in INCLUDE.finditer(shown)]
