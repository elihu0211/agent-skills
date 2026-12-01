"""原生圖表的資料：同樣的輸入寫出同樣的位元組，交付簡報的過期檢查（verify.py）才比得出真正的改動。

兩個會讓每次建置都不同的來源：XlsxWriter 把建檔時間寫進內嵌活頁簿；平行運算算出的值（如模型指標）末位每次可能
不同，而圖表 XML 與活頁簿照寫完整的浮點位數。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from pptx.chart.data import CategoryChartData
from pptx.chart.xlsx import CategoryWorkbookWriter

__all__ = ["StableChartData", "stable"]

WORKBOOK_DATE = datetime(2000, 1, 1)  # 固定值，不代表任何事
DIGITS = 12  # 有效位數：遠多於任何圖表顯示得出的位數，又吃得掉浮點末位的抖動


def stable(value: float) -> float:
    """圖表用的值：取固定的有效位數。"""
    return float(f"{value:.{DIGITS}g}")


class _StableWorkbookWriter(CategoryWorkbookWriter):
    @contextmanager
    def _open_worksheet(self, xlsx_file: Any) -> Iterator[tuple[Any, Any]]:
        with super()._open_worksheet(xlsx_file) as (workbook, worksheet):
            workbook.set_properties({"created": WORKBOOK_DATE})
            yield workbook, worksheet


class StableChartData(CategoryChartData):
    """內嵌活頁簿不帶建檔當下時間的 `CategoryChartData`。"""

    @property
    def xlsx_blob(self) -> bytes:
        return _StableWorkbookWriter(self).xlsx_blob
