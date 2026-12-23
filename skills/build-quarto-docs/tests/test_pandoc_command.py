"""取 pandoc 的輸出不經 `quarto pandoc`：那層轉送偶爾只寫出前段，結束碼仍是 0。"""

from __future__ import annotations

import os
import platform
from pathlib import Path

import _machine
import pytest
from conftest import run_check, write
from lint import tools
from lint.files import Blocked


def _script(path: Path, body: str) -> None:
    write(path, f"#!/bin/sh\n{body}\n").chmod(0o755)


@pytest.mark.skipif(os.name == "nt", reason="假的執行檔是 sh 腳本")
def test_output_cut_off_by_the_quarto_launcher_does_not_reach_the_check(
    repo: Path, lib: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """照 Quarto 的目錄配置做一份假安裝：`quarto pandoc` 只吐半截、結束碼 0，內附的二進位吐完整的。"""
    bin_dir = tmp_path / "quarto" / "bin"
    ast = '{"pandoc-api-version":[1,23],"meta":{},"blocks":[]}'
    _script(bin_dir / "quarto", f"if [ \"$1\" = --paths ]; then echo '{bin_dir}'; else printf %s '{ast[:20]}'; fi")
    for arch in ("aarch64", "x86_64"):
        _script(bin_dir / "tools" / arch / "pandoc", f"printf %s '{ast}'")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("QUARTO_PANDOC", raising=False)
    write(lib / "01-a.qmd", "---\ntitle: 本篇\n---\n\n內文。\n")
    r = run_check(repo, "unparsed-markdown", "demo/docs/01-a.qmd")
    assert r.returncode == 0, r.stderr


def _quarto_in(monkeypatch: pytest.MonkeyPatch, bin_dir: Path, system: str = "linux", machine: str = "x86_64") -> None:
    """一台指定作業系統與架構的機器，Quarto 裝在 `bin_dir`。"""
    monkeypatch.setattr(tools, "locate", lambda _name: "quarto")
    monkeypatch.setattr(tools, "run_tool", lambda _cmd, **_kw: f"{bin_dir}\n{bin_dir.parent / 'share'}\n")
    monkeypatch.setattr(_machine, "system", lambda *_a: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    monkeypatch.delenv("QUARTO_PANDOC", raising=False)


@pytest.mark.parametrize(
    ("system", "machine", "shipped_at"),
    [
        ("darwin", "arm64", "tools/aarch64/pandoc"),
        ("darwin", "x86_64", "tools/x86_64/pandoc"),
        ("linux", "aarch64", "tools/aarch64/pandoc"),
        ("windows", "AMD64", "tools/pandoc.exe"),
    ],
)
def test_runs_the_binary_quarto_ships(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, system: str, machine: str, shipped_at: str
):
    expected = write(tmp_path / "bin" / shipped_at, "")
    _quarto_in(monkeypatch, tmp_path / "bin", system, machine)
    assert tools.pandoc_command() == [str(expected)]


def test_quarto_pandoc_variable_wins_as_it_does_for_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """conda 版 Quarto 不內附 pandoc，靠啟用環境時設的 QUARTO_PANDOC。"""
    own = write(tmp_path / "env" / "pandoc", "")
    _quarto_in(monkeypatch, tmp_path / "bin")
    monkeypatch.setenv("QUARTO_PANDOC", str(own))
    assert tools.pandoc_command() == [str(own)]


def test_a_quarto_without_the_binary_blocks_instead_of_using_the_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _quarto_in(monkeypatch, tmp_path / "bin")
    with pytest.raises(Blocked, match="QUARTO_PANDOC"):
        tools.pandoc_command()
