# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查單篇 Obsidian 筆記的排版：粗體定界符、表格、標題階層、範本殘留；選配圖後結論、流水帳與指令區塊。

跨筆記的檢查（斷鏈、欄位、章節順序、必備章節）屬於 audit-obsidian-vault。
結束碼：0 無問題；1 發現問題；2 用法或環境錯誤。
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections.abc import Collection, Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import book

SKIP_DIRS = {"node_modules", "_assets"}  # 另略過所有 `.` 開頭的目錄
TEMPLATES_DIR = "_templates"
# 選配檢查：旗標 --check-<名稱>
OPTIONAL_CHECKS = {
    "architecture": "Mermaid 圖後面緊接一句結論",
    "content": "工作日誌式的流水帳措辭",
    "commands": "指令區塊裡的 `#` 註解（zsh 互動模式預設不當註解）",
}

HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")
MATH = re.compile(r"(?<!\\)\$\$.+?(?<!\\)\$\$|(?<!\\)\$(?![\s$])[^$]*?(?<![\s\\])\$")
THEMATIC_BREAK = re.compile(r"^\s*(?:\*\s*){3,}$")
WIKILINK_IN_TABLE = re.compile(r"\[\[([^\]]*[^\]\\]\|[^\]]*)\]\]")
RAW_HTML = re.compile(r"</?(?:br|hr|div|span|p|b|i|strong|em|table|tr|td|th)\b[^>]*>", re.IGNORECASE)
VARIABLE = re.compile(r"\{\{[a-z_]+\}\}")
STATUS = re.compile(r"^status:[ \t]*[\"']?([^\"'\n]*?)[\"']?[ \t]*$", re.MULTILINE)
# 日期詞後面直接是動作，或「把／將…」加動作；不跨子句。版本日、樣本日、日本日照裡的「本日」不是今天
CHANGELOG = re.compile(
    r"(?:(?<![版樣基日文成資原副標腳範])本日|今天|今日)(?:我們|又|再|也|已)*"
    r"(?:[把將][^，。；：、！？,;]{0,20}?)?(?:修正|調整|移除|新增|更新|修好|改為|改成)|已全部修好"
)
SHELL_LANGS = {"bash", "sh", "zsh", "shell"}
CALLOUT_PREFIX = re.compile(r"^\s*(?:>[ \t]?)+")
SCRIPT_BLOCK = re.compile(r"\A\s*#!|^\s*(?:function\s+)?[\w-]+\s*\(\)\s*\{", re.MULTILINE)
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*\\?['\"]?([A-Za-z_]\w*)")
PLATFORMS = re.compile(r"^platforms:[ \t]*(\[.*?\]|(?:\n[ \t]+-[ \t]+\S+)+)", re.MULTILINE)

Problem = tuple[int, str, str]  # (1-based 行號, 規則, 說明)


def _blank(m: re.Match[str]) -> str:
    return " " * len(m.group(0))


def mask(line: str) -> str:
    """行內程式碼與行內數學換成等長空白，其餘位置不變。"""
    return MATH.sub(_blank, CODE_SPAN.sub(_blank, line))


def _is_punctuation(char: str) -> bool:
    return bool(char) and unicodedata.category(char)[0] in "PS"


def _flanking(line: str, start: int, end: int) -> tuple[bool, bool]:
    """定界符能不能開頭、能不能收尾（CommonMark 0.31.2 §6.2 的 left-／right-flanking）。"""
    before, after = line[start - 1 : start], line[end : end + 1]
    space_before, space_after = not before.strip(), not after.strip()
    opens = not space_after and (not _is_punctuation(after) or space_before or _is_punctuation(before))
    closes = not space_before and (not _is_punctuation(before) or space_after or _is_punctuation(after))
    return opens, closes


def emphasis_problems(line: str, masked: str) -> Iterator[tuple[str, str]]:
    if THEMATIC_BREAK.match(line):
        return
    for char in "*~=":
        runs = [m.span() for m in re.finditer(rf"(?<!\\){re.escape(char)}+", masked)]
        for start, end in runs:
            if char == "*" and end - start >= 4:
                near = line[max(0, start - 6) : end + 6]
                yield "unbalanced-emphasis", f"連續 {end - start} 個星號（{near}）；遮罩碼用反引號包住"
        pairs = [(start, end) for start, end in runs if end - start == 2]
        if len(pairs) % 2:
            yield "unbalanced-emphasis", f"`{char * 2}` 沒有成對（共 {len(pairs)} 個）：{line.strip()[:80]}"
        if char == "=":  # `==` 是 Obsidian 自己的語法，不受 CommonMark 規則約束
            continue
        for (start, end), (close_start, close_end) in zip(pairs[::2], pairs[1::2]):
            if not (_flanking(line, start, end)[0] and _flanking(line, close_start, close_end)[1]):
                near = line[max(0, start - 6) : close_end + 8]
                where = "GitHub 與 Obsidian 即時預覽" if char == "*" else "GitHub"
                message = f"`{char * 2}` 夾在標點與文字之間，{where}會露出符號（{near}）；把括號或標點移到外面"
                yield "cjk-emphasis-delimiter", message


def table_problems(line: str, masked: str, previous: str) -> Iterator[tuple[str, str]]:
    for m in WIKILINK_IN_TABLE.finditer(masked):
        yield "table-unescaped-pipe", f"表格裡的 [[{m.group(1)}]] 要把 `|` 寫成 `\\|`，否則會被當成欄位分隔"
    if previous and not previous.startswith(("|", ">", "#", "%%")):
        yield "missing-blank-before-table", f"表格前要空一行，否則 Obsidian 當成一般文字（前一行：{previous[:40]}）"


def heading_problems(level: int, title: str, previous: int, has_h1: bool) -> Iterator[tuple[str, str]]:
    if level == 1 and has_h1:
        yield "multiple-h1", f"一篇只留一個 H1（{title}）"
    if previous and level > previous + 1:
        yield "heading-level-skip", f"標題從 H{previous} 跳到 H{level}（{title}）"
    if "**" in mask(title):
        yield "bold-in-heading", f"標題本身已是粗體，不再加 `**`（{title}）"


def _commented_lines(body: list[str]) -> Iterator[int]:
    """引號與 heredoc 之外有 `#` 註解的行索引；引號狀態跨行延續。"""
    quote = heredoc = None
    for offset, line in enumerate(body):
        if heredoc:
            heredoc = None if line.strip() == heredoc else heredoc
            continue
        index = 0
        while index < len(line):
            char = line[index]
            if char == "\\" and quote != "'":
                index += 2
                continue
            if quote:
                quote = None if char == quote else quote
            elif char in "'\"":
                quote = char
            elif char == "#" and (index == 0 or line[index - 1] in " \t;&|"):
                yield offset
                break
            index += 1
        if quote is None and (m := HEREDOC.search(line)):
            heredoc = m.group(1)


def command_problems(frontmatter: str, lines: list[str]) -> Iterator[Problem]:
    """整塊貼上 zsh 時 `#` 會被當成指令；只宣告非 macOS 平台的筆記與存成檔案的腳本不查。"""
    platforms = PLATFORMS.search(frontmatter)
    if platforms and "macOS" not in platforms.group(1):
        return
    plain = [CALLOUT_PREFIX.sub("", line) for line in lines]  # callout 裡的程式碼區塊也要查
    for fence in dc.fences(plain):
        body = fence.body(plain)
        if fence.info.lower().partition(" ")[0] not in SHELL_LANGS or SCRIPT_BLOCK.search("\n".join(body)):
            continue
        for offset in _commented_lines(body):
            text = body[offset].strip()[:60]
            yield fence.start + 2 + offset, "shell-block-comment", f"指令區塊裡有 `#` 註解（{text}）；說明移到區塊後面"


def diagram_problems(lines: list[str], fences: list[dc.Fence], draft: bool) -> Iterator[Problem]:
    for fence in fences:
        if fence.info.lower().partition(" ")[0] != "mermaid" or not fence.closed:
            continue
        after = next((line.strip() for line in lines[fence.end + 1 :] if line.strip()), "")
        if draft and after.startswith(book.HINT):
            continue
        if not after or after.startswith(("#", "```", "~~~", "|", "%%")):
            yield fence.end + 1, "mermaid-missing-conclusion", "圖後面要緊接一句話，寫出看圖要得到的結論"


def check_text(text: str, checks: Collection[str] = (), *, draft_status: str = "seed", template: bool = False) -> list[Problem]:
    """一篇筆記的問題；`checks` 是 `OPTIONAL_CHECKS` 的名稱，`template` 表示變數與提示是刻意留的。"""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        start = next((i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    frontmatter = "\n".join(lines[:start])
    status = STATUS.search(frontmatter)
    draft = template or bool(status and status.group(1) == draft_status)
    fences = [dc.Fence(start + f.start, start + f.end, f.info, f.closed) for f in dc.fences(lines[start:])]
    fenced = {i: f for f in fences for i in range(f.start, f.end + 1)}

    out: list[Problem] = []
    in_math = has_h1 = False
    level = 0
    for i, line in enumerate(lines):
        number, stripped = i + 1, line.strip()
        fence = fenced.get(i)
        masked = line if fence else mask(line)
        if not template and (not fence) and (m := VARIABLE.search(masked)):
            out.append((number, "leftover-placeholder", f"範本變數 {m.group(0)} 還沒代入"))
        if not draft and book.HINT in masked and (not fence or fence.info.lower().startswith("mermaid")):
            message = f"範本提示還沒處理（{stripped[:40]}）；草稿把 status 設成 {draft_status}"
            out.append((number, "leftover-placeholder", message))
        if i < start or fence:
            continue
        if stripped == "$$":
            in_math = not in_math
            continue
        if in_math or (stripped.startswith("%%") and stripped.endswith("%%")):
            continue
        found: list[tuple[str, str]] = []
        if m := HEADING.match(line):
            found += heading_problems(len(m.group(1)), m.group(2), level, has_h1)
            level = len(m.group(1))
            has_h1 = has_h1 or level == 1
        else:
            found += emphasis_problems(line, masked)
            if stripped.startswith("|"):
                found += table_problems(line, masked, lines[i - 1].strip() if i > start else "")
            elif m := RAW_HTML.search(masked):
                found.append(("raw-html-in-prose", f"內文用了 HTML 標籤 {m.group(0)}；改用 Markdown 寫法或空行分段"))
            if "content" in checks and (m := CHANGELOG.search(masked)):
                found.append(("changelog-prose", f"像工作日誌（{m.group(0)}）；只寫現況與原因，歷程留給 git"))
        out.extend((number, rule, message) for rule, message in found)
    if "architecture" in checks:
        out.extend(diagram_problems(lines, fences, draft))
    if "commands" in checks:
        out.extend(command_problems(frontmatter, lines))
    return sorted(out, key=lambda p: (p[0], p[1]))


def check_files(files: list[tuple[Path, str]], checks: Collection[str], *, include_templates: bool = False) -> list[dc.Finding]:
    """[(路徑, 顯示名稱)] 的問題；`_templates/` 裡的檔案預設略過。"""
    out: list[dc.Finding] = []
    statuses: dict[Path, str] = {}
    for path, name in files:
        template = TEMPLATES_DIR in path.parts
        if template and not include_templates:
            continue
        folder = path.parent
        if folder not in statuses:
            statuses[folder] = book.load_book(folder)["draft_status"]
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            out.append(dc.Finding("unreadable", name, None, f"無法讀取：{exc}"))
            continue
        problems = check_text(text, checks, draft_status=statuses[folder], template=template)
        out.extend(dc.Finding(rule, name, line, message) for line, rule, message in problems)
    return out


def is_skipped(parts: Collection[str]) -> bool:
    return any(part.startswith(".") or part in SKIP_DIRS for part in parts)


def find_notes(targets: list[Path]) -> list[tuple[Path, str]]:
    """指定的 .md 檔，加上目錄底下的；同一個檔案只列一次。"""
    found: dict[Path, tuple[Path, str]] = {}
    for target in targets:
        dc.require_path(target, "筆記路徑")
        if target.is_file():
            names = [(target, str(target))] if target.suffix.lower() == ".md" else []
        else:
            names = [(p, p.relative_to(target).as_posix()) for p in sorted(target.rglob("*.md"))]
            names = [(p, name) for p, name in names if not is_skipped(Path(name).parts)]
        for path, name in names:
            found.setdefault(path.resolve(), (path, name))
    return list(found.values())


def add_check_args(parser: argparse.ArgumentParser) -> None:
    for name, what in OPTIONAL_CHECKS.items():
        parser.add_argument(f"--check-{name}", action="store_true", help=f"另外檢查：{what}")
    parser.add_argument("--all", action="store_true", help="開啟全部選配檢查")


def checks_from(args: argparse.Namespace) -> frozenset[str]:
    return frozenset(name for name in OPTIONAL_CHECKS if args.all or getattr(args, f"check_{name}"))


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path, help="要檢查的 .md 檔案或目錄")
    add_check_args(ap)
    ap.add_argument("--include-templates", action="store_true", help=f"一併檢查 {TEMPLATES_DIR}/ 裡的範本")
    ap.add_argument("--json", action="store_true", dest="as_json", help=dc.JSON_HELP)
    ap.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    args = ap.parse_args(argv)
    notes = find_notes(args.paths)
    if not args.include_templates:
        notes = [(path, name) for path, name in notes if TEMPLATES_DIR not in path.parts]
    findings = check_files(notes, checks_from(args), include_templates=args.include_templates)
    summary = f"檢查 {len(notes)} 篇筆記，發現 {len(findings)} 個排版問題"
    return dc.emit_report(findings, as_json=args.as_json, limit=args.limit, summary=summary, extra={"notes_checked": len(notes)})


if __name__ == "__main__":
    sys.exit(dc.run(main))
