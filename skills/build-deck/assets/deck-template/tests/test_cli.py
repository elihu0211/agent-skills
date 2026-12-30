"""命令列：new、build、lint、outline、inspect、schema、template、theme 的結束碼與產出。"""

from __future__ import annotations

import io
import math
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import TEMPLATE, one_slide, write
from pptx import Presentation

from deckstyle import cli, outline
from deckstyle.blocks import REGISTRY
from deckstyle.chartdata import stable
from deckstyle.verify import differences

AUTHOR = "author:\n  - name: 作者甲\n    affiliation: 範例單位\n"


def _deck(path: Path, spec: dict[str, Any]) -> Path:
    """把內部形狀的規格寫成使用者看到的 deck.yml（kebab-case）。"""

    def kebab(v: Any) -> Any:
        if isinstance(v, dict):
            return {str(k).replace("_", "-"): kebab(x) for k, x in v.items()}
        return [kebab(x) for x in v] if isinstance(v, list) else v

    return write(
        path / "deck.yml" if path.suffix != ".yml" else path,
        yaml.safe_dump(kebab(spec), allow_unicode=True, sort_keys=False),
    )


@pytest.fixture
def project(repo: Path) -> Path:
    """有品牌與專案層作者的假專案。"""
    write(repo / "_quarto.yml", AUTHOR)
    return repo


def test_new_copies_template_and_builds(project: Path) -> None:
    dest = project / "deck"
    assert cli.main(["new", str(dest)]) == 0
    assert (dest / "deck.yml").is_file()
    assert (dest / "screens" / "sample.png").is_file()
    assert cli.main(["build", str(dest)]) == 0  # 傳目錄即可
    built = dest / "_output" / "scan-proposal-demo.pptx"
    assert built.is_file()
    cover = Presentation(str(built)).slides[0]
    assert "作者甲\n範例單位" in {sh.text_frame.text for sh in cover.shapes if sh.has_text_frame}


def test_new_refuses_to_overwrite(project: Path) -> None:
    cli.main(["new", str(project / "d")])
    assert cli.main(["new", str(project / "d")]) == 2
    assert cli.main(["new", str(project / "d"), "--force"]) == 0


def test_build_returns_1_when_lint_fails(project: Path) -> None:
    spec = one_slide([("note", {"lines": ["呼叫 load_data 函式"]})])
    path = _deck(project / "d", spec)
    out = project / "o.pptx"
    assert cli.main(["build", str(path), "-o", str(out)]) == 1
    assert out.is_file()  # lint 失敗仍留下 pptx 供檢視
    assert cli.main(["build", str(path), "-o", str(out), "--no-lint"]) == 0


def test_check_passes_on_a_fresh_deck_and_writes_nothing(project: Path) -> None:
    path = _deck(project / "d", one_slide([("note", {"lines": ["第一版"]})]))
    out = project / "o.pptx"
    assert cli.main(["build", str(path), "-o", str(out)]) == 0
    before = out.read_bytes()
    assert cli.main(["build", str(path), "-o", str(out), "--check"]) == 0
    assert out.read_bytes() == before


