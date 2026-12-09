r"""前置與圖用 \input、\usepackage 這類指令讀進來的本地檔：內容改了，量測結果可能跟著變，要進快取鍵。

找不到的當成 TeX 發行版附的套件，不追。以巨集組出來的檔名、圖檔與資料檔（\includegraphics、pgfplots 的 table）
不在範圍內。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

from .source import mask_inactive

INPUT = re.compile(r"\\(?:input|include|InputIfFileExists)(?![A-Za-z@])\s*(?:\{([^{}#\\]+)\}|([^\s{}#%\\]+))")
LOAD = re.compile(r"\\(usepackage|RequirePackage|documentclass|LoadClass|usetikzlibrary|usepgflibrary|usepgfplotslibrary)"
                  r"\s*(?:\[[^\]]*\]\s*)?\{([^{}#\\]+)\}")
# 各載入指令實際讀的檔名
FILES = {
    "usepackage": ("{}.sty",), "RequirePackage": ("{}.sty",), "documentclass": ("{}.cls",), "LoadClass": ("{}.cls",),
    "usetikzlibrary": ("tikzlibrary{}.code.tex", "pgflibrary{}.code.tex"), "usepgflibrary": ("pgflibrary{}.code.tex",),
    "usepgfplotslibrary": ("tikzlibrarypgfplots.{}.code.tex",),
}


def _candidates(text: str) -> Iterator[tuple[str, ...]]:
    text = mask_inactive(text)
    for braced, bare in INPUT.findall(text):
        name = (braced or bare).strip().strip('"')
        yield (f"{name}.tex", name)
    for command, listed in LOAD.findall(text):
        for item in filter(None, (x.strip() for x in listed.split(","))):
            yield tuple(pattern.format(item) for pattern in FILES[command])


def referenced_files(text: str, dirs: list[Path]) -> list[Path]:
    """text 引用、在 dirs 找得到的檔，連同它們再引用的。"""
    found: set[Path] = set()
    queue = [(text, dirs)]
    while queue:
        body, bases = queue.pop()
        for names in _candidates(body):
            hit = next((base / name for base in bases for name in names if (base / name).is_file()), None)
            if hit is None or (path := hit.resolve()) in found:
                continue
            found.add(path)
            queue.append((path.read_text(encoding="utf-8", errors="ignore"), [*dirs, path.parent]))
    return sorted(found)


def digest(text: str, dirs: list[Path]) -> str:
    h = hashlib.sha256()
    for path in referenced_files(text, dirs):
        h.update(f"{path.as_posix()}\0".encode())
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()
