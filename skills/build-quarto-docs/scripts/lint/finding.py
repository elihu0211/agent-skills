"""文件檢查的共用部分：專案與文件庫的判定、設定、讀檔與文字判讀、PDF 位置，以及違規（Finding）與結果（Result）。

文件庫是在自己的 `_metadata.yml`（Quarto 的目錄層設定）宣告 `doc-lint` 的目錄，其下的 `.qmd`／`.md` 是它的來源。
檢查拿到任何檔案或目錄，都先往上找最近的文件庫，再整庫檢查——跨檔的檢查（連結、章節引用、文獻鍵）
不會因為只傳了一份檔案而漏看別份。專案根（`_quarto.yml` 所在）與沒宣告 `doc-lint` 的目錄層設定是共用設定，不算庫。

範圍由庫自己決定，不存庫清單：每支檢查預設套用到每個文件庫，前提不成立的才略過——沒有 `bibliography` 就不驗
文獻、沒宣告文體詞彙就不驗文體、不是 xelatex 就不驗 PDF 版面。庫要多略過哪一項，寫在 `doc-lint.skip`。
專案層的設定（專案自己的檢查放哪、額外的非內容目錄、連結例外清單）寫在 `_quarto.yml` 的 `doc-lint`。

結束碼：0 通過｜1 內容違規｜2 檢查跑不起來（路徑錯、產物未產出、缺外部工具、檔案或設定讀不懂、檢查本身出錯）。
兩者刻意分開——一次路徑錯誤被報成內容問題會把人帶往完全錯的方向。讀檔一律經 `read_text()`，
未預期的例外由執行端一律轉成 2。
"""

from __future__ import annotations

import functools
import os
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePath

import yaml

#: Quarto 的目錄層設定檔（支援 .yml 與 .yaml）；宣告了 `doc-lint` 的才是文件庫。
LIBRARY_MARK = "_metadata.yml"
LIBRARY_FILES = ("_metadata.yml", "_metadata.yaml")
#: Quarto 專案檔（專案根）。
PROJECT_FILES = ("_quarto.yml", "_quarto.yaml")
#: 設定鍵：專案 `_quarto.yml` 與文件庫 `_metadata.yml` 的頂層 `doc-lint`。
CONFIG_KEY = "doc-lint"
#: 預設不是文件內容的目錄：文獻原件、資產、重建腳本、各種快取與產出。專案可在 `doc-lint.exclude-dirs` 再加。
NON_CONTENT_DIRS = frozenset(
    {"references", "assets", "_assets", "scripts", "_output", ".quarto", ".venv", "node_modules", ".git"}
    | {".ruff_cache", ".pytest_cache", "__pycache__"}
)
#: 各層的說明檔與流水帳（給人與代理看的入口），不是庫的來源：不算 `.qmd` 來源。
ENTRY_STEMS = frozenset({"README", "AGENTS", "CHANGELOG"})
PLATFORMS_YML = Path(__file__).resolve().parents[2] / "assets" / "platforms.yml"


class Blocked(Exception):
    """這道檢查跑不起來（檔案讀不懂、缺檔、缺工具）。由執行端轉成結束碼 2，不是內容違規。"""


class ConfigError(ValueError):
    """`doc-lint` 設定寫得讀不懂。寧可擋下，不猜：猜錯會讓檢查悄悄少跑。"""


def is_entry(path: PurePath) -> bool:
    return path.stem.upper() in ENTRY_STEMS


class _UniqueKeyLoader(yaml.SafeLoader):
    """YAML 不容許重複的鍵，PyYAML 預設卻默默取後者；共用的 _metadata.yml 被重複附加時最容易發生。"""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"重複的鍵 {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)


def load_yaml(path: Path) -> dict:
    """讀一份 YAML 設定；空檔是 {}，讀不懂（含重複的鍵）丟 ConfigError。"""
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path} 不是合法的 UTF-8（byte {e.start}）") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"{path} 不是合法的 YAML：{e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} 的最上層要是對照表")
    return data


# ---- 專案與文件庫 ----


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


