"""照抄自上游的規定還對得上嗎：拿這台機器裝的 Quarto 與 xeCJK 的原始檔比對，升級後改了就點名；沒裝就略過。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml
from lint import quarto_facts, tools
from lint.checks import glyph_coverage


@pytest.fixture(scope="module")
def quarto_share() -> Path:
    exe = tools.locate("quarto")
    if not exe:
        pytest.skip("這台沒有 Quarto")
    done = subprocess.run([exe, "--paths"], capture_output=True, encoding="utf-8", check=True)
    return next(p for line in done.stdout.splitlines() if (p := Path(line.strip())).name == "share")


def test_the_pandoc_we_run_is_the_one_quarto_runs():
    """pandoc_command 照抄 Quarto 找 pandoc 的規則：直接執行到的要和 `quarto pandoc` 是同一版。"""
    if not (exe := tools.locate("quarto")):
        pytest.skip("這台沒有 Quarto")

    def version(cmd: list[str]) -> str:
        done = subprocess.run([*cmd, "--version"], capture_output=True, encoding="utf-8", check=True)
        return done.stdout.splitlines()[0]

    assert version(tools.pandoc_command()) == version([exe, "pandoc"])


def test_crossref_types_match_quarto(quarto_share):
    lua = (quarto_share / "filters" / "main.lua").read_text(encoding="utf-8")
    theorems = re.search(r"^theorem_types = \{\n(.*?)^\}", lua, re.MULTILINE | re.DOTALL).group(1)
    listed = re.search(r"^function valid_ref_types\(\)\n(.*?)^end", lua, re.MULTILINE | re.DOTALL).group(1)
    upstream = [
        *re.findall(r"^  (\w+) = \{", theorems, re.MULTILINE),
        *re.findall(r"""\bref_type\s*=\s*["'](\w+)["']""", lua),
        *re.findall(r'^\s*table\.insert\(types, "(\w+)"\)', listed, re.MULTILINE),
    ]
    assert set(quarto_facts.CROSSREF_TYPES) == set(upstream)


def test_default_latex_engine_matches_quarto(quarto_share):
    options = yaml.safe_load((quarto_share / "schema" / "document-options.yml").read_text(encoding="utf-8"))
    (engine,) = (x for x in options if x["name"] == "pdf-engine")
    assert re.search(r"`latex`: `(\w+)`", engine["description"]["long"]).group(1) == quarto_facts.DEFAULT_LATEX_ENGINE


def test_the_latex_template_keeps_spaces_between_cjk_characters(quarto_share):
    """cjk-line-break 的前提：Quarto 的 LaTeX 範本以 `space` 選項載入 xeCJK，行末換行才印得出空白。"""
    options = (quarto_share / "formats" / "pdf" / "pandoc" / "passoptions.latex").read_text(encoding="utf-8")
    assert "\\PassOptionsToPackage{space}{xeCJK}" in options


def _codepoints(sty: str, name: str) -> set[int]:
    """xeCJK.sty 裡一張字元清單的碼位；清單可以引用別張清單（\\exp_not:V）。"""
    body = re.search(rf"\\clist_const:N[ne] \\c__xeCJK_{name}_chars_clist\s*\{{(.*?)\}}", sty, re.DOTALL).group(1)
    points: set[int] = set()
    for lo, hi in re.findall(r'"([0-9A-F]+)\s*(?:->\s*"([0-9A-F]+))?', body):
        points |= set(range(int(lo, 16), int(hi or lo, 16) + 1))
    return points.union(*(_codepoints(sty, ref) for ref in re.findall(r"c__xeCJK_(\w+)_chars_clist", body)))


def test_cjk_classification_matches_xecjk():
    kpsewhich = tools.locate("xelatex") and Path(tools.locate("xelatex")).with_name("kpsewhich")
    found = kpsewhich and kpsewhich.exists() and subprocess.run(
        [str(kpsewhich), "xeCJK.sty"], capture_output=True, encoding="utf-8", check=False).stdout.strip()
    if not found:
        pytest.skip("這台沒有 xeCJK")
    sty = Path(found).read_text(encoding="utf-8")
    upstream = set().union(*(_codepoints(sty, name) for name in ("CJK", "FullLeft", "FullRight")))
    ours = {cp for lo, hi in glyph_coverage.CJK_RANGES for cp in range(lo, hi + 1)} | glyph_coverage.CJK_PUNCT
    assert ours == upstream
