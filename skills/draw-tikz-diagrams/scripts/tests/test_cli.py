"""命令列：結束碼、--limit、文字與 JSON 輸出、靜態規則（完整檢查與 --static-only 都跑）、放行註記與 .qmd 抽圖的邊界。"""

from __future__ import annotations

import shutil
from pathlib import Path

import check
from conftest import FIXTURES, run_json, run_text
from tikz_guard.rules import static_issues
from tikz_guard.settings import tolerances
from tikz_guard.source import parse_pragma, scan_latex, scan_qmd


def test_exit_codes(capsys, tmp_path):
    assert run_text(capsys, FIXTURES / "clean.tex", "--from-pdf", FIXTURES / "clean.pdf")[0] == 0
    rc, _, err = run_text(capsys, FIXTURES / "rules.tex", "--from-pdf", FIXTURES / "rules.pdf", "--limit", "2")
    assert rc == 1
    assert sum(line.startswith("✗ ") and "[" in line for line in err.splitlines()) == 2 and "另有" in err
    assert run_text(capsys, FIXTURES / "nope.tex")[0] == 2
    assert run_text(capsys, FIXTURES / "clean.tex", "--mode", "latex", "--engine", "/nonexistent/xelatex",
                    "--no-cache")[0] == 2
    assert run_text(capsys, FIXTURES, "--keep-pdf", tmp_path / "x.pdf")[0] == 2


def test_environment_error_as_json(capsys):
    rc, report = run_json(capsys, FIXTURES / "nope.tex")
    assert rc == 2 and report["ok"] is False and "找不到" in report["error"]


def test_empty_directory_passes_with_note(capsys, tmp_path):
    rc, _, err = run_text(capsys, tmp_path)
    assert rc == 0 and "沒有找到 tikzpicture" in err


STATIC_BAD = """\
````markdown
```{=latex}
\\begin{tikzpicture}
  \\node at (1,2) {demo};
\\end{tikzpicture}
```
````

```{=latex}
% tikz-guard: allow bogus-rule
\\begin{tikzpicture}
  \\node at (1,2) (a) {A};
  \\node[right=of a] (b) {B};
  \\draw (a) -- node[pos=0.9] {x} (b);
\\end{tikzpicture}
```
"""


def test_static_only_runs_without_tex(capsys, tmp_path):
    src = tmp_path / "static_bad.qmd"
    src.write_text(STATIC_BAD, encoding="utf-8")
    rc, report = run_json(capsys, src, "--static-only")
    assert rc == 1 and report["figures"] == 1 and report["compiled"] == 0
    assert {i["rule"] for i in report["issues"]} == {"abs-coord", "pos-near-arrow", "invalid-allow"}


def test_static_only_summary_does_not_claim_compiling(capsys):
    rc, out, _ = run_text(capsys, FIXTURES / "clean.tex", "--static-only")
    assert rc == 0 and "只跑靜態規則" in out and "快取" not in out


def test_typo_pragma_fails_in_full_mode(capsys, tmp_path):
    """放行註記拼錯（node-overlaps）在完整檢查也要擋下，不能默默放行。"""
    for name in ("clean.tex", "styles.tex"):
        shutil.copy(FIXTURES / name, tmp_path / name)
    src = tmp_path / "clean.tex"
    text = src.read_text(encoding="utf-8")
    src.write_text(text.replace("% expect: none", "% tikz-guard: allow node-overlaps  % 打錯的規則名", 1),
                   encoding="utf-8")
    rc, report = run_json(capsys, src, "--from-pdf", FIXTURES / "clean.pdf")
    assert rc == 1 and [i["rule"] for i in report["issues"]] == ["invalid-allow"]
    assert "node-overlaps" in report["issues"][0]["message"]


def test_pragma_has_one_parser():
    ok = parse_pragma("node-overlap, label-on-node  % 角標刻意壓在卡片上")
    assert ok.rules == ("node-overlap", "label-on-node") and not ok.unknown and ok.reason == "角標刻意壓在卡片上"
    hashed = parse_pragma("node-overlap # 原因")
    assert hashed.rules == () and hashed.unknown == ("node-overlap # 原因",) and hashed.reason == ""
    assert parse_pragma("invalid-allow  % 想跳過註記檢查").unknown == ("invalid-allow",)


def _figure(code: str):
    (fig,) = scan_latex(code, Path("x.tex"), 1, None, 0)
    return fig


def test_allow_applies_only_to_valid_names_and_needs_reason():
    fig = _figure("% tikz-guard: allow abs-coord\n\\begin{tikzpicture}\\node at (0,0) {A};\\end{tikzpicture}")
    assert fig.allow == {"abs-coord"}
    assert [i.rule for i in static_issues(fig, tolerances())] == ["invalid-allow", "abs-coord"]
    assert [i.rule for i in check.figure_issues(fig, {}, check.parse_args(["x.tex"]))] == ["invalid-allow"]


def test_pos_near_arrow_includes_the_limit():
    tol = tolerances()

    def flagged(pos: float | str) -> bool:
        fig = _figure(f"\\begin{{tikzpicture}}\\draw (a) -- node[pos={pos}] {{x}} (b);\\end{{tikzpicture}}")
        return any(i.rule == "pos-near-arrow" for i in static_issues(fig, tol))

    limit = tol.pos_near_arrow
    assert [flagged(p) for p in (0.5, round(limit - 0.01, 3), limit, round(limit + 0.01, 3), ".9", 1)] == [
        False, False, True, True, True, True]


def test_bare_tikzpicture_in_qmd_warns(capsys, tmp_path):
    """Pandoc 會把 raw block 外的 tikzpicture 當 raw TeX 送進 PDF：量不到就要說，不能回報 0 張圖通過。"""
    text = "---\ntitle: x\n---\n\n`\\begin{tikzpicture}` 是行內程式碼\n\n\\begin{tikzpicture}\n\\node {A};\n\\end{tikzpicture}\n"
    figures, warnings = scan_qmd(text, Path("bare.qmd"))
    assert figures == [] and len(warnings) == 1 and warnings[0].startswith("bare.qmd:7：")
    src = tmp_path / "bare.qmd"
    src.write_text(text, encoding="utf-8")
    rc, report = run_json(capsys, src, "--static-only")
    assert rc == 0 and report["figures"] == 0 and len(report["warnings"]) == 1


def test_unfilled_figure_template_is_not_compiled(capsys, tmp_path):
    """帶 <<key>> 的 .tex 是由程式填值的圖範本，填值後的圖在產出的文件裡檢查；靜態規則照跑。"""
    src = tmp_path / "template.tex"
    src.write_text("\\begin{tikzpicture}\n\\node (a) {<<n_days>> 天};\n\\end{tikzpicture}\n", encoding="utf-8")
    rc, report = run_json(capsys, src, "--engine", "no-such-engine", "--no-cache")
    assert rc == 0 and report["compiled"] == 0, report
    assert any("圖範本" in w for w in report["warnings"])
