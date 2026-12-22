"""寫進檔案的整數單位：英吋與點 → EMU，形狀調整值 → 十萬分之一，一律四捨五入。

引擎的長度一律從這裡取，不用 `pptx.util` 的同名類別：它以 `int()` 截斷，剛好落在整數上的長度只要帶一點浮點誤差就少
1 EMU（1.75 - 0.20 得 1417320，同值的 1.75 - 0.12 - 0.08 得 1417319）。算式重排後畫面沒變、檔案卻不同，
版控裡的簡報就全被 `verify.stale_reason` 判成過期。
"""

from __future__ import annotations

from typing import Self

from pptx.util import Length

__all__ = ["Inches", "Pt", "adjustment"]

_EMU_PER_INCH = 914400
_EMU_PER_PT = 12700
_ADJ_SCALE = 100_000


class Inches(Length):
    """英吋。"""

    def __new__(cls, inches: float) -> Self:
        return super().__new__(cls, round(inches * _EMU_PER_INCH))


class Pt(Length):
    """點（1/72 英吋）。"""

    def __new__(cls, points: float) -> Self:
        return super().__new__(cls, round(points * _EMU_PER_PT))


def adjustment(ratio: float) -> float:
    """形狀調整值（圓角、箭頭頭部等，對短邊的比例）：指派給 `shape.adjustments[i]` 後寫進檔案的是四捨五入的整數。

    python-pptx 寫檔時自己乘十萬再截斷，所以多給半格，截斷後剛好落在四捨五入的值。
    """
    return (round(ratio * _ADJ_SCALE) + 0.5) / _ADJ_SCALE
