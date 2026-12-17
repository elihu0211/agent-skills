# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Obsidian Markdown 筆記排版、分層、架構與內容離線守門工具（純標準函式庫）。

用法：
    lint_notes.py <paths...> [--check-architecture] [--check-content] [--check-commands] [--all]
                             [--include-templates] [--json] [--limit N]

結束碼：0 無問題；1 發現問題；2 用法或環境錯誤。
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

SKIP_DIRS = {".git", ".obsidian", ".agents", "node_modules", "_assets"}
TEMPLATES_DIR = "_templates"
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
WIKILINK_INNER_RE = re.compile(r"\[\[([^\]]+)\]\]")
RAW_HTML_RE = re.compile(r"<\/?(?:br\s*/?|div|span|p|b|i|strong|em|table|tr|td|th|hr\s*/?)\b[^>]*>", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"<主題名>|<所屬 MOC>|<筆記名>|<章名>|<一句話")
CALLOUT_HEADER_RE = re.compile(r"^[ \t]*>\s*\[!([a-zA-Z0-9_-]+)\]")
CHANGELOG_PROSE_RE = re.compile(
    r"(?:本日(?:已|我們|將)?(?:修正|調整|移除|新增|更新|修好)|今天(?:把|將).{1,12}(?:改為|改成|修好)|已全部修好|接上時有\s*\d+\s*處)"
)


