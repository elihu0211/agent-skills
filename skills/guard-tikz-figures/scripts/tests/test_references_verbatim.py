"""快取鍵要跟著引用檔的內容走；hook 的相對路徑從專案根算；程式碼示範裡的圖不是圖。"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import check
import pytest
from conftest import SCRIPTS
from tikz_guard import context, quarto
from tikz_guard.source import scan_file

FIGURE = "\\begin{tikzpicture}\n\\node {a};\n\\end{tikzpicture}\n"


def write(root, rel: str, text: str):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _no_tex(monkeypatch):
    monkeypatch.setattr(context, "engine_binary", lambda engine: engine)


@pytest.mark.parametrize("reference", [
    "\\input{colors}", "\\input colors.tex", "\\usepackage{colors}", "\\input{sub/chain}",
])
def test_latex_preamble_key_follows_referenced_files(tmp_path, reference):
    name = "colors.sty" if "usepackage" in reference else "colors.tex"
    write(tmp_path, "sub/chain.tex", "\\input{colors}\n")
    styles = write(tmp_path, "styles.tex", reference + "\n")
    src = write(tmp_path, "a.tex", FIGURE)
    keys = []
    for body in ("\\def\\c{red}", "\\def\\c{blue}"):
        write(tmp_path, name, body)
        keys.append(context.latex_context(src, [styles], None).key)
    assert keys[0] != keys[1]


def test_own_preamble_key_follows_referenced_files(tmp_path):
    src = write(tmp_path, "a.tex", "\\documentclass{article}\n\\input{colors}\n\\begin{document}\n" + FIGURE
                + "\\end{document}\n")
    keys = []
    for body in ("one", "two"):
        write(tmp_path, "colors.tex", body)
        keys.append(context.latex_context(src, [], None).key)
    assert keys[0] != keys[1]


def test_figure_key_follows_files_the_figure_reads(tmp_path):
    src = write(tmp_path, "a.tex", "\\begin{tikzpicture}\n\\input{nodes}\n\\end{tikzpicture}\n")
    ctx = context.latex_context(src, [], None)
    (figure,), _ = scan_file(src)
    keys = []
    for body in ("\\node {a};", "\\node {b};"):
        write(tmp_path, "nodes.tex", body)
        keys.append(check._figure_key(ctx, figure))
    assert keys[0] != keys[1]


def _fake_quarto(monkeypatch, preamble: str):
    monkeypatch.setattr(quarto, "quarto_binary", lambda: "quarto")
    monkeypatch.setattr(quarto, "version", lambda *_: "1.7.0")
    monkeypatch.setattr(quarto, "probe", lambda *_: {"preamble": preamble, "body_head": "", "engine": "xelatex"})
    context._PROBES.clear()


def test_quarto_key_follows_files_the_preamble_inputs(monkeypatch, tmp_path):
    write(tmp_path, "_quarto.yml", "project:\n  type: default\n")
    src = write(tmp_path, "docs/a.qmd", "---\nformat: pdf\n---\n")
    _fake_quarto(monkeypatch, "\\input{colors}\n")
    keys = []
    for body in ("one", "two"):
        write(tmp_path, "docs/colors.tex", body)
        keys.append(context.quarto_context(src, None, 10, None).key)
    assert keys[0] != keys[1]


def test_quarto_preamble_cache_follows_files_named_in_the_frontmatter(monkeypatch, tmp_path):
    """include-in-header 的內容在 render 時就併進前置：檔案改了要重新取前置。"""
    write(tmp_path, "_quarto.yml", "project:\n  type: default\n")
    src = write(tmp_path, "docs/a.qmd", "---\ninclude-in-header: head.tex\n---\n")
    calls = []
    _fake_quarto(monkeypatch, "")
    monkeypatch.setattr(quarto, "probe", lambda *a: calls.append(a) or {"preamble": "", "body_head": "", "engine": "x"})
    for body in ("one", "two"):
        write(tmp_path, "docs/head.tex", body)
        context.quarto_context(src, None, 10, tmp_path / "cache")
    assert len(calls) == 2


def test_hook_resolves_relative_arguments_from_the_project_root(tmp_path):
    """宿主的工作目錄可能在子目錄：--preamble 的相對路徑仍從專案根找，不能因此整個沒檢查。"""
    write(tmp_path, "tex/styles.tex", "\\usepackage{tikz}\n")
    src = write(tmp_path, "docs/a.tex", FIGURE)
    payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(src)}, "cwd": str(src.parent)})
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "hook.py"), "--adapter", "claude", "--", "--mode", "latex",
         "--preamble", "tex/styles.tex", "--engine", "/nonexistent/xelatex", "--no-cache"],
        input=payload, cwd=src.parent, env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)},
        capture_output=True, text=True, encoding="utf-8", check=False)
    message = json.loads(done.stdout)["systemMessage"]
    assert "前置檔" not in message and "nonexistent" in message, message


@pytest.mark.parametrize("example", [
    "\\begin{verbatim}\n" + FIGURE + "\\end{verbatim}\n",
    "\\begin{verbatim*}\n50% off\n" + FIGURE + "\\end{verbatim*}\n",
    "\\begin{Verbatim}[frame=single]\n" + FIGURE + "\\end{Verbatim}\n",
    "\\begin{lstlisting}[language=TeX]\n" + FIGURE + "\\end{lstlisting}\n",
    "\\begin{minted}{latex}\n" + FIGURE + "\\end{minted}\n",
    "\\begin{comment}\n" + FIGURE + "\\end{comment}\n",
    "\\verb|\\begin{tikzpicture}| 與 \\verb+\\end{tikzpicture}+\n",
    "\\lstinline{\\begin{tikzpicture}} 與 \\mintinline{latex}{\\end{tikzpicture}}\n",
])
def test_code_examples_are_not_figures(tmp_path, example):
    src = write(tmp_path, "a.tex", example + FIGURE)
    figures, _ = scan_file(src)
    assert [f.line for f in figures] == [example.count("\n") + 1]
    assert figures[0].code == FIGURE.rstrip("\n")


def test_a_commented_out_verbatim_does_not_hide_a_figure(tmp_path):
    src = write(tmp_path, "a.tex", "% \\begin{verbatim}\n\\% \\verb|%| 之後\n" + FIGURE + "\\begin{verbatim}\nx\n\\end{verbatim}\n")
    assert len(scan_file(src)[0]) == 1
