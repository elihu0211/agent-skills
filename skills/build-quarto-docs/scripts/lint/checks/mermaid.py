"""Mermaid 圖表守門：確保支援深／淺色主題自動切換，不寫死色碼、subgraph 透明底。

對齊 draw-mermaid-diagrams 技能規範：
- 改用 YAML frontmatter（`--- config: ... ---`）取代舊版 `%%{init:...}%%`
- 不寫死 `theme`／`themeVariables` 或固定 `fill:#...`／`color:#...`（避免暗黑模式黑字配黑底）
- `flowchart` 的每個 `subgraph` 皆設 `fill:transparent` 搭配語意 `stroke`（避免紫底藍字撞色）
- `sequenceDiagram` 不使用 `rect rgb(...)` 色塊（暗黑模式會產生破碎白塊）
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.finding import Finding, Result, fences, label, markdown_sources, read_text

NAME = "mermaid"
STAGE = "source"
HINT = (
    "  Mermaid 守門：改用 YAML frontmatter（look: neo），不寫死 theme／字色／背景色；"
    "每個 subgraph 加上 style <id> fill:transparent,stroke:<語意色>,stroke-width:1.5px。"
)

#: ```mermaid 與 Quarto 的 ```{mermaid}
MERMAID_INFO = re.compile(r"^\{?\s*mermaid\s*\}?$")
LEGACY_INIT = re.compile(r"%%\{\s*init(?:ialize)?\s*:", re.IGNORECASE)
HARDCODED_THEME = re.compile(r"^\s*(theme|themeVariables)\s*:", re.MULTILINE)
SUBGRAPH_DECL = re.compile(r"^\s*subgraph\s+([\w-]+)\b", re.MULTILINE)
#: classDef 可一次定義多個類別（classDef a,b fill:…）
STYLE_LINE = re.compile(r"^\s*(style|classDef)\s+([\w,-]+)\s+(.+)$", re.MULTILINE)
FILL_PROP = re.compile(r"\bfill\s*:\s*([^,\s;]+)", re.IGNORECASE)
COLOR_PROP = re.compile(r"(?<![a-z-])color\s*:\s*([^,\s;]+)", re.IGNORECASE)
SEQ_RECT = re.compile(r"^\s*rect\s+(?:rgb|rgba)\s*\(", re.IGNORECASE | re.MULTILINE)


def _extract_blocks(text: str) -> list[tuple[int, str]]:
    """頂層的 Mermaid 圍欄（行號, 內容）。包在 ````markdown 這類圍欄裡的是在示範寫法，不算。"""
    lines = text.split("\n")
    return [
        (start + 1, "\n".join(lines[start + 1 : end])) for start, end, info in fences(lines) if MERMAID_INFO.match(info)
    ]


def _frontmatter(block: str) -> str:
    if not block.startswith("---\n"):
        return ""
    head, sep, _ = block[4:].partition("\n---\n")
    return head if sep else ""


def _check_block(path: Path, start_line: int, block: str) -> list[Finding]:
    findings: list[Finding] = []

    if LEGACY_INIT.search(block):
        findings.append(Finding("Mermaid 使用舊版 %%{init:...}%%；改用 YAML frontmatter", path, start_line))

    fm = _frontmatter(block)
    if fm and HARDCODED_THEME.search(fm):
        findings.append(Finding("Mermaid 寫死 theme／themeVariables，會鎖死深／淺色自動切換", path, start_line))

    transparent_targets: set[str] = set()
    for m in STYLE_LINE.finditer(block):
        kind, target, props = m.group(1), m.group(2), m.group(3)
        fill_m = FILL_PROP.search(props)
        if fill_m:
            val = fill_m.group(1).lower()
            if val in {"transparent", "none"}:
                if kind == "style":
                    transparent_targets.add(target)
            else:
                findings.append(
                    Finding(
                        f"Mermaid {kind} {target} 寫死 fill:{fill_m.group(1)}（請改 fill:transparent 配語意 stroke）",
                        path,
                        start_line,
                    )
                )
        color_m = COLOR_PROP.search(props)
        if color_m:
            findings.append(
                Finding(
                    f"Mermaid {kind} {target} 寫死字色 color:{color_m.group(1)}（交由宿主主題自動切換）",
                    path,
                    start_line,
                )
            )

    for sg in SUBGRAPH_DECL.finditer(block):
        sg_id = sg.group(1)
        if sg_id not in transparent_targets:
            findings.append(
                Finding(
                    f"Mermaid subgraph {sg_id} 缺少 style {sg_id} fill:transparent（暗黑模式會紫底藍字撞色）",
                    path,
                    start_line,
                )
            )

    if "sequenceDiagram" in block and SEQ_RECT.search(block):
        msg = "Mermaid sequenceDiagram 避免使用 rect rgb(...) 色塊（改用 autonumber 與原生 alt／else）"
        findings.append(Finding(msg, path, start_line))

    return findings


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    blocks_checked = 0
    for path in markdown_sources(root):
        text = read_text(path)
        for start_line, block in _extract_blocks(text):
            blocks_checked += 1
            res.findings.extend(_check_block(path, start_line, block))
    res.summary = f"{blocks_checked} 個 Mermaid 區塊合規"
    return res