def library_mark(d: Path) -> Path | None:
    return next((d / n for n in LIBRARY_FILES if (d / n).is_file()), None)


def declares_library(metadata: Path | None) -> bool:
    """這份 `_metadata.yml`（或根 `_quarto.yml`）是否宣告了文件庫（頂層有 `doc-lint` 鍵）。"""
    return metadata is not None and metadata.is_file() and CONFIG_KEY in load_yaml(metadata)


def _dir_is_library(d: Path, project: Path) -> bool:
    if mark := library_mark(d):
        return declares_library(mark)
    if d == project and (pf := project_file(d)):
        # 單層專案支援：若根 _quarto.yml 宣告了 doc-lint 且含 library 層鍵（或無任何子庫），專案根本身即為文件庫
        block = _block(load_yaml(pf), pf)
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


def _existing(paths: Iterable[str | Path]) -> list[Path]:
    """給的路徑裡存在的那些。全都不存在就是路徑打錯（Blocked）；混著不存在的（如剛刪掉的檔案）只略過那幾個。"""
    given = [Path(p) for p in paths]
    found = [p for p in given if p.exists()]
    if given and not found:
        raise Blocked(f"路徑不存在：{', '.join(map(str, given))}")
    return found


def library_roots(paths: Iterable[str | Path]) -> list[Path]:
    """一批檔案或目錄所屬的文件庫（去重、排序）。

    檔案或庫裡的目錄對到所屬的庫；不在任何庫裡的目錄（如專案根）改找它底下的全部文件庫；不在任何庫裡的檔案略過。
    """
    roots: set[Path] = set()
    for p in _existing(paths):
        if (r := library_root(p)) is not None:
            roots.add(r)
        elif p.is_dir():
            roots.update(libraries_in(p))
    return sorted(roots)


def project_roots(paths: Iterable[str | Path]) -> list[Path]:
    """一批路徑所屬的專案根，給以整個專案為單位的檢查（SCOPE = "project"）。"""
    return sorted({project_root(p) for p in _existing(paths)})


def skipped_dirs(project: Path) -> frozenset[str]:
    return NON_CONTENT_DIRS | project_config(project).exclude_dirs


def current_project() -> Path | None:
    """目前工作目錄所在的專案根；不在任何專案裡回 None。"""
    start = Path.cwd().resolve()
    return next((d for d in (start, *start.parents) if project_file(d)), None)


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


# ---- 讀檔與文字的共用判讀 ----


def read_text(path: Path) -> str:
    """以 UTF-8 讀檔；讀不懂就丟 Blocked，不默默替換字元。

    讀不懂就丟 Blocked，不默默替換字元；因此讀檔只有這一個入口。"""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise Blocked(f"{path.name}: 非法 UTF-8 位元組於 byte {e.start}（{e.reason}）") from e


#: CommonMark 的程式碼圍欄開頭：最多三格縮排、三個以上的 ` 或 ~，其後是 info string（` 圍欄的 info 不能含 `）。
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def fences(lines: list[str]) -> list[tuple[int, int, str]]:
    """頂層的程式碼圍欄：（開頭行, 收尾行, info string），行號從 0 起。

    照 CommonMark 配對：收尾用同一種字元、長度不短於開頭、後面不帶字；沒收尾的延伸到檔尾。
    所以 ```` 圍欄裡的 ``` 是內容，``` 圍欄裡的 ~~~ 也是，不會把「在不在圍欄裡」翻過來。
    """
    out = []
    i = 0
    while i < len(lines):
        m = FENCE_OPEN.match(lines[i])
        if not m or (m.group(1)[0] == "`" and "`" in m.group(2)):
            i += 1
            continue
        mark = m.group(1)
        close = re.compile(rf"^ {{0,3}}{re.escape(mark[0])}{{{len(mark)},}}[ \t]*$")
        j = i + 1
        while j < len(lines) and not close.match(lines[j]):
            j += 1
        out.append((i, min(j, len(lines) - 1), m.group(2).strip()))
        i = j + 1
    return out


