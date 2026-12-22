"""fixture 逐張比對：回報的規則集合要等於圖上方的 `% expect:` 註記；rules.tex 每種壓疊後面緊接著它的修法。

有 TeX 時重新編譯並確認夾帶的 PDF 沒有過期；沒有 TeX 的機器（CI）只量夾帶的 PDF，規則判斷照樣全部驗到。
fixture 改了就重產 PDF：uv run scripts/check.py assets/fixtures/<名稱> --mode latex --no-cache --keep-pdf assets/fixtures/<名稱去副檔名>.pdf
"""

from __future__ import annotations

import re

import pytest
from conftest import FIXTURES, needs_tex, run_json
from tikz_guard.rules import RULES, STATIC_RULES

CASES = {"clean.tex": [], "rules.tex": ["--max-width", "10cm"], "doc.qmd": []}


def expected(name: str) -> dict[int, set[str]]:
    """每張圖（以 \\begin{tikzpicture} 所在行為鍵）預期的規則集合。"""
    want, pending = {}, None
    for n, line in enumerate((FIXTURES / name).read_text(encoding="utf-8").split("\n"), 1):
        m = re.search(r"%\s*expect:\s*(.+)$", line)
        if m:
            pending = set() if m.group(1).strip() == "none" else {r.strip() for r in m.group(1).split(",")}
        if re.match(r"\s*\\begin\{tikzpicture\}", line):
            assert pending is not None, f"{name}:{n} 沒有 % expect: 註記"
            want[n], pending = pending, None
    return want


def test_every_rule_is_shown_with_its_fix():
    figures = list(expected("rules.tex").values())
    bad, fixed = figures[::2], figures[1::2]
    assert len(bad) == len(fixed) and all(bad) and not any(fixed)
    assert set().union(*bad) == {*RULES, *STATIC_RULES}


def compare(name: str, report: dict, from_pdf: bool) -> None:
    want = expected(name)
    got: dict[int, set[str]] = {n: set() for n in want}
    for issue in report["issues"]:
        got.setdefault(issue["line"], set()).add(issue["rule"])
    if from_pdf:
        # 編不過的圖不在 PDF 裡：只剩靜態規則，另有一則略過警告
        skipped = {int(re.search(r":(\d+)", w).group(1)) for w in report["warnings"]}
        for n in [n for n, rules in want.items() if "compile" in rules]:
            want[n] &= set(STATIC_RULES)
            assert n in skipped, f"{name}:{n} 編不過的圖應以警告略過：{report['warnings']}"
    assert got == want, f"{name}：規則不符（行 → 規則）\n預期 {want}\n實得 {got}"
    assert report["figures"] == len(want)


@pytest.mark.parametrize("name", CASES)
def test_bundled_pdf_matches_expectations(capsys, name):
    stem = name.rsplit(".", 1)[0]
    _, report = run_json(capsys, FIXTURES / name, "--from-pdf", FIXTURES / f"{stem}.pdf", *CASES[name])
    compare(name, report, from_pdf=True)


@needs_tex
@pytest.mark.parametrize("name", CASES)
def test_fresh_compile_matches_expectations(capsys, tmp_path, name):
    _, report = run_json(capsys, FIXTURES / name, "--mode", "latex", "--no-cache", "--keep-pdf", tmp_path / "x.pdf",
                         *CASES[name])
    compare(name, report, from_pdf=False)


def test_qmd_reports_line_label_and_nodes(capsys):
    _, report = run_json(capsys, FIXTURES / "doc.qmd", "--from-pdf", FIXTURES / "doc.pdf")
    assert not report["ok"] and report["files"] == 1 and report["figures"] == 2
    (issue,) = report["issues"]
    assert (issue["line"], issue["label"], issue["figure"], issue["rule"]) == (13, "fig:through", 1, "edge-through-node")
    assert issue["nodes"] == ["「B」"] and "穿過節點" in issue["message"]
