"""Quarto 專案：專案根、專案層的 `doc-lint` 設定、輸出目錄與非內容目錄，以及收在專案裡的另一個專案。

專案根是往上第一個有 `_quarto.yml` 的目錄；專案層的設定（專案自己的檢查放哪、額外的非內容目錄、連結例外清單）
寫在它的 `doc-lint` 區塊。
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from lint.files import Blocked, ConfigError, load_yaml

#: Quarto 專案檔（專案根）。
PROJECT_FILES = ("_quarto.yml", "_quarto.yaml")
#: 設定鍵：專案 `_quarto.yml` 與文件庫 `_metadata.yml` 的頂層 `doc-lint`。
CONFIG_KEY = "doc-lint"
#: 預設不是文件內容的目錄：文獻原件、資產、重建腳本、各種快取與產出。專案可在 `doc-lint.exclude-dirs` 再加。
NON_CONTENT_DIRS = frozenset(
    {"references", "assets", "_assets", "scripts", "_output", ".quarto", ".venv", "node_modules", ".git"}
    | {".ruff_cache", ".pytest_cache", "__pycache__"}
)


def project_file(d: Path) -> Path | None:
    return next((d / n for n in PROJECT_FILES if (d / n).is_file()), None)


@functools.cache
def project_root(path: Path) -> Path:
    """Quarto 專案根：往上找第一個有 `_quarto.yml` 的目錄。"""
    start = path.resolve()
    for d in (start, *start.parents):
        if project_file(d):
            return d
    raise Blocked(f"找不到 _quarto.yml（Quarto 專案根）：{path}")


def current_project() -> Path | None:
    """目前工作目錄所在的專案根；不在任何專案裡回 None。"""
    start = Path.cwd().resolve()
    return next((d for d in (start, *start.parents) if project_file(d)), None)


def label(root: Path) -> str:
    """輸出用的庫名：相對專案根的路徑。"""
    return str(root.resolve().relative_to(project_root(root)))


# ---- 設定區塊 ----


def doc_lint_block(data: dict, where: Path) -> dict:
    """設定檔頂層的 `doc-lint` 區塊；沒有或是空值都當 {}，不是對照表就擋下。"""
    block = data.get(CONFIG_KEY)
    if block is None:
        return {}
    if not isinstance(block, dict):
        raise ConfigError(f"{where} 的 {CONFIG_KEY} 要是對照表（鍵: 值），得到 {block!r}")
    return block


def string_list(value, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ConfigError(f"{key} 要是字串清單，得到 {value!r}")
    return tuple(value)


@dataclass(frozen=True)
class ProjectConfig:
    """專案 `_quarto.yml` 的 `doc-lint` 區塊。"""

    #: 專案自己的檢查模組所在目錄（相對專案根）；與技能附的檢查同一套介面。
    extra_checks: Path | None = None
    #: 加到預設 NON_CONTENT_DIRS 的目錄名稱（如原始資料 `sources`）。
    exclude_dirs: frozenset[str] = frozenset()
    #: 連結檢查的例外清單檔（相對專案根）；一行一個目標，結尾 / 的是前綴。
    link_ignore: Path | None = None
    #: 文件短代號的樣式（如 03-01、03-A1）：連結文字可省略標題前的短代號，章節引用以它找文件。
    short_code: str = r"\d{2}-(?:\d{2}|A\d)"
    #: 專案根本身就是文件庫（單層專案）；這時 LIBRARY_KEYS 也寫在 `_quarto.yml`。
    root_library: bool = False


#: 只有文件庫才有的鍵（文體詞彙、須有文獻的文體、略過的檢查）
LIBRARY_KEYS = frozenset({"types", "paper-type", "skip"})
#: 專案 `_quarto.yml` 的 `doc-lint` 可寫的鍵；`root-library: true` 時另可寫 LIBRARY_KEYS
PROJECT_KEYS = frozenset({"extra-checks", "exclude-dirs", "link-ignore", "short-code", "thresholds", "root-library"})


@functools.cache
def project_config(project: Path) -> ProjectConfig:
    path = project_file(project)
    if path is None:
        raise Blocked(f"{project} 沒有 _quarto.yml")
    block = doc_lint_block(load_yaml(path), path)
    root_library = block.get("root-library", False)
    if not isinstance(root_library, bool):
        raise ConfigError(f"root-library 要是 true 或 false，得到 {root_library!r}")
    allowed = PROJECT_KEYS | LIBRARY_KEYS if root_library else PROJECT_KEYS
    if unknown := set(block) - allowed:
        hint = "；文件庫的鍵寫在該庫的 _metadata.yml，或加 root-library: true 讓專案根本身成為文件庫" if unknown & LIBRARY_KEYS else ""
        raise ConfigError(f"{path.name} 的 {CONFIG_KEY} 沒有這些鍵：{', '.join(sorted(unknown))}"
                          f"（可用：{', '.join(sorted(allowed))}）{hint}")
    out: dict = {"root_library": root_library}
    for key in ("extra-checks", "link-ignore"):
        if (value := block.get(key)) is not None:
            if not isinstance(value, str):
                raise ConfigError(f"{key} 要是相對專案根的路徑，得到 {value!r}")
            out[key.replace("-", "_")] = project / value
    if "short-code" in block:
        try:
            re.compile(str(block["short-code"]))
        except re.error as e:
            raise ConfigError(f"short-code 不是合法的正規表示式：{e}") from e
        out["short_code"] = str(block["short-code"])
    return ProjectConfig(exclude_dirs=frozenset(string_list(block.get("exclude-dirs"), "exclude-dirs")), **out)


def skipped_dirs(project: Path) -> frozenset[str]:
    return NON_CONTENT_DIRS | project_config(project).exclude_dirs


def output_dir(project: Path) -> Path:
    """Quarto 的輸出根：專案 `_quarto.yml` 的 project.output-dir；沒寫時 Quarto 把 PDF 放在來源旁。"""
    proj = load_yaml(project_file(project)).get("project") or {}
    value = proj.get("output-dir") if isinstance(proj, dict) else None
    return project / value if value else project


# ---- 給的路徑 ----


def existing(paths: Iterable[str | Path]) -> list[Path]:
    """給的路徑裡存在的那些。全都不存在就是路徑打錯（Blocked）；混著不存在的（如剛刪掉的檔案）只略過那幾個。"""
    given = [Path(p) for p in paths]
    found = [p for p in given if p.exists()]
    if given and not found:
        raise Blocked(f"路徑不存在：{', '.join(map(str, given))}")
    return found


def project_of(path: Path) -> Path | None:
    try:
        return project_root(path)
    except Blocked:
        return None


def group_by_project(paths: Iterable[str | Path]) -> tuple[dict[Path, list[Path]], list[Path]]:
    """存在的路徑依所屬專案分組，不屬於任何專案的另外列出：一條路徑對不到專案，其餘的照樣要查。"""
    groups: dict[Path, list[Path]] = {}
    outside: list[Path] = []
    for p in existing(paths):
        root = project_of(p)
        (outside if root is None else groups.setdefault(root, [])).append(p)
    return dict(sorted(groups.items())), outside


def has_project(folder: Path) -> bool:
    """folder 自己、上層或底下有 Quarto 專案；底下的隱藏與非內容目錄不進去。"""
    if project_of(folder) is not None:
        return True
    for d, dirs, _names in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in NON_CONTENT_DIRS and not x.startswith(".")]
        if project_file(Path(d)):
            return True
    return False


def _is_vendored(path: Path, base: Path) -> bool:
    """path 屬於 base 底下、收在隱藏或非內容目錄裡的另一個 Quarto 專案。"""
    resolved = path.resolve()
    if not resolved.is_relative_to(base) or (root := project_root(resolved)) == base:
        return False
    skip = skipped_dirs(base)
    return any(part.startswith(".") or part in skip for part in root.relative_to(base).parts)


def split_vendored(paths: Iterable[str | Path]) -> tuple[list[str | Path], list[str | Path]]:
    """把路徑分成（要檢查的, 屬於內部另一個專案的），後者如技能附的範本。

    走訪目錄本來就不進隱藏與非內容目錄；直接給檔名（pre-commit 的檔案清單）要走同一條規則，否則那種範本
    會被當成第二個專案。以目前工作目錄所在的專案為準：在那個內部專案或 worktree 裡執行時照常檢查它。
    不是另一個專案的一般檔案不受影響；不存在的路徑原樣保留，打錯路徑仍由後面回報。
    """
    base = current_project()
    keep: list[str | Path] = []
    ignored: list[str | Path] = []
    for p in paths:
        inner = base is not None and Path(p).exists() and _is_vendored(Path(p), base)
        (ignored if inner else keep).append(p)
    return keep, ignored
