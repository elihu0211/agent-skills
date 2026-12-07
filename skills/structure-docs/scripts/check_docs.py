#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查文件目錄（預設 docs/）的機械規則：索引登記、相對連結與已採用 ADR 唯增性。

只看文件目錄下的 `.md` 檔。輸出合約在 `_doc_checker.py`。
結束碼：0 無問題；1 有問題；2 用法或環境錯誤（文件目錄不存在、設定檔格式錯誤）。
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

CONFIG_NAME = ".agents/structure-docs.json"
CONFIG_SCHEMA = {"docs_dir": "str", "index_file": "str", "adr_dir": "str", "ignore_files": "list[str]"}

_LINK_START = re.compile(r"!?\[[^\]]*\]\(")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
_STATUS_LINE_RE = re.compile(
    r"(?im)^(?:\s*(?:[-*]\s*)?(?:\*\*)?(?:狀態|status)(?:\*\*)?\s*[:：]\s*)(.+?)\s*$"
)
# 長詞與終局狀態在前：「accepted gap」不能先被「accepted」吃掉，「Superseded（原 Accepted）」算已取代
_STATUS_WORDS = (
    ("accepted gap", "gap"),
    ("接受的缺口", "gap"),
    ("superseded", "superseded"),
    ("已取代", "superseded"),
    ("deprecated", "deprecated"),
    ("已棄用", "deprecated"),
    ("accepted", "accepted"),
    ("已採用", "accepted"),
    ("proposed", "proposed"),
    ("規劃中", "proposed"),
)
# 已採用的決策只能維持原狀，或依 Nygard（2011）標成 deprecated／superseded 並註明取代者
_LOCKED_NEXT = {"accepted", "superseded", "deprecated"}
_REPLACEMENT_REF = re.compile(r"(?i)\b(?:superseded|replaced|deprecated)\s+(?:by|in\s+favou?r\s+of)\b|取代")
_ADR_DIRS = {"adr", "adrs", "decisions"}
_ADR_WORDS = {"adr", "decision", "decisions"}


@dataclass(frozen=True)
class Layout:
    root: Path
    docs_rel: str
    docs_root: Path
    index_rel: str
    index_path: Path
    adr_root: Path | None
    ignore_files: frozenset[str]

    def touches(self, path: Path) -> bool:
        return path == self.index_path or path == self.docs_root or path.is_relative_to(self.docs_root)


def resolve_layout(root: Path, docs_dir: str | None = None, index: str | None = None) -> Layout:
    """命令列參數優先，其次 `.agents/structure-docs.json`，最後是預設的 docs/ 與 docs/README.md。"""
    root = root.resolve()
    cfg = dc.load_json_config(root / CONFIG_NAME, CONFIG_SCHEMA)
    docs_rel = docs_dir or cfg.get("docs_dir") or "docs"
    index_rel = index or cfg.get("index_file") or f"{docs_rel.rstrip('/')}/README.md"
    adr_rel = cfg.get("adr_dir")
    return Layout(
        root=root,
        docs_rel=docs_rel,
        docs_root=(root / docs_rel).resolve(),
        index_rel=index_rel,
        index_path=(root / index_rel).resolve(),
        adr_root=(root / adr_rel).resolve() if adr_rel else None,
        ignore_files=frozenset(cfg.get("ignore_files") or ()),
    )


def link_destinations(line: str) -> list[str]:
    """行內連結與圖片的目的地：支援 `<含空白的路徑>`、成對括號與連結標題（CommonMark 6.3）。"""
    out: list[str] = []
    for m in _LINK_START.finditer(line):
        i = m.end()
        while i < len(line) and line[i] in " \t":
            i += 1
        if line.startswith("<", i):
            j = line.find(">", i + 1)
            if j != -1:
                out.append(line[i + 1 : j])
            continue
        depth, j = 0, i
        while j < len(line) and line[j] not in " \t":
            if line[j] == "\\":
                j += 2
                continue
            if line[j] == "(":
                depth += 1
            elif line[j] == ")":
                if depth == 0:
                    break
                depth -= 1
            j += 1
        if j > i:
            out.append(_ESCAPED.sub(r"\1", line[i:j]))
    return out


def local_path(dest: str) -> str | None:
    """相對連結的檔案路徑（去掉 #片段與 ?查詢、解百分比編碼）；外部網址與頁內錨點回傳 None。"""
    if not dest or dest.startswith("#") or _SCHEME.match(dest):
        return None
    return unquote(re.split(r"[#?]", dest, maxsplit=1)[0]) or None


def _links(text: str) -> list[tuple[int, str, str]]:
    """[(行號, 原始目的地, 本機路徑)]，略過程式碼圍欄與行內程式碼。"""
    return [
        (lno, dest, path)
        for lno, line in dc.prose_lines(text)
        for dest in link_destinations(line)
        if (path := local_path(dest))
    ]


def _normalize_status(val: str) -> str:
    plain = re.sub(r"[\[\]`*（）()]", " ", val).strip().lower()
    for word, code in _STATUS_WORDS:
        if word in plain:
            return code
    return plain.split()[0] if plain.split() else ""


