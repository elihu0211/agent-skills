"""專案根 README 的「簡報與專論」：每個倉庫同一份說明，指令與路徑依這個倉庫的實況填入。

- 沒有 Quarto 文件的倉庫只有簡報：不寫渲染指令，也不要求 Quarto 與 XeLaTeX。`_quarto.yml` 可能只供作者與輸出位置，
  所以要宣告了 `project.render`、`deckstyle.render-command`、`format` 或 `default` 以外的 `project.type`（如 `book`），
  或找得到 `.qmd`，才算有文件。
- 渲染文件的指令預設 `quarto render`；專案在 `_quarto.yml` 最上層宣告 `deckstyle.render-command` 就改用它
  （例如整個專案不能直接 `quarto render`、要走自己的建置腳本時）。Quarto 把最上層的自訂鍵當成中繼資料，不影響渲染
  （2026-12-08 以 1.11.9 實測）。
- `deckstyle` 指令前綴依宣告 deckstyle 依賴的 `pyproject.toml` 決定：簡報目錄往上最近的一份在倉庫根就是
  `uv run`，在子目錄就是 `uv run --project <子目錄>`。
- 有 deck.yml 宣告 `facts` 才提佔位數字從哪裡來。
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, yamlio

BEGIN = "<!-- deckstyle:readme -->"
END = "<!-- /deckstyle:readme -->"
OFFICIAL_OUTPUT = "_output"
QUARTO_RENDER = "quarto render"
_SKIP = {".git", "_output", "node_modules", ".venv", "dist", "__pycache__", ".quarto"}
#: deck.yml 最上層的 `facts:`；規格在填值前可能不是合法 YAML（`{名稱}` 佔位），所以逐行找、不解析
_FACTS = re.compile(r"^facts[ \t]*:", re.MULTILINE)
#: PEP 508 需求字串開頭的套件名稱
_REQUIREMENT_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


class ReadmeError(Exception):
    """README 標記不成對，或設定讀不了。"""


@dataclass(frozen=True)
class Deck:
    directory: Path
    """相對專案根。"""
    project: Path | None = None
    """建置環境：往上最近一份宣告 deckstyle 依賴的 pyproject.toml 所在目錄（相對專案根）；沒有則為 None。"""
    facts: bool = False
    """規格最上層宣告了 `facts`。"""


@dataclass(frozen=True)
class Facts:
    has_quarto: bool
    """有 Quarto 文件要渲染，不只是有一份 `_quarto.yml`。"""
    output_dir: str | None
    render: tuple[str, ...]
    decks: tuple[Deck, ...]
    render_command: str | None = None
    """渲染文件的指令：`_quarto.yml` 的 `deckstyle.render-command`，沒宣告就是 `quarto render`；沒有 Quarto 文件為 None。"""
    projects: tuple[Path, ...] = ()
    """宣告 deckstyle 依賴的 pyproject.toml 所在目錄（相對專案根，排序）。"""

    @property
    def beside_decks(self) -> bool:
        """產物放在各簡報旁：只有簡報，又沒設 `project.output-dir`。"""
        return not self.has_quarto and self.output_dir is None


def collect(root: Path) -> Facts:
    root = root.resolve()
    quarto = _quarto_path(root)
    output_dir: str | None = None
    render: tuple[str, ...] = ()
    render_command: str | None = None
    declared = False
    if quarto is not None:
        data = yamlio.load(quarto)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ReadmeError(f"{quarto.name}：最上層須為對應表")
        layer = config.load_layer(quarto)
        raw_dir = layer.get("output_dir")
        if raw_dir is not None and not isinstance(raw_dir, str):
            raise ReadmeError(f"{quarto.name}：project.output-dir 須為字串")
        output_dir = raw_dir
        render = tuple(_render_globs(data))
        render_command = _render_command(quarto.name, data)
        typed = _table(data, "project").get("type") not in (None, "default")
        declared = bool(render) or render_command is not None or "format" in data or typed
    decks, projects, has_qmd = _scan(root)
    has_quarto = declared or (quarto is not None and has_qmd)
    if has_quarto and render_command is None:
        render_command = QUARTO_RENDER
    return Facts(has_quarto, output_dir, render, tuple(decks), render_command, tuple(projects))


def runner(project: Path | None) -> str:
    """在倉庫根跑 deckstyle 的前綴：建置環境在根目錄（或沒有宣告）是 `uv run`，在子目錄加 `--project`。"""
    if project is None or project == Path():
        return "uv run"
    return f"uv run --project {project.as_posix()}"


def default_project(facts: Facts) -> Path | None:
    """還沒有簡報時用的建置環境：根目錄有宣告就用根目錄，否則倉庫裡只有一份宣告就用它。"""
    if Path() in facts.projects:
        return Path()
    return facts.projects[0] if len(facts.projects) == 1 else None


def commands(facts: Facts) -> list[str]:
    """說明裡的指令區塊：先渲染文件，再逐份建簡報；沒有簡報時教怎麼開第一份。"""
    lines = [facts.render_command] if facts.render_command else []
    if facts.decks:
        lines.extend(
            f"{runner(deck.project)} deckstyle build {deck.directory.as_posix()} --pdf" for deck in facts.decks
        )
    else:
        prefix = runner(default_project(facts))
        lines.extend([f"{prefix} deckstyle new slides/<名稱>", f"{prefix} deckstyle build slides/<名稱> --pdf"])
    return lines


def render(root: Path) -> str:
    """這份倉庫此刻該放進 README 的說明，結尾有換行。"""
    facts = collect(root)
    numbers = (
        "，`{名稱}` 佔位的數字由 `deck.yml` 的 `facts` 宣告的函式供應" if any(d.facts for d in facts.decks) else ""
    )
    build = f"`deckstyle build` 建簡報{numbers}。`--pdf` 要 PowerPoint 或 LibreOffice。"
    needs = ""
    outro = build
    if facts.has_quarto:
        needs = "，需要 [Quarto](https://quarto.org) 1.7+ 與 XeLaTeX"
        shown = "、".join(f"`{item}`" for item in facts.render) if facts.render else "`project.render`"
        outro = f"`{facts.render_command}` 渲染 {shown}。{build}"
    setup = "" if facts.output_dir == OFFICIAL_OUTPUT else "先在 `_quarto.yml` 設 `output-dir: _output`。"
    where = "產出在各簡報目錄的 `_output/`" if facts.beside_decks else f"{setup}產出在 `_output/`"
    intro = f"字型色票在 `_brand.yml`{needs}。{where}，不進版控。"
    lines = [
        "## 簡報與專論",
        "",
        f"在倉庫根執行。{intro}",
        "",
        "```bash",
        *commands(facts),
        "```",
        "",
        outro,
    ]
    return "\n".join(lines) + "\n"


def splice(text: str, section: str) -> str:
    """把說明放進標記之間；沒有標記就接在文末。標記外的文字保留。"""
    block = f"{BEGIN}\n{section.strip()}\n{END}\n"
    if BEGIN not in text and END not in text:
        base = text.rstrip("\n")
        return f"{base}\n\n{block}" if base else block
    _markers(text)
    start = text.index(BEGIN)
    end = text.index(END) + len(END)
    tail = text[end:].removeprefix("\n")
    return text[:start] + block + tail


def extract(text: str) -> str | None:
    """標記內的說明；還沒有標記回傳 None。"""
    if BEGIN not in text and END not in text:
        return None
    _markers(text)
    return text[text.index(BEGIN) + len(BEGIN) : text.index(END)].strip("\n")


def gitignore_ignores_output(root: Path) -> bool:
    path = root / ".gitignore"
    if not path.is_file():
        return False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip().rstrip("/")
        if line in {OFFICIAL_OUTPUT, f"**/{OFFICIAL_OUTPUT}", f"/{OFFICIAL_OUTPUT}"}:
            return True
    return False


def ensure_gitignore(root: Path) -> bool:
    """補上 `_output/`。已有則不動，回傳是否寫入。"""
    if gitignore_ignores_output(root):
        return False
    path = root / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    prefix = "" if text == "" or text.endswith("\n") else "\n"
    path.write_text(f"{text}{prefix}{OFFICIAL_OUTPUT}/\n", encoding="utf-8")
    return True


def problems(root: Path) -> list[str]:
    """說明過期、輸出目錄不是 `_output`，或產物目錄沒被忽略。空清單表示可以收尾。"""
    root = root.resolve()
    facts = collect(root)
    found: list[str] = []
    if not facts.beside_decks and facts.output_dir != OFFICIAL_OUTPUT:
        shown = facts.output_dir if facts.output_dir else "未設定"
        found.append(f"_quarto.yml 的 project.output-dir 是{shown}，要設為 {OFFICIAL_OUTPUT}")
    if facts.output_dir == OFFICIAL_OUTPUT and not gitignore_ignores_output(root):
        found.append(".gitignore 要有 _output/")
    readme = root / "README.md"
    if not readme.is_file():
        found.append("README.md 還沒有簡報與專論說明")
        return found
    current = extract(readme.read_text(encoding="utf-8"))
    if current is None:
        found.append("README.md 還沒有 deckstyle:readme 標記")
    elif current != render(root).strip():
        found.append("README.md 的簡報與專論說明與目前的 deck.yml、project.render 不一致")
    return found


def _markers(text: str) -> None:
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(END) < text.index(BEGIN):
        raise ReadmeError("README 的 deckstyle:readme 標記要成對，且各只出現一次")


def _quarto_path(root: Path) -> Path | None:
    return next((root / name for name in ("_quarto.yml", "_quarto.yaml") if (root / name).is_file()), None)


def _render_globs(data: dict[str, Any]) -> list[str]:
    project = data.get("project")
    if not isinstance(project, dict):
        return []
    listed = project.get("render")
    if isinstance(listed, str):
        return [listed]
    if isinstance(listed, list):
        return [item for item in listed if isinstance(item, str)]
    return []


def _render_command(name: str, data: dict[str, Any]) -> str | None:
    """`_quarto.yml` 最上層 `deckstyle.render-command`；沒宣告是 None。"""
    declared = data.get("deckstyle")
    if declared is None:
        return None
    if not isinstance(declared, dict):
        raise ReadmeError(f"{name}：deckstyle 須為對應表")
    command = declared.get("render-command")
    if command is None:
        return None
    if not isinstance(command, str) or not command.strip() or "\n" in command.strip():
        raise ReadmeError(f"{name}：deckstyle.render-command 須為一行指令")
    return command.strip()


def _declares_deckstyle(pyproject: Path) -> bool:
    """這份 pyproject.toml 就是 deckstyle，或把它列為依賴（含 `tool.uv.sources` 的 path 依賴）。"""
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    project = _table(data, "project")
    if _normalized(project.get("name")) == "deckstyle":
        return True
    deps = project.get("dependencies")
    if isinstance(deps, list) and any(_requirement(dep) == "deckstyle" for dep in deps):
        return True
    sources = _table(data, "tool", "uv", "sources")
    return any(_normalized(name) == "deckstyle" for name in sources)


def _table(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    for key in keys:
        value = data.get(key)
        data = value if isinstance(value, dict) else {}
    return data


def _requirement(dep: object) -> str | None:
    match = _REQUIREMENT_NAME.match(dep) if isinstance(dep, str) else None
    return _normalized(match.group(1)) if match else None


def _normalized(name: object) -> str | None:
    return re.sub(r"[-_.]+", "-", name).lower() if isinstance(name, str) else None


def _scan(root: Path) -> tuple[list[Deck], list[Path], bool]:
    """走過倉庫（略過點開頭的目錄與產物目錄，不跟隨連結）：每份簡報目錄、宣告 deckstyle 依賴的專案目錄、有沒有 `.qmd`。"""
    found: list[tuple[Path, bool]] = []
    projects: list[Path] = []
    has_qmd = False
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in _SKIP and not name.startswith("."))
        directory = Path(dirpath).relative_to(root)
        has_qmd = has_qmd or any(name.endswith(".qmd") for name in filenames)
        if "pyproject.toml" in filenames and _declares_deckstyle(Path(dirpath) / "pyproject.toml"):
            projects.append(directory)
        spec_name = next((name for name in ("deck.yml", "deck.yaml") if name in filenames), None)
        if spec_name is None:
            continue
        text = (Path(dirpath) / spec_name).read_text(encoding="utf-8")
        found.append((directory, bool(_FACTS.search(text))))
    decks = [Deck(directory, _nearest(directory, projects), has_facts) for directory, has_facts in found]
    return decks, sorted(projects), has_qmd


def _nearest(directory: Path, projects: list[Path]) -> Path | None:
    """簡報目錄往上（含自己）最近的建置環境。"""
    owners = [p for p in projects if p == directory or p in directory.parents]
    return max(owners, key=lambda p: len(p.parts), default=None)
