"""文件庫的設定：本庫的 `doc-lint` 區塊，以及照 Quarto 規則從上層繼承來的書目、輸出格式與 PDF 引擎。

範圍由庫自己決定，不存庫清單：每支檢查預設套用到每個文件庫，前提不成立的才略過（沒有書目就不驗文獻、
沒宣告文體詞彙就不驗文體、不編 xelatex／lualatex 的 PDF 就不驗 PDF 版面）。庫要多略過哪一項，寫在 `doc-lint.skip`。
Quarto 自己的鍵照 Quarto 的合併方式讀，檢查的前提才和實際的編譯設定一致。
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

from lint.files import ConfigError, frontmatter, load_yaml
from lint.library import metadata_file
from lint.project import (
    CONFIG_KEY,
    LIBRARY_KEYS,
    doc_lint_block,
    project_config,
    project_file,
    project_root,
    string_list,
)

#: Quarto 的 LaTeX 輸出沒寫 pdf-engine 時用的引擎（2026-12-02 於 Quarto 1.11.9 核對
#: share/schema/document-options.yml 的 pdf-engine 說明，`quarto render --to latex` 也印出 pdf-engine: lualatex）
DEFAULT_LATEX_ENGINE = "lualatex"


@dataclass(frozen=True)
class LibraryConfig:
    """一個文件庫的守門設定。全空就是預設：每支檢查都跑，前提不成立的自己略過。"""

    #: frontmatter `type` 的合法詞彙；空 = 不驗文體。
    types: tuple[str, ...] = ()
    #: `types` 之中須有文獻與編號章節的那一個。
    paper_type: str | None = None
    #: 本庫不適用的檢查（名稱由執行端對照已登記的檢查）。
    skip: frozenset[str] = frozenset()
    #: 各層設定的 `bibliography` 合起來的書目檔（Quarto 把各層串接，各自相對宣告處的目錄）；空 = 庫層沒有書目。
    bibliography: tuple[Path, ...] = ()
    #: 庫的輸出格式有 pdf 時，編 PDF 的 LaTeX 引擎（沒寫就是 Quarto 的預設）；不編 LaTeX PDF 時是 None。
    pdf_engine: str | None = None


def quarto_settings(root: Path) -> list[tuple[Path, dict]]:
    """Quarto 套到這個目錄的設定檔與內容，近者在前：本目錄與各上層的 `_metadata.yml`，最後是專案的 `_quarto.yml`。"""
    project = project_root(root)
    out = []
    for d in (root.resolve(), *root.resolve().parents):
        if mark := metadata_file(d):
            out.append((mark, load_yaml(mark)))
        if d == project:
            out.append((project_file(d), load_yaml(project_file(d))))
            break
    return out


def bibliography_files(where: Path, value) -> list[Path]:
    """一層設定（或一份文件的 frontmatter）的 `bibliography`：路徑或路徑清單，相對 `where`。"""
    items = value if isinstance(value, list) else [] if value is None else [value]
    if not all(isinstance(x, str) for x in items):
        raise ConfigError(f"bibliography 要是路徑或路徑清單，得到 {value!r}")
    return [(where / x).resolve() for x in items if x]


def document_bibliography(src: Path, text: str) -> list[Path]:
    """文件自己 frontmatter 的 `bibliography`；Quarto 把它接在各層設定的書目之後。"""
    return bibliography_files(src.parent, frontmatter(text).get("bibliography"))


def _formats(settings: list[tuple[Path, dict]]) -> set[str]:
    """庫的輸出格式：最近一層寫了 `format` 的那一層決定（上層的格式清單不疊加，選項才合併）；都沒寫是 html。"""
    for _, data in settings:
        if "format" in data:
            fmt = data["format"]
            if isinstance(fmt, dict):
                return set(fmt)
            return {fmt} if isinstance(fmt, str) else set(fmt) if isinstance(fmt, list) else set()
    return {"html"}


def _pdf_engine(data: dict) -> str | None:
    fmt = data.get("format")
    pdf = fmt.get("pdf") if isinstance(fmt, dict) else None
    if isinstance(pdf, dict) and "pdf-engine" in pdf:
        return str(pdf["pdf-engine"])
    return str(data["pdf-engine"]) if "pdf-engine" in data else None


@functools.cache
def config(root: Path) -> LibraryConfig:
    """讀文件庫的設定。`doc-lint` 區塊只看本庫自己的 `_metadata.yml`（單層專案則是 `_quarto.yml`）。"""
    project = project_root(root)
    if mark := metadata_file(root):
        block = doc_lint_block(load_yaml(mark), mark)
        if unknown := set(block) - LIBRARY_KEYS - {"thresholds"}:
            allowed = ", ".join(sorted(LIBRARY_KEYS | {"thresholds"}))
            raise ConfigError(f"{mark.name} 的 {CONFIG_KEY} 沒有這些鍵：{', '.join(sorted(unknown))}（可用：{allowed}）")
    elif root.resolve() == project and project_config(project).root_library:
        block = doc_lint_block(load_yaml(project_file(project)), project)  # 鍵已由 project_config 驗過
    else:
        block = {}
    types = string_list(block.get("types"), "types")
    paper = block.get("paper-type")
    if paper is not None and paper not in types:
        raise ConfigError(f"paper-type「{paper}」不在 types {list(types)} 之內")
    settings = quarto_settings(root)
    bibliography = [f for path, data in reversed(settings) for f in bibliography_files(path.parent, data.get("bibliography"))]
    engine = None
    if "pdf" in _formats(settings):
        engine = next((e for _, data in settings if (e := _pdf_engine(data))), DEFAULT_LATEX_ENGINE)
    return LibraryConfig(
        types=types,
        paper_type=paper,
        skip=frozenset(string_list(block.get("skip"), "skip")),
        bibliography=tuple(dict.fromkeys(bibliography)),
        pdf_engine=engine,
    )