SHELL_LANGS = {"bash", "sh", "zsh", "shell"}
CALLOUT_PREFIX_RE = re.compile(r"^\s*(?:>[ \t]?)+")
SCRIPT_BLOCK_RE = re.compile(r"\A\s*#!|^\s*(?:function\s+)?[\w-]+\s*\(\)\s*\{", re.M)
HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)-?\s*\\?['\"]?([A-Za-z_]\w*)")
PLATFORMS_RE = re.compile(r"^platforms:[ \t]*(\[.*?\]|(?:\n[ \t]+-[ \t]+\S+)+)", re.M)


def _targets_macos(text: str) -> bool:
    """frontmatter 沒宣告 `platforms`，或宣告含 macOS，才受 zsh 貼上規則約束。"""
    head = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    declared = head and PLATFORMS_RE.search(head.group(1))
    return not declared or "macOS" in declared.group(1)


def _shell_blocks(lines: list[str]):
    """逐一給出 shell 區塊的（內容起始行號, 內容行）；外層用更長的 fence 時，內層只算內容。"""
    fence, lang, quoted, start, body = None, "", None, 0, []
    for number, line in enumerate(lines, 1):
        if fence is None:
            quoted = CALLOUT_PREFIX_RE.match(line)
            if match := FENCE_RE.match(CALLOUT_PREFIX_RE.sub("", line)):
                info = match.group(2).strip().split()
                fence, lang, start, body = match.group(1), (info[0].lower() if info else ""), number + 1, []
            continue
        content = CALLOUT_PREFIX_RE.sub("", line) if quoted else line
        closing = content.strip()
        if closing.startswith(fence) and set(closing) == {fence[0]}:
            if lang in SHELL_LANGS:
                yield start, body
            fence = None
        else:
            body.append(content)


def _commented_lines(body: list[str]):
    """給出「引號與 heredoc 之外出現 `#` 註解」的行索引；引號狀態跨行延續。"""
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
        if quote is None and (match := HEREDOC_RE.search(line)):
            heredoc = match.group(1)


def _check_shell_comments(text: str, lines: list[str], rel: str) -> list[dc.Finding]:
    """zsh 互動模式預設不開 interactive_comments，整塊貼上的 `#` 註解會被當成指令內容。"""
    if not _targets_macos(text):
        return []
    found: list[dc.Finding] = []
    for start, body in _shell_blocks(lines):
        if SCRIPT_BLOCK_RE.search("\n".join(body)):
            continue
        for offset in _commented_lines(body):
            found.append(
                dc.Finding(
                    "shell-block-comment",
                    rel,
                    start + offset,
                    f"指令區塊內有 `#` 註解（{body[offset].strip()[:60]}）；說明移到區塊後的條列（存成檔案的腳本以 shebang 開頭）",
                )
            )
    return found


def _is_punct(ch: str) -> bool:
    if not ch:
        return False
    cat = unicodedata.category(ch)
    return cat.startswith("P") or cat.startswith("S")


def _is_ws(ch: str) -> bool:
    return not ch or ch.isspace()


def _inline_mask(line: str) -> list[bool]:
    """標記單行內應略過檢查的範圍（行內程式碼 `` 與行內數學 $...$ / $$...$$）。"""
    n = len(line)
    masked = [False] * n

    # 1. 行內反引號 code span（CommonMark §6.1 同長度閉合）
    i = 0
    while i < n:
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            ticks = j - i
            k = j
            found = -1
            while k < n:
                if line[k] == "`":
                    m = k
                    while m < n and line[m] == "`":
                        m += 1
                    if m - k == ticks:
                        found = m
                        break
                    k = m
                else:
                    k += 1
            if found != -1:
                for p in range(i, found):
                    masked[p] = True
                i = found
                continue
            i = j
            continue
        i += 1

    # 2. 行內數學（先 $$...$$ 再 $...$，避免公式內的 * 或 _ 誤判）
    i = 0
    while i < n:
        if not masked[i] and line[i] == "$" and (i == 0 or line[i - 1] != "\\"):
            if i + 1 < n and line[i + 1] == "$":
                k = i + 2
                found = -1
                while k < n - 1:
                    if not masked[k] and not masked[k + 1] and line[k : k + 2] == "$$" and line[k - 1] != "\\":
                        found = k + 2
                        break
                    k += 1
                if found != -1:
                    for p in range(i, found):
                        masked[p] = True
                    i = found
                    continue
            else:
                k = i + 1
                found = -1
                while k < n:
                    if not masked[k] and line[k] == "$" and line[k - 1] != "\\":
                        if k > i + 1 and not line[i + 1].isspace() and not line[k - 1].isspace():
                            found = k + 1
                        break
                    k += 1
                if found != -1:
                    for p in range(i, found):
                        masked[p] = True
                    i = found
                    continue
        i += 1
    return masked


def _unmasked_text(line: str, masked: list[bool]) -> str:
    return "".join(" " if masked[i] else ch for i, ch in enumerate(line))


def _check_emphasis_runs(
    line: str,
    masked: list[bool],
    display_path: str,
    lineno: int,
) -> list[dc.Finding]:
    """依 CommonMark §6.2 檢查 ** / ~~ / == 成對與左右翼規則。"""
    findings: list[dc.Finding] = []
    n = len(line)

    # 先檢查 **（連續 4 個以上 * 常為遮罩碼 A12******89 未包反引號）
    star_runs: list[tuple[int, int, bool, bool]] = []
    i = 0
    while i < n:
        if not masked[i] and line[i] == "*" and (i == 0 or line[i - 1] != "\\"):
            j = i
            while j < n and not masked[j] and line[j] == "*":
                j += 1
            length = j - i
            if length >= 4:
                snippet = line[max(0, i - 6) : min(n, j + 6)]
                findings.append(
                    dc.Finding(
                        "unbalanced-emphasis",
                        display_path,
                        lineno,
                        f"連續 {length} 個星號未包反引號（{snippet}），請改以 `{line[i:j]}` 包住避免破版",
                    )
                )
            elif length == 2:
                before = line[i - 1] if i > 0 else ""
                after = line[j] if j < n else ""
                left_flank = (not _is_ws(after)) and ((not _is_punct(after)) or _is_ws(before) or _is_punct(before))
                right_flank = (not _is_ws(before)) and ((not _is_punct(before)) or _is_ws(after) or _is_punct(after))
                star_runs.append((i, j, left_flank, right_flank))
            i = j
        else:
            i += 1

    if len(star_runs) % 2 == 1:
        findings.append(
            dc.Finding(
                "unbalanced-emphasis",
                display_path,
                lineno,
                f"本行粗體定界符 `**` 未成對閉合（共 {len(star_runs)} 個）：{line.strip()[:80]}",
            )
        )
    for idx in range(0, len(star_runs) - 1, 2):
        os, _oe, left_ok, _ = star_runs[idx]
        _cs, ce, _, right_ok = star_runs[idx + 1]
        snippet = line[max(0, os - 6) : min(n, ce + 8)]
        if not left_ok or not right_ok:
            findings.append(
                dc.Finding(
                    "cjk-emphasis-delimiter",
                    display_path,
                    lineno,
                    f"`**` 貼鄰全形標點與中文字導致無法閉合（{snippet}）；請將括號／標點移出粗體外（如 `**詞**（English）字`）或於外側補空白",
                )
            )

    # 再檢查 ~~ 與 ==
    for delim in ("~~", "=="):
        runs: list[tuple[int, bool, bool]] = []
        idx = 0
        while idx < n - 1:
            if (
                not masked[idx]
                and not masked[idx + 1]
                and line[idx : idx + 2] == delim
                and (idx == 0 or line[idx - 1] != "\\")
            ):
                before = line[idx - 1] if idx > 0 else ""
                after = line[idx + 2] if idx + 2 < n else ""
                left_ok = (not _is_ws(after)) and ((not _is_punct(after)) or _is_ws(before) or _is_punct(before))
                right_ok = (not _is_ws(before)) and ((not _is_punct(before)) or _is_ws(after) or _is_punct(after))
                runs.append((idx, left_ok, right_ok))
                idx += 2
            else:
                idx += 1
        if len(runs) % 2 == 1:
            findings.append(
                dc.Finding(
                    "unbalanced-emphasis",
                    display_path,
                    lineno,
                    f"本行 `{delim}` 定界符未成對閉合（共 {len(runs)} 個）：{line.strip()[:80]}",
                )
            )
        for p in range(0, len(runs) - 1, 2):
            os, left_ok, _ = runs[p]
            cs, _, right_ok = runs[p + 1]
            if not left_ok or not right_ok:
                snippet = line[max(0, os - 6) : min(n, cs + 8)]
                findings.append(
                    dc.Finding(
                        "cjk-emphasis-delimiter",
                        display_path,
                        lineno,
                        f"`{delim}` 貼鄰全形標點與中文字可能無法閉合（{snippet}）；請調整標點位置或於外側補空白",
                    )
                )

    return findings


def _strip_frontmatter_offset(lines: list[str]) -> int:
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                return idx + 1
    return 0


def _collect_fences_and_mermaid(lines: list[str], start: int) -> tuple[set[int], list[dc.Fence]]:
    """回傳 (圍欄內所有行號集合, 圍欄物件清單)，精確略過前導 frontmatter。"""
    sub = lines[start:]
    found = dc.fences(sub)
    inside: set[int] = set()
    adjusted: list[dc.Fence] = []
    for f in found:
        abs_start = start + f.start
        abs_end = start + f.end
        inside.update(range(abs_start, abs_end + 1))
        adjusted.append(dc.Fence(abs_start, abs_end, f.info, f.closed))
    return inside, adjusted


def check_markdown_file(
    path: Path,
    *,
    display_path: str | None = None,
    check_architecture: bool = False,
    check_content: bool = False,
    check_commands: bool = False,
    include_templates: bool = False,
) -> list[dc.Finding]:
    """檢查單篇 Markdown 筆記，回傳 Finding 清單。"""
    rel = display_path or str(path)
    is_template = TEMPLATES_DIR in path.parts
    if is_template and not include_templates:
        return []

    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    start = _strip_frontmatter_offset(lines)
    inside_fence, fence_objs = _collect_fences_and_mermaid(lines, start)

    findings: list[dc.Finding] = []
    in_math_block = False
    h1_count = 0
    prev_heading_level = 0

    for idx in range(start, len(lines)):
        if idx in inside_fence:
            continue
        line = lines[idx]
        lineno = idx + 1
        stripped = line.strip()

        if stripped == "$$":
            in_math_block = not in_math_block
            continue
        if in_math_block:
            continue

        # 整行 Obsidian 註解 %% ... %%
        if stripped.startswith("%%") and stripped.endswith("%%"):
            continue

        # 標題檢查（H1 個數、跳階、標題內粗體）
        m_h = HEADING_RE.match(line)
        if m_h:
            lvl = len(m_h.group(1))
            title_text = m_h.group(2)
            if lvl == 1:
                h1_count += 1
                if h1_count > 1:
                    findings.append(
                        dc.Finding(
                            "multiple-h1",
                            rel,
                            lineno,
                            f"出現多個 H1 標題（#{h1_count}：{title_text}）；全篇應僅保留一個與檔名相同的 H1",
                        )
                    )
            if prev_heading_level and lvl > prev_heading_level + 1:
                findings.append(
                    dc.Finding(
                        "heading-level-skip",
                        rel,
                        lineno,
                        f"標題階層跳級 H{prev_heading_level} → H{lvl}（{line.strip()}）",
                    )
                )
            prev_heading_level = lvl

            h_mask = _inline_mask(title_text)
            if "**" in _unmasked_text(title_text, h_mask):
                findings.append(
                    dc.Finding(
                        "bold-in-heading",
                        rel,
                        lineno,
                        f"標題內不應重複使用粗體 `**`（{line.strip()}）",
                    )
                )
            continue

        masked = _inline_mask(line)
        unmasked = _unmasked_text(line, masked)

        # 1 & 2. CommonMark CJK 定界符與未成對強調
        findings.extend(_check_emphasis_runs(line, masked, rel, lineno))

        # 3 & 4. 表格未跳脫 | 與表格前缺空行
        if stripped.startswith("|"):
            for m_wl in WIKILINK_INNER_RE.finditer(unmasked):
                inner = m_wl.group(1)
                if re.search(r"(?<!\\)\|", inner):
                    findings.append(
                        dc.Finding(
                            "table-unescaped-pipe",
                            rel,
                            lineno,
                            f"表格內的 [[{inner}]] 含未跳脫 `|`，請改寫為 `\\|` 避免欄位錯位",
                        )
                    )
            if idx > start:
                prev = lines[idx - 1].strip()
                if prev and not prev.startswith(("|", ">", "#", "%%")):
                    findings.append(
                        dc.Finding(
                            "missing-blank-before-table",
                            rel,
                            lineno,
                            f"Markdown 表格前缺少空白行（前一行：{prev[:40]}）",
                        )
                    )

        # 5. 正文裸 HTML（非表格列、非程式碼）
        if not stripped.startswith("|"):
            m_html = RAW_HTML_RE.search(unmasked)
            if m_html:
                findings.append(
                    dc.Finding(
                        "raw-html-in-prose",
                        rel,
                        lineno,
                        f"正文出現裸 HTML 標籤 `{m_html.group(0)}`，請改用標準 Markdown 換行或結構",
                    )
                )

        # 6. 殘留模板佔位符（排除模板本身）
        if not is_template:
            m_ph = PLACEHOLDER_RE.search(unmasked)
            if m_ph:
                findings.append(
                    dc.Finding(
                        "leftover-placeholder",
                        rel,
                        lineno,
                        f"殘留未填寫的模板佔位符 `{m_ph.group(0)}`",
                    )
                )

        # 12. 內容品質：工作日誌流水帳措辭（選用）
        if check_content:
            m_cl = CHANGELOG_PROSE_RE.search(unmasked)
            if m_cl:
                findings.append(
                    dc.Finding(
                        "changelog-prose",
                        rel,
                        lineno,
                        f"疑似工作日誌／變更流水帳措辭（{m_cl.group(0)}）；知識筆記只寫現況與背後原因",
                    )
                )

    # 10 & 11. 架構與圖表配對檢查（選用）
    if check_architecture:
        for f in fence_objs:
            info_lang = f.info.split()[0].lower() if f.info else ""
            if info_lang != "mermaid" or not f.closed:
                continue
            body_text = "\n".join(f.body(lines))
            if "look:" not in body_text:
                findings.append(
                    dc.Finding(
                        "mermaid-missing-look-neo",
                        rel,
                        f.start + 1,
                        "Mermaid 圖表未宣告 `look: neo` 主題設定",
                    )
                )
            nxt = f.end + 1
            while nxt < len(lines) and not lines[nxt].strip():
                nxt += 1
            if nxt >= len(lines) or lines[nxt].strip().startswith(("#", "```", "~~~", "|", "%%")):
                findings.append(
                    dc.Finding(
                        "mermaid-missing-conclusion",
                        rel,
                        f.end + 1,
                        "Mermaid 圖表結束後應緊接一句文字重述關鍵結論，不可直接接下一個標題、表格或程式碼區塊",
                    )
                )

    # 13. 指令區塊整塊可貼：不放 `#` 註解（選用）
    if check_commands:
        findings.extend(_check_shell_comments(text, lines, rel))

    findings.sort(key=lambda item: (item.line or 0, item.rule))
    return findings


def _iter_markdown_files(targets: list[Path], *, include_templates: bool) -> list[tuple[Path, str]]:
    seen: set[Path] = set()
    files: list[tuple[Path, str]] = []
    for raw in targets:
        target = dc.require_path(raw, "筆記路徑")
        if target.is_file():
            if target.suffix.lower() == ".md":
                resolved = target.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    files.append((target, str(target)))
            continue
        if target.is_dir():
            for md in sorted(target.rglob("*.md")):
                rel_parts = md.relative_to(target).parts
                if any(part in SKIP_DIRS for part in rel_parts):
                    continue
                if not include_templates and TEMPLATES_DIR in rel_parts:
                    continue
                resolved = md.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    files.append((md, md.relative_to(target).as_posix()))
            continue
        raise dc.UsageError(f"路徑必須為 .md 檔案或目錄：{target}")
    return files


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Obsidian 筆記排版、分層、架構與內容守門檢查器。")
    ap.add_argument("paths", nargs="+", type=Path, help="要檢查的 .md 檔案或目錄")
    ap.add_argument("--check-architecture", action="store_true", help="啟用 Mermaid 圖表結論句與 look: neo 架構檢查")
    ap.add_argument("--check-content", action="store_true", help="啟用工作日誌流水帳措辭檢查")
    ap.add_argument("--check-commands", action="store_true", help="啟用指令區塊 `#` 註解檢查（整塊貼上 zsh 會當成指令）")
    ap.add_argument("--all", action="store_true", help="啟用全部檢查項目（排版＋架構＋內容＋指令區塊）")
    ap.add_argument("--include-templates", action="store_true", help="一併檢查 _templates/ 內檔案")
    ap.add_argument("--json", action="store_true", dest="as_json", help=dc.JSON_HELP)
    ap.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    return ap


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    args = build_parser().parse_args(argv)
    arch = args.check_architecture or args.all
    content = args.check_content or args.all
    commands = args.check_commands or args.all
    files = _iter_markdown_files(args.paths, include_templates=args.include_templates)

    findings: list[dc.Finding] = []
    for path, display in files:
        try:
            findings.extend(
                check_markdown_file(
                    path,
                    display_path=display,
                    check_architecture=arch,
                    check_content=content,
                    check_commands=commands,
                    include_templates=args.include_templates,
                )
            )
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(dc.Finding("unreadable", display, None, f"無法讀取：{exc}"))

    return dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=args.limit,
        summary=f"檢查 {len(files)} 篇筆記，發現 {len(findings)} 個排版／結構問題",
        extra={"notes_checked": len(files)},
    )


if __name__ == "__main__":
    sys.exit(dc.run(main))
