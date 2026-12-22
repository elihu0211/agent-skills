"""寫進檔案的整數單位：同一個長度或比例不論用哪種算式得出，結果都一樣；引擎只從 `units` 取換算。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE

from deckstyle import units
from deckstyle.units import Inches, Pt, adjustment


@pytest.mark.parametrize(
    ("written", "same_length"),
    [
        (1.75 - 0.20, 1.75 - 0.12 - 0.08),  # 泳道的角色欄：改寫算式後曾差 1 EMU
        (0.3, 0.1 + 0.2),
        (0.7, 0.8 - 0.1),
    ],
)
def test_equal_lengths_give_the_same_emu(written: float, same_length: float) -> None:
    assert written != same_length  # 浮點值真的不同，這項測試才有意義
    assert Inches(written) == Inches(same_length)


def test_design_grid_lengths_are_exact() -> None:
    """設計參數以 0.01 吋、0.1 點為單位，換算後要剛好是整數倍，不因浮點誤差少 1。"""
    assert [int(Inches(i / 100)) for i in range(1500)] == [i * 9144 for i in range(1500)]
    assert [int(Pt(i / 10)) for i in range(1000)] == [i * 1270 for i in range(1000)]


def test_adjustments_are_rounded_in_the_file() -> None:
    """調整值寫進檔案的整數是四捨五入的結果：0.58 乘十萬是 57999.99…，截斷會少 1。"""
    slide = Presentation().slides.add_slide(Presentation().slide_layouts[6])
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 0, 0, Inches(1), Inches(1))
    for ratio, written in ((0.58, 58000), (0.3, 30000), (0.1 + 0.2, 30000), (0.0, 0), (0.5, 50000)):
        shape.adjustments[0] = adjustment(ratio)
        assert shape._element.xpath(".//a:gd/@fmla") == [f"val {written}"]


def test_every_shape_adjustment_goes_through_units() -> None:
    src = Path(units.__file__).parent
    direct = [
        f"{p.name}: {line.strip()}"
        for p in src.rglob("*.py")
        for line in p.read_text(encoding="utf-8").splitlines()
        if re.search(r"\.adjustments\[\d+\] = (?!adjustment\()", line)
    ]
    assert direct == []


def test_engine_takes_its_lengths_from_units() -> None:
    """`pptx.util` 的 `Inches`、`Pt` 會截斷；引擎原始碼只有 `units` 能碰 `pptx.util` 的換算。"""
    src = Path(units.__file__).parent
    imports = {
        p.name: set(re.findall(r"\w+", m[1]))
        for p in src.rglob("*.py")
        if p.name != "units.py"
        and (m := re.search(r"^from pptx\.util import (.+)$", p.read_text(encoding="utf-8"), re.MULTILINE))
    }
    assert {name: found - {"Emu", "Length"} for name, found in imports.items() if found - {"Emu", "Length"}} == {}
