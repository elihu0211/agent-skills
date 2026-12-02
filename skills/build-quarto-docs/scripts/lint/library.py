"""文件庫：哪個目錄是庫、一批路徑屬於哪些庫、庫裡有哪些來源，以及來源之間的 include 關係。

文件庫是在自己的 `_metadata.yml`（Quarto 的目錄層設定）宣告 `doc-lint` 的目錄，其下的 `.qmd`／`.md` 是它的來源。
檢查拿到任何檔案或目錄，都先往上找最近的文件庫，再整庫檢查：跨檔的檢查（連結、章節引用、文獻鍵）
不會因為只傳了一份檔案而漏看別份。專案根與沒宣告 `doc-lint` 的目錄層設定是共用設定，不算庫。
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Iterable
from pathlib import Path, PurePath

from lint.files import load_yaml, read_text
from lint.project import (
    CONFIG_KEY,
    doc_lint_block,
    existing,
    project_file,
    project_root,
    skipped_dirs,
)
from lint.text import includes

#: Quarto 的目錄層設定檔（支援 .yml 與 .yaml）；宣告了 `doc-lint` 的才是文件庫。
LIBRARY_FILES = ("_metadata.yml", "_metadata.yaml")
LIBRARY_MARK = LIBRARY_FILES[0]
#: 各層的說明檔與流水帳（給人與代理看的入口），不是庫的來源：不算 `.qmd` 來源。
ENTRY_STEMS = frozenset({"README", "AGENTS", "CHANGELOG"})


def is_entry(path: PurePath) -> bool:
    return path.stem.upper() in ENTRY_STEMS


def library_mark(d: Path) -> Path | None:
    """目錄裡的 Quarto 目錄層設定檔（`_metadata.yml` 或 `_metadata.yaml`）。"""
    return next((d / n for n in LIBRARY_FILES if (d / n).is_file()), None)


def declares_library(metadata: Path | None) -> bool:
    """這份 `_metadata.yml`（或根 `_quarto.yml`）是否宣告了文件庫（頂層有 `doc-lint` 鍵）。"""
    return metadata is not None and metadata.is_file() and CONFIG_KEY in load_yaml(metadata)


def _dir_is_library(d: Path, project: Path) -> bool:
    if mark := library_mark(d):
        return declares_library(mark)
    if d == project and (pf := project_file(d)):
        block = doc_lint_block(load_yaml(pf), pf)
        if any(k in block for k in ("types", "paper-type", "skip")) or block.get("root-library"):
            return True
    return False


def nearest_library(rel: PurePath, is_library: Callable[[PurePath], bool]) -> PurePath | None:
    """文件庫的判定規則本身：`rel`（相對專案根）自身或最近的上層裡，第一個是文件庫的目錄；專案根（`.`）不算。"""
    for d in (rel, *rel.parents):
        if not d.parts:
            break
        if is_library(d):
            return d
    return None


@functools.cache
def library_root(path: Path) -> Path | None:
    """路徑所屬的文件庫；子目錄優先，單層專案若根 `_quarto.yml` 宣告為文件庫則回傳根目錄。"""
    start = path.resolve()
    root = project_root(start)
    lib = nearest_library(start.relative_to(root), lambda d: _dir_is_library(root / d, root))
    if lib is not None:
        return root / lib
    return root if _dir_is_library(root, root) else None


def library_roots(paths: Iterable[str | Path]) -> list[Path]:
    """一批檔案或目錄所屬的文件庫（去重、排序）。

    檔案或庫裡的目錄對到所屬的庫；不在任何庫裡的目錄（如專案根）改找它底下的全部文件庫；不在任何庫裡的檔案略過。
    """
    roots: set[Path] = set()
    for p in existing(paths):
        if (r := library_root(p)) is not None:
            roots.add(r)
        elif p.is_dir():
            roots.update(libraries_in(p))
    return sorted(roots)


def libraries_in(folder: Path) -> list[Path]:
    """目錄底下所有文件庫的根目錄；隱藏目錄（如 .claude/ 底下別的 worktree）與非內容目錄不進去。"""
    project = project_root(folder)
    skip = skipped_dirs(project)
    found = []
    for d, dirs, _names in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in skip and not x.startswith(".")]
        here = Path(d).resolve()
        if (here != project and declares_library(library_mark(here))) or (
            here == project and _dir_is_library(here, project)
        ):
            found.append(Path(d))
    return sorted(found)


# ---- 庫裡的來源 ----


def _files(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    """庫裡這些副檔名的檔案，不進非內容目錄，也不進另一個文件庫（有自己的設定與略過清單）。
    所有檢查的走訪都經這裡，範圍才只有一份定義。"""
    project = project_root(root)
    skip = skipped_dirs(project)
    found = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [
            x for x in dirs
            if x not in skip and not x.startswith(".") and not declares_library(library_mark(Path(d, x)))
        ]
        found += [Path(d, n) for n in names if Path(n).suffix in suffixes and Path(d, n).is_file()]
    return sorted(found)


def sources(root: Path) -> list[Path]:
    """文件庫的內容來源檔（`*.qmd`），已排除產出、快取與說明檔。"""
    return [p for p in _files(root, (".qmd",)) if not is_entry(p)]


def markdown_sources(root: Path) -> list[Path]:
    """文件庫裡所有 Markdown 文字（`*.qmd` 與 `*.md`，含 README／AGENTS），給只看文字的檢查用。

    純 Markdown 的庫（不經 Quarto 編譯）沒有 `.qmd`，文字都在 `.md`；README 與 AGENTS 一樣是會被讀的中文，
    也一樣會引用別份文件、在改名後斷鏈。
    """
    return _files(root, (".qmd", ".md"))


def printed_in(library: Path) -> dict[Path, list[Path]]:
    """庫裡每份來源印在哪些文件上，產物層檢查靠它找 PDF。

    Quarto 不單獨編譯名稱以 `_` 開頭的檔案或目錄：這種片段只出現在直接或間接 include 它的文件裡；
    其餘來源就是自己一份。沒人 include 的片段給空清單。include 的路徑相對寫它的那份檔案，
    開頭是 / 的從專案根算（Quarto 的規則）。程式碼區塊與行內程式碼裡的是示範，不算。
    """
    found = sources(library)
    project = project_root(library)
    included_by: dict[str, set[Path]] = {}
    for src in found:
        for target in includes(read_text(src)):
            base = project if target.startswith("/") else src.parent
            included_by.setdefault(os.path.abspath(base / target.lstrip("/")), set()).add(src)

    def documents(src: Path, seen: frozenset[Path]) -> set[Path]:
        if not any(part.startswith("_") for part in src.relative_to(library).parts):
            return {src}
        parents = included_by.get(os.path.abspath(src), set()) - seen
        return {doc for parent in parents for doc in documents(parent, seen | {parent})}

    return {src: sorted(documents(src, frozenset({src}))) for src in found}
