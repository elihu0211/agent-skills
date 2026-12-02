"""Mermaid 圖表的離線靜態檢查（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成 draw-mermaid-diagrams 與 build-quarto-docs 裡的 `_mermaid_lint.py`：
- CommonMark 巢狀圍欄解析（跳過示範外層圍欄內的假範例）
- 同時支援 ```` ```mermaid ```` 與 Quarto ```` ```{mermaid} ````
- 支援 `\r\n` CRLF frontmatter
- 抓 `%%{init:...}%%` 與 `%%{initialize:...}%%`
- 抓 frontmatter 寫死 `theme`／`themeVariables`
- 抓 `style`／多目標 `classDef` 寫死 `fill:`（非 transparent/none）與任何 `color:`
- 同時承認 `style <id> fill:transparent` 與 `classDef <cls> fill:transparent` + `class <id> <cls>`
- 抓 `sequenceDiagram` 的 `rect rgb(...)`/`rgba(...)`
- 可選 `require_frontmatter=True` 強制檢查 `look: neo` frontmatter
- `check_mmdc(..., timeout=30.0)` 具明確逾時保護
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "_output", "__pycache__", ".pytest_cache", ".ruff_cache"}
)
DOC_SUFFIXES = frozenset({".md", ".qmd"})

FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
MERMAID_INFO = re.compile(r"^\{?\s*mermaid\s*\}?$", re.IGNORECASE)
LEGACY_INIT = re.compile(r"%%\{\s*init(?:ialize)?\s*:", re.IGNORECASE)
HARDCODED_THEME = re.compile(r"^\s*(theme|themeVariables)\s*:", re.MULTILINE)
LOOK_NEO = re.compile(r"^\s*look\s*:\s*['\"]?neo['\"]?\s*(?:#.*)?$", re.MULTILINE)
SUBGRAPH_DECL = re.compile(r"^\s*subgraph\s+([\w-]+)\b", re.MULTILINE)
STYLE_LINE = re.compile(r"^\s*(style|classDef)\s+([\w,-]+)\s+(.+)$", re.MULTILINE)
CLASS_BIND = re.compile(r"^\s*class\s+([\w,-]+)\s+([\w-]+)\s*;?\s*$", re.MULTILINE)
FILL_PROP = re.compile(r"\bfill\s*:\s*([^,\s;]+)", re.IGNORECASE)
COLOR_PROP = re.compile(r"(?<![a-z-])color\s*:\s*([^,\s;]+)", re.IGNORECASE)
SEQ_RECT = re.compile(r"^\s*rect\s+(?:rgb|rgba)\s*\(", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class Issue:
    file: str
    line: int
    rule: str
    message: str


def fences(lines: list[str]) -> list[tuple[int, int, str]]:
    """頂層 CommonMark 程式碼圍欄：(開頭行, 收尾行, info string)，行號 0-based。"""
    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(lines):
        m = FENCE_OPEN.match(lines[i])
        if not m or (m.group(1)[0] == "`" and "`" in m.group(2)):
            i += 1
            continue
        mark = m.group(1)
        close = re.compile(rf"^ {{0,3}}{re.escape(mark[0])}{{{len(mark)},}}[ \t]*$")
        j = i + 1
        while j < len(lines) and not close.match(lines[j]):
            j += 1
        out.append((i, min(j, len(lines) - 1), m.group(2).strip()))
        i = j + 1
    return out


def extract_blocks_from_text(text: str) -> list[tuple[int, str]]:
    """從文字抽出頂層 Mermaid 區塊：[(起始行號 1-based, 區塊內容), ...]。"""
    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    for start, end, info in fences(lines):
        if MERMAID_INFO.match(info):
            # start 是開頭 ``` 行（0-based），start + 1 是其 1-based 行號；內容從 start + 1 到 end
            blocks.append((start + 1, "\n".join(lines[start + 1 : end])))
    return blocks


def extract_blocks(path: Path) -> list[tuple[int, str]]:
    return extract_blocks_from_text(path.read_text(encoding="utf-8"))


def parse_frontmatter(block: str) -> str:
    normalized = block.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return ""
    head, sep, _ = normalized[4:].partition("\n---\n")
    if not sep:
        head, sep, _ = normalized[4:].partition("\n---")
        if not sep:
            return ""
    return head


def lint_block(
    rel_file: str,
    start_line: int,
    block: str,
    *,
    require_frontmatter: bool = False,
) -> list[Issue]:
    issues: list[Issue] = []

    if LEGACY_INIT.search(block):
        issues.append(
            Issue(
                file=rel_file,
                line=start_line,
                rule="legacy-init",
                message="改用 YAML frontmatter（--- config: ... ---）取代舊版 %%{init:...}%%",
            )
        )

    fm = parse_frontmatter(block)
    if require_frontmatter and (not fm or not LOOK_NEO.search(fm)):
        issues.append(
            Issue(
                file=rel_file,
                line=start_line,
                rule="missing-frontmatter",
                message="缺少宣告 look: neo 的 YAML frontmatter（--- / config: / look: neo / ---）",
            )
        )
    if fm and HARDCODED_THEME.search(fm):
        issues.append(
            Issue(
                file=rel_file,
                line=start_line,
                rule="hardcoded-theme",
                message="移除 frontmatter 的 theme／themeVariables，保留閱讀器深／淺色自動切換",
            )
        )

    transparent_targets: set[str] = set()
    transparent_classes: set[str] = set()
    for m in STYLE_LINE.finditer(block):
        kind, raw_targets, props = m.group(1), m.group(2), m.group(3)
        targets = [t.strip() for t in raw_targets.split(",") if t.strip()]
        fill_m = FILL_PROP.search(props)
        if fill_m:
            val = fill_m.group(1).lower()
            if val in {"transparent", "none"}:
                if kind == "style":
                    transparent_targets.update(targets)
                else:
                    transparent_classes.update(targets)
            else:
                issues.append(
                    Issue(
                        file=rel_file,
                        line=start_line,
                        rule="hardcoded-color",
                        message=f"{kind} {raw_targets} 不可寫死 fill:{fill_m.group(1)}（請用 fill:transparent 搭配語意 stroke）",
                    )
                )
        color_m = COLOR_PROP.search(props)
        if color_m:
            issues.append(
                Issue(
                    file=rel_file,
                    line=start_line,
                    rule="hardcoded-color",
                    message=f"{kind} {raw_targets} 不可寫死字色 color:{color_m.group(1)}（交由宿主深／淺色主題決定）",
                )
            )

    for m in CLASS_BIND.finditer(block):
        node_ids = [t.strip() for t in m.group(1).split(",") if t.strip()]
        cls_name = m.group(2).strip()
        if cls_name in transparent_classes:
            transparent_targets.update(node_ids)

    for sg in SUBGRAPH_DECL.finditer(block):
        sg_id = sg.group(1)
        if sg_id not in transparent_targets:
            issues.append(
                Issue(
                    file=rel_file,
                    line=start_line,
                    rule="subgraph-fill",
                    message=f"subgraph {sg_id} 缺少 style {sg_id} fill:transparent,stroke:<語意色>,stroke-width:1.5px",
                )
            )

    if "sequenceDiagram" in block and SEQ_RECT.search(block):
        issues.append(
            Issue(
                file=rel_file,
                line=start_line,
                rule="sequence-rect",
                message="sequenceDiagram 避免使用 rect rgb(...) 色塊（暗黑模式會產生破碎色塊），改用 autonumber 與原生 alt／else",
            )
        )

    return issues


def check_mmdc(
    rel_file: str,
    start_line: int,
    block: str,
    *,
    timeout: float = 30.0,
) -> list[Issue]:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "diagram.mmd"
        out = Path(tmp) / "diagram.svg"
        src.write_text(block, encoding="utf-8")
        try:
            proc = subprocess.run(
                ["mmdc", "-i", str(src), "-o", str(out)],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return [
                Issue(
                    file=rel_file,
                    line=start_line,
                    rule="mmdc-timeout",
                    message=f"mmdc 渲染超過 {timeout:g} 秒逾時",
                )
            ]
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip().splitlines()[:3]
            return [
                Issue(
                    file=rel_file,
                    line=start_line,
                    rule="mmdc-syntax",
                    message="mmdc 渲染失敗：" + " | ".join(err),
                )
            ]
    return []
