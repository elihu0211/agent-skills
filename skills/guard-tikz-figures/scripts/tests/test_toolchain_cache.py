"""找工具（資料檔列的位置、Windows 的 PATHEXT）、前置與量測快取的鍵，以及有 TeX 時快取真的省下重編。"""

from __future__ import annotations

import shutil
import subprocess

import pytest
import yaml
from conftest import FIXTURES, needs_tex, run_json
from tikz_guard import cache, context, quarto, toolchain


def test_platform_table_covers_every_system():
    homes = yaml.safe_load(toolchain.PLATFORMS.read_text(encoding="utf-8"))["homes"]
    assert set(homes) == {"darwin", "windows", "linux"} and all(homes.values())


def test_finds_windows_tinytex_by_pathext(monkeypatch, tmp_path):
    """PATH 沒有時找 %APPDATA%\\TinyTeX，並照 PATHEXT 試副檔名；在任何系統上以假目錄模擬。"""
    bin_dir = tmp_path / "AppData" / "TinyTeX" / "bin" / "windows"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xelatex.exe").touch()
    (bin_dir / "xelatex.exe").chmod(0o755)
    monkeypatch.setattr(toolchain._machine, "system", lambda *_: "windows")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    for var in ("LOCALAPPDATA", "ProgramFiles"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    found = toolchain.find_tool("xelatex")
    assert found and found.endswith("xelatex.exe") and "TinyTeX" in found
    assert toolchain.find_tool("lualatex") is None


def test_figure_key_follows_pymupdf_version(monkeypatch, tmp_path):
    """換了讀 PDF 的 PyMuPDF，舊的量測不能沿用。"""
    args = ("ctx", "xelatex", "", tmp_path, "\\begin{tikzpicture}\\end{tikzpicture}")
    monkeypatch.setattr(cache.metadata, "version", lambda name: "1.24.0")
    old = cache.figure_key(*args)
    monkeypatch.setattr(cache.metadata, "version", lambda name: "1.25.0")
    assert cache.figure_key(*args) != old


def test_figure_key_follows_tex_packages(monkeypatch, tmp_path):
    """套件升降版後引擎與前置都沒變，舊量測（含「編得過」）不能沿用。"""
    root = tmp_path / "texlive"
    (root / "tlpkg").mkdir(parents=True)
    tlpdb = root / "tlpkg" / "texlive.tlpdb"
    ls_r = root / "ls-R"
    for f in (tlpdb, ls_r, tmp_path / "kpsewhich", tmp_path / "xetex"):
        f.write_text("1", encoding="utf-8")

    def fake_run(cmd, cwd, timeout, env=None):
        return subprocess.CompletedProcess(cmd, 0, str(root) if cmd[-1].endswith("TEXMFROOT") else f"{ls_r}\n", "")

    monkeypatch.setattr(toolchain, "run", fake_run)
    args = ("ctx", str(tmp_path / "xetex"), "", tmp_path, "\\begin{tikzpicture}\\end{tikzpicture}")
    keys = []
    for content in ("1", "22"):
        tlpdb.write_text(content, encoding="utf-8")
        toolchain.tex_state.cache_clear()
        keys.append(cache.figure_key(*args))
    toolchain.tex_state.cache_clear()
    assert keys[0] != keys[1]


def test_preamble_key_follows_quarto_version(monkeypatch, tmp_path):
    """Quarto 換版會改 LaTeX 範本：前置快取（連帶每張圖的量測）要失效。"""
    (tmp_path / "_quarto.yml").write_text("project:\n  type: default\n", encoding="utf-8")
    src = tmp_path / "a.qmd"
    src.write_text("---\nformat: pdf\n---\n", encoding="utf-8")
    monkeypatch.setattr(quarto, "quarto_binary", lambda: "quarto")
    monkeypatch.setattr(quarto, "probe", lambda *a: {"preamble": "", "body_head": "", "engine": "xelatex"})
    monkeypatch.setattr(context, "engine_binary", lambda engine: engine)
    keys = []
    for version in ("1.6.40", "1.7.0"):
        monkeypatch.setattr(quarto, "version", lambda binary, timeout, v=version: v)
        keys.append(context.quarto_context(src, None, 10, None).key)
    assert keys[0] != keys[1]


def test_preamble_key_covers_brand_and_extensions(tmp_path):
    """品牌與擴充不以檔名出現在 _quarto.yml，卻會改前置，也要進快取鍵。"""
    for rel, text in {
        "_quarto.yml": "project:\n  type: default\n",
        "docs/_metadata.yml": "format: pdf\n",
        "_brand.yml": 'color:\n  palette:\n    blue: "#1E3A5F"\n',
        "_brand/extra.yml": "logo: x\n",
        "_extensions/acme/brand-tex/brand-tex.lua": "return {}\n",
        "docs/_extensions/local/_extension.yml": "title: local\n",
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    got = [p.relative_to(tmp_path).as_posix() for p in quarto.config_files(tmp_path, tmp_path / "docs")]
    assert sorted(got) == sorted(["_quarto.yml", "docs/_metadata.yml", "_brand.yml", "_brand/extra.yml",
                                  "_extensions/acme/brand-tex/brand-tex.lua", "docs/_extensions/local/_extension.yml"])


@needs_tex
def test_cache_recompiles_only_changed_figures(capsys, tmp_path):
    for name in ("rules.tex", "styles.tex"):
        shutil.copy(FIXTURES / name, tmp_path / name)
    src, store = tmp_path / "rules.tex", tmp_path / "cache"
    _, first = run_json(capsys, src, "--mode", "latex", "--cache-dir", store)
    _, second = run_json(capsys, src, "--mode", "latex", "--cache-dir", store)
    assert first["compiled"] == first["figures"] and second["compiled"] == 0
    assert first["issues"] == second["issues"]
    text = src.read_text(encoding="utf-8")
    src.write_text(text.replace("right=0.5pt of draft", "right=8mm of draft", 1), encoding="utf-8")
    _, third = run_json(capsys, src, "--mode", "latex", "--cache-dir", store)
    assert third["compiled"] == 1 and len(third["issues"]) == len(first["issues"]) - 1


@pytest.mark.parametrize("skipped", ["_output", ".hidden", "node_modules", "site_libs", "docs/a_files"])
def test_directory_scan_skips_outputs(capsys, tmp_path, skipped):
    repo = tmp_path / "repo"
    (repo / "docs" / "sub").mkdir(parents=True)
    for name in ("clean.tex", "styles.tex"):
        shutil.copy(FIXTURES / name, repo / "docs" / name)
    shutil.copy(FIXTURES / "doc.qmd", repo / "docs" / "sub" / "_fragment.qmd")
    (repo / skipped).mkdir(parents=True)
    shutil.copy(FIXTURES / "rules.tex", repo / skipped / "rules.tex")
    (repo / "docs" / "tikz-guard-1234abcd.qmd").write_text("```{=latex}\n\\begin{tikzpicture}\\end{tikzpicture}\n```\n",
                                                          encoding="utf-8")
    (repo / "docs" / "preamble.tex").write_text("% 只在註解提到 tikzpicture 的前置檔不算圖\n\\usepackage{tikz}\n",
                                                encoding="utf-8")
    _, report = run_json(capsys, repo, "--static-only")
    wanted = sum((FIXTURES / name).read_text(encoding="utf-8").count("% expect:") for name in ("clean.tex", "doc.qmd"))
    assert (report["files"], report["figures"]) == (2, wanted)
