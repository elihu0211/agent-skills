"""找 TeX 引擎與 Quarto、跑子行程；找不到或跑不完都是執行環境問題（結束碼 2）。

各作業系統的標準安裝位置寫在 ../../assets/platforms.yml；找法（PATH → 資料檔列的目錄，Windows 照 PATHEXT 試副檔名）
是各技能共用的 `_machine`。
"""

from __future__ import annotations

import functools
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


@functools.cache
def tex_state(engine: str) -> str:
    """TeX 安裝的套件狀態。套件升降版（tlmgr、apt、TeX Live 換版）時引擎路徑與前置都不變，編譯結果卻可能
    不同、甚至編不過，所以量測快取要另外看它：kpathsea 的 ls-R 與 TeX Live 套件資料庫的大小與修改時間，
    套件管理器裝完都會重寫。兩者都找不到（或沒有 kpsewhich）回空字串。"""
    real = Path(engine).resolve()
    sibling = real.with_name("kpsewhich" + real.suffix)
    kpsewhich = str(sibling) if sibling.is_file() else find_tool("kpsewhich")
    if not kpsewhich:
        return ""
    try:
        files = run([kpsewhich, "-all", "ls-R"], Path(kpsewhich).parent, 60).stdout.splitlines()
        root = run([kpsewhich, "-var-value=TEXMFROOT"], Path(kpsewhich).parent, 60).stdout.strip()
    except EnvError:
        return ""
    if root:
        files.append(f"{root}/tlpkg/texlive.tlpdb")
    stats = ((f, Path(f).stat()) for f in files if Path(f).is_file())
    return "\n".join(f"{f}:{s.st_size}:{s.st_mtime_ns}" for f, s in stats)


def run(cmd: list[str], cwd: Path, timeout: int, env: dict | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, check=False, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        raise EnvError(f"{Path(cmd[0]).name} 超過 {timeout} 秒沒有結束（--timeout 可調）") from e
    except OSError as e:
        raise EnvError(f"無法執行 {cmd[0]}：{e}") from e
