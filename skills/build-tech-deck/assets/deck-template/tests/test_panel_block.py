"""`panel`：並排分組面板的寬度比例、規格錯誤與放不下時的停法。"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.util import Emu

from deckstyle import outline
from deckstyle.spec import SpecError, validate
from deckstyle.theme import Theme

Build = Callable[..., Path]

PANELS = {
    "panels": [
        {"title": "左組", "weight": 2, "items": [{"title": "甲", "body": "說明"}, {"title": "乙"}]},
        {"title": "右組", "kind": "amber", "items": [{"title": "丙", "body": "說明"}]},
    ]
}


def _spec(kw: dict[str, Any] | None = None) -> dict[str, Any]:
    return one_slide([("panel", copy.deepcopy(kw or PANELS))])


def test_weight_sets_relative_widths(build_spec: Build, theme: Theme) -> None:
    slide = list(Presentation(str(build_spec(_spec()))).slides)[1]
    titles = {
        sh.text_frame.text: sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text in ("左組", "右組")
    }
    left, right = (Emu(titles[k].width).inches for k in ("左組", "右組"))
    assert (left + 0.36) / (right + 0.36) == pytest.approx(2.0, abs=0.02)  # 標題寬 ＝ 面板寬 − 兩側內距 0.18
    assert Emu(titles["左組"].left).inches > theme.layout.left  # 標題縮在外框內


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda kw: kw["panels"][0].update(weight=0), "weight 須為正數"),
        (lambda kw: kw["panels"][0].update(weight="寬"), "weight 須為正數"),
        (lambda kw: kw["panels"][0].update(items=[]), "items 不可為空"),
        (lambda kw: kw["panels"][1].update(kind="紫"), "不是合法的 kind"),
        (lambda kw: kw["panels"][1].update(色="紫"), "未知欄位"),
    ],
)
def test_spec_errors(edit: Callable[[dict[str, Any]], Any], message: str) -> None:
    kw = copy.deepcopy(PANELS)
    edit(kw)
    with pytest.raises(SpecError, match=message):
        validate(_spec(kw))


def test_panel_title_too_wide_stops_the_build(build_spec: Build) -> None:
    kw = copy.deepcopy(PANELS)
    kw["panels"][1]["title"] = "這是一個非常非常非常非常非常長的面板標題"
    with pytest.raises(SpecError, match="面板標題"):
        build_spec(_spec(kw))


def test_outline_lists_each_panel() -> None:
    text = outline.export(_spec())
    assert "**左組**" in text and "**丙**" in text
