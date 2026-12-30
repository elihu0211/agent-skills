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
CONFIG_SCHEMA = {
    "docs_dir": "str",
    "index_file": "str",
    "adr_dir": "str",
    "adr_statuses": "dict[str,list[str]]",
    "ignore_files": "list[str]",
}

_LINK_START = re.compile(r"!?\[[^\]]*\]\(")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
# 參照式連結（CommonMark 4.7、6.3）：`[標籤]: 目的地 "標題"` 定義，配 `[文字][標籤]`、`[標籤][]` 或 `[標籤]`；`[^…]` 是註腳
_REF_DEF = re.compile(
    r"""^ {0,3}\[(?!\^)((?:\\.|[^\[\]\\])+)\]:[ \t]*(<[^<>]*>|[^\s<]\S*)(?:[ \t]+(?:"[^"]*"|'[^']*'|\([^()]*\)))?[ \t]*$"""
)
_REF_USE = re.compile(r"(?<!\\)\[((?:[^\[\]]|\[[^\[\]]*\])*)\](?:\[([^\[\]]*)\]|(\())?")
_HIDE_BRACKETS = str.maketrans("[]", "\x00\x01")
_STATUS_LINE_RE = re.compile(
    r"(?im)^(?:\s*(?:[-*]\s*)?(?:\*\*)?(?:狀態|status)(?:\*\*)?\s*[:：]\s*)(.+?)\s*$"
)
# 段落式狀態（Nygard 原格式）：`## Status` 標題後第一行，或寫在標題上的 `## Status: Accepted`
_STATUS_HEADING_RE = re.compile(
    r"(?i)^ {0,3}#{1,6}[ \t]+(?:\*\*)?(?:狀態|status)(?:\*\*)?[ \t]*(?:[:：][ \t]*(.*?))?[ \t#]*$"
)
# 決策狀態與認得的寫法；專案用設定檔的 adr_statuses 追加
ADR_STATUSES: dict[str, tuple[str, ...]] = {
    "gap": ("accepted gap", "接受的缺口"),
    "superseded": ("superseded", "已取代"),
    "deprecated": ("deprecated", "已棄用"),
    "accepted": ("accepted", "已採用"),
    "proposed": ("proposed", "規劃中"),
    "rejected": ("rejected", "已否決"),
}
# 已採用的決策只能維持原狀，或標成 superseded／deprecated 並註明取代者
_ENDED = {"superseded", "deprecated"}
_LOCKED_NEXT = {"accepted", *_ENDED}
_REPLACEMENT_REF = re.compile(r"(?i)\b(?:superseded|replaced|deprecated)\s+(?:by|in\s+favou?r\s+of)\b|取代")
# MADR 範本的 frontmatter `date` 是「決策最後更新日」，改狀態時會一起改，不算改本文
_FRONTMATTER_DATE = re.compile(r"^date[ \t]*:")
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
    adr_statuses: dict[str, tuple[str, ...]]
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
    extra = cfg.get("adr_statuses") or {}
    if unknown := sorted(set(extra) - set(ADR_STATUSES)):
        raise dc.UsageError(f"{CONFIG_NAME} 的 adr_statuses 不認得 {'、'.join(unknown)}；可用：{'、'.join(ADR_STATUSES)}")
    return Layout(
        root=root,
        docs_rel=docs_rel,
        docs_root=(root / docs_rel).resolve(),
        index_rel=index_rel,
        index_path=(root / index_rel).resolve(),
        adr_root=(root / adr_rel).resolve() if adr_rel else None,
        adr_statuses={code: (*words, *(w.lower() for w in extra.get(code, ()))) for code, words in ADR_STATUSES.items()},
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


def _label(raw: str) -> str:
    return " ".join(raw.split()).casefold()


def _used_labels(line: str, defined: dict) -> set[str]:
    used: set[str] = set()
    for m in _REF_USE.finditer(line):
        text, ref, inline = m.groups()
        used |= _used_labels(text, defined)  # 徽章：[![圖][i]][連結]
        if not inline and (label := _label(ref or text)) in defined:
            used.add(label)
    return used


def reference_destinations(text: str) -> list[tuple[int, str]]:
    """有被引用的參照式連結定義：[(定義行號, 目的地)]。沒被引用的定義不會呈現成連結，所以不算。"""
    lines = text.splitlines()
    defined: dict[str, tuple[int, str]] = {}
    body: list[str] = []
    for lno, _ in dc.prose_lines(text):
        # 標籤常是行內程式碼（[`a.py`]），所以保留內容、只遮掉裡面的方括號
        line = dc.INLINE_CODE.sub(lambda m: m.group(0).translate(_HIDE_BRACKETS), lines[lno - 1])
        if m := _REF_DEF.match(line):
            raw = m.group(2)
            dest = raw[1:-1] if raw.startswith("<") else _ESCAPED.sub(r"\1", raw)
            defined.setdefault(_label(m.group(1)), (lno, dest))
        else:
            body.append(line)
    used = {label for line in body for label in _used_labels(line, defined)}
    return [entry for label, entry in defined.items() if label in used]


def _links(text: str, doc: Path, root: Path) -> list[tuple[int, str, Path]]:
    """[(行號, 原始目的地, 指到的檔案)]，略過程式碼圍欄與行內程式碼；`/` 開頭的連結從專案根算起（與 GitHub 相同）。"""
    found = [(lno, dest) for lno, line in dc.prose_lines(text) for dest in link_destinations(line)]
    found += reference_destinations(text)
    return [
        (lno, dest, root / path.lstrip("/") if path.startswith("/") else doc.parent / path)
        for lno, dest in sorted(found)
        if (path := local_path(dest))
    ]


def _normalize_status(val: str, statuses: dict[str, tuple[str, ...]]) -> str:
    """狀態行對應的代碼。一行提到幾個狀態時，被取代或棄用的優先（「原 Accepted，已取代」），其餘取最先出現的
    （「Rejected (not accepted)」）；同一處取較長的寫法（「accepted gap」）。"""
    plain = re.sub(r"[\[\]`*（）()]", " ", val).strip().lower()
    found = [
        (code not in _ENDED, plain.find(word), -len(word), code)
        for code, words in statuses.items()
        for word in words
        if word in plain
    ]
    return min(found)[-1] if found else next(iter(plain.split()), "")


def _section_status_lines(lines: list[str], statuses: dict[str, tuple[str, ...]]) -> dict[int, str]:
    """{行索引: 狀態文字}：段落式狀態。標題下第一行不是以狀態詞開頭時不當狀態行（例如日期清單）。"""
    fenced = {i for f in dc.fences(lines) for i in range(f.start, f.end + 1)}
    known = tuple(word for words in statuses.values() for word in words)
    out: dict[int, str] = {}
    expect = False
    for i, line in enumerate(lines):
        if i in fenced:
            expect = False
        elif m := _STATUS_HEADING_RE.match(line):
            expect = not m.group(1)
            if m.group(1):
                out[i] = m.group(1)
        elif expect and line.strip():
            expect = False
            plain = re.sub(r"^\s*(?:[-*+]\s+)?[\[`*_（(]*", "", line).lower()
            if plain.startswith(known):
                out[i] = line
    return out


def _statuses_and_body(text: str, statuses: dict[str, tuple[str, ...]]) -> tuple[set[str], list[str]]:
    """(狀態代碼, 去掉狀態行的本文)：同時認 `狀態：…` 單行（含 frontmatter）與 `## 狀態` 段落兩種寫法。"""
    lines = text.splitlines()
    section = _section_status_lines(lines, statuses)
    frontmatter = 0
    if lines and lines[0].strip() == "---":
        frontmatter = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    values = [m.group(1) for m in _STATUS_LINE_RE.finditer(text)] + list(section.values())
    body = [
        line
        for i, line in enumerate(lines)
        if i not in section and not _STATUS_LINE_RE.match(line) and not (i < frontmatter and _FRONTMATTER_DATE.match(line))
    ]
    return {_normalize_status(v, statuses) for v in values}, body


def _git(root: Path, *args: str) -> str | None:
    """git 的 stdout；失敗、逾時或沒裝 git 回傳 None。"""
    try:
        r = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _compare_ref(root: Path, base: str | None) -> str:
    """ADR 的比對點：預設 `HEAD`；`base` 取它與 `HEAD` 的 merge-base。解析不出來就停下，不能當成沒問題。"""
    if base is None:
        return "HEAD"
    commit = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{base}^{{commit}}")
    if commit is None:
        raise dc.UsageError(f"--base 找不到 git ref：{base}")
    merge_base = _git(root, "merge-base", commit.strip(), "HEAD")
    if merge_base is None:
        raise dc.UsageError(f"{base} 與 HEAD 沒有共同祖先（淺層 clone 要先取回歷史，例如 fetch-depth: 0）")
    return merge_base.strip()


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


def _check_adr_append_only(layout: Layout, rel_posix: str, cur_text: str, ref: str) -> list[dc.Finding]:
    # `./` 讓路徑相對 root 解析；root 可能是 repo 的子目錄
    old_text = _git(layout.root, "show", f"{ref}:./{rel_posix}")
    if old_text is None:
        return []
    old_statuses, old_body = _statuses_and_body(old_text, layout.adr_statuses)
    if "accepted" not in old_statuses:
        return []

    cur_statuses, cur_body = _statuses_and_body(cur_text, layout.adr_statuses)
    if not _only_reference_lines_added(old_body, cur_body):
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


def check_docs(layout: Layout, base: str | None = None) -> tuple[list[dc.Finding], int]:
    """回傳 (問題, 文件數)；文件目錄不存在時丟 `UsageError`。"""
    if not layout.docs_root.is_dir():
        raise dc.UsageError(f"找不到文件目錄：{layout.docs_rel}（以 --docs-dir 或 {CONFIG_NAME} 的 docs_dir 指定）")
    ref = _compare_ref(layout.root, base)

    md_files: list[Path] = []
    for cur, dirs, files in os.walk(layout.docs_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        md_files.extend(Path(cur) / f for f in sorted(files) if f.endswith(".md"))

    md_resolved = {d.resolve() for d in md_files}
    findings: list[dc.Finding] = []
    indexed: set[Path] = set()
    if layout.index_path.is_file():
        index_links = _links(layout.index_path.read_text(encoding="utf-8", errors="replace"), layout.index_path, layout.root)
        indexed = {target.resolve() for _, _, target in index_links}
        if layout.index_path not in md_resolved:  # 索引在文件目錄外，下面的迴圈不會查到它
            rel_index = _rel(layout.index_path, layout.root)
            findings.extend(
                dc.Finding("broken-link", rel_index, lno, f"連結目標不存在：{dest}")
                for lno, dest, target in index_links
                if not os.path.exists(target)
            )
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

        for lno, dest, target in _links(text, doc, layout.root):
            if not os.path.exists(target):  # 過長的名稱算不存在；Path.exists() 到 3.13 都會拋例外
                findings.append(dc.Finding("broken-link", rel_doc, lno, f"連結目標不存在：{dest}"))

        if _is_adr(doc, layout.adr_root, layout.docs_root) and doc.is_relative_to(layout.root):
            findings.extend(_check_adr_append_only(layout, rel_doc, text, ref))

    return findings, len(md_files)


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查 Diátaxis 文件索引登記、相對連結與已採用 ADR 唯增性")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）；--docs-dir、--index 與設定檔都相對於它")
    parser.add_argument("--docs-dir", default=None, help="文件根目錄（預設讀設定檔或 docs）")
    parser.add_argument("--index", default=None, help="索引檔路徑（預設 <文件目錄>/README.md）")
    parser.add_argument(
        "--base",
        default=None,
        metavar="REF",
        help="已採用 ADR 改與 REF 和 HEAD 的 merge-base 比對（預設比 HEAD）；CI 用它抓已提交的改寫",
    )
    parser.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    parser.add_argument("--json", action="store_true", help=dc.JSON_HELP)
    args = parser.parse_args()

    layout = resolve_layout(dc.require_path(Path(args.root), "專案根目錄"), args.docs_dir, args.index)
    findings, doc_count = check_docs(layout, args.base)
    return dc.emit_report(
        findings,
        as_json=args.json,
        limit=args.limit,
        summary=f"檢查 {doc_count} 份文件（{layout.docs_rel}，索引 {layout.index_rel}），發現 {len(findings)} 個問題",
        extra={"docs_dir": layout.docs_rel, "index_file": layout.index_rel, "doc_count": doc_count},
    )


if __name__ == "__main__":
    raise SystemExit(dc.run(main))
