"""專案根 README 的「簡報與專論」：每個倉庫同一份說明，路徑由設定與 deck.yml 填入。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, yamlio

BEGIN = "<!-- deckstyle:readme -->"
END = "<!-- /deckstyle:readme -->"
OFFICIAL_OUTPUT = "_output"
_SKIP = {".git", "_output", "node_modules", ".venv", "dist", "__pycache__", ".quarto"}


class ReadmeError(Exception):
    """README 標記不成對，或設定讀不了。"""


@dataclass(frozen=True)
class Deck:
    directory: Path
    """相對專案根。"""
    output_file: str


@dataclass(frozen=True)
class Facts:
    has_quarto: bool
    output_dir: str | None
    render: tuple[str, ...]
    decks: tuple[Deck, ...]


def collect(root: Path) -> Facts:
    root = root.resolve()
    quarto = _quarto_path(root)
    output_dir: str | None = None
    render: tuple[str, ...] = ()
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
    return Facts(quarto is not None, output_dir, render, tuple(_decks(root)))


def render(root: Path) -> str:
    """這份倉庫此刻該放進 README 的說明，結尾有換行。"""
    facts = collect(root)
    lines = ["## 簡報與專論", "", "兩者都用根目錄 `_brand.yml` 的字型與色票。"]
    if facts.output_dir == OFFICIAL_OUTPUT:
        lines.append("專論與簡報都鏡射到倉庫根 `_output/`，不進版控。")
    else:
        lines.append(
            "在 `_quarto.yml` 的 `project:` 設 `output-dir: _output` 後，專論與簡報都鏡射到倉庫根 `_output/`，不進版控。"
        )
    lines.append("")
    lines.extend(_papers(facts))
    lines.append("")
    lines.extend(_slides(facts))
    return "\n".join(lines).rstrip() + "\n"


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
    if facts.has_quarto and facts.output_dir != OFFICIAL_OUTPUT:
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


def _decks(root: Path) -> list[Deck]:
    found: list[Deck] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in _SKIP and not name.startswith("."))
        spec_name = next((name for name in ("deck.yml", "deck.yaml") if name in filenames), None)
        if spec_name is None:
            continue
        directory = Path(dirpath)
        found.append(Deck(directory.relative_to(root), _output_stem(directory / spec_name, directory.name)))
    return found


def _output_stem(path: Path, fallback: str) -> str:
    try:
        data = yamlio.load(path)
    except yamlio.YamlError:
        return fallback
    if isinstance(data, dict):
        value = data.get("output-file", data.get("output_file"))
        if isinstance(value, str) and value:
            return value
    return fallback


def _papers(facts: Facts) -> list[str]:
    lines = [
        "專論是 `.qmd`。在倉庫根目錄渲染；需要 [Quarto](https://quarto.org) 1.7 以上、XeLaTeX，以及品牌檔列出的字型：",
        "",
        "```bash",
        "quarto render",
        "```",
        "",
    ]
    if facts.render:
        shown = "、".join(f"`{item}`" for item in facts.render)
        lines.append(
            f"`project.render` 是 {shown}。PDF 寫到 `_output/` 下與來源相同的相對路徑。只渲染一份時把路徑接在指令後面。"
        )
    else:
        lines.append("在 `_quarto.yml` 的 `project.render` 列出要渲染的路徑。只渲染一份時把路徑接在指令後面。")
    return lines


def _slides(facts: Facts) -> list[str]:
    intro = "簡報來源是各目錄的 `deck.yml`。要由程式計算的數字寫在同目錄 `facts.py`，由 `deck.yml` 的 `facts:` 帶入。"
    if not facts.decks:
        landed = "產出在" if facts.output_dir == OFFICIAL_OUTPUT else "設好 `output-dir: _output` 之後，產出在"
        return [
            intro,
            "",
            "尚未建立簡報。在倉庫根目錄執行：",
            "",
            "```bash",
            "uv run deckstyle new slides/<名稱>",
            "uv run deckstyle build slides/<名稱> --pdf",
            "```",
            "",
            f"{landed} `_output/slides/<名稱>/<名稱>.pptx` 與同名 `.pdf`。`--pdf` 需要 PowerPoint 或 LibreOffice。",
        ]
    lines = [intro, "", "在倉庫根目錄執行：", ""]
    mirror = facts.output_dir == OFFICIAL_OUTPUT
    for deck in facts.decks:
        rel = deck.directory.as_posix()
        lines.extend(["```bash", f"uv run deckstyle build {rel} --pdf", "```", ""])
        out = f"_output/{rel}/{deck.output_file}.pptx"
        if mirror:
            lines.append(f"`{rel}` 的產出是 `{out}` 與同名 `.pdf`。")
        else:
            lines.append(f"設好 `output-dir: _output` 之後，`{rel}` 的產出是 `{out}` 與同名 `.pdf`。")
        lines.append("")
    lines.append("`--pdf` 需要 PowerPoint 或 LibreOffice。")
    return lines