def test_check_fails_when_the_spec_moved_on(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = project / "o.pptx"
    old = _deck(project / "a", one_slide([("note", {"lines": ["第一版"]})]))
    assert cli.main(["build", str(old), "-o", str(out)]) == 0
    new = _deck(project / "b", one_slide([("note", {"lines": ["第二版"]})]))
    before = out.read_bytes()
    assert cli.main(["build", str(new), "-o", str(out), "--check"]) == 1
    assert "不是由目前的規格與引擎建出" in capsys.readouterr().err
    assert out.read_bytes() == before


def test_check_fails_when_the_deck_was_never_built(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _deck(project / "d", one_slide([("note", {"lines": ["x"]})]))
    assert cli.main(["build", str(path), "-o", str(project / "none.pptx"), "--check"]) == 1
    assert "沒有這份簡報" in capsys.readouterr().err
    assert not (project / "none.pptx").exists()


def _chart(value: float) -> list[tuple[str, dict[str, Any]]]:
    return [("chart", {"categories": ["甲", "乙"], "series": [{"name": "誤差", "values": [value, 2.5]}]})]


def test_stable_absorbs_last_digit_jitter_and_keeps_real_changes() -> None:
    value = 290.21240590350476
    assert stable(value) == stable(math.nextafter(value, math.inf))
    assert stable(value) != stable(value + 1e-6)


def test_charts_build_identically_across_time_and_float_jitter(project: Path) -> None:
    """過期檢查比的是內容：含原生圖表的簡報隔一秒、值的末位抖動後重建，也要一模一樣。"""
    value = 472.4857305705062
    first, second = project / "first.pptx", project / "second.pptx"
    assert cli.main(["build", str(_deck(project / "a", one_slide(_chart(value)))), "-o", str(first)]) == 0
    time.sleep(1.1)  # 活頁簿的建檔時間精度是秒
    again = _deck(project / "b", one_slide(_chart(math.nextafter(value, math.inf))))
    assert cli.main(["build", str(again), "-o", str(second)]) == 0
    assert differences(first, second) == []


def test_embedded_chart_workbook_stays_editable(project: Path) -> None:
    out = project / "o.pptx"
    assert cli.main(["build", str(_deck(project / "d", one_slide(_chart(1.0)))), "-o", str(out)]) == 0
    with zipfile.ZipFile(out) as deck:
        name = next(n for n in deck.namelist() if n.endswith(".xlsx"))
        with zipfile.ZipFile(io.BytesIO(deck.read(name))) as book:
            assert "xl/worksheets/sheet1.xml" in book.namelist()
            assert "2000-01-01T00:00:00Z" in book.read("docProps/core.xml").decode("utf-8")


def test_build_uses_spec_deny_list(project: Path) -> None:
    spec = one_slide([("note", {"lines": ["連到 shop-api 服務"]})])
    assert cli.main(["build", str(_deck(project / "a", spec)), "-o", str(project / "a.pptx")]) == 0
    spec["lint"] = {"deny": ["shop-api"]}
    assert cli.main(["build", str(_deck(project / "b", spec)), "-o", str(project / "b.pptx")]) == 1


def test_build_uses_the_layered_deny_list(project: Path) -> None:
    write(project / "_quarto.yml", AUTHOR + "lint:\n  deny: [shop-api]\n")
    spec = one_slide([("note", {"lines": ["連到 shop-api 服務"]})])
    del spec["author"]
    assert cli.main(["build", str(_deck(project / "d", spec)), "-o", str(project / "o.pptx")]) == 1


def test_build_reports_spec_errors(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    spec = one_slide([("note", {})])
    assert cli.main(["build", str(_deck(project / "d", spec)), "-o", str(project / "o.pptx")]) == 1
    err = capsys.readouterr().err
    assert "規格有誤" in err and "從封面算起" in err
    assert "schema spec" not in err, "不帶 -o 會把整份 JSON Schema 印出來"


def test_build_without_brand_says_where_to_put_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".git").mkdir()
    spec = one_slide([("note", {"lines": ["x"]})])
    assert cli.main(["build", str(_deck(tmp_path / "d", spec))]) == 1
    assert "_brand.yml" in capsys.readouterr().err


def test_build_missing_spec(tmp_path: Path) -> None:
    assert cli.main(["build", str(tmp_path / "none.yml")]) == 2


def test_find_spec_accepts_both_yaml_extensions(tmp_path: Path) -> None:
    with pytest.raises(cli.CliError, match="沒有規格檔"):
        cli.find_spec(tmp_path)
    write(tmp_path / "deck.yaml", "title: x\n")
    assert cli.find_spec(tmp_path).name == "deck.yaml"
    write(tmp_path / "deck.yml", "title: x\n")
    assert cli.find_spec(tmp_path).name == "deck.yml"


def test_broken_yaml_names_file_and_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tmp_path / "deck.yml", "title: [\n")
    assert cli.main(["build", str(tmp_path)]) == 1  # 規格內容錯誤：hook 以結束碼 1 才擋下，2 只提醒
    assert "deck.yml" in capsys.readouterr().err


def test_missing_image_is_a_spec_error_naming_the_page(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    spec = one_slide([("shots", {"items": [{"image": "screens/not-there.png", "title": "缺圖"}]})])
    assert cli.main(["build", str(_deck(project / "d", spec))]) == 1
    err = capsys.readouterr().err
    assert "第 2 頁" in err and "not-there" in err


def test_non_mapping_deck_is_rejected(tmp_path: Path) -> None:
    write(tmp_path / "deck.yml", "- a\n")
    assert cli.main(["build", str(tmp_path)]) == 1


def test_default_output_name_follows_output_file(project: Path) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["output_file"] = "D02_期末簡報_v1.0"
    deck = project / "deck"
    _deck(deck, spec)
    assert cli.main(["build", str(deck)]) == 0
    assert (deck / "_output" / "D02_期末簡報_v1.0.pptx").is_file()


def test_output_stays_next_to_the_deck_without_output_dir(project: Path) -> None:
    """沒設 output-dir 時維持舊預設：輸出緊鄰簡報來源，套件不需要知道專案結構。"""
    deck = project / "slides" / "d"
    _deck(deck, one_slide([("note", {"lines": ["x"]})]))
    assert cli.main(["build", str(deck)]) == 0
    assert (deck / "_output" / "d.pptx").is_file()


def test_output_mirrors_to_the_project_root_when_output_dir_is_set(project: Path) -> None:
    """專案層 _quarto.yml 設 output-dir 後，簡報輸出鏡射到專案根（與 Quarto 文件的 _output/ 同一慣例）。

    `output-dir` 寫在 `project:` 底下，是 Quarto 官方格式、也是真實專案唯一會出現的寫法
    （不是最上層鍵）；最上層的寫法另有 test_config.py 的 test_output_dir_top_level_overrides_the_project_nesting 測。
    """
    write(project / "_quarto.yml", AUTHOR + "project:\n  output-dir: _output\n")
    deck = project / "slides" / "d"
    _deck(deck, one_slide([("note", {"lines": ["x"]})]))
    assert cli.main(["build", str(deck)]) == 0
    assert (project / "_output" / "slides" / "d" / "d.pptx").is_file()
    assert not (deck / "_output").exists()


def test_explicit_output_path_overrides_output_dir(project: Path) -> None:
    write(project / "_quarto.yml", AUTHOR + "project:\n  output-dir: _output\n")
    deck = project / "slides" / "d"
    _deck(deck, one_slide([("note", {"lines": ["x"]})]))
    out = project / "elsewhere.pptx"
    assert cli.main(["build", str(deck), "-o", str(out)]) == 0
    assert out.is_file()


def test_kebab_keys_in_deck_yml_reach_the_engine(project: Path) -> None:
    """使用者寫 kebab-case（short-title、arch-graph、col-w），引擎內部用 snake_case，兩邊接得起來。"""
    write(
        project / "d" / "deck.yml",
        """
title: 題名
subtitle: 副題
category: 分類
short-title: 短名
slides:
  - title: 一頁
    blocks:
      - block: table
        col-w: [1, 1]
        rows: [[欄一, 欄二], [甲, [乙, green]]]
      - block: arch-graph
        nodes:
          - {id: a, col: 0, row: 0, title: A}
""",
    )
    assert cli.main(["build", str(project / "d"), "-o", str(project / "o.pptx")]) == 0


def test_lint_subcommand(tmp_path: Path, template_pptx: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["lint", str(template_pptx)]) == 0
    assert cli.main(["lint", str(template_pptx), "--json"]) == 0
    assert '"wrap": []' in capsys.readouterr().out
    assert cli.main(["lint", str(tmp_path / "missing.pptx")]) == 2


def test_lint_subcommand_deny(build_spec: Any) -> None:
    path = build_spec(one_slide([("note", {"lines": ["連到 shop-api 服務"]})]))
    assert cli.main(["lint", str(path)]) == 0
    assert cli.main(["lint", str(path), "--deny", "shop-api"]) == 1
    assert cli.main(["lint", str(path), "--deny", "shop-api", "--allow", "shop-api"]) == 0


def test_theme_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["theme", str(TEMPLATE)]) == 0
    assert "品牌：example-brand" in capsys.readouterr().out


def test_theme_subcommand_without_brand(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert cli.main(["theme", str(tmp_path)]) == 1


def test_python_dash_m_entry() -> None:
    import subprocess
    import sys

    # 引擎把 stdout 設成 UTF-8（cli.main），讀回時也照 UTF-8 解；text=True 會用語系編碼（Windows 是 cp1252）
    r = subprocess.run(
        [sys.executable, "-m", "deckstyle", "theme", str(TEMPLATE)], capture_output=True, encoding="utf-8", check=False
    )
    assert r.returncode == 0
    assert "品牌" in r.stdout


def test_inspect_lists_layers(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    deck = project / "course" / "deck"
    write(project / "course" / "_metadata.yml", "author:\n  - name: 作者乙\n    affiliation: 範例單位\n")
    spec = one_slide([("note", {"lines": ["x"]})])
    del spec["author"]
    _deck(deck, spec)
    assert cli.main(["inspect", str(deck)]) == 0
    out = capsys.readouterr().out
    assert out.index("_quarto.yml") < out.index("_metadata.yml") < out.index("deck.yml")
    assert "作者：範例單位 作者甲　作者乙" in out


def test_build_without_any_author_explains_where_to_put_it(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(project / "_quarto.yml", "")
    spec = one_slide([("note", {"lines": ["x"]})])
    del spec["author"]
    assert cli.main(["build", str(_deck(project / "d", spec)), "-o", str(project / "o.pptx")]) == 1
    assert "_quarto.yml" in capsys.readouterr().err


# ---- 大綱 ----


def test_outline_covers_every_block(template_spec: dict[str, Any]) -> None:
    text = outline.export(template_spec)
    assert text.startswith("# ")
    assert text.count("\n## ") == len(template_spec["slides"])
    assert "> 講稿：" in text
    assert "作者：範例單位 範例作者" in text


@pytest.mark.parametrize("kind", list(REGISTRY))
def test_outline_handles_each_block(kind: str) -> None:
    from conftest import ALL_TEMPLATES, load_template_spec

    from deckstyle.spec import slides_of

    sample = next(
        kw
        for tpl in ALL_TEMPLATES
        for page in slides_of(load_template_spec(tpl))
        for name, kw in page["blocks"]
        if name == kind
    )
    assert REGISTRY[kind].outline(sample).strip()


def test_storyline_lists_one_title_per_page(template_spec: dict[str, Any]) -> None:
    """故事線：封面主張在前，每頁一行、頁碼同建置訊息，章節是小標；範例每頁至多一張主圖。"""
    text = outline.storyline(template_spec)
    assert text.startswith("# ") and template_spec["subtitle"] in text
    pages = template_spec["slides"]
    numbered = [line for line in text.splitlines() if line[:1].isdigit()]
    assert len(numbered) == sum(p.get("type") != "divider" for p in pages)
    assert numbered[0].startswith("2. ")
    assert text.count("\n## ") == sum(p.get("type") == "divider" for p in pages)
    assert "⚠" not in text and "> 講稿" not in text


def test_storyline_flags_a_page_with_two_exhibits() -> None:
    chart = {"type": "column", "categories": ["甲", "乙"], "series": [{"name": "值", "values": [1, 2]}]}
    spec = one_slide(
        [("banner", {"kind": "blue", "title": "主張"}), ("chart", chart), ("chart", chart), ("note", {"lines": ["x"]})],
        title="乙是甲的兩倍",
    )
    spec["slides"][0]["source"] = "資料來源：測試"
    line = outline.storyline(spec).splitlines()[-1]
    assert line == "2. 【01 測試】乙是甲的兩倍〔chart、chart〕　⚠ 2 張主圖：同答一個問題才留，否則拆頁"


def test_outline_cli_writes_file(project: Path) -> None:
    spec = one_slide([("note", {"lines": ["試點全數達標"]})], title="測試頁")
    path = _deck(project / "d", spec)
    out = project / "o.md"
    assert cli.main(["outline", str(path), "-o", str(out)]) == 0
    assert "## 01 測試　測試頁" in out.read_text(encoding="utf-8")
    assert cli.main(["build", str(path), "-o", str(project / "o.pptx"), "--outline", str(project / "x.md")]) == 0
    assert (project / "x.md").is_file()


def test_new_list_names_every_template(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["new", "--list"]) == 0
    out = capsys.readouterr().out
    for name, about in cli.templates().items():
        assert about, f"範本 {name} 的 deck.yml 第一行要寫「# 範本：」說明"
        assert name in out and about in out


def test_new_without_a_dir_or_with_an_unknown_template_fails(project: Path) -> None:
    assert cli.main(["new"]) == 2
    assert cli.main(["new", str(project / "d"), "--template", "沒有這個"]) == 2


@pytest.mark.parametrize("name", list(cli.templates()))
def test_every_template_builds_clean(project: Path, name: str) -> None:
    """每個內建範本複製出來就能建置，且零折行、白話與文風檢查全過。"""
    dest = project / name
    assert cli.main(["new", str(dest), "--template", name]) == 0
    assert cli.main(["build", str(dest)]) == 0
