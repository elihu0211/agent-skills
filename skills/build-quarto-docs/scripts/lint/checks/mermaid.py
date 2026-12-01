"""Mermaid 圖表守門：直接委派給單一權威實作 `_mermaid_lint.py`，確保深／淺色自動切換。"""

from __future__ import annotations

from pathlib import Path

from lint import _mermaid_lint as ml
from lint.finding import Finding, Result, label, markdown_sources, read_text

NAME = "mermaid"
STAGE = "source"
HINT = (
    "  Mermaid 守門：改用 YAML frontmatter（look: neo），不寫死 theme／字色／背景色；"
    "每個 subgraph 加上 style <id> fill:transparent,stroke:<語意色>,stroke-width:1.5px。"
)


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    blocks_checked = 0
    for path in markdown_sources(root):
        text = read_text(path)
        for start_line, block in ml.extract_blocks_from_text(text):
            blocks_checked += 1
            for issue in ml.lint_block(str(path), start_line, block):
                res.findings.append(Finding(f"Mermaid {issue.message}", path, issue.line))
    res.summary = f"{blocks_checked} 個 Mermaid 區塊合規"
    return res
