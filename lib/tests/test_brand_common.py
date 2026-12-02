"""brand_common 的字型組拆法：依位置，與 build-quarto-docs 的 PDF 濾鏡（brand-latex.lua 的 split）同一條規則。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import brand_common as bc  # noqa: E402


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Noto Sans, Noto Sans CJK TC", ("Noto Sans", "Noto Sans CJK TC")),
        ({"family": "'Source Sans 3', \"Noto Sans CJK TC\""}, ("Source Sans 3", "Noto Sans CJK TC")),
        ("Noto Sans CJK TC", ("Noto Sans CJK TC", "Noto Sans CJK TC")),  # 只寫一個就兩者都用它
        ("Noto Sans CJK TC, Inter", ("Noto Sans CJK TC", "Inter")),  # 不從名稱猜哪個是中文
        ("Inter, Roboto, Source Han Sans TC", ("Inter", "Roboto")),  # 第三個以後不用
        ("sans-serif, Georgia, serif", ("Georgia", "Georgia")),  # 通用家族不是字型
        ("serif", ("", "")),
        (None, ("", "")),
    ],
)
def test_font_stack_splits_by_position(value: object, expected: tuple[str, str]) -> None:
    assert bc.split_latin_cjk(bc.parse_font_stack(value)) == expected
