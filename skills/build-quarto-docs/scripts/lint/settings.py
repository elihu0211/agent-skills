"""文件庫的設定：本庫 `doc-lint` 區塊，以及照 Quarto 規則從上層繼承來的書目與 PDF 引擎。

範圍由庫自己決定，不存庫清單：每支檢查預設套用到每個文件庫，前提不成立的才略過（沒有 `bibliography`
就不驗文獻、沒宣告文體詞彙就不驗文體、不是 xelatex 就不驗 PDF 版面）。庫要多略過哪一項，寫在 `doc-lint.skip`。
"""

from __future__ import annotations

import functools
import os
from dataclasses import dataclass
from pathlib import Path

from lint.files import ConfigError, load_yaml
from lint.library import library_mark
from lint.project import (
    CONFIG_KEY,
    PROJECT_KEYS,
    doc_lint_block,
    project_file,
    project_root,
    string_list,
)


@dataclass(frozen=True)
class LibraryConfig:
    """一個文件庫從 `_metadata.yml` 讀到的守門設定。全空就是預設：每支檢查都跑，前提不成立的自己略過。"""

    #: frontmatter `type` 的合法詞彙；空 = 不驗文體。
    types: tuple[str, ...] = ()
    #: `types` 之中須有文獻與編號章節的那一個。
    paper_type: str | None = None
    #: 本庫不適用的檢查（名稱由執行端對照已登記的檢查）。
    skip: frozenset[str] = frozenset()
    #: Quarto 官方的 `bibliography`，換算成相對庫目錄的路徑；沒有 = 不驗文獻。
    bibliography: str | None = None
    #: PDF 引擎是 xelatex 或 lualatex：產物層版面檢查對兩者皆適用。
    xelatex: bool = False


LIBRARY_KEYS = {"types", "paper-type", "skip", "thresholds"}


def quarto_settings(root: Path) -> list[tuple[Path, dict]]:
    """Quarto 套到這個目錄的設定，近者在前：本目錄與各上層的 `_metadata.yml`，最後是專案的 `_quarto.yml`。"""
    project = project_root(root)
    out = []
    for d in (root.resolve(), *root.resolve().parents):
        if mark := library_mark(d):
            out.append((d, load_yaml(mark)))
        if d == project:
            out.append((d, load_yaml(project_file(d))))
            break
    return out


def _bibliography(root: Path, settings: list[tuple[Path, dict]]) -> str | None:
    """最近一份宣告 `bibliography` 的設定裡的書目檔，換算成相對本庫的路徑（Quarto 依宣告處的目錄解析）。"""
    for where, data in settings:
        if "bibliography" not in data:
            continue
        value = data["bibliography"]
        items = value if isinstance(value, list) else [value] if value else []
        if len(items) > 1:
            raise ConfigError("文獻檢查只認單一書目檔，bibliography 列了多個")
        return os.path.relpath(where / str(items[0]), root.resolve()) if items else None
    return None


def _pdf_engine(data: dict) -> str | None:
    fmt = data.get("format")
    pdf = fmt.get("pdf") if isinstance(fmt, dict) else None
    if isinstance(pdf, dict) and "pdf-engine" in pdf:
        return str(pdf["pdf-engine"])
    return str(data["pdf-engine"]) if "pdf-engine" in data else None


@functools.cache
def config(root: Path) -> LibraryConfig:
    """讀文件庫的設定。`doc-lint` 區塊只看本庫自己的 `_metadata.yml`；`bibliography` 與 `pdf-engine` 是 Quarto 的鍵，
    照 Quarto 的合併規則由上層繼承、近者優先，檢查的前提才和 Quarto 實際的編譯設定一致。"""
    mark = library_mark(root)
    if mark is not None:
        block = doc_lint_block(load_yaml(mark), mark)
    elif root.resolve() == project_root(root) and (pf := project_file(root)):
        block = doc_lint_block(load_yaml(pf), pf)
    else:
        block = {}
    if unknown := set(block) - (PROJECT_KEYS if root.resolve() == project_root(root) else LIBRARY_KEYS):
        raise ConfigError(f"{CONFIG_KEY} 沒有這些鍵：{', '.join(sorted(unknown))}（可用：{', '.join(sorted(LIBRARY_KEYS))}）")
    types = string_list(block.get("types"), "types")
    paper = block.get("paper-type")
    if paper is not None and paper not in types:
        raise ConfigError(f"paper-type「{paper}」不在 types {list(types)} 之內")
    settings = quarto_settings(root)
    engine = next((e for _, data in settings if (e := _pdf_engine(data))), None)
    return LibraryConfig(
        types=types,
        paper_type=paper,
        skip=frozenset(string_list(block.get("skip"), "skip")),
        bibliography=_bibliography(root, settings),
        xelatex=engine in ("xelatex", "lualatex"),
    )
