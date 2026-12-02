"""YAML 讀取：安全載入，布林、整數與浮點照 YAML 1.2 核心結構。"""

from __future__ import annotations

import math

import pytest

from deckstyle import yamlio


@pytest.mark.parametrize("word", ["no", "No", "NO", "yes", "on", "off", "y", "n"])
def test_yaml_1_1_booleans_stay_strings(word: str) -> None:
    assert yamlio.loads(f"k: {word}\n") == {"k": word}


@pytest.mark.parametrize(("text", "value"), [("true", True), ("True", True), ("FALSE", False), ("false", False)])
def test_true_and_false_are_booleans(text: str, value: bool) -> None:
    assert yamlio.loads(f"k: {text}\n") == {"k": value}


def test_numbers_and_chinese_text_survive() -> None:
    assert yamlio.loads("a: 1.5\nb: 00 摘要 · Summary\nc: [1, 2]\n") == {
        "a": 1.5,
        "b": "00 摘要 · Summary",
        "c": [1, 2],
    }


@pytest.mark.parametrize("text", ["9:30", "1:20:30", "190:20:30.15", "1_000", "0b101", "+12_5.0"])
def test_yaml_1_1_numbers_stay_strings(text: str) -> None:
    """YAML 1.1 的六十進位、底線分隔與二進位不是 1.2 的數字：時刻 9:30 不會變成 570。"""
    assert yamlio.loads(f"k: {text}\n") == {"k": text}


@pytest.mark.parametrize(
    ("text", "value"),
    [("010", 10), ("-7", -7), ("0o17", 15), ("0x1F", 31), ("1e3", 1000.0), (".5", 0.5), ("-1.", -1.0)],
)
def test_yaml_1_2_numbers(text: str, value: float) -> None:
    """前導 0 是十進位（010 是 10，不是 YAML 1.1 的八進位 8）；八進位要寫 0o。"""
    loaded = yamlio.loads(f"k: {text}\n")["k"]
    assert loaded == value and type(loaded) is type(value)


def test_special_floats() -> None:
    data = yamlio.loads("a: .inf\nb: -.Inf\nc: .NaN\n")
    assert data["a"] == math.inf and data["b"] == -math.inf and math.isnan(data["c"])


def test_syntax_error_names_file_and_line() -> None:
    with pytest.raises(yamlio.YamlError, match=r"x\.yml:\d+"):
        yamlio.loads("a: 1\nb: [\n", "x.yml")


def test_unsafe_tags_are_rejected() -> None:
    with pytest.raises(yamlio.YamlError):
        yamlio.loads("k: !!python/object/apply:os.system ['echo hi']\n")
