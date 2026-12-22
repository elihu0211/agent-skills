"""掃描知識庫一次，並照 Obsidian 解析連結目標。"""

from __future__ import annotations

import os
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import _doc_checker as dc

from .config import LAYOUT_IGNORED_DIRS
from .properties import FRONTMATTER, load_frontmatter, scalar_text

WIKILINK = re.compile(r"\[\[([^\]\\\|#]+)(?:#[^\]\\\|]+)?(?:\\?\|[^\]]+)?\]\]")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
# 不是知識庫內容的目錄（另加所有 `.` 開頭目錄，如 .git、.obsidian）：連附件都不收
SKIP_DIRS = frozenset({"node_modules"})
DOC_FILES = frozenset({"README.md", "AGENTS.md", "CLAUDE.md"})


@dataclass
class Note:
    rel: str
    text: str
    properties: dict[str, Any]
    yaml_error: tuple[str, int | None] | None  # (原因, 行號)
    links: list[tuple[int, str]]  # (行號, [[目標]])
    h1: tuple[int, str] | None = None  # 正文第一個 H1（行號, 標題）
    h2: list[tuple[int, str]] = field(default_factory=list)  # 正文的 H2（行號, 標題）
    lead: tuple[int, str] | None = None  # H1 後第一段的第一行；緊接標題或程式碼區塊時為 None

    @property
    def path(self) -> PurePosixPath:
        return PurePosixPath(self.rel)

    def scalar(self, key: str) -> str:
        return scalar_text(self.properties.get(key))

    def values(self, key: str) -> list[str]:
        """清單屬性的各項；純量當成一項的清單，`aliases: a` 與 `aliases: [a]` 同樣處理。"""
        value = self.properties.get(key)
        return [s for x in (value if isinstance(value, list) else [value]) if (s := scalar_text(x))]


@dataclass
class Vault:
    root: Path
    notes: list[Note] = field(default_factory=list)
    unreadable: list[tuple[str, str]] = field(default_factory=list)
    bases: list[tuple[str, str]] = field(default_factory=list)  # 獨立 .base 檔（相對路徑, 內容）
    files: dict[str, list[str]] = field(default_factory=dict)  # 含副檔名的路徑尾綴（轉小寫）→ 檔案相對路徑
    by_rel: dict[str, Note] = field(default_factory=dict)

    def add_file(self, rel: str) -> None:
        """`a/b/c.md` 登記成 `a/b/c.md`、`b/c.md`、`c.md`。"""
        parts = rel.casefold().split("/")
        for i in range(len(parts)):
            self.files.setdefault("/".join(parts[i:]), []).append(rel)

    def resolve(self, target: str, source: str = "") -> list[str] | None:
        """`source` 裡的 `[[target]]` 對到的筆記；對到其他既有檔案時回傳空串列，找不到回傳 None。

        照桌面版 1.15.1 的程式與實測（2026-12-22）：不分大小寫；名稱含「.」且有同名檔案時照原樣比對，其餘
        一律補上 .md。`/a` 從知識庫根目錄、`./a` 與 `../a` 從來源筆記的資料夾算完整路徑，其餘比對路徑尾綴。
        尾綴以整段資料夾名比對，比 app 的字串尾綴嚴一點。
        """
        key = target.casefold()
        name = posixpath.basename(key)
        if "." not in name or name not in self.files:
            key += ".md"
        anchored = key.startswith(("/", "./", "../"))
        if anchored:
            folder = "" if key.startswith("/") else posixpath.dirname(source.casefold())
            key = posixpath.normpath(posixpath.join(folder, key.lstrip("/")))
        hits = [rel for rel in self.files.get(key, []) if not anchored or rel.casefold() == key]
        return [rel for rel in hits if rel in self.by_rel] if hits else None

    def only_note(self, target: str, source: str) -> str | None:
        """目標恰好是一篇筆記時的相對路徑。"""
        hits = self.resolve(target, source)
        return hits[0] if hits and len(hits) == 1 else None


def body_lines(text: str) -> list[tuple[int, str]]:
    """frontmatter 與程式碼區塊以外的原始行（1-based）；行內程式碼保留，標題文字才完整。"""
    lines = text.splitlines()
    match = FRONTMATTER.match("\n".join(lines))
    skip = set(range(match.group(0).count("\n") + 1)) if match else set()
    for f in dc.fences(lines):
        skip.update(range(f.start, f.end + 1))
    return [(i + 1, line) for i, line in enumerate(lines) if i not in skip]


def outline(text: str) -> tuple[tuple[int, str] | None, list[tuple[int, str]], tuple[int, str] | None]:
    """(H1, H2 清單, 首段第一行)：只看 frontmatter 之後、程式碼區塊之外的行，行號 1-based。"""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].rstrip() == "---":
        start = next((i + 1 for i in range(1, len(lines)) if lines[i].rstrip() == "---"), 0)
    prose = {n: line for n, line in dc.prose_lines(text) if n > start}
    h1: tuple[int, str] | None = None
    h2: list[tuple[int, str]] = []
    for n, line in prose.items():
        m = HEADING.match(line)
        if m and len(m.group(1)) == 1 and h1 is None:
            h1 = (n, m.group(2))
        elif m and len(m.group(1)) == 2:
            h2.append((n, m.group(2)))
    after = h1[0] if h1 else start
    first = next((i + 1 for i in range(after, len(lines)) if lines[i].strip()), None)
    lead = (first, prose[first]) if first in prose and not HEADING.match(prose[first]) else None
    return h1, h2, lead


def read_note(rel: str, text: str) -> Note:
    properties, yaml_error = load_frontmatter(text)
    links = [(n, m.group(1).strip()) for n, line in dc.prose_lines(text) for m in WIKILINK.finditer(line)]
    return Note(rel, text, properties, yaml_error, links, *outline(text))


def _walk(root: Path):
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        yield from (Path(cur) / f for f in sorted(files) if not f.startswith("."))


def scan(root: Path, rule: dict[str, Any]) -> Vault:
    """讀一次整個知識庫。說明檔、忽略目錄裡的檔案與附件都是有效的連結目標，只是不當筆記檢查。"""
    ignored = LAYOUT_IGNORED_DIRS[rule["layout"]] | set(rule["ignored_dirs"])
    doc_files = DOC_FILES | set(rule["doc_files"])
    vault = Vault(root)
    for path in _walk(root):
        rel = path.relative_to(root).as_posix()
        vault.add_file(rel)
        kind = path.suffix.lower()
        if kind not in (".md", ".base") or path.name in doc_files or ignored & set(rel.split("/")[:-1]):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            vault.unreadable.append((rel, str(exc)))
            continue
        if kind == ".base":
            vault.bases.append((rel, text))
        else:
            note = read_note(rel, text)
            vault.notes.append(note)
            vault.by_rel[rel] = note
    return vault
