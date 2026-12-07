"""Mermaid 圖表的離線靜態檢查（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成 draw-mermaid-diagrams 與 build-quarto-docs 裡的 `_mermaid_lint.py`：
- CommonMark 巢狀圍欄解析（跳過示範外層圍欄內的假範例），支援 ```` ```mermaid ```` 與 Quarto ```` ```{mermaid} ````
- 抓 `%%{init:...}%%` 與 `%%{initialize:...}%%`、frontmatter 寫死的 `theme`／`themeVariables`
- 抓 `style`／多目標 `classDef` 寫死 `fill:`（非 transparent/none）與任何 `color:`
- 每個 `subgraph` 要有可指名的 ID 並設透明底（`style <id> fill:transparent` 或 `classDef` + `class`）
- 抓 `sequenceDiagram` 的 `rect rgb(...)`／`rgba(...)`
- `require_frontmatter=True` 時，預設外觀為 neo 的圖表類型須在 `config:` 下寫明 `look: neo`
- 每筆問題報在出問題的那一行；`check_mmdc(..., timeout=30.0)` 具明確逾時保護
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
HARDCODED_THEME = re.compile(r"^\s*(theme|themeVariables)\s*:")
LOOK_NEO = re.compile(r"^look\s*:\s*['\"]?neo['\"]?\s*(?:#.*)?$")
SUBGRAPH = re.compile(r"^\s*subgraph\b(.*)$")
SUBGRAPH_ID = re.compile(r"^([^\s\[\]\"]+)\s*\[")
STYLE_LINE = re.compile(r"^\s*(style|classDef)\s+([\w,-]+)\s+(.+)$")
CLASS_BIND = re.compile(r"^\s*class\s+([\w,-]+)\s+([\w-]+)\s*;?\s*$")
FILL_PROP = re.compile(r"\bfill\s*:\s*([^,\s;]+)", re.IGNORECASE)
COLOR_PROP = re.compile(r"(?<![a-z-])color\s*:\s*([^,\s;]+)", re.IGNORECASE)
SEQ_RECT = re.compile(r"^\s*rect\s+(?:rgb|rgba)\s*\(", re.IGNORECASE)
# Mermaid 12 起預設 redux-color 主題與 neo 外觀的圖表類型；其餘類型預設 classic 外觀
# （mermaid@12.3.0 docs/config/theming.md〈Per-diagram defaults〉，2026-12-02 核對）。
# 開頭關鍵字照各類型的 detector：`graph` 與 `flowchart` 同屬流程圖，`stateDiagram-v2` 屬狀態圖。
NEO_DEFAULT = re.compile(
    r"^(flowchart|graph|classDiagram|erDiagram|requirementDiagram|sequenceDiagram|stateDiagram"
    r"|agentflow-beta|swimlane-beta|usecase-beta|venn-beta)\b"
)


@dataclass(frozen=True)
class Issue:
    file: str
    line: int
    rule: str
    message: str


def _fence_spans(lines: list[str]) -> list[tuple[int, int, int, str]]:
    """頂層 CommonMark 程式碼圍欄：(開頭行, 內容結束行, 圍欄結束行, info string)，行號 0-based。"""
    out: list[tuple[int, int, int, str]] = []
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
        out.append((i, j, min(j, len(lines) - 1), m.group(2).strip()))
        i = j + 1
    return out


def fences(lines: list[str]) -> list[tuple[int, int, str]]:
    """頂層 CommonMark 程式碼圍欄：(開頭行, 收尾行, info string)，行號 0-based。"""
    return [(start, fence_end, info) for start, _, fence_end, info in _fence_spans(lines)]


def extract_blocks_from_text(text: str) -> list[tuple[int, str]]:
    """從文字抽出頂層 Mermaid 區塊：[(開頭圍欄的 1-based 行號, 區塊內容), ...]。

    區塊第 i 行（0-based）在檔案的第 `行號 + 1 + i` 行。
    """
    lines = text.splitlines()
    return [
        (start + 1, "\n".join(lines[start + 1 : body_end]))
        for start, body_end, _, info in _fence_spans(lines)
        if MERMAID_INFO.match(info)
    ]


def extract_blocks(path: Path) -> list[tuple[int, str]]:
    return extract_blocks_from_text(path.read_text(encoding="utf-8"))


def _frontmatter_end(lines: list[str]) -> int:
    """區塊開頭 `---` frontmatter 的收尾行索引；沒有 frontmatter 時回傳 -1。"""
    if not lines or lines[0].strip() != "---":
        return -1
    return next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), -1)


def _look_neo_under_config(fm: list[str]) -> bool:
    """`config:` 的直屬子鍵裡有 `look: neo`（縮排比照第一個子鍵）。"""
    for i, line in enumerate(fm):
        if line.rstrip() != "config:":
            continue
        child_indent: int | None = None
        for child in fm[i + 1 :]:
            if not child.strip() or child.lstrip().startswith("#"):
                continue
            indent = len(child) - len(child.lstrip())
            if indent == 0:
                break
            child_indent = indent if child_indent is None else child_indent
            if indent == child_indent and LOOK_NEO.match(child.strip()):
                return True
    return False


def _subgraph_id(rest: str) -> str | None:
    """`subgraph` 後面的宣告 → 可給 `style` 指名的 ID；Mermaid 自動編號（無法指名）時回傳 None。

    依 flowDb.addSubGraph（mermaid@12.3.0，2026-12-02 核對）：只寫標題時以標題當 ID，
    但標題含空白（不論有無引號）就改用自動編號 `subGraphN`。
    """
    rest = rest.strip()
    m = SUBGRAPH_ID.match(rest)
    if m:
        return m.group(1)
    title = rest[1:-1] if len(rest) >= 2 and rest[0] == rest[-1] == '"' else rest
    return title if title and not re.search(r"\s", title) else None


def lint_block(
    rel_file: str,
    start_line: int,
    block: str,
    *,
    require_frontmatter: bool = False,
) -> list[Issue]:
    lines = block.replace("\r\n", "\n").split("\n")
    fm_end = _frontmatter_end(lines)
    fm = lines[1:fm_end] if fm_end > 0 else []
    body_from = fm_end + 1 if fm_end > 0 else 0
    issues: list[Issue] = []

    def add(index: int | None, rule: str, message: str) -> None:
        issues.append(Issue(rel_file, start_line if index is None else start_line + 1 + index, rule, message))

    for i, line in enumerate(lines):
        if LEGACY_INIT.search(line):
            add(i, "legacy-init", "改用 YAML frontmatter（--- config: ... ---）取代舊版 %%{init:...}%%")

    for i, line in enumerate(fm, start=1):
        if HARDCODED_THEME.match(line):
            add(i, "hardcoded-theme", "移除 frontmatter 的 theme／themeVariables，保留閱讀器深／淺色自動切換")

    first = next((ln.strip() for ln in lines[body_from:] if ln.strip() and not ln.strip().startswith("%%")), "")
    if require_frontmatter and NEO_DEFAULT.match(first) and not _look_neo_under_config(fm):
        add(None, "missing-frontmatter", "缺少 config: 下的 look: neo（--- / config: / look: neo / ---）")

    transparent_targets: set[str] = set()
    transparent_classes: set[str] = set()
    for i, line in enumerate(lines):
        m = STYLE_LINE.match(line)
        if not m:
            continue
        kind, raw_targets, props = m.groups()
        targets = [t.strip() for t in raw_targets.split(",") if t.strip()]
        fill_m = FILL_PROP.search(props)
        if fill_m and fill_m.group(1).lower() in {"transparent", "none"}:
            (transparent_targets if kind == "style" else transparent_classes).update(targets)
        elif fill_m:
            add(i, "hardcoded-color", f"{kind} {raw_targets} 不可寫死 fill:{fill_m.group(1)}（請用 fill:transparent 搭配語意 stroke）")
        color_m = COLOR_PROP.search(props)
        if color_m:
            add(i, "hardcoded-color", f"{kind} {raw_targets} 不可寫死字色 color:{color_m.group(1)}（交由宿主深／淺色主題決定）")

    for line in lines:
        m = CLASS_BIND.match(line)
        if m and m.group(2).strip() in transparent_classes:
            transparent_targets.update(t.strip() for t in m.group(1).split(",") if t.strip())

    for i, line in enumerate(lines):
        m = SUBGRAPH.match(line)
        if not m:
            continue
        sg_id = _subgraph_id(m.group(1))
        if sg_id is None:
            add(
                i,
                "subgraph-fill",
                'subgraph 沒有可指名的 ID：改寫成 subgraph <id>["標題"]，再加 style <id> fill:transparent,stroke:<語意色>,stroke-width:1.5px',
            )
        elif sg_id not in transparent_targets:
            add(i, "subgraph-fill", f"subgraph {sg_id} 缺少 style {sg_id} fill:transparent,stroke:<語意色>,stroke-width:1.5px")

    if first.startswith("sequenceDiagram"):
        for i, line in enumerate(lines):
            if SEQ_RECT.match(line):
                add(i, "sequence-rect", "sequenceDiagram 避免使用 rect rgb(...) 色塊（暗黑模式會產生破碎色塊），改用 autonumber 與原生 alt／else")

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
            return [Issue(rel_file, start_line, "mmdc-timeout", f"mmdc 渲染超過 {timeout:g} 秒逾時")]
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip().splitlines()[:3]
            return [Issue(rel_file, start_line, "mmdc-syntax", "mmdc 渲染失敗：" + " | ".join(err))]
    return []
