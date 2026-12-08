"""品牌：讀 Quarto 官方的 _brand.yml，簡報的顏色與字型只從這裡來。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import BRAND_FILE, write

from deckstyle import brand, yamlio

# 引擎（theme.py）讀的每個色票名稱：沒寫的要能由基準色推導出來
_ENGINE_READS = (
    "ink",
    "white",
    "paper",
    "slate",
    "slate-lite",
    "slate-mute",
    "slate-rule",
    "slate-dim",
    "slate-wash",
    *(f"{f}{s}" for f in ("blue", "indigo", "green", "amber", "rose") for s in ("", "-lite", "-text")),
)


def _data() -> dict[str, Any]:
    return yamlio.load(BRAND_FILE)


def test_project_brand_is_valid() -> None:
    b = brand.load(BRAND_FILE)
    assert b.name
    assert b.base.latin and b.base.ea and b.headings.latin and b.monospace
    assert len(b.hex("blue")) == 6
    assert all(len(v) == 6 for v in b.color.values())


def test_every_required_name_is_present_in_the_project_brand() -> None:
    b = brand.load(BRAND_FILE)
    assert set(_ENGINE_READS) <= set(b.palette)
    assert set(brand.REQUIRED_COLORS) <= set(b.color)


def test_semantic_color_may_be_a_literal_hex() -> None:
    data = _data()
    data["color"]["primary"] = "#112233"
    assert brand.parse(data).color["primary"] == "112233"


def test_font_roles_may_be_mappings() -> None:
    """brand.yml 的 base、headings、monospace 都可寫成 {family: ..., ...}。"""
    data = _data()
    data["typography"]["base"] = {"family": "Noto Sans TC", "size": "16px"}
    data["typography"]["headings"] = {"family": "Source Serif 4, Noto Serif TC", "weight": 700}
    data["typography"]["monospace"] = {"family": "Fira Code"}
    b = brand.parse(data)
    assert b.base == brand.Typeface("Noto Sans TC", "Noto Sans TC")
    assert b.headings == brand.Typeface("Source Serif 4", "Noto Serif TC")
    assert b.monospace == "Fira Code"


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda d: d.pop("color"), "color.palette"),
        (lambda d: d["color"]["palette"].pop("blue"), "缺引擎必要的色票：blue"),
        (lambda d: d["color"]["palette"].update(blue="2563EB"), "#RRGGBB"),
        (lambda d: d["color"].update(primary="no-such-name"), "#RRGGBB"),
        (lambda d: d.pop("typography"), "typography.base"),
    ],
)
def test_invalid_brand_is_rejected(edit: Any, message: str) -> None:
    data = _data()
    edit(data)
    with pytest.raises(brand.BrandError, match=message):
        brand.parse(data)


def test_minimal_brand_derives_lite_text_and_semantic_colors() -> None:
    """只要寫 7 個基準色即可自動推導其餘色階與語義色（相容極簡跨技能 _brand.yml）。

    `indigo` 不在七色之內也沒有 `purple` 可借，退到 `blue` 本身：七色的極簡品牌檔仍可用，只是
    認證／安全的節點暫時跟系統元件同色，與 build-quarto-docs 的 tikz-styles.tex 同一套退用哲學。
    """
    minimal = {
        "color": {
            "palette": {
                "ink": "#0F172A",
                "white": "#FFFFFF",
                "slate": "#475569",
                "blue": "#1E3A5F",
                "green": "#059669",
                "amber": "#D97706",
                "rose": "#E11D48",
            }
        },
        "typography": {"base": "Source Sans 3, Noto Sans CJK TC"},
    }
    b = brand.parse(minimal)
    assert set(_ENGINE_READS) <= set(b.palette)
    assert set(brand.REQUIRED_COLORS) <= set(b.color)
    assert b.hex("indigo") == b.hex("blue")


def test_indigo_falls_back_to_purple_before_blue() -> None:
    """有 `purple` 時 indigo 借它，不直接退到 blue——與 tikz-styles.tex 缺 indigo 退用 purple 一致。"""
    minimal = {
        "color": {
            "palette": {
                "ink": "#0F172A",
                "white": "#FFFFFF",
                "slate": "#475569",
                "blue": "#1E3A5F",
                "green": "#059669",
                "amber": "#D97706",
                "rose": "#E11D48",
                "purple": "#6F1ED1",
            }
        },
        "typography": {"base": "Source Sans 3, Noto Sans CJK TC"},
    }
    b = brand.parse(minimal)
    assert b.hex("indigo") == "6F1ED1"


def test_find_walks_up_to_the_project_root(repo: Path) -> None:
    deep = repo / "a" / "b"
    deep.mkdir(parents=True)
    assert brand.find(deep) == repo / "_brand.yml"


def test_nearest_brand_wins(repo: Path) -> None:
    near = write(repo / "course" / "_brand.yml", (repo / "_brand.yml").read_text(encoding="utf-8"))
    assert brand.find(repo / "course" / "deck") == near


def test_brand_directory_form_is_found(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    path = write(tmp_path / "_brand" / "_brand.yml", "x: 1\n")
    assert brand.find(tmp_path) == path


def test_search_stops_at_the_project_root(tmp_path: Path) -> None:
    """專案根（含 .git）以上的 _brand.yml 不該被誤讀。"""
    write(tmp_path / "_brand.yml", "x: 1\n")
    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    assert brand.find(project) is None


def test_discover_explains_where_to_put_the_file(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    with pytest.raises(brand.BrandError, match="找不到 _brand.yml"):
        brand.discover(tmp_path)


def test_load_error_names_the_file(tmp_path: Path) -> None:
    path = write(tmp_path / "_brand.yml", "color: {}\n")
    with pytest.raises(brand.BrandError, match="_brand.yml"):
        brand.load(path)


@pytest.mark.parametrize(
    ("stack", "expected"),
    [
        ("IBM Plex Sans, 'Noto Sans TC'", ("IBM Plex Sans", "Noto Sans TC")),
        ("Noto Sans, Noto Sans CJK TC", ("Noto Sans", "Noto Sans CJK TC")),
        ("Noto Sans CJK TC", ("Noto Sans CJK TC", "Noto Sans CJK TC")),
        # 只看位置，不從名稱猜哪個是中文；第三個以後與通用家族都不用（同 PDF 文件的 brand-latex 濾鏡）
        ("Noto Sans CJK TC, Inter", ("Noto Sans CJK TC", "Inter")),
        ("Georgia, Source Han Sans TC, Noto Sans CJK TC", ("Georgia", "Source Han Sans TC")),
        ("Georgia, serif", ("Georgia", "Georgia")),
    ],
)
def test_font_stack_splits_latin_and_cjk_by_position(stack: str, expected: tuple[str, str]) -> None:
    """字型組照 CSS font-family 寫「英數字型, 中文字型」：主題的 latin 取第一個、ea 取第二個；只寫一個就共用。"""
    data = _data()
    data["typography"]["base"] = stack
    assert brand.parse(data).base == brand.Typeface(*expected)


def test_headings_and_base_are_separate_roles() -> None:
    """標題（headings）與內文（base）各自拆英數與中文，互不影響。"""
    data = _data()
    data["typography"]["base"] = "Source Sans 3, Noto Sans CJK TC"
    data["typography"]["headings"] = "Source Serif 4, Noto Serif CJK TC"
    b = brand.parse(data)
    assert b.base == brand.Typeface("Source Sans 3", "Noto Sans CJK TC")
    assert b.headings == brand.Typeface("Source Serif 4", "Noto Serif CJK TC")


@pytest.mark.parametrize("headings", [None, {"color": "ink"}, ""])
def test_headings_fall_back_to_base(headings: Any) -> None:
    """沒寫 headings，或只寫了顏色等沒有家族的設定，標題就用內文字型。"""
    data = _data()
    data["typography"]["base"] = "IBM Plex Sans, Noto Sans TC"
    if headings is None:
        data["typography"].pop("headings", None)
    else:
        data["typography"]["headings"] = headings
    b = brand.parse(data)
    assert b.headings == b.base == brand.Typeface("IBM Plex Sans", "Noto Sans TC")


def test_monospace_falls_back_to_the_base_latin_font() -> None:
    """typography.monospace 給封面架構縮影的代號與圖說；沒寫就用內文的英數字型。"""
    data = _data()
    data["typography"]["monospace"] = "JetBrains Mono, monospace"
    assert brand.parse(data).monospace == "JetBrains Mono"
    del data["typography"]["monospace"]
    data["typography"]["base"] = "IBM Plex Sans, Noto Sans TC"
    data["typography"]["headings"] = "Source Serif 4, Noto Serif TC"
    assert brand.parse(data).monospace == "IBM Plex Sans"


def test_families_list_every_font_with_its_roles() -> None:
    """doctor 要檢查的家族：標題與內文的英數、中文，等寬，加上 typography.fonts；同名合併角色。"""
    data = _data()
    data["typography"].update(
        base="Source Sans 3, Noto Sans CJK TC",
        headings="Source Serif 4, Noto Sans CJK TC",
        monospace="JetBrains Mono",
        fonts=[{"family": "Source Sans 3", "source": "system"}, {"family": "Inter", "source": "google"}],
    )
    assert brand.parse(data).families() == {
        "Source Serif 4": ["標題英數"],
        "Noto Sans CJK TC": ["標題中文", "內文中文"],
        "Source Sans 3": ["內文英數", "typography.fonts"],
        "JetBrains Mono": ["等寬"],
        "Inter": ["typography.fonts"],
    }


@pytest.mark.parametrize("fonts", ["Source Sans 3", [{"source": "system"}], ["Source Sans 3"]])
def test_fonts_list_needs_a_family_per_entry(fonts: Any) -> None:
    data = _data()
    data["typography"]["fonts"] = fonts
    with pytest.raises(brand.BrandError, match="typography.fonts"):
        brand.parse(data)


def test_example_brand_uses_the_shared_fonts() -> None:
    """範本附的品牌：Source Sans 3 配 Noto Sans CJK TC，等寬 JetBrains Mono，三者都列在 typography.fonts。"""
    b = brand.load(BRAND_FILE)
    assert b.base == b.headings == brand.Typeface("Source Sans 3", "Noto Sans CJK TC")
    assert b.monospace == "JetBrains Mono"
    assert b.fonts == ("Source Sans 3", "Noto Sans CJK TC", "JetBrains Mono")