def _git_head_text(root: Path, rel_posix: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "show", f"HEAD:{rel_posix}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _is_adr(path: Path, adr_root: Path | None, docs_root: Path | None = None) -> bool:
    """位於 `adr_dir`、`adr/`／`adrs/`／`decisions/` 目錄，或檔名有 adr／decision 字詞（或「決策」）。"""
    if adr_root is not None and path.is_relative_to(adr_root):
        return True
    if docs_root is not None and path.is_relative_to(docs_root):
        parent_parts = path.relative_to(docs_root).parts[:-1]
        if any(part.lower() in _ADR_DIRS for part in parent_parts):
            return True
    elif path.parent.name.lower() in _ADR_DIRS:
        return True
    return bool(set(re.split(r"[^a-z0-9]+", path.stem.lower())) & _ADR_WORDS) or "決策" in path.stem


def _only_reference_lines_added(old: list[str], new: list[str]) -> bool:
    """本文只多了空行或「Superseded by …／已由 … 取代」這類指向取代者的行。"""
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag != "insert" or not all(not ln.strip() or _REPLACEMENT_REF.search(ln) for ln in new[j1:j2]):
            return False
    return True


def _check_adr_append_only(root: Path, rel_posix: str, cur_text: str) -> list[dc.Finding]:
    old_text = _git_head_text(root, rel_posix)
    if old_text is None:
        return []
    old_statuses = {_normalize_status(m.group(1)) for m in _STATUS_LINE_RE.finditer(old_text)}
    if "accepted" not in old_statuses:
        return []

    def body(txt: str) -> list[str]:
        return [ln for ln in txt.splitlines() if not _STATUS_LINE_RE.match(ln)]

    cur_statuses = {_normalize_status(m.group(1)) for m in _STATUS_LINE_RE.finditer(cur_text)}
    if not _only_reference_lines_added(body(old_text), body(cur_text)):
        return [
            dc.Finding(
                "accepted-adr-modified",
                rel_posix,
                None,
                "已採用（Accepted）的決策紀錄不可修改既有本文；要變更請新增一筆 ADR，"
                "舊檔只改狀態為「已取代／Superseded」或「已棄用／Deprecated」，並可加一行指向取代者。",
            )
        ]
    if not cur_statuses or not cur_statuses <= _LOCKED_NEXT:
        return [
            dc.Finding(
                "accepted-adr-status-invalid",
                rel_posix,
                None,
                "已採用（Accepted）的決策紀錄狀態只能維持「已採用／Accepted」，或改為「已取代／Superseded」、「已棄用／Deprecated」。",
            )
        ]
    return []


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else Path(os.path.relpath(path, root)).as_posix()


def check_docs(layout: Layout) -> tuple[list[dc.Finding], int]:
    """回傳 (問題, 文件數)；文件目錄不存在時丟 `UsageError`。"""
    if not layout.docs_root.is_dir():
        raise dc.UsageError(f"找不到文件目錄：{layout.docs_rel}（以 --docs-dir 或 {CONFIG_NAME} 的 docs_dir 指定）")

    md_files: list[Path] = []
    for cur, dirs, files in os.walk(layout.docs_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        md_files.extend(Path(cur) / f for f in sorted(files) if f.endswith(".md"))

    md_resolved = {d.resolve() for d in md_files}
    findings: list[dc.Finding] = []
    indexed: set[Path] = set()
    if layout.index_path.is_file():
        index_text = layout.index_path.read_text(encoding="utf-8", errors="replace")
        indexed = {(layout.index_path.parent / path).resolve() for _, _, path in _links(index_text)}
        if layout.index_path.resolve() not in md_resolved:
            rel_idx = _rel(layout.index_path.resolve(), layout.root)
            for lno, dest, path in _links(index_text):
                if not (layout.index_path.parent / path).exists():
                    findings.append(dc.Finding("broken-link", rel_idx, lno, f"連結目標不存在：{dest}"))
    else:
        findings.append(dc.Finding("missing-index", layout.index_rel, None, "找不到文件索引：每份文件必須登記於單一索引"))

    for doc in md_files:
        doc = doc.resolve()
        rel_doc = _rel(doc, layout.root)
        rel_in_docs = doc.relative_to(layout.docs_root).as_posix()
        text = doc.read_text(encoding="utf-8", errors="replace")

        ignored = rel_in_docs in layout.ignore_files or rel_doc in layout.ignore_files
        if doc != layout.index_path and not ignored and layout.index_path.is_file() and doc not in indexed:
            findings.append(dc.Finding("unindexed-doc", rel_doc, None, f"未登記在 {layout.index_rel}，請補上類型與連結"))

        for lno, dest, path in _links(text):
            if not (doc.parent / path).exists():
                findings.append(dc.Finding("broken-link", rel_doc, lno, f"連結目標不存在：{dest}"))

        if _is_adr(doc, layout.adr_root, layout.docs_root) and doc.is_relative_to(layout.root):
            findings.extend(_check_adr_append_only(layout.root, rel_doc, text))

    return findings, len(md_files)


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查 Diátaxis 文件索引登記、相對連結與已採用 ADR 唯增性")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）；--docs-dir、--index 與設定檔都相對於它")
    parser.add_argument("--docs-dir", default=None, help="文件根目錄（預設讀設定檔或 docs）")
    parser.add_argument("--index", default=None, help="索引檔路徑（預設 <文件目錄>/README.md）")
    parser.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    parser.add_argument("--json", action="store_true", help=dc.JSON_HELP)
    args = parser.parse_args()

    layout = resolve_layout(dc.require_path(Path(args.root), "專案根目錄"), args.docs_dir, args.index)
    findings, doc_count = check_docs(layout)
    return dc.emit_report(
        findings,
        as_json=args.json,
        limit=args.limit,
        summary=f"檢查 {doc_count} 份文件（{layout.docs_rel}，索引 {layout.index_rel}），發現 {len(findings)} 個問題",
        extra={"docs_dir": layout.docs_rel, "index_file": layout.index_rel, "doc_count": doc_count},
    )


if __name__ == "__main__":
    raise SystemExit(dc.run(main))
