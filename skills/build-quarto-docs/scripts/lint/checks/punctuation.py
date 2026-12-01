"""中文標點全半形一致性：中文字後緊接的 , ; : ( 一律用全形。

## 為什麼擋在這裡

半形標點緊接中文不會讓 render 失敗，只會讓字距與中文標點的預留空白不同——同一卷
裡兩種寫法並存，在 PDF 上看得出來而在原始碼裡看不出來。2026-09-23 盤點時，論文庫
十四篇分成壁壘分明的兩派：六篇通篇半形、八篇通篇全形，合計四千餘處。分岔本身不是
誰寫錯，而是沒有任何機制會指出它。

## 判準：只看中文字後面那一個字元

不驗「整份文件用哪一派」，只驗單一位置——**前一個字元是中日韓文字或全形符號時，
緊接的標點必須是全形**。英文與數字語境完全不受影響：``Dahl, Magesh``、``fp32``、
``\\texttt{a,b}``、``\\label{tbl:x}``、``0.30`` 的前一字元都不是中文，一律放行。

這條判準的好處是它不需要理解上下文，也不會因為一份文件同時含中英文而誤判;代價是
它管不到「中文後接英文再接半形標點」那種夾雜寫法，那類由人工審閱處理。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.finding import (
    Finding,
    Result,
    blank_fences,
    is_raw_latex,
    label,
    markdown_sources,
    read_text,
)

NAME = "punctuation"
STAGE = "source"
HINT = "  中文標點：中文字後的 , ; : ( 改全形 ，；：（ ；英文與數字語境不受影響。"

#: 中日韓統一表意文字、中文標點區、全形符號區。全形標點本身也算在內——
#: ``）;`` 這種「全形右括號後接半形分號」同樣要擋。
CJK = "一-鿿　-〿＀-￯"

PATTERN = re.compile(f"([{CJK}])([,;:(])")

INLINE_CODE = re.compile(r"`[^`\n]*`")

FULLWIDTH = {",": "，", ";": "；", ":": "：", "(": "（"}


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    n = 0
    for path in markdown_sources(root):
        text = read_text(path)
        n += 1
        # 程式圍欄與行內程式碼的半形標點是程式語法，不是中文散文；僅保留 `.qmd` 的 raw LaTeX 圍欄（```{=latex}）
        keep = is_raw_latex if path.suffix == ".qmd" else (lambda _info: False)
        lines = blank_fences(text, keep).splitlines()
        # frontmatter 不驗：那裡是識別碼與標籤，不是正文。
        start = 0
        if lines and lines[0].strip() == "---":
            for i, line in enumerate(lines[1:], 2):
                if line.strip() == "---":
                    start = i
                    break
        for i, raw in enumerate(lines[start:], start + 1):
            text_line = INLINE_CODE.sub(lambda m: " " * len(m.group(0)), raw)
            for m in PATTERN.finditer(text_line):
                half = m.group(2)
                around = text_line[max(0, m.start() - 12) : m.end() + 12]
                res.findings.append(Finding(f"中文後半形「{half}」應作「{FULLWIDTH[half]}」：…{around}…", path, i))
    res.summary = f"{n} 份中文標點皆為全形"
    return res


