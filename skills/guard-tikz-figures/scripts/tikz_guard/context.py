"""一組共用前置的編譯環境：latex 模式取 --preamble 或來源自己的前置，quarto 模式取專案 render 出的前置。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from . import cache as measure_cache
from . import quarto, references
from .source import mask_comments
from .toolchain import EnvError, engine_binary

DEFAULT_PREAMBLE = (
    "\\usepackage{tikz}\n"
    "\\usetikzlibrary{arrows.meta,positioning,fit,calc,shapes.geometric,shapes.misc,backgrounds}\n"
)

_PROBES: dict[str, dict] = {}  # 本次執行已取得的 Quarto 前置（--no-cache 時也不重複 render）


@dataclass
class Context:
    engine: str
    preamble: str
    body_head: str
    inputs: list[Path]
    key: str


def quarto_context(src: Path, engine: str | None, timeout: int, cache: Path | None) -> Context:
    root = quarto.project_root(src) or src.parent
    here = quarto.probe_dir(src, root)
    text = src.read_text(encoding="utf-8") if src.suffix == ".qmd" else ""
    front = quarto.frontmatter(text)
    binary = quarto.quarto_binary()
    h = hashlib.sha256(
        f"quarto|{measure_cache.MEASURE_VERSION}|{quarto.version(binary, timeout)}|{front}".encode())
    for f in quarto.config_files(root, here, front):
        h.update(f"{f.relative_to(root) if f.is_relative_to(root) else f}".encode())
        h.update(f.read_bytes())
    key = h.hexdigest()
    found = _PROBES.get(key) or measure_cache.read(cache, "preamble", key)
    if found is None:
        found = quarto.probe(here, root, front, timeout)
        measure_cache.write(cache, "preamble", key, found)
    _PROBES[key] = found
    inputs = list(dict.fromkeys(p.resolve() for p in (src.parent, here, root)))
    refs = references.digest(f"{found['preamble']}\n{found['body_head']}", inputs)
    return Context(engine_binary(engine or found["engine"]), found["preamble"], found["body_head"], inputs,
                   hashlib.sha256(f"{key}|{refs}".encode()).hexdigest())


def latex_context(src: Path, preambles: list[Path], engine: str | None) -> Context:
    if preambles:
        parts = []
        for p in preambles:
            if not p.is_file():
                raise EnvError(f"找不到前置檔 {p}")
            body = p.read_text(encoding="utf-8")
            if re.search(r"^\s*\\documentclass", mask_comments(body), re.MULTILINE):
                parts.append(body.split("\\begin{document}", 1)[0])
            else:
                parts.append(f"\\input{{{p.resolve().as_posix()}}}")
        preamble = "\n".join(parts)
        if not re.search(r"^\s*\\documentclass", mask_comments(preamble), re.MULTILINE):
            preamble = "\\documentclass{article}\n" + preamble
        inputs = [src.parent.resolve(), *(p.resolve().parent for p in preambles)]
    else:
        text = src.read_text(encoding="utf-8")
        masked = mask_comments(text)
        own = re.search(r"^\s*\\documentclass", masked, re.MULTILINE)
        cut = masked.find("\\begin{document}")
        if own and cut > 0:
            preamble = text[own.start() : cut]
        else:
            preamble = "\\documentclass{article}\n" + DEFAULT_PREAMBLE
        inputs = [src.parent.resolve()]
    engine = engine or "xelatex"
    refs = references.digest(preamble, inputs)
    key = hashlib.sha256(f"latex|{measure_cache.MEASURE_VERSION}|{engine}|{preamble}|{refs}".encode()).hexdigest()
    return Context(engine_binary(engine), preamble, "", inputs, key)
