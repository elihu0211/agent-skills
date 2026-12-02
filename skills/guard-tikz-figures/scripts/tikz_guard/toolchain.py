"""找 TeX 引擎與 Quarto、跑子行程；找不到或跑不完都是執行環境問題（結束碼 2）。

各作業系統的標準安裝位置寫在 ../../assets/platforms.yml，這裡只有找法：PATH → 資料檔列的位置。
"""

from __future__ import annotations

import glob
import os
import platform
import shutil
import subprocess
from pathlib import Path

PLATFORMS = Path(__file__).resolve().parents[2] / "assets" / "platforms.yml"


class EnvError(Exception):
    """執行環境問題：結束碼 2。"""


def system() -> str:
    return platform.system().lower()


def homes() -> list[str]:
    """這個作業系統在 PATH 之外要找的目錄樣式。"""
    import yaml

    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))["homes"].get(system(), [])


def expand(pattern: str) -> str | None:
    """展開 ~ 與 ${VAR}；用到沒設定的環境變數就回 None（這一條不適用這台機器）。"""
    expanded = os.path.expandvars(os.path.expanduser(pattern))
    return None if "$" in expanded else expanded


def find_tool(name: str) -> str | None:
    """名稱或路徑；PATH 上找不到時，再找資料檔列的標準安裝位置。"""
    if os.sep in name or (os.altsep and os.altsep in name):
        return name if Path(name).is_file() else None
    found = shutil.which(name)
    if found:
        return found
    # Windows 的執行檔帶副檔名（xelatex.exe、可能是 quarto.cmd），照 PATHEXT 的順序試；其他系統沒有 PATHEXT
    suffixes = ["", *(ext.lower() for ext in os.environ.get("PATHEXT", "").split(";") if ext)]
    for pattern in homes():
        expanded = expand(pattern)
        if expanded is None:
            continue
        for d in sorted(glob.glob(expanded)):
            for suffix in suffixes:
                cand = Path(d) / f"{name}{suffix}"
                if cand.is_file():
                    return str(cand)
    return None


def engine_binary(engine: str) -> str:
    binary = find_tool(engine)
    if not binary:
        raise EnvError(f"找不到 {engine}：安裝 TeX Live 或 TinyTeX（quarto install tinytex），或以 --engine 指定路徑")
    return binary


def run(cmd: list[str], cwd: Path, timeout: int, env: dict | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, check=False, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        raise EnvError(f"{Path(cmd[0]).name} 超過 {timeout} 秒沒有結束（--timeout 可調）") from e
    except OSError as e:
        raise EnvError(f"無法執行 {cmd[0]}：{e}") from e
