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

from lint.brand import brand_file
from lint.files import load_yaml, read_text
from lint.project import (
    CONFIG_KEY,
    PROJECT_FILES,
    existing,
    project_config,
    project_root,
    skipped_dirs,
)
from lint.text import includes

#: Quarto 的目錄層設定檔（.yml 與 .yaml 都認）；宣告了 `doc-lint` 的才是文件庫。
LIBRARY_FILES = ("_metadata.yml", "_metadata.yaml")
#: 給外部腳本比對檔名用的慣用名稱；本技能的程式一律經 metadata_file() 找，兩種副檔名才不會漏一種。
LIBRARY_MARK = LIBRARY_FILES[0]
#: 各層的說明檔與流水帳（給人與代理看的入口），不是庫的來源：不算 `.qmd` 來源。除了 CHANGELOG，都是 Quarto 專案
#: 不編譯的檔名（1.11.9 原始碼的 projectHiddenIgnoreGlob，2026-12-22 核對）。
ENTRY_STEMS = frozenset({"README", "AGENTS", "AGENTS.LOCAL", "CLAUDE", "CLAUDE.LOCAL", "CHANGELOG"})


def is_entry(path: PurePath) -> bool:
    return path.stem.upper() in ENTRY_STEMS or path.name.lower().endswith(".llms.md")


def metadata_file(d: Path) -> Path | None:
    """目錄裡的 Quarto 目錄層設定檔（`_metadata.yml` 或 `_metadata.yaml`）。"""
    return next((d / n for n in LIBRARY_FILES if (d / n).is_file()), None)


def declares_library(metadata: Path | None) -> bool:
    """這份 `_metadata.yml`（或根 `_quarto.yml`）是否宣告了文件庫（頂層有 `doc-lint` 鍵）。"""
    return metadata is not None and metadata.is_file() and CONFIG_KEY in load_yaml(metadata)


def _dir_is_library(d: Path, project: Path) -> bool:
    """目錄宣告了 doc-lint 的目錄層設定；專案根另可在 `_quarto.yml` 寫 `root-library: true`（單層專案）。"""
    if declares_library(metadata_file(d)):
        return True
    return d == project and project_config(project).root_library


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


def settings_scope(path: Path) -> Path | None:
    """設定檔影響的目錄：`_quarto.yml`、`_metadata.yml` 是它所在的目錄；品牌檔與書目檔（`.bib`，常由幾個庫
    共用、放在庫外）是整個專案；不是設定檔回 None。"""
    if path.name in PROJECT_FILES or path.name in LIBRARY_FILES:
        return path.parent
    project = project_root(path)
    if path.suffix.lower() == ".bib":
        return project
    brand = brand_file(project)
    return project if brand is not None and brand.resolve() == path.resolve() else None


def library_roots(paths: Iterable[str | Path]) -> list[Path]:
    """一批檔案或目錄所屬的文件庫（去重、排序）。

    檔案或庫裡的目錄對到所屬的庫；不在任何庫裡的目錄（如專案根）改找它底下的全部文件庫；
    設定檔（含品牌檔與書目檔）對到它影響的目錄裡的全部文件庫；其餘不在任何庫裡的檔案略過。
    """
    roots: set[Path] = set()
    for p in existing(paths):
        if p.is_file() and (scope := settings_scope(p)) is not None:
            roots.update(r.resolve() for r in (library_root(scope), *libraries_in(scope)) if r is not None)
        elif (r := library_root(p)) is not None:
            roots.add(r)
        elif p.is_dir():
            roots.update(r.resolve() for r in libraries_in(p))
    return sorted(roots)


def libraries_in(folder: Path) -> list[Path]:
    """目錄底下所有文件庫的根目錄；隱藏目錄（如 .claude/ 底下別的 worktree）與非內容目錄不進去。"""
    project = project_root(folder)
    skip = skipped_dirs(project)
    found = []
    for d, dirs, _names in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in skip and not x.startswith(".")]
        if _dir_is_library(Path(d).resolve(), project):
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
            if x not in skip and not x.startswith(".") and not declares_library(metadata_file(Path(d, x)))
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


def is_fragment(src: Path, library: Path) -> bool:
    """Quarto 不單獨編譯名稱以 `_` 開頭的檔案或目錄：這種片段只出現在 include 它的文件裡。"""
    return any(part.startswith("_") for part in src.relative_to(library).parts)


def target_file(target: str, doc: Path, project: Path) -> Path:
    """印在主檔 `doc` 裡的相對路徑 `target` 指的檔案（不保證存在）；include、Markdown 連結與圖片同一條規則。

    Quarto 一律從主檔所在目錄算，寫在片段裡的（不論第幾層）也一樣；開頭是 / 的從專案根算
    （Quarto 1.11.9，2026-12-22 以實際編譯與它的原始碼核對）。
    """
    path = project / target.lstrip("/") if target.startswith("/") else doc.parent / target
    return Path(os.path.normpath(path))


def include_graphs(library: Path) -> dict[Path, dict[Path, dict[str, Path]]]:
    """庫裡每份會單獨編譯的文件（主檔）展開 include 的圖：印在它裡面的檔案 → {include 的目標: 指到的 `.qmd` 或 `.md`}。

    路徑照 `target_file` 從主檔算，所以逐份主檔走訪：同一個片段在不同目錄的主檔裡，同一行 include 可能指到
    不同的檔案。哪些 include 會展開見 `text.includes`。
    """
    project = project_root(library)
    by_path = {os.path.abspath(p): p for p in markdown_sources(library)}
    texts = {p: read_text(p) for p in by_path.values()}
    nested = {p: includes(text, nested=True) for p, text in texts.items()}
    out = {}
    for doc in sources(library):
        if is_fragment(doc, library):
            continue
        graph, todo = {}, [doc]
        while todo:
            if (src := todo.pop()) in graph:
                continue
            found = includes(texts[doc]) if src == doc else nested[src]
            hits = {i.target: by_path.get(os.path.abspath(target_file(i.target, doc, project))) for i in found}
            graph[src] = {target: hit for target, hit in hits.items() if hit is not None}
            todo += graph[src].values()
        out[doc] = graph
    return out


def loops_back(graph: dict[Path, dict[str, Path]], src: Path, target: str) -> bool:
    """在一份主檔的 include 圖裡，`src` 的這個 include 會不會繞回 `src` 自己；Quarto 遇到就編譯失敗。"""
    seen: set[Path] = set()
    todo = [hit] if (hit := graph.get(src, {}).get(target)) else []
    while todo:
        if (path := todo.pop()) == src:
            return True
        if path not in seen:
            seen.add(path)
            todo += graph[path].values()
    return False


def documents(library: Path) -> dict[Path, set[Path]]:
    """庫裡每份會單獨編譯的文件，與印在它裡面的檔案：它自己加上直接或間接 include 的 `.qmd` 與 `.md`。

    同一份 PDF 裡的錨點彼此引用得到，產物層也要到這份 PDF 去驗它的片段。
    """
    return {doc: set(graph) for doc, graph in include_graphs(library).items()}


def printed_in(library: Path, files: Iterable[Path] | None = None) -> dict[Path, list[Path]]:
    """每個檔案（預設是庫裡每份 `.qmd` 來源）印在哪些文件上，產物層檢查靠它找 PDF；沒人 include 的片段給空清單。"""
    docs = documents(library)
    wanted = sources(library) if files is None else files
    return {src: sorted(d for d, members in docs.items() if src in members) for src in wanted}
