"""佔位符供值：規格宣告 facts 時引擎自己填值，名稱對不上就停；沒宣告就原樣讀。"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import TEMPLATE

from deckstyle import cli, facts
from deckstyle.spec import SpecError


def test_fill_replaces_every_placeholder_and_leaves_flow_mappings() -> None:
    text = "共 {n} 台，{block: note} 不算佔位符"
    assert facts.fill(text, {"n": "5"}) == "共 5 台，{block: note} 不算佔位符"


@pytest.mark.parametrize(("values", "message"), [({}, "規格缺"), ({"n": "5", "m": "6"}, "規格沒用到")])
def test_fill_stops_when_names_do_not_match(values: dict[str, str], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        facts.fill("共 {n} 台", values)


def _deck(tmp_path: Path, facts_ref: str, body: str = "共 {machines} 台") -> Path:
    deck = tmp_path / "deck"
    deck.mkdir()
    spec = (TEMPLATE / "deck.yml").read_text(encoding="utf-8")
    first_title = spec.index("  title:", spec.index("slides:"))
    end = spec.index("\n", first_title)
    spec = spec[:first_title] + f"  title: {body}" + spec[end:]
    (deck / "deck.yml").write_text(f"facts: {facts_ref}\n" + spec, encoding="utf-8")
    return deck


def test_spec_declaring_a_facts_file_is_filled_before_parsing(tmp_path: Path) -> None:
    deck = _deck(tmp_path, "numbers.py:values")
    (deck / "numbers.py").write_text("def values():\n    return {'machines': '5'}\n", encoding="utf-8")
    spec, _ = cli.load_raw(deck)
    assert spec["slides"][0]["title"] == "共 5 台"


def test_facts_can_name_an_importable_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = tmp_path / "site"
    pkg.mkdir()
    (pkg / "deckfacts_demo.py").write_text("def values():\n    return {'machines': '7'}\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(pkg))
    spec, _ = cli.load_raw(_deck(tmp_path, "deckfacts_demo:values"))
    assert spec["slides"][0]["title"] == "共 7 台"


@pytest.mark.parametrize(
    ("ref", "message"),
    [("no_colon", "模組:函式"), ("missing.py:values", "不存在"), ("numbers.py:nope", "找不到函式")],
)
def test_bad_facts_reference_names_the_problem(tmp_path: Path, ref: str, message: str) -> None:
    deck = _deck(tmp_path, ref)
    (deck / "numbers.py").write_text("def values():\n    return {'machines': '5'}\n", encoding="utf-8")
    with pytest.raises(SpecError, match=message):
        cli.load_raw(deck)


def test_spec_without_facts_is_read_as_is(tmp_path: Path) -> None:
    deck = tmp_path / "deck"
    deck.mkdir()
    (deck / "deck.yml").write_text((TEMPLATE / "deck.yml").read_text(encoding="utf-8"), encoding="utf-8")
    spec, _ = cli.load_raw(deck)
    assert "facts" not in spec
