"""`fold_timeline`：條的位置由天數換算、規格寫錯就停、放不下就說出改法。"""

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

FOLD = {
    "segments": [{"label": f"第 {i} 段", "days": 40} for i in range(1, 5)],
    "folds": [
        {"label": "第 1 次", "learn": 1, "gap": 5, "exam": 30, "rest": 5},
        {"label": "第 2 次", "learn": 2, "gap": 5, "exam": 30, "rest": 5},
    ],
}


def _spec(**edit: Any) -> dict[str, Any]:
    kw = copy.deepcopy(FOLD)
    kw.update(edit)
    return one_slide([("fold_timeline", kw)])


def test_bars_sit_where_the_days_say(build_spec: Build, theme: Theme) -> None:
    slide = list(Presentation(str(build_spec(_spec()))).slides)[1]
    exams = sorted(
        (sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text == "考 30 天"), key=lambda s: s.top
    )
    cells = {
        sh.text_frame.text: sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.startswith("第 ")
    }
    x0 = Emu(cells["第 1 段"].left).inches
    seg_w = Emu(cells["第 1 段"].width).inches
    assert len(exams) == 2
    # 第 1 次考第 2 段起點，第 2 次考第 3 段起點：差一段的寬
    assert Emu(exams[1].left - exams[0].left).inches == pytest.approx(seg_w, abs=0.02)
    assert Emu(exams[0].left).inches == pytest.approx(x0 + seg_w, abs=0.02)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        ({"segments": [{"label": "唯一", "days": 40}]}, "至少兩段"),
        ({"folds": [{"label": "甲", "learn": 4, "exam": 10}]}, "learn 須為 1 到 3"),
        ({"folds": [{"label": "甲", "learn": 1, "exam": 0}]}, "exam 須為正整數"),
        ({"folds": [{"label": "甲", "learn": 1, "exam": 10, "gap": 40}]}, "學習條不見了"),
        ({"folds": [{"label": "甲", "learn": 1, "exam": 38, "rest": 5}]}, "超過考試段"),
        ({"folds": [{"label": "甲", "learn": 1, "exam": 10}, {"label": "甲", "learn": 2, "exam": 10}]}, "名稱重複"),
        ({"segments": [{"label": "甲", "days": 0}, {"label": "乙", "days": 5}]}, "days 須為正整數"),
        ({"unit": 5}, "unit 須為字串"),
    ],
)
def test_spec_errors(edit: dict[str, Any], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        validate(_spec(**edit))


def test_text_too_wide_for_its_bar_stops_the_build(build_spec: Build) -> None:
    long = {"label": "第 1 次", "learn": 1, "exam": 2}
    with pytest.raises(SpecError, match="條上的字"):
        build_spec(_spec(folds=[long]))


def test_outline_lists_segments_and_folds() -> None:
    text = outline.export(_spec())
    assert "第 4 段" in text and "學前幾段" in text


def test_caption_sits_right_of_its_bar_and_too_long_stops_the_build(build_spec: Build) -> None:
    folds = copy.deepcopy(FOLD["folds"])
    folds[0]["caption"] = "為什麼分 5 次"
    slide = list(Presentation(str(build_spec(_spec(folds=folds)))).slides)[1]
    cap = next(sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text == "為什麼分 5 次")
    exam = next(sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text == "考 30 天")
    assert cap.left > exam.left + exam.width
    folds[0]["caption"] = "很長的說明" * 20
    with pytest.raises(SpecError, match="caption"):
        build_spec(_spec(folds=folds))
    assert "為什麼分 5 次" in outline.export(_spec(folds=[{**FOLD["folds"][0], "caption": "為什麼分 5 次"}]))


def test_segment_start_shows_before_days_and_outline_lists_it(build_spec: Build) -> None:
    segs = copy.deepcopy(FOLD["segments"])
    segs[1]["start"] = "02-13"
    slide = list(Presentation(str(build_spec(_spec(segments=segs)))).slides)[1]
    assert any(sh.has_text_frame and sh.text_frame.text == "02-13 起｜40 天" for sh in slide.shapes)
    assert "02-13" in outline.export(_spec(segments=segs))
    with pytest.raises(SpecError, match="start"):
        validate(_spec(segments=[{"label": "甲", "days": 5, "start": " "}, {"label": "乙", "days": 5}]))
