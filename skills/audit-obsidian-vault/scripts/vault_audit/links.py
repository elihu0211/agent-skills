"""兩種版面共用：斷鏈、連到不存在的標題或區塊、沒收尾的區塊。

標題與區塊的比對照桌面版 1.15.1（2026-12-22 核對）；連結寫法見 https://obsidian.md/help/links。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from functools import cache
from urllib.parse import unquote

import _doc_checker as dc

from .finding import AuditFinding, error, warning
from .vault import Note, Vault, body_lines

# 帶 `#` 的 wikilink：(目標，空字串是本篇；標題鏈或 `^區塊`)
ANCHOR_LINK = re.compile(r"\[\[([^\]\[\\|#]*)#([^\]\[\\|]+)(?:\\?\|[^\]]*)?\]\]")
CLOSED_WIKILINK = re.compile(r"\[\[[^\[\]]*\]\]")
# Markdown 連結與嵌入的目的地：`<含空格的路徑>`，或不含空白（可含一層括號）的路徑，後面可接標題文字
MD_LINK = re.compile(
    r"""\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(?:<([^<>]*)>|((?:[^\s()]|\([^\s()]*\))+))(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)"""
)
URL = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]+:|//)")  # http:、mailto:、obsidian: 等
INLINE_MATH = re.compile(r"\$\$?[^$]+\$\$?")  # `$E[X](t)$` 不是連結
FILE_SUFFIX = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,9}$")
# app 比對標題前先把這些字元換成空白
HEADING_NOISE = re.compile(r'[!"#$%&()*+,.:;<=>?@^`{|}~/\[\]\\\r\n]')
ATX_HEADING = re.compile(r"^[ \t>]*(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
SETEXT_UNDERLINE = re.compile(r"^[ \t]{0,3}(=+|-+)[ \t]*$")
BLOCK_ID = re.compile(r"(?:^|\s)\^([A-Za-z0-9-]+)[ \t]*$")


def link_findings(vault: Vault, note: Note) -> Iterator[AuditFinding]:
    for line, target in note.links:
        if vault.resolve(target, note.rel) is None:
            yield error("broken-link", note.rel, f"[[{target}]] 找不到目標", line)
    yield from _md_link_findings(vault, note)


def _file_target(destination: str) -> str | None:
    """連結目的地指到的檔案路徑；網址、頁內錨點與看不出是檔案的字串回傳 None。"""
    if URL.match(destination):
        return None
    path = unquote(destination.split("#", 1)[0])
    return path if "/" in path or FILE_SUFFIX.search(path) else None


def _md_link_findings(vault: Vault, note: Note) -> Iterator[AuditFinding]:
    """相對路徑的 Markdown 連結與嵌入：Obsidian 當內部連結解析，另認磁碟上存在的資料夾與隱藏檔。"""
    folder = vault.root / note.path.parent
    for n, line in dc.prose_lines(note.text):
        for m in MD_LINK.finditer(CLOSED_WIKILINK.sub("", INLINE_MATH.sub("", line))):
            destination = m.group(1) if m.group(1) is not None else m.group(2)
            path = _file_target(destination)
            if path is None or vault.resolve(path, note.rel) is not None:
                continue
            bases = (vault.root,) if path.startswith("/") else (folder, vault.root)
            # os.path.exists 把過長的名稱當成不存在；Path.exists() 到 3.13 都會拋例外
            if not any(os.path.exists(base / path.lstrip("/")) for base in bases):
                yield warning("broken-link", note.rel, f"]({destination}) 找不到目標", n)


def _strip_heading(heading: str) -> str:
    return " ".join(HEADING_NOISE.sub(" ", heading).split()).lower()


@cache
def anchors_of(text: str) -> tuple[list[tuple[int, str]], set[str]]:
    """(標題：層級與比對用文字, 區塊 ID)。寧可多認（引言裡的標題也算），才不會誤報斷鏈。"""
    body = body_lines(text)
    headings: list[tuple[int, str]] = []
    for (n, line), (after_n, after) in zip(body, [*body[1:], (0, "")]):
        if m := ATX_HEADING.match(line):
            headings.append((len(m.group(1)), _strip_heading(m.group(2))))
        elif line.strip() and after_n == n + 1 and (u := SETEXT_UNDERLINE.match(after)):
            headings.append((1 if u.group(1)[0] == "=" else 2, _strip_heading(line)))
    return headings, {m.group(1).lower() for _, line in body if (m := BLOCK_ID.search(line))}


def has_anchor(anchor: str, text: str) -> bool:
    """單一 `^id` 找區塊；`A#B` 依序找層級越來越深的標題。"""
    headings, blocks = anchors_of(text)
    parts = [p for p in anchor.split("#") if p]
    if not parts:
        return True
    if len(parts) == 1 and parts[0].startswith("^"):
        return parts[0][1:].lower() in blocks
    wanted = [_strip_heading(p) for p in parts]
    depth = level = 0
    for current, title in headings:
        if current > level and title == wanted[depth]:
            depth, level = depth + 1, current
            if depth == len(wanted):
                return True
    return False


def anchor_findings(vault: Vault, note: Note) -> Iterator[AuditFinding]:
    """連到筆記裡不存在的標題或區塊：Obsidian 照樣開檔、停在開頭，不會提示。"""
    lines = note.text.splitlines()
    for n, _ in dc.prose_lines(note.text):
        code = [m.span() for m in dc.INLINE_CODE.finditer(lines[n - 1])]
        for m in ANCHOR_LINK.finditer(lines[n - 1]):
            if any(start <= m.start() < end for start, end in code):
                continue
            target, anchor = m.group(1).strip(), m.group(2).strip()
            rel = vault.only_note(target, note.rel) if target else note.rel
            # 斷鏈、撞名另有規則；非筆記的目標（PDF 頁碼等）不查
            if rel and not has_anchor(anchor, vault.by_rel[rel].text):
                kind = "區塊" if anchor.startswith("^") else "標題"
                yield warning("broken-anchor", note.rel, f"[[{target}#{anchor}]] 目標裡沒有這個{kind}", n)


def unclosed_findings(note: Note, bases_checked: bool) -> Iterator[AuditFinding]:
    """沒收尾的區塊不是語法錯誤，Obsidian 只會默默把後面的內容當程式碼或藏起來。"""
    for f in dc.fences(note.text.splitlines()):
        if not f.closed and not (bases_checked and f.info.lower() == "base"):  # base 區塊另由 base-error 回報
            yield warning("unclosed-block", note.rel, "程式碼區塊沒收尾，之後的內容都變成程式碼", f.start + 1)
    for n, line in dc.prose_lines(note.text):
        if "[[" in CLOSED_WIKILINK.sub("", line):
            yield warning("unclosed-block", note.rel, "[[ 沒收尾，會照字面顯示而不是連結", n)
    marks = [n for n, line in body_lines(note.text) for _ in range(dc.INLINE_CODE.sub("", line).count("%%"))]
    if len(marks) % 2:
        yield warning("unclosed-block", note.rel, "%% 註解沒收尾，閱讀檢視會藏掉之後的內容", marks[-1])
