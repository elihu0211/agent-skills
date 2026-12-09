"""文件檢查的測試共用：腳本目錄進 sys.path，並提供暫時的迷你專案與「像 hook 一樣」跑 doclint 的函式。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
DOCLINT = SCRIPTS / "doclint.py"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def bbox_doc(*pages: str) -> str:
    """`pdftotext -bbox` 真實的輸出格式：帶 XHTML namespace 的完整文件（照 poppler 26.12 的輸出抄）。"""
    body = "".join(f"  {page}\n" for page in pages)
    return (
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" '
        '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">'
        '<html xmlns="http://www.w3.org/1999/xhtml">\n<head>\n<title></title>\n'
        '<meta name="Producer" content="xdvipdfmx (20260317)"/>\n</head>\n<body>\n<doc>\n'
        f"{body}</doc>\n</body>\n</html>\n"
    )


def bbox_page(*words: tuple[float, float, str], width: float = 595.28, height: float = 841.89) -> str:
    """一頁；每個字給 (xMax, yMax, 文字)。"""
    inner = "".join(f'<word xMin="1.000000" yMin="1.000000" xMax="{x:f}" yMax="{y:f}">{t}</word>\n' for x, y, t in words)
    return f'<page width="{width:f}" height="{height:f}">\n{inner}</page>'


def fake_pdftotext(*args: str) -> str:
    """沒有問題的產物：文字層是空的，位置層是一頁空白。"""
    return bbox_doc(bbox_page()) if "-bbox" in args else ""


@pytest.fixture(autouse=True)
def _fresh_caches():
    """專案與庫的設定以 functools.cache 記住；每個測試用新的暫存專案，快取要清掉。"""
    from lint import library, project, settings, thresholds
    from lint.checks import glyph_coverage

    caches = (project.project_root, project.project_config, library.library_root, settings.config, thresholds.of)
    for fn in (*caches, glyph_coverage.charsets):
        fn.cache_clear()
    yield


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """迷你專案：根有 _quarto.yml，demo/docs/ 是一個文件庫（_metadata.yml 宣告 doc-lint）。"""
    root = tmp_path.resolve()
    write(root / "_quarto.yml", "project:\n  output-dir: _output\n")
    write(root / "demo" / "docs" / "_metadata.yml", "format: pdf\ndoc-lint: {}\n")
    return root


@pytest.fixture
def lib(repo: Path) -> Path:
    return repo / "demo" / "docs"


def run_check(repo: Path, check: str, *args: str) -> subprocess.CompletedProcess[str]:
    """在專案根以 doclint 只跑一支檢查（兩個階段都算），與 hook 呼叫的方式相同（以檔案或目錄為位置引數）。"""
    return subprocess.run(
        [sys.executable, str(DOCLINT), "--stage", "all", "--only", check, *args],
        cwd=repo, capture_output=True, encoding="utf-8", check=False,
    )
