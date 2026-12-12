"""測試共用：範本自帶的品牌與作者設定、單頁規格產生器與建置輔助。

測試只讀範本自帶的 `_brand.yml`、`_quarto.yml`，不往上層找：技能裝進別的專案時，上層是宿主專案的設定，
內容與範本無關。需要分層或找不到品牌的情形，用 `repo` 夾具建假專案。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from deckstyle import brand, cli, config, engine
from deckstyle.theme import Theme

TEMPLATES = Path(engine.__file__).parent / "templates"
TEMPLATE = TEMPLATES / "default"
GALLERY = TEMPLATES / "gallery"
#: 內建的全部範本（`deckstyle new --list` 列的就是這些目錄）；涵蓋率與建置檢查逐一走過
ALL_TEMPLATES = tuple(sorted(p.name for p in TEMPLATES.iterdir() if (p / "deck.yml").is_file()))
# 範本自帶的品牌與作者設定（使用者複製到自己專案根再改的那兩份），與 pyproject.toml 同一層
BRAND_FILE = Path(__file__).resolve().parents[1] / "_brand.yml"
QUARTO_FILE = BRAND_FILE.with_name("_quarto.yml")


@pytest.fixture(scope="session")
def theme() -> Theme:
    """範本自帶的品牌（_brand.yml）加套件的 design.yml。"""
    return Theme.build(brand.load(BRAND_FILE))


def load_template_spec(name: str) -> dict[str, Any]:
    """內建範本 deck.yml 讀成內部形狀；作者固定，不依賴專案根的 _quarto.yml。"""
    spec, _ = cli.load_raw(TEMPLATES / name)
    return {**spec, "author": {"name": "範例作者", "affiliation": "範例單位"}, "lang": config.DEFAULT_LANG}


@pytest.fixture(scope="session")
def template_spec() -> dict[str, Any]:
    """預設範本（提案常用的寫法）。"""
    return load_template_spec("default")


@pytest.fixture(scope="session")
def gallery_spec() -> dict[str, Any]:
    """圖鑑範本（每個區塊與選填欄位的寫法）。"""
    return load_template_spec("gallery")


@pytest.fixture(scope="session")
def template_pptx(tmp_path_factory: pytest.TempPathFactory, template_spec: dict[str, Any], theme: Theme) -> Path:
    out = tmp_path_factory.mktemp("deck") / "t.pptx"
    engine.build(template_spec, out, TEMPLATE, theme)
    return out


@pytest.fixture(scope="session")
def gallery_pptx(tmp_path_factory: pytest.TempPathFactory, gallery_spec: dict[str, Any], theme: Theme) -> Path:
    out = tmp_path_factory.mktemp("gallery") / "g.pptx"
    engine.build(gallery_spec, out, GALLERY, theme)
    return out


def one_slide(blocks: list[tuple[str, dict[str, Any]]], title: str = "標題", notes: str = "") -> dict[str, Any]:
    """只有一頁內容的最小規格（內部形狀：snake_case 鍵）。"""
    return {
        "title": "題名",
        "subtitle": "副題",
        "category": "分類",
        "short_title": "測試",
        "author": "作者",
        "slides": [
            {"ref": "01 測試", "title": title, "blocks": [{"block": n, **kw} for n, kw in blocks], "notes": notes}
        ],
    }


@pytest.fixture
def build_spec(tmp_path: Path, theme: Theme) -> Callable[..., Path]:
    """把規格建成 pptx 並回傳路徑（圖片相對於範本目錄；可帶別的 Theme）。"""

    def _build(spec: dict[str, Any], t: Theme | None = None) -> Path:
        out = tmp_path / "t.pptx"
        engine.build(spec, out, TEMPLATE, t or theme)
        return out

    return _build


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """假專案：`.git` 標出專案根，內含真實的 `_brand.yml` 副本。"""
    (tmp_path / ".git").mkdir()
    (tmp_path / "_brand.yml").write_text(BRAND_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
