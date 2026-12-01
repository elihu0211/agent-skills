"""TikZ 佈局契約：相對定位 + diagram/layout，禁止數值絕對座標。

重疊圖的根因幾乎都是 at (x,y) 手調；字一改座標全失效。引擎在
技能的 tikz-layout.tex（diagram/layout、\\DiagramFit、\\DiagramSpanBelow）。本檢查擋回歸。
跨欄底條請用 \\DiagramSpanBelow，勿手調 minimum width + below=of 假裝跨欄
（此為文件契約，本檢查不對 minimum width 硬擋，以免誤傷全寬管線圖）。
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
    line_of,
    read_text,
    sources,
)

NAME = "tikz-layout"
STAGE = "source"
HINT = (
    "  TikZ：tikzpicture 加 diagram/layout；節點用 below=of／right=of；"
    "外框 \\DiagramFit；跨欄 \\DiagramSpanBelow；禁止 at (1.2,3) 這類數值絕對座標。"
)

# 數值絕對座標（允許 at (a.east)／at ($(a)!0.5!(b)$) 等符號／calc）。
ABS_AT = re.compile(r"\bat\s*\(\s*[-+]?\.?\d")
# 每個 tikzpicture 選項列應掛佈局引擎。
TIKZ_BEGIN = re.compile(r"\\begin\{tikzpicture\}\s*")
HAS_LAYOUT = re.compile(r"diagram/layout(?:/(?:tight|loose))?")
COMMENT = re.compile(r"(?<!\\)%[^\n]*")


def _options(text: str, i: int) -> str:
    """i 起若是 [選項]，回傳選項內文；方括號依深度配對，`>={Stealth[round]}` 裡的 ] 不會提早收尾。"""
    if i >= len(text) or text[i] != "[":
        return ""
    depth = 0
    for j in range(i, len(text)):
        depth += {"[": 1, "]": -1}.get(text[j], 0)
        if depth == 0:
            return text[i + 1 : j]
    return text[i + 1 :]


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    scanned = 0
    for path in sources(root):
        raw = read_text(path)
        text = blank_fences(raw, is_raw_latex) if path.suffix == ".qmd" else raw
        masked = COMMENT.sub("", text)
        if "\\begin{tikzpicture}" not in masked:
            continue
        scanned += 1
        for i, ln in enumerate(masked.splitlines(), 1):
            if ABS_AT.search(ln):
                res.findings.append(Finding("數值絕對座標 at (…,…)；改 relative positioning", path, i))
        for m in TIKZ_BEGIN.finditer(masked):
            if not HAS_LAYOUT.search(_options(masked, m.end())):
                line = line_of(masked, m.start())
                res.findings.append(Finding("tikzpicture 未掛 diagram/layout（或 tight／loose）", path, line))
    res.summary = f"{scanned} 份含 TikZ，皆遵守佈局契約"
    return res


