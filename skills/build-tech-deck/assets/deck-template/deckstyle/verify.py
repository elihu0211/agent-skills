"""過期檢查：交付的 .pptx 是不是由目前的規格、資料、品牌與引擎建出來的。

引擎的輸出可重現（同樣的輸入建出同樣的內容），所以重建一次、逐一比對壓縮檔裡的成員就能判定；不比壓縮檔本身，
成員的壓縮時間戳每次都不同。用字型量版面，比對要在建置交付檔的同一套字型與鎖定依賴下做。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

__all__ = ["differences", "stale_reason"]

SHOWN = 3  # 原因裡列出的成員數上限


def differences(built: Path, delivered: Path) -> list[str]:
    """兩份 .pptx 內容不同的成員名稱（含只在其中一份的），依名稱排序。"""
    with zipfile.ZipFile(built) as a, zipfile.ZipFile(delivered) as b:
        ours, theirs = set(a.namelist()), set(b.namelist())
        return sorted((ours ^ theirs) | {n for n in ours & theirs if a.read(n) != b.read(n)})


def stale_reason(built: Path, delivered: Path) -> str | None:
    """`delivered` 與剛建出的 `built` 不一致的原因；一致回傳 None。"""
    if not delivered.is_file():
        return "沒有這份簡報"
    if not zipfile.is_zipfile(delivered):
        return "不是 .pptx"
    found = differences(built, delivered)
    if not found:
        return None
    more = "…" if len(found) > SHOWN else ""
    return f"不是由目前的規格與引擎建出（{len(found)} 個部分不同：{'、'.join(found[:SHOWN])}{more}）"