def blank_fences(text: str, keep: Callable[[str], bool] = lambda _info: False) -> str:
    """把圍欄區塊（含圍欄行）換成空行，行數不變，行號照舊；`keep(info)` 為真的圍欄保留原文。"""
    lines = text.split("\n")
    for start, end, info in fences(lines):
        if not keep(info):
            lines[start : end + 1] = [""] * (end + 1 - start)
    return "\n".join(lines)


def is_raw_latex(info: str) -> bool:
    """`.qmd` 的 raw LaTeX 圍欄（```{=latex}）：內容會原樣進 PDF，是正文而不是程式碼。"""
    return info.replace(" ", "").startswith("{=")


#: 以此為界把字元算成兩個顯示寬（CJK 全形起點）。
CJK_START = 0x2E80
#: 編號章節標題 `## N.`。
NUMBERED_SECTION = re.compile(r"^## (\d+)\.", re.MULTILINE)
#: LaTeX 交叉引用：\ref／\pageref／\cref／\Cref／\autoref。
CROSS_REF = re.compile(r"\\(?:page)?ref\{([^}]+)\}|\\[cC]ref\{([^}]+)\}|\\autoref\{([^}]+)\}")


def display_width(s: str) -> int:
    """顯示寬：CJK 全形算 2、其餘算 1。"""
    return sum(2 if ord(c) > CJK_START else 1 for c in s)


def line_of(text: str, pos: int) -> int:
    """字元位置所在的行號（從 1 起）。"""
    return text.count("\n", 0, pos) + 1


def cross_refs(text: str) -> set[str]:
    """文字裡交叉引用到的錨點；一個引數可帶多個以逗號分隔的錨點（\\cref{a,b}）。"""
    return {a.strip() for g in CROSS_REF.findall(text) for arg in g if arg for a in arg.split(",")}


def label(root: Path) -> str:
    """輸出用的庫名：相對專案根的路徑。"""
    return str(root.resolve().relative_to(project_root(root)))


# ---- 專案與文件庫的設定 ----


def _block(data: dict, where: Path) -> dict:
    """設定檔頂層的 `doc-lint` 區塊；沒有或是空值都當 {}，不是對照表就擋下。"""
    block = data.get(CONFIG_KEY)
    if block is None:
        return {}
    if not isinstance(block, dict):
        raise ConfigError(f"{where} 的 {CONFIG_KEY} 要是對照表（鍵: 值），得到 {block!r}")
    return block


def _names(value, key: str) -> tuple[str, ...]:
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


PROJECT_KEYS = {
    "extra-checks",
    "exclude-dirs",
    "link-ignore",
    "short-code",
    "thresholds",
    "root-library",
    "types",
    "paper-type",
    "skip",
}


@functools.cache
def project_config(project: Path) -> ProjectConfig:
    path = project_file(project)
    if path is None:
        raise Blocked(f"{project} 沒有 _quarto.yml")
    block = _block(load_yaml(path), path)
    if unknown := set(block) - PROJECT_KEYS:
        raise ConfigError(f"{path.name} 的 {CONFIG_KEY} 沒有這些鍵：{', '.join(sorted(unknown))}"
                          f"（可用：{', '.join(sorted(PROJECT_KEYS))}）")
    out = {}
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
    return ProjectConfig(exclude_dirs=frozenset(_names(block.get("exclude-dirs"), "exclude-dirs")), **out)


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
    #: 完整引擎名稱（xelatex / lualatex / pdflatex / None）
    pdf_engine: str | None = None


LIBRARY_KEYS = {"types", "paper-type", "skip", "thresholds"}


