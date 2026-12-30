"""量測快取：每張圖量出的原始圖形與字，以及 Quarto 專案的前置，依會影響結果的輸入取雜湊存成 JSON。

圖形分類與規則判斷每次重算，不進快取，所以快取鍵只要涵蓋會改變量測結果的輸入：前置、引擎、來源目錄、
圖原始碼、前置與圖以指令引用的本地檔，以及讀 PDF 的 PyMuPDF 版本（換版可能讀出不同的字框）。
"""

from __future__ import annotations

import hashlib
import json
import os
from importlib import metadata
from pathlib import Path

from . import toolchain

MEASURE_VERSION = 4  # 量測輸出格式或取得前置的方式變更時加一，讓舊快取失效
DIR_NAME = "tikz-guard"


def default_dir() -> Path:
    # Windows 的慣例是 %LOCALAPPDATA%；其他系統照 XDG
    base = os.environ.get("XDG_CACHE_HOME") or (os.name == "nt" and os.environ.get("LOCALAPPDATA")) \
        or os.path.expanduser("~/.cache")
    return Path(base) / DIR_NAME


def _path(cache: Path, kind: str, key: str) -> Path:
    return cache / kind / key[:2] / f"{key}.json"


def read(cache: Path | None, kind: str, key: str):
    if cache is None:
        return None
    try:
        return json.loads(_path(cache, kind, key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write(cache: Path | None, kind: str, key: str, value) -> None:
    if cache is None:
        return
    path = _path(cache, kind, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def figure_key(context_key: str, engine: str, body_head: str, source_dir: Path, code: str, refs: str = "") -> str:
    """前置、引擎、TeX 套件狀態、PyMuPDF、圖原始碼與它讀進來的檔（refs 是它們的雜湊）都沒變，量測結果就
    不會變；來源目錄影響圖裡 \\input 與圖檔的相對路徑。"""
    reader = metadata.version("pymupdf")
    return hashlib.sha256(
        f"{context_key}|{engine}|{toolchain.tex_state(engine)}|pymupdf {reader}|{body_head}|{source_dir.resolve()}|{refs}|{code}".encode()).hexdigest()
