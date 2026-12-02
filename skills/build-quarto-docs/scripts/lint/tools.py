"""外部工具：先看 PATH，再看 `assets/platforms.yml` 列的標準安裝位置；doctor 與 PDF 檢查共用同一套找法。

各作業系統的位置與裝法只寫在資料檔，程式碼不寫死路徑。
"""

from __future__ import annotations

import functools
import glob
import os
import platform
import shutil
import subprocess
from pathlib import Path

import yaml

from lint.files import Blocked

PLATFORMS = Path(__file__).resolve().parents[2] / "assets" / "platforms.yml"


@functools.cache
def platforms() -> dict:
    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))


def system() -> str:
    """資料檔的平台鍵：darwin、windows、linux。"""
    return platform.system().lower()


def expand(pattern: str) -> str | None:
    """展開 ~ 與 ${VAR}；用到沒設定的環境變數就回 None（這一條不適用這台機器）。"""
    out, rest = "", pattern
    while "${" in rest:
        head, _, tail = rest.partition("${")
        name, _, rest = tail.partition("}")
        value = os.environ.get(name)
        if not value:
            return None
        out += head + value
    return os.path.expanduser(out + rest)


def find_tool(name: str, homes: list[str]) -> str | None:
    """PATH 上的 `name`，沒有就依序找 `homes`（可含 ~、${VAR} 與 glob）。"""
    if found := shutil.which(name):
        return found
    # Windows 的執行檔帶副檔名（xelatex.exe、quarto.cmd），照 PATHEXT 的順序試；其他系統沒有 PATHEXT
    suffixes = ["", *(ext.lower() for ext in os.environ.get("PATHEXT", "").split(";") if ext)]
    for pattern in homes:
        path = expand(pattern)
        if path is None:
            continue
        for d in sorted(glob.glob(path)):
            for suffix in suffixes:
                cand = Path(d) / f"{name}{suffix}"
                if cand.is_file():
                    return str(cand)
    return None


def locate(name: str) -> str | None:
    """依資料檔替這台機器找 `name`。"""
    homes = platforms()["tools"].get(name, {}).get("homes", {})
    return find_tool(name, homes.get(system(), []))


def run_tool(cmd: list[str], *, timeout: int = 120) -> str:
    """執行外部工具（如 pdftotext）並以 UTF-8 解讀輸出；Windows 的預設編碼不是 UTF-8。"""
    done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    if done.returncode != 0:
        raise Blocked(f"{Path(cmd[0]).name} 失敗：{(done.stderr or done.stdout).strip()[:200]}")
    return done.stdout


def missing_tool(name: str) -> str:
    """缺外部工具時的說明：裝法依作業系統寫在 doctor 的資料檔，這裡只指路。"""
    return f"找不到 {name}：執行 doctor.py 看這台機器的裝法"