def _quarto_settings(root: Path) -> list[tuple[Path, dict]]:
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
        block = _block(load_yaml(mark), mark)
    elif root.resolve() == project_root(root) and (pf := project_file(root)):
        block = _block(load_yaml(pf), pf)
    else:
        block = {}
    if unknown := set(block) - (PROJECT_KEYS if root.resolve() == project_root(root) else LIBRARY_KEYS):
        raise ConfigError(f"{CONFIG_KEY} 沒有這些鍵：{', '.join(sorted(unknown))}（可用：{', '.join(sorted(LIBRARY_KEYS))}）")
    types = _names(block.get("types"), "types")
    paper = block.get("paper-type")
    if paper is not None and paper not in types:
        raise ConfigError(f"paper-type「{paper}」不在 types {list(types)} 之內")
    settings = _quarto_settings(root)
    engine = next((e for _, data in settings if (e := _pdf_engine(data))), None)
    return LibraryConfig(
        types=types,
        paper_type=paper,
        skip=frozenset(_names(block.get("skip"), "skip")),
        bibliography=_bibliography(root, settings),
        xelatex=engine in ("xelatex", "lualatex"),
        pdf_engine=engine,
    )


# ---- 產物（PDF）的位置 ----


def output_dir(project: Path) -> Path:
    """Quarto 的輸出根：專案 `_quarto.yml` 的 project.output-dir；沒寫時 Quarto 把 PDF 放在來源旁。"""
    proj = load_yaml(project_file(project)).get("project") or {}
    value = proj.get("output-dir") if isinstance(proj, dict) else None
    return project / value if value else project


