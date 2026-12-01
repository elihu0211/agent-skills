"""禁用字元：xelatex + CJK 字型不支援的 Unicode。

提前擋下並指出位置，避免 render 後才發現缺字。缺字不會讓 render 失敗，只會
安靜產出一份印不出那幾個符號的 PDF。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.finding import Finding, Result, label, read_text, sources

NAME = "forbidden-chars"
STAGE = "source"
HINT = "  禁用字元：○ 改 X 或 $\\circ$，(1)(2) 取代圓圈數字。"

#: ○ 與全部圓圈數字：① 到 ⑳（U+2460–2473）、㉑ 到 ㉟（U+3251–325F）、㊱ 到 ㊿（U+32B1–32BF）
PATTERN = re.compile(r"[○\u2460-\u2473\u3251-\u325f\u32b1-\u32bf]")


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    n = 0
    for path in sources(root):
        lines = read_text(path).splitlines()
        n += 1
        for i, line in enumerate(lines, 1):
            if PATTERN.search(line):
                res.findings.append(Finding(f"含禁用字元：{line.strip()[:60]}", path, i))
    res.summary = f"{n} 份無禁用字元"
    return res


