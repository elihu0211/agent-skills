"""Mermaid 圖表的離線靜態檢查（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成 draw-mermaid-diagrams 與 build-quarto-docs 裡的 `_mermaid_lint.py`：
- CommonMark 巢狀圍欄解析（跳過示範外層圍欄內的假範例），支援 ```` ```mermaid ```` 與 Quarto ```` ```{mermaid} ````，
  含清單項目裡縮排的圍欄；frontmatter 前的 Quarto `%%|` 選項列略過
- 抓 `%%{init:...}%%` 與 `%%{initialize:...}%%`、frontmatter 寫死的 `theme`／`themeVariables`
- 抓 `style`／多目標 `classDef` 寫死 `fill:`（非 transparent/none）與任何 `color:`
- 每個 `subgraph` 要有可指名的 ID 並設透明底（`style <id> fill:transparent` 或 `classDef` + `class`）
- 抓 `sequenceDiagram` 的 `rect rgb(...)`／`rgba(...)`
- `require_frontmatter=True` 時，預設外觀為 neo 的圖表類型須在 `config:` 下寫明 `look: neo`
- 每筆問題報在出問題的那一行；`check_mmdc(..., timeout=30.0)` 具明確逾時保護
- `check_mmdc(..., layout=True)` 另量渲染出的尺寸：縮到閱讀欄後字太小，或流程圖高過兩個畫面
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "_output", "__pycache__", ".pytest_cache", ".ruff_cache"}
)
DOC_SUFFIXES = frozenset({".md", ".qmd"})

FENCE_OPEN = re.compile(r"(`{3,}|~{3,})(.*)$")
LIST_MARKER = re.compile(r"([-+*]|\d{1,9}[.)])( +|$)")
THEMATIC_BREAK = re.compile(r"([-*_])(?: *\1){2,} *$")
HEADING = re.compile(r"#{1,6}(?: |$)")
# 能打斷段落的行首；其他縮排較淺的行可能只是清單項目段落的延續行（CommonMark lazy continuation）
BLOCK_START = re.compile(r" *(?:[-+*] |\d{1,9}[.)] |#{1,6}(?: |$)|>|```|~~~|([-*_])(?: *\1){2,} *$)")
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


VIEWBOX = re.compile(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"')
# 以約 800px 寬的閱讀欄估算：比欄寬的圖整張等比縮小（預設字級 16px），比欄窄的照原尺寸
COLUMN_PX, TEXT_PX, MIN_TEXT_PX, MAX_SHOWN_HEIGHT_PX = 800, 16, 9.0, 1400
BANDS = "改成分層帶狀（整張 TB、層內節點用線或 ~~~ 串起並設 direction LR、跨層連線接 subgraph）或拆成兩張圖"


@dataclass(frozen=True)
class Issue:
    file: str
    line: int
    rule: str
    message: str


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _fence_spans(lines: list[str]) -> list[tuple[int, int, int, int, str]]:
    """不在別的圍欄裡的 CommonMark 程式碼圍欄，含清單項目裡的（引用區塊裡的不看）。

    回傳 (開頭行, 內容結束行（不含）, 圍欄最後一行, 圍欄縮排欄數, info string)，行號 0-based。
    圍欄最多比所在清單項目的內容欄多縮排 3 格；再多就是縮排式程式碼區塊。
    """
    out: list[tuple[int, int, int, int, str]] = []
    items: list[int] = []  # 目前各層清單項目的內容欄
    can_close = True  # 前面沒有開著的段落：縮排較淺的行就結束清單項目
    i = 0
    while i < len(lines):
        line = lines[i].expandtabs(4)
        if not line.strip():
            can_close = True
            i += 1
            continue
        col = _indent(line)
        left_item = False
        if can_close or BLOCK_START.match(line):
            while items and col < items[-1]:
                items.pop()
                left_item = True
        in_paragraph = not (can_close or left_item)
        base = items[-1] if items else 0
        rest = line[col:]
        while col - base <= 3 and not THEMATIC_BREAK.match(rest) and (item := LIST_MARKER.match(rest)):
            marker, gap = item.groups()
            # 只有非空、有序清單從 1 起的項目能打斷段落（CommonMark 5.2）
            if in_paragraph and (not rest[item.end() :] or (marker[0].isdigit() and int(marker[:-1]) != 1)):
                break
            in_paragraph = False
            # 標記後空超過 4 格或整行只有標記時，內容欄是標記後一格
            width = len(marker) + (len(gap) if len(gap) <= 4 and rest[item.end() :] else 1)
            col += width
            base = col
            items.append(base)
            rest = rest[width:]
        m = FENCE_OPEN.match(rest) if col - base <= 3 else None
        if not m or (m.group(1)[0] == "`" and "`" in m.group(2)):
            # 空項目、標題、分隔線與縮排式程式碼之後沒有段落可延續
            can_close = bool(
                not rest.strip()
                or HEADING.match(rest)
                or THEMATIC_BREAK.match(rest)
                or (col - base > 3 and not in_paragraph)
            )
            i += 1
            continue
        mark = m.group(1)
        close = re.compile(rf" *{re.escape(mark[0])}{{{len(mark)},}}[ \t]*$")
        closed = False
        j = i + 1
        while j < len(lines):
            body = lines[j].expandtabs(4)
            if body.strip():
                if _indent(body) < base:  # 清單項目結束，裡面沒收尾的圍欄跟著結束
                    break
                if _indent(body) - base <= 3 and close.match(body):
                    closed = True
                    break
            j += 1
        out.append((i, j, j if closed else j - 1, col, m.group(2).strip()))
        i = j + 1 if closed else j
        can_close = True
    return out


def fences(lines: list[str]) -> list[tuple[int, int, str]]:
    """程式碼圍欄（含清單項目裡的）：(開頭行, 收尾行, info string)，行號 0-based。"""
    return [(start, fence_end, info) for start, _, fence_end, _, info in _fence_spans(lines)]


def _dedent(line: str, columns: int) -> str:
    """去掉至多 `columns` 欄的行首空白（圍欄本身的縮排不屬於內容）。"""
    if not columns:
        return line
    text = line.lstrip(" \t")
    return line[: len(line) - len(text)].expandtabs(4)[columns:] + text


def extract_blocks_from_text(text: str) -> list[tuple[int, str]]:
    """從文字抽出 Mermaid 區塊：[(開頭圍欄的 1-based 行號, 去掉圍欄縮排的區塊內容), ...]。

    區塊第 i 行（0-based）在檔案的第 `行號 + 1 + i` 行。
    """
    lines = text.splitlines()
    return [
        (start + 1, "\n".join(_dedent(ln, indent) for ln in lines[start + 1 : body_end]))
        for start, body_end, _, indent, info in _fence_spans(lines)
        if MERMAID_INFO.match(info)
    ]


def extract_blocks(path: Path) -> list[tuple[int, str]]:
    return extract_blocks_from_text(path.read_text(encoding="utf-8"))


def _option_lines(lines: list[str]) -> int:
    """區塊開頭 Quarto `%%|` 選項列的行數。"""
    return next((i for i, ln in enumerate(lines) if not ln.lstrip().startswith("%%|")), len(lines))


def _frontmatter_span(lines: list[str]) -> tuple[int, int] | None:
    """區塊開頭 `---` frontmatter 的起訖行索引；Quarto 的 `%%|` 選項列可排在它前面。"""
    start = _option_lines(lines)
    if start == len(lines) or lines[start].strip() != "---":
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() == "---"), None)
    return None if end is None else (start, end)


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
    fm_start, fm_end = _frontmatter_span(lines) or (0, -1)
    fm = lines[fm_start + 1 : fm_end] if fm_end > 0 else []
    body_from = fm_end + 1
    issues: list[Issue] = []

    def add(index: int | None, rule: str, message: str) -> None:
        issues.append(Issue(rel_file, start_line if index is None else start_line + 1 + index, rule, message))

    for i, line in enumerate(lines):
        if LEGACY_INIT.search(line):
            add(i, "legacy-init", "改用 YAML frontmatter（--- config: ... ---）取代舊版 %%{init:...}%%")

    for i, line in enumerate(fm, start=fm_start + 1):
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


def layout_issues(rel_file: str, start_line: int, block: str, svg: str) -> list[Issue]:
    """渲染出的 SVG 在閱讀欄裡還讀不讀得了。高度只看流程圖：時序圖本來就隨訊息數變長。"""
    box = VIEWBOX.search(svg)
    if not box:
        return []
    width, height = float(box.group(1)), float(box.group(2))
    scale = min(1.0, COLUMN_PX / width) if width else 1.0
    lines = block.replace("\r\n", "\n").split("\n")
    body_from = (_frontmatter_span(lines) or (0, -1))[1] + 1
    first = next((ln.strip() for ln in lines[body_from:] if ln.strip() and not ln.strip().startswith("%%")), "")
    size = f"畫出來 {width:.0f}×{height:.0f}px"
    issues = []
    if TEXT_PX * scale < MIN_TEXT_PX:
        issues.append(Issue(rel_file, start_line, "layout-wide",
                            f"{size}，縮到 {COLUMN_PX}px 的閱讀欄後字只剩 {TEXT_PX * scale:.1f}px：{BANDS}"))
    if re.match(r"(flowchart|graph)\b", first) and height * scale > MAX_SHOWN_HEIGHT_PX:
        issues.append(Issue(rel_file, start_line, "layout-tall",
                            f"{size}，在閱讀欄裡高 {height * scale:.0f}px、超過兩個畫面：{BANDS}"))
    return issues


def _mmdc_source(rel_file: str, block: str) -> str:
    if not rel_file.lower().endswith(".qmd"):
        return block
    # Quarto 拿掉 `%%|` 選項列才交給 Mermaid（quarto 1.11.9 實測，2026-12-09）；留著它 frontmatter 就不在開頭
    lines = block.split("\n")
    return "\n".join(lines[_option_lines(lines) :])


def check_mmdc_file(
    rel_file: str,
    blocks: list[tuple[int, str]],
    *,
    timeout: float = 30.0,
    layout: bool = False,
) -> list[Issue]:
    """一份檔案的圖交給 mmdc 一次渲染，只啟動一次瀏覽器。

    整批失敗（任何一張壞掉、逾時、輸出不齊）才逐張重跑，才指得出是哪一行。
    """
    sources = [_mmdc_source(rel_file, block) for _, block in blocks]
    if len(blocks) > 1 and not any("```" in source for source in sources):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "all.md"
            src.write_text("".join(f"```mermaid\n{source}\n```\n\n" for source in sources), encoding="utf-8")
            try:
                proc = subprocess.run(
                    [shutil.which("mmdc") or "mmdc", "-i", str(src), "-o", str(Path(tmp) / "out.md")],
                    check=False,
                    capture_output=True,
                    timeout=timeout * len(blocks),
                )
                ok = proc.returncode == 0
            except subprocess.TimeoutExpired:
                ok = False
            svgs = [Path(tmp) / f"out-{i}.svg" for i in range(1, len(blocks) + 1)]
            if ok and all(svg.is_file() for svg in svgs):
                if not layout:
                    return []
                return [
                    issue
                    for (start_line, _), source, svg in zip(blocks, sources, svgs)
                    for issue in layout_issues(rel_file, start_line, source, svg.read_text(encoding="utf-8"))
                ]
    return [
        issue
        for start_line, block in blocks
        for issue in check_mmdc(rel_file, start_line, block, timeout=timeout, layout=layout)
    ]


def check_mmdc(
    rel_file: str,
    start_line: int,
    block: str,
    *,
    timeout: float = 30.0,
    layout: bool = False,
) -> list[Issue]:
    block = _mmdc_source(rel_file, block)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "diagram.mmd"
        out = Path(tmp) / "diagram.svg"
        src.write_text(block, encoding="utf-8")
        try:
            proc = subprocess.run(
                [shutil.which("mmdc") or "mmdc", "-i", str(src), "-o", str(out)],  # Windows 的 mmdc 是 .cmd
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
        if layout and out.is_file():
            return layout_issues(rel_file, start_line, block, out.read_text(encoding="utf-8"))
    return []
