"""找 TeX 引擎與 Quarto、跑子行程；找不到或跑不完都是執行環境問題（結束碼 2）。

各作業系統的標準安裝位置寫在 ../../assets/platforms.yml；找法（PATH → 資料檔列的目錄，Windows 照 PATHEXT 試副檔名）
是各技能共用的 `_machine`。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import _machine

PLATFORMS = Path(__file__).resolve().parents[2] / "assets" / "platforms.yml"


class EnvError(Exception):
    """執行環境問題：結束碼 2。"""


def homes() -> list[str]:
    """這個作業系統在 PATH 之外要找的目錄樣式。"""
    import yaml

    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))["homes"].get(_machine.system(), [])


def find_tool(name: str) -> str | None:
    """名稱或路徑；PATH 上找不到時，再找資料檔列的標準安裝位置。"""
    return _machine.find_tool([name], homes())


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
