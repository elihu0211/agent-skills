"""外部工具：先看 PATH，再看 `assets/platforms.yml` 列的標準安裝位置；doctor 與 PDF 檢查共用同一套找法。

各作業系統的位置與裝法只寫在資料檔，程式碼不寫死路徑；找法（Windows 照 PATHEXT 試副檔名）是各技能共用的 `_machine`。
"""

from __future__ import annotations

import functools
import os
import platform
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
    homes = platforms()["tools"].get(name, {}).get("homes", {}).get(_machine.system(), [])
    if name == "pdftotext":
        return _prefer_poppler(name, homes)
    return _machine.find_tool([name], homes)


def _prefer_poppler(name: str, homes: list[str]) -> str | None:
    """同名的 xpdf 版沒有 `-bbox`，而 Git Bash 的 PATH 把 Git 附的那一份排在 poppler 前面。

    挑第一個 poppler 的；一個都沒有才回第一個找到的，由執行時的錯誤訊息說明。
    """
    on_path = (shutil.which(name, path=d) for d in os.environ.get("PATH", "").split(os.pathsep) if d)
    at_home = _machine.find_tool([name], homes, env={**os.environ, "PATH": ""})
    found = [exe for exe in (*on_path, at_home) if exe]
    return next((exe for exe in found if _is_poppler(exe)), found[0] if found else None)


def _is_poppler(exe: str) -> bool:
    done = subprocess.run([exe, "-v"], capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=False)
    return "poppler" in (done.stdout + done.stderr).lower()


def pandoc_command() -> list[str] | None:
    """解析 Markdown 用的 pandoc：Quarto 內附的那一份（render 用的就是它），沒有 Quarto 才用 PATH 上的。

    直接執行二進位，不經 `quarto pandoc`：那層轉送輸出時偶爾只寫出前段，結束碼仍是 0。
    """
    if quarto := locate("quarto"):
        return [_quarto_pandoc(quarto)]
    return [exe] if (exe := shutil.which("pandoc")) else None


def _quarto_pandoc(quarto: str) -> str:
    """找法照 Quarto：`QUARTO_PANDOC` 指到檔案就用它（conda 版不內附、靠它），否則是安裝目錄裡內附的那一份。"""
    if (custom := os.environ.get("QUARTO_PANDOC")) and Path(custom).is_file():
        return custom
    bin_dir = Path(run_tool([quarto, "--paths"]).splitlines()[0].strip())
    if _machine.system() == "windows":
        exe = bin_dir / "tools" / "pandoc.exe"
    else:
        arch = platform.machine()
        exe = bin_dir / "tools" / ("aarch64" if arch == "arm64" else arch) / "pandoc"
    if not exe.is_file():
        raise Blocked(f"找不到 Quarto 內附的 pandoc（{exe}）：把環境變數 QUARTO_PANDOC 設成 render 用的那一份")
    return str(exe)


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
