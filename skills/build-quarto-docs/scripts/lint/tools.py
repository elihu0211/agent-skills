"""外部工具：先看 PATH，再看 `assets/platforms.yml` 列的標準安裝位置；doctor 與 PDF 檢查共用同一套找法。

各作業系統的位置與裝法只寫在資料檔，程式碼不寫死路徑；找法（Windows 照 PATHEXT 試副檔名）是各技能共用的 `_machine`。
"""

from __future__ import annotations

import functools
import shutil
import subprocess
from pathlib import Path

import _machine
import yaml

from lint.files import Blocked

PLATFORMS = Path(__file__).resolve().parents[2] / "assets" / "platforms.yml"


@functools.cache
def platforms() -> dict:
    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))


def locate(name: str) -> str | None:
    """依資料檔替這台機器找 `name`：PATH，再來是這個作業系統的 `homes`。"""
    homes = platforms()["tools"].get(name, {}).get("homes", {})
    return _machine.find_tool([name], homes.get(_machine.system(), []))


def pandoc_command() -> list[str] | None:
    """解析 Markdown 用的 pandoc：Quarto 內附的那一份（render 用的就是它），沒有 Quarto 才用 PATH 上的。"""
    if quarto := locate("quarto"):
        return [quarto, "pandoc"]
    return [exe] if (exe := shutil.which("pandoc")) else None


def run_tool(cmd: list[str], *, stdin: str | None = None, timeout: int = 120) -> str:
    """執行外部工具（如 pdftotext）並以 UTF-8 解讀輸出；Windows 的預設編碼不是 UTF-8。"""
    done = subprocess.run(
        cmd, input=stdin, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=False
    )
    if done.returncode != 0:
        raise Blocked(f"{Path(cmd[0]).name} 失敗：{(done.stderr or done.stdout).strip()[:200]}")
    return done.stdout


def missing_tool(name: str) -> str:
    """缺外部工具時的說明：裝法依作業系統寫在 doctor 的資料檔，這裡只指路。"""
    return f"找不到 {name}：執行 doctor.py 看這台機器的裝法"
