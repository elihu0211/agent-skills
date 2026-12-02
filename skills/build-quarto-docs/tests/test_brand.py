"""品牌：品牌檔的找法與字型組的拆法只有一條規則，濾鏡（Lua）、doctor 與 brand-source 檢查都照它。"""

from __future__ import annotations

import re
from pathlib import Path

import _brand_common as bc
import pytest
from conftest import SCRIPTS, run_check, write
from lint import brand, project

LUA = SCRIPTS.parent / "assets" / "filters" / "brand-latex.lua"


def _lua_list(name: str) -> list[str]:
    body = re.search(rf"local {name} = \{{(.*?)\}}", LUA.read_text(encoding="utf-8"), re.DOTALL)
    assert body, name
    return re.findall(r'"([^"]+)"', body.group(1))


def test_the_filter_uses_the_same_brand_files_and_generic_families():
    """Lua 讀不到 Python 的常數：兩份清單由這裡比對，改一邊就得改另一邊。"""
    assert tuple(_lua_list("BRAND_FILES")) == bc.BRAND_FILENAMES
    assert set(_lua_list("GENERIC_FONTS")) == bc.GENERIC_FONTS


@pytest.mark.parametrize(
    ("typography", "expected"),
    [
        (  # 通用家族不是字型；剩一個就英數與中文都用它
            {"base": "Source Serif 4, serif"},
            {"mainfont": "Source Serif 4", "CJKmainfont": "Source Serif 4", "sansfont": "Source Serif 4",
             "CJKsansfont": "Source Serif 4", "CJKmonofont": "Source Serif 4"},
        ),
        (  # 字型組「英數, 中文」
            {"base": "Noto Sans, Noto Sans CJK TC"},
            {"mainfont": "Noto Sans", "CJKmainfont": "Noto Sans CJK TC", "sansfont": "Noto Sans",
             "CJKsansfont": "Noto Sans CJK TC", "CJKmonofont": "Noto Sans CJK TC"},
        ),
        (  # 依位置：第二個是中文字型，第三個以後不用（不猜字型名稱像不像中文）
            {"base": "Noto Serif CJK TC", "headings": "Inter, Roboto, Source Han Sans TC", "monospace": "JetBrains Mono"},
            {"mainfont": "Noto Serif CJK TC", "CJKmainfont": "Noto Serif CJK TC", "sansfont": "Inter",
             "CJKsansfont": "Roboto", "monofont": "JetBrains Mono", "CJKmonofont": "Noto Serif CJK TC"},
        ),
        (
            {"base": {"family": "'Latin', \"中文\""}, "monospace": "Mono, 等寬中文"},
            {"mainfont": "Latin", "CJKmainfont": "中文", "sansfont": "Latin", "CJKsansfont": "中文",
             "monofont": "Mono", "CJKmonofont": "等寬中文"},
        ),
        ({"headings": "Only Headings"}, {}),  # 沒寫 base 就什麼都不填，與濾鏡相同
    ],
)
def test_font_stacks_split_by_position(typography: dict, expected: dict):
    assert brand.latex_fonts(typography) == expected


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ("project:\n  type: default\n", "_brand.yml"),
        ("project:\n  brand: b/p.yml\n", "b/p.yml"),
        ("project:\n  brand:\n    light: b/p.yml\n    dark: b/d.yml\n", "b/p.yml"),
        ("project:\n  brand: b/p.yml\nbrand: b/top.yml\n", "b/top.yml"),  # 頂層（文件選項）蓋過 project.brand
        ("project:\n  type: default\nbrand: false\n", None),
    ],
)
def test_the_brand_file_is_found_the_way_quarto_finds_it(tmp_path: Path, config: str, expected: str | None):
    write(tmp_path / "_quarto.yml", config)
    for rel in ("_brand.yml", "b/p.yml", "b/top.yml"):
        write(tmp_path / rel, "color: {}\n")
    project.project_root.cache_clear()
    got = brand.brand_file(tmp_path)
    assert got == (tmp_path / expected if expected else None)


def test_brand_source_checks_every_settings_layer_frontmatter_and_cjk_mono(repo: Path, lib: Path):
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\n  brand: brand/main.yml\nmainfont: Foo\n")
    write(repo / "brand" / "main.yml", "color: {}\n")  # 品牌只由 project.brand 指定，也算有品牌
    write(lib / "01-a.qmd", "---\ntitle: x\nformat:\n  pdf:\n    CJKsansfont: Bar\n---\n\n\\setCJKmonofont{Baz}\n")
    r = run_check(repo, "brand-source", str(lib))
    assert r.returncode == 1, r.stdout
    for part in ("_quarto.yml 不應寫死字型欄位 mainfont", "frontmatter 不應寫死字型欄位 CJKsansfont", "\\setCJKmonofont"):
        assert part in r.stderr, (part, r.stderr)


@pytest.mark.parametrize("changed", ["_quarto.yml", "_brand.yml", "demo/_metadata.yml"])
def test_a_changed_settings_file_checks_the_libraries_it_affects(repo: Path, lib: Path, changed: str):
    """hook 盯著這些檔：改了它們，doclint 要驗受影響的庫，不能什麼都不跑就回 0。"""
    write(repo / "_brand.yml", "color: {}\n")
    write(repo / "demo" / "_metadata.yml", "author: x\n")  # 課程層的共用設定，不是庫
    write(lib / "01-a.qmd", "中文,半形。\n")
    r = run_check(repo, "punctuation", changed)
    assert r.returncode == 1 and "01-a.qmd" in r.stderr, r.stdout + r.stderr
