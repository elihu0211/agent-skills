"""層帶模式與命令列：範例都通過、溢字擋下、畫布自動放寬、規格錯誤逐條回報、--svg 是合法 XML、目錄與多檔的探索與結束碼。"""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import layered
import pytest
from conftest import EXAMPLES, run_draw, write_spec
from design import DESIGN

OVERFLOW = """\
title: 溢字測試
bands:
  - color: blue
    name: 一層
    boxes:
      - [這個方塊的標題故意寫得非常非常非常非常非常非常長，長到畫布放到最寬也一定放不下]
      - [短]
      - [短]
      - [短]
"""


@pytest.mark.parametrize("spec", sorted(EXAMPLES.glob("*.yml")), ids=lambda p: p.stem)
def test_examples_pass(capsys, spec):
    assert run_draw(capsys, spec, "--check")[0] == 0


def test_overflow_blocks_with_room_at_the_widest_canvas(capsys, tmp_path):
    """引擎已放寬到最寬才擋下，訊息裡的可用寬度要是最寬時的（不是起始寬度 2000 的）。"""
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "o.yml", OVERFLOW), "--check", "--json")
    assert rc == 1 and not record["ok"] and {i["rule"] for i in record["issues"]} == {"overflow"}
    grid = layered.Grid.of(3000, 1)
    room = grid.box_w(4) - DESIGN.box.inset
    assert record["size"][0] == 3000 and f"可用 {room:.0f}px" in record["issues"][0]["message"]


def test_canvas_widens_until_text_fits(capsys, tmp_path):
    wide = OVERFLOW.replace("這個方塊的標題故意寫得非常非常非常非常非常非常長，長到畫布放到最寬也一定放不下",
                            "這個方塊的標題比預設寬度能放的長一些")
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "w.yml", wide), "--check", "--json")
    w, _ = record["size"]
    assert rc == 0 and 2000 < w <= 3000 and w % 100 == 0
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "n.yml", "width: 2000\n" + wide), "--check", "--json")
    assert rc == 1
    assert [(i["rule"], i["where"], i["message"]) for i in record["issues"]] == [
        ("schema", "width", "畫布寬由引擎算，刪掉 width")]


def test_schema_errors_point_at_each_place(capsys, tmp_path):
    spec = """\
title: 規格錯誤測試
columns:
  - {title: 甲}
  - {title: 乙}
bands:
  - color: pink
    name: 一層
    cells:
      - - [甲一]
  - color: gray
    name: 二層
    cells:
      - - [一, 二, 三, 四]
      - - [乙二]
    bridge: 最後一層不能有說明框
"""
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "s.yml", spec), "--check", "--json")
    assert rc == 1 and {i["rule"] for i in record["issues"]} == {"schema"}
    wheres = {i["where"] for i in record["issues"]}
    assert {"bands[1].color", "bands[1].cells", "bands[2].cells[1][1]", "bands[2].bridge"} <= wheres


def test_svg_is_valid_xml(capsys, tmp_path):
    run_draw(capsys, EXAMPLES / "lakehouse-bands.yml", "--check", "--svg", tmp_path / "web.svg")
    ET.parse(tmp_path / "web.svg")


def _repo(tmp_path):
    repo = tmp_path / "repo"
    for d in ("docs/sub", ".agents", "node_modules"):
        (repo / d).mkdir(parents=True)
    shutil.copy(EXAMPLES / "lakehouse-bands.yml", repo / "docs" / "ok.yml")
    shutil.copy(EXAMPLES / "http2-http3-columns.yml", repo / "docs" / "sub" / "ok-too.yaml")
    bad = "title: 壞色票\nbands:\n  - {color: pink, name: 一層, boxes: [[甲]]}\n"
    for rel in ("docs/sub/bad.yml", ".agents/hidden.yml", "node_modules/vendored.yml"):
        (repo / rel).write_text(bad, encoding="utf-8")
    (repo / "docs" / "broken.yml").write_text("title: 語法錯誤\nbands:\n  - {color: blue\n", encoding="utf-8")
    (repo / "docs" / "deck.yml").write_text("slides:\n  - title: 簡報規格不是分層圖\n", encoding="utf-8")
    (repo / "docs" / "template.yml").write_text("name: {{ 樣板 }}: x\n", encoding="utf-8")
    return repo


def test_directory_finds_specs_including_broken_ones(capsys, tmp_path):
    repo = _repo(tmp_path)
    rc, records, _ = run_draw(capsys, "--check", "--json", repo)
    got = {Path(r["spec"]).relative_to(repo).as_posix(): r["ok"] for r in records}
    assert rc == 1
    assert got == {"docs/ok.yml": True, "docs/sub/ok-too.yaml": True, "docs/sub/bad.yml": False, "docs/broken.yml": False}
    (repo / "docs" / "sub" / "bad.yml").unlink()
    (repo / "docs" / "broken.yml").unlink()
    assert run_draw(capsys, "--check", repo)[0] == 0


def test_empty_directory_passes_with_note(capsys, tmp_path):
    rc, _, err = run_draw(capsys, "--check", tmp_path)
    assert rc == 0 and "沒有找到分層圖規格" in err


def test_usage_and_missing_files_exit_2(capsys, tmp_path):
    repo = _repo(tmp_path)
    with pytest.raises(SystemExit) as e:
        run_draw(capsys, "-o", tmp_path / "x.png", repo)
    assert e.value.code == 2
    assert run_draw(capsys, "--check", repo / "docs" / "ok.yml", tmp_path / "nope.yml")[0] == 2
    with pytest.raises(SystemExit) as e:
        run_draw(capsys, "--verify-png", repo)
    assert e.value.code == 2


def test_environment_errors_are_json_records(capsys, tmp_path):
    """--json 時，讀不到檔這類執行環境問題也要有一行可解析的記錄，呼叫端才分得出不是規格錯。"""
    rc, (record,), err = run_draw(capsys, "--check", "--json", tmp_path / "nope.yml")
    assert rc == 2 and record["ok"] is False and "讀不到規格檔" in record["error"] and "nope.yml" in record["spec"]
    assert "讀不到規格檔" in err
