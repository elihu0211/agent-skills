"""設計參數 design.yml 的載入與驗證：預設值合格；各種不合規格都被擋下並指出位置。"""

from __future__ import annotations

import re
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

import pytest

from deckstyle import design, yamlio


def _data() -> dict[str, Any]:
    return yamlio.load(design.DESIGN_PATH)


def test_default_design_loads() -> None:
    d = design.load()
    assert d.layout.width == pytest.approx(d.layout.right - d.layout.left)
    assert d.page.footer is True


def test_kebab_keys_become_snake_fields() -> None:
    d = design.load()
    assert d.layout.slide_w == 13.333
    assert d.geometry.radius_pt == 1.5
    assert d.frame.cover_subtitle_w == 5.83


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda d: d.update(schema=2), "schema"),
        (lambda d: d.update(extra={}), "未知的區段"),
        (lambda d: d.pop("layout"), "layout"),
        (lambda d: d["layout"].update(left=13.0), "left < right"),
        (lambda d: d["layout"].update(bottom=7.2), "footer-text"),
        (lambda d: d["layout"].update(**{"side-w": 11.5}), "side-w"),
        (lambda d: d["layout"].pop("gap"), "缺 gap"),
        (lambda d: d["type"].update(extra=1), "未知 extra"),
        (lambda d: d["type"].update(**{"slide-title": -1}), "正數"),
        (lambda d: d["page"].update(transition="spin"), "transition"),
        (lambda d: d["page"].update(footer="yes"), "true 或 false"),
        (lambda d: d["lint"].update(safety=1.5), "safety"),
        (lambda d: d["frame"].pop("ref-y"), "缺 ref_y"),
        (lambda d: d["frame"].update(**{"title-h": 1.2}), "layout 的 top"),
        (lambda d: d["frame"].update(**{"accent-y": 3.95}), "未知 accent_y"),
        (lambda d: d["page"].update(rules=False), "未知 rules"),
        (lambda d: d["lint"].update(**{"single-line": 1.2}), "single-line"),
        (lambda d: d.pop("blocks"), "缺少 blocks"),
        (lambda d: d["blocks"].update(cards=[16]), r"blocks cards：須為對應表"),
        (lambda d: d["blocks"]["cards"].update(title=["md", -1]), r"blocks cards\.title 須為字級表的階名"),
        (lambda d: d["blocks"]["banner"].update(title="大"), r"blocks banner\.title 須為字級表的階名"),
        (lambda d: d.pop("cover"), "缺少 cover 表"),
        (lambda d: d["flowchart"].pop("rank"), "flowchart：缺 rank"),
        (lambda d: d["table"].update(**{"big-row-h": "大"}), "table big_row_h 須為正數"),
        (lambda d: d["gaps"].update(**{"notes-min": 0.5}), r"gaps：notes-min（0\.5）須不大於 notes（0\.34）"),
        (lambda d: d["box"].update(**{"air-min": 0.4}), "box：air-min"),
        (lambda d: d["formula"].update(**{"pad-y-min": 0.2}), "formula：pad-y-min"),
        (lambda d: d["cover"].update(**{"gap-min": 0.6}), "cover：gap-min"),
        (lambda d: d["cover"].update(**{"map-gap-min": 0.2}), "cover：map-gap-min"),
        (lambda d: d["plot"].update(**{"row-min-h": 9}), "plot：row-min-h"),
        (lambda d: d["plot"].update(**{"actual-frac": 1.2}), "actual-frac"),
    ],
)
def test_invalid_design_is_rejected(edit: Any, message: str) -> None:
    data = _data()
    edit(data)
    with pytest.raises(design.DesignError, match=message):
        design.parse(data)


def test_every_parameter_is_used_by_the_engine() -> None:
    """改了沒有效果的參數比沒有參數更糟：每個欄位都要有程式讀它。"""
    engine = Path(design.__file__).parent
    code = "\n".join(p.read_text(encoding="utf-8") for p in engine.rglob("*.py") if p.name != "design.py")
    d = design.load()
    sections = [getattr(d, f.name) for f in fields(d)]
    names = {f"{type(s).__name__}.{f.name}" for s in sections if is_dataclass(s) for f in fields(s)}
    assert [n for n in sorted(names) if not re.search(rf"[._\"]{n.split('.')[1]}\b", code)] == []


def test_top_level_must_be_a_mapping() -> None:
    with pytest.raises(design.DesignError, match="對應表"):
        design.parse([])


def test_load_accepts_another_file(tmp_path: Path) -> None:
    text = design.DESIGN_PATH.read_text(encoding="utf-8").replace("gap: 0.18", "gap: 0.25")
    path = tmp_path / "design.yml"
    path.write_text(text, encoding="utf-8")
    assert design.load(path).layout.gap == 0.25


def test_block_sizes_come_in_tiers() -> None:
    """區塊字級可分階：清單依項目多寡取第幾階，單一個數就不分階。"""
    d = design.load()
    assert d.size("cards", "body", 0) > d.size("cards", "body", 1)
    assert d.size("banner", "title") == d.size("banner", "title", 1)
