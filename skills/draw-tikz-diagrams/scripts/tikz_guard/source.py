"""從文件來源抽出每張 tikzpicture：.tex 直接找環境，.qmd 只找 {=latex}／{=tex} raw block；順手讀放行註記與圖的標籤。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .rules import ALLOWABLE
from .toolchain import EnvError

# quarto 模式在來源旁暫放的探針與整批編譯的暫存目錄都以這個開頭；消費端的 .gitignore 也靠它
TEMP_PREFIX = "tikz-guard-"
SOURCE_SUFFIXES = {".qmd", ".tex"}
# 不是來源的目錄：site_libs 是 Quarto 網站輸出的 JS／CSS，底線開頭的是 Quarto 的輸出、執行快取與外掛
SKIP_DIRS = {"node_modules", "site_libs", "_site", "_book", "_manuscript", "_output", "_freeze", "_extensions"}
ALLOW = re.compile(r"%\s*tikz-guard:\s*allow\s+([^\r\n]+)")
BEGIN_FIG = re.compile(r"\\begin\{(figure|wrapfigure|subfigure|SCfigure|marginfigure)\*?\}")
FENCE_ANY = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
DIV = re.compile(r"^\s*(:{3,})\s*(.*)$")
INLINE_CODE = re.compile(r"(`+).+?\1")
# 內容照原樣印出或整段丟掉、不會執行的環境（tcblisting 會同時排版結果，不在此列）
VERBATIM_ENVS = r"(?:verbatim|Verbatim|BVerbatim|LVerbatim|lstlisting|minted|comment|filecontents)\*?"
# 一次掃過、先出現的先算：註解裡的 \begin{verbatim} 不開環境，verbatim 裡的 % 也不是註解
INACTIVE = re.compile(
    r"(?P<escape>\\[\\%])"
    r"|%[^\n]*"
    rf"|\\begin\{{(?P<env>{VERBATIM_ENVS})\}}(?s:.*?)\\end\{{(?P=env)\}}"
    r"|\\(?:verb\*?|lstinline(?:\[[^\]\n]*\])?|mintinline(?:\[[^\]\n]*\])?\{\w+\})"
    r"(?:\{(?:[^{}\n]|\{[^{}\n]*\})*\}|(?P<delim>[^A-Za-z*\s{\[])[^\n]*?(?P=delim))"
)


@dataclass(frozen=True)
class Pragma:
    """一行 `% tikz-guard: allow 規則, 規則  % 原因`。"""

    rules: tuple[str, ...]  # 認得、可以放行的規則
    unknown: tuple[str, ...]  # 拼錯或不能放行的名稱
    reason: str


def parse_pragma(rest: str) -> Pragma:
    """`allow` 之後的部分：逗號分隔的規則名，第一個 `%` 之後是原因。"""
    names_part, _, reason = rest.partition("%")
    names = [n.strip() for n in names_part.split(",") if n.strip()]
    return Pragma(tuple(n for n in names if n in ALLOWABLE), tuple(n for n in names if n not in ALLOWABLE),
                  reason.strip())


@dataclass
class Figure:
    file: Path
    line: int
    index: int
    code: str
    label: str | None = None
    pragmas: list[Pragma] = field(default_factory=list)

    @property
    def allow(self) -> set[str]:
        return {rule for p in self.pragmas for rule in p.rules}

    @property
    def where(self) -> str:
        tag = f" {self.label}" if self.label else ""
        return f"{self.file}:{self.line}{tag}"


def mask_comments(text: str) -> str:
    """把 LaTeX 註解換成空白（保留位置），找環境時才不會把註解裡的字當真。"""
    return re.sub(r"(?<!\\)((?:\\\\)*)%[^\n]*", lambda m: m.group(1) + " " * (len(m.group(0)) - len(m.group(1))), text)


def mask_inactive(text: str) -> str:
    """註解之外，連 verbatim 類環境與 \\verb 的示範程式碼也換成空白（保留位置與換行）。"""
    return INACTIVE.sub(lambda m: m.group(0) if m.group("escape") else re.sub(r"[^\n]", " ", m.group(0)), text)


def scan_latex(text: str, file: Path, line0: int, div_label: str | None, start_index: int) -> list[Figure]:
    """在一段 LaTeX 裡找最外層的 tikzpicture；line0 是 text 第一行在檔案裡的行號。"""
    masked = mask_inactive(text)
    figures, depth, start = [], 0, 0
    for m in re.finditer(r"\\(begin|end)\{tikzpicture\}", masked):
        if m.group(1) == "begin":
            if depth == 0:
                start = m.start()
            depth += 1
            continue
        if depth == 0:
            continue
        depth -= 1
        if depth:
            continue
        code = text[start : m.end()]
        if re.search(r"(?<!\\)#[1-9]", mask_inactive(code)):
            continue  # 巨集定義裡的圖（含 #1 參數）無法單獨編譯
        above = re.search(r"(?:^[ \t]*%[^\n]*\n)*[ \t]*\Z", text[:start], re.MULTILINE)
        marks = ALLOW.findall(code) + ALLOW.findall(above.group(0) if above else "")
        figures.append(Figure(file, line0 + text.count("\n", 0, start), start_index + len(figures) + 1, code,
                              _figure_label(masked, start, m.end()) or div_label, [parse_pragma(r) for r in marks]))
    return figures


def _figure_label(masked: str, start: int, end: int) -> str | None:
    """同一個 figure 環境裡的 \\label；優先取 fig: 開頭的。"""
    opens = list(BEGIN_FIG.finditer(masked, 0, start))
    for env in reversed(opens):
        name = env.group(0)[len("\\begin{") : -1]
        if f"\\end{{{name}}}" in masked[env.end() : start]:
            continue
        close = masked.find(f"\\end{{{name}}}", end)
        span = masked[env.start() : close if close >= 0 else len(masked)]
        labels = re.findall(r"\\label\{([^}]+)\}", span)
        return next((x for x in labels if x.startswith("fig")), labels[0] if labels else None)
    return None


def scan_qmd(text: str, file: Path) -> tuple[list[Figure], list[str]]:
    """從頂層 {=latex}／{=tex} raw block 抽圖（略過外層示範圍欄如 ````markdown）；::: {#fig-…} 當標籤後備。
    raw block 以外的 tikzpicture Pandoc 照樣當 raw TeX 送進 PDF，量不到就回一則警告。"""
    figures: list[Figure] = []
    warnings: list[str] = []
    lines = text.splitlines()
    divs: list[str | None] = []
    i = 0
    while i < len(lines):
        any_fence = FENCE_ANY.match(lines[i])
        if any_fence and not (any_fence.group(1)[0] == "`" and "`" in any_fence.group(2)):
            mark = any_fence.group(1)
            info = any_fence.group(2).strip()
            close_re = re.compile(rf"^ {{0,3}}{re.escape(mark[0])}{{{len(mark)},}}[ \t]*$")
            j = i + 1
            while j < len(lines) and not close_re.match(lines[j]):
                j += 1
            if re.match(r"^\{=(?:latex|tex)\}$", info):
                label = next((d for d in reversed(divs) if d), None)
                figures += scan_latex("\n".join(lines[i + 1 : j]), file, i + 2, label, len(figures))
            i = j + 1
            continue
        if "\\begin{tikzpicture}" in INLINE_CODE.sub("", lines[i]):
            warnings.append(f"{file}:{i + 1}：tikzpicture 不在 {{=latex}} raw block 裡，守門量不到它；"
                            "包進 ```{=latex} 區塊")
        div = DIV.match(lines[i])
        if div and lines[i].lstrip().startswith(":::"):
            rest = div.group(2).strip()
            if rest:
                found = re.search(r"#(fig-[\w-]+)", rest)
                divs.append(found.group(1) if found else None)
            elif divs:
                divs.pop()
        i += 1
    return figures, warnings


def scan_file(path: Path) -> tuple[list[Figure], list[str]]:
    """一個來源檔的圖，以及量不到的圖的警告。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise EnvError(f"讀不到 {path}：{e}") from e
    if path.suffix.lower() == ".qmd":
        return scan_qmd(text, path)
    return scan_latex(text, path, 1, None, 0), []


def has_tikz(path: Path) -> bool:
    """這個檔案是不是可能有圖的來源（.qmd、.tex 且有 tikzpicture 環境）；讀不到就當成不是。"""
    if path.suffix.lower() not in SOURCE_SUFFIXES or path.name.startswith(TEMP_PREFIX):
        return False
    try:
        return "\\begin{tikzpicture}" in path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def find_sources(paths: list[Path]) -> list[Path]:
    """展開目錄：遞迴找含 tikzpicture 的 .qmd／.tex，略過 . 開頭的目錄、SKIP_DIRS 與 *_files（Quarto 的輸出附件），
    以及自己暫放的 tikz-guard-* 檔。底線開頭的目錄只收 .qmd：那是 include 用的片段（如 `_chapters/`）；
    裡面的 .tex 可能是輸出或待代入的樣板，不一定能單獨編譯，要檢查就直接指定。"""
    out: list[Path] = []
    for path in paths:
        if not path.exists():
            raise EnvError(f"找不到 {path}")
        if path.is_file():
            out.append(path)
            continue
        for root, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS and not d.endswith("_files"))
            fragments = any(part.startswith("_") for part in Path(root).relative_to(path).parts)
            out += [p for name in sorted(files) if (not fragments or name.lower().endswith(".qmd"))
                    and has_tikz(p := Path(root) / name)]
    return list(dict.fromkeys(out))