def frontmatter(text: str) -> dict:
    """文件開頭的 YAML frontmatter；沒有則回傳 {}，YAML 語法錯誤拋 ConfigError。"""
    m = re.match(r"---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.DOTALL)
    if not m:
        return {}
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        raise ConfigError(f"YAML frontmatter 語法錯誤：{e}") from e
    return data if isinstance(data, dict) else {}


def pdf_for(src: Path) -> Path:
    """來源檔對應的 PDF：Quarto 依來源相對於專案根的路徑，鏡射到輸出根底下；frontmatter 的 output-file 改檔名。"""
    project = project_root(src)
    rel = src.resolve().relative_to(project)
    name = frontmatter(read_text(src)).get("output-file")
    target = rel.with_name(str(name)) if name else rel
    return output_dir(project) / target.with_suffix(".pdf")


#: Quarto 的 include 短代碼
INCLUDE = re.compile(r"\{\{<\s*include\s+([^\s>]+)\s*>\}\}")
INCLUDE_DEMO = re.compile(r"`[^`\n]*`")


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
        text = INCLUDE_DEMO.sub("", blank_fences(read_text(src), lambda _info: False))
        for target in (m.group(1).strip("\"'") for m in INCLUDE.finditer(text)):
            base = project if target.startswith("/") else src.parent
            included_by.setdefault(os.path.abspath(base / target.lstrip("/")), set()).add(src)

    def documents(src: Path, seen: frozenset[Path]) -> set[Path]:
        if not any(part.startswith("_") for part in src.relative_to(library).parts):
            return {src}
        parents = included_by.get(os.path.abspath(src), set()) - seen
        return {doc for parent in parents for doc in documents(parent, seen | {parent})}

    return {src: sorted(documents(src, frozenset({src}))) for src in found}


def stale_outputs(printed: dict[Path, list[Path]]) -> list[Finding]:
    """`printed_in` 的結果裡，哪些地方讓產物層沒得驗：PDF 沒產出、舊於來源，或片段沒人 include。
    一份文件還沒編只報一次，不逐個片段重複。"""
    out: list[Finding] = []
    missing: set[Path] = set()
    for src, docs in printed.items():
        if not docs:
            out.append(Finding("沒有任何文件 include 它，沒有 PDF 可驗", src))
        for doc in docs:
            pdf = pdf_for(doc)
            if not pdf.exists():
                if doc not in missing:
                    missing.add(doc)
                    out.append(Finding("尚未產出 PDF", doc))
            elif src.stat().st_mtime > pdf.stat().st_mtime:
                out.append(Finding("PDF 舊於原始碼", src))
    return out


def find_tool(name: str) -> str | None:
    """先看 PATH，再依 `assets/platforms.yml` 的標準安裝路徑查找外部工具（跨平台一致）。"""
    import glob
    import platform
    import shutil

    if found := shutil.which(name):
        return found
    if not PLATFORMS_YML.is_file():
        return None
    table = yaml.safe_load(PLATFORMS_YML.read_text(encoding="utf-8")) or {}
    homes = (table.get("tools", {}).get(name, {}).get("homes", {}) or {}).get(platform.system().lower(), [])
    suffixes = ["", *(ext.lower() for ext in os.environ.get("PATHEXT", "").split(";") if ext)]
    for pattern in homes:
        out, rest = "", pattern
        while "${" in rest:
            head, _, tail = rest.partition("${")
            var, _, rest = tail.partition("}")
            val = os.environ.get(var)
            if not val:
                out = ""
                break
            out += head + val
        else:
            expanded = os.path.expanduser(out + rest)
            for d in sorted(glob.glob(expanded)):
                for suffix in suffixes:
                    cand = Path(d) / f"{name}{suffix}"
                    if cand.is_file():
                        return str(cand)
    return None


def run_tool(cmd: list[str], *, timeout: int = 120) -> str:
    """執行外部工具（如 pdftotext）並以 UTF-8 解讀輸出；Windows 的預設編碼不是 UTF-8。"""
    import subprocess

    done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    if done.returncode != 0:
        raise Blocked(f"{Path(cmd[0]).name} 失敗：{(done.stderr or done.stdout).strip()[:200]}")
    return done.stdout


def missing_tool(name: str) -> str:
    """缺外部工具時的說明：裝法依作業系統寫在 doctor 的資料檔，這裡只指路。"""
    return f"找不到 {name}：執行 doctor.py 看這台機器的裝法"


# ---- 結果與輸出 ----


@dataclass(frozen=True)
class Finding:
    """一處違規。file/line 有值時指到該行。"""

    message: str
    file: Path | None = None
    line: int | None = None

    def rel(self) -> str:
        if self.file is None:
            return ""
        try:
            return str(self.file.resolve().relative_to(Path.cwd().resolve()))
        except ValueError:
            return str(self.file)

    def human(self) -> str:
        loc = self.rel()
        if loc and self.line:
            loc = f"{loc}:{self.line}"
        return f"{loc} {self.message}".strip()


@dataclass
class Result:
    """一支檢查在一個文件庫上的結果。

    blocked 與 findings 是不同的事：前者是「這道檢查跑不起來」（檔案讀不到、
    產物尚未產出、缺少外部工具），後者是「內容違規」，故在型別上就分開。
    """

    check: str
    library: str
    findings: list[Finding] = field(default_factory=list)
    blocked: str | None = None
    skipped: str | None = None
    summary: str = ""

    @property
    def ok(self) -> bool:
        return not self.findings and not self.blocked

    def exit_code(self) -> int:
        if self.blocked:
            return 2
        return 1 if self.findings else 0

    def as_dict(self) -> dict:
        return {
            "check": self.check, "library": self.library, "ok": self.ok, "summary": self.summary,
            "blocked": self.blocked, "skipped": self.skipped,
            "findings": [{"file": f.rel() or None, "line": f.line, "message": f.message} for f in self.findings],
        }


def emit(results: list[Result], hints: dict[str, str]) -> int:
    """印出全部結果，回傳行程結束碼。0 通過｜1 內容違規｜2 檢查跑不起來。"""
    worst = 0
    for r in sorted(results, key=lambda r: (r.check, r.library)):
        tag = f"{r.check}[{r.library}]"
        if r.skipped:
            print(f"⊘ {tag}: {r.skipped}")
            continue
        if r.blocked:
            print(f"✗ {tag}: {r.blocked}", file=sys.stderr)
        elif r.findings:
            print(f"✗ {tag}: {len(r.findings)} 處", file=sys.stderr)
            for f in r.findings:
                print(f"    {f.human()}", file=sys.stderr)
        else:
            print(f"✓ {tag}{': ' + r.summary if r.summary else ''}")
        worst = max(worst, r.exit_code())
    # 修法提示只在「內容違規」時印，且只印有違規的檢查：blocked 是檢查跑不起來，對它印修法只會帶錯方向。
    for name in sorted({r.check for r in results if r.findings}):
        print(f"\n[{name}]\n{hints.get(name, '').rstrip()}", file=sys.stderr)
    return worst
