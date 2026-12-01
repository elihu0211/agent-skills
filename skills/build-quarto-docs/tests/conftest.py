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


@pytest.fixture(autouse=True)
def _fresh_caches():
    """finding 以 functools.cache 記住專案與庫的設定；每個測試用新的暫存專案，快取要清掉。"""
    from lint import finding, thresholds

    for fn in (finding.project_root, finding.library_root, finding.project_config, finding.config, thresholds.of):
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


def check_name(script: str) -> str:
    return script.removeprefix("check_").removesuffix(".py").replace("_", "-")


def run_script(repo: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
    """在專案根以 doclint 只跑一支檢查（兩個階段都算），與 hook 呼叫的方式相同（以檔案或目錄為位置引數）。"""
    return subprocess.run(
        [sys.executable, str(DOCLINT), "--stage", "all", "--only", check_name(script), *args],
        cwd=repo, capture_output=True, encoding="utf-8", check=False,
    )
