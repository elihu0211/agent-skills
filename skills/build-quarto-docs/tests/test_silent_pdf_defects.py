"""render 照樣成功、只有 PDF 壞掉的來源寫法：各一組壞的要擋、好的要放行。

判定依據是實際編譯量到的行為（XeLaTeX＋pandoc 的 LaTeX 範本），不是寫法看起來像不像。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import run_check, write
from lint.tools import pandoc_command

HEAD = "---\ntitle: 本篇\n---\n\n## 1. 本篇界定的事\n\n"

needs_pandoc = pytest.mark.skipif(not pandoc_command(), reason="這台沒有 Quarto 或 pandoc，Markdown 內文解析不了")


def check(repo: Path, lib: Path, name: str, body: str):
    doc = write(lib / "01-a.qmd", HEAD + body)
    return run_check(repo, name, str(doc.relative_to(repo)))


def raw(body: str) -> str:
    return f"```{{=latex}}\n{body}\n```\n"


def xelatex(lib: Path) -> None:
    write(lib / "_metadata.yml", "format:\n  pdf:\n    pdf-engine: xelatex\ndoc-lint: {}\n")


# ---- 沒被解析的 Markdown ----


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (raw("見 [別篇](02-b.qmd) 的說明。"), "連結"),
        (raw("\\begin{itemize}\\item [官網](https://example.com)\\end{itemize}"), "連結"),
        (raw("這是 **重點** 所在。"), "粗體"),
        (raw("\\node[box-system] {**系統**};"), "粗體"),
    ],
)
def test_markdown_inside_raw_latex_is_reported(repo: Path, lib: Path, body: str, message: str):
    r = check(repo, lib, "unparsed-markdown", body)
    assert r.returncode == 1, r.stdout
    assert message in r.stderr and "01-a.qmd:8 " in r.stderr, r.stderr


@pytest.mark.parametrize(
    "body",
    [
        raw("\\draw[->](a) -- (b);\n\\node[box](x.north){};\n\\path[fill](#1) circle(1pt);"),
        raw("次方 $x^{**}$、$$y^{**}$$ 與 \\(z^{**}\\)。"),
        raw("樣式 \\texttt{**/*.qmd}、\\nolinkurl{a/**/b/**}。\n% 舊稿：**刪掉** [x](y.qmd)"),
        raw("\\begin{verbatim}\n**範例** [x](y.qmd)\n\\end{verbatim}"),
        "```markdown\n**範例** [x](y.qmd)\n- 甲\n```\n",
        "行內程式 `**kwargs**` 與 `[x](y.qmd)` 不算。\n",
    ],
)
def test_latex_syntax_and_code_are_not_markdown(repo: Path, lib: Path, body: str):
    r = check(repo, lib, "unparsed-markdown", body)
    assert r.returncode == 0, r.stderr


@needs_pandoc
@pytest.mark.parametrize(
    ("body", "message", "line"),
    [
        ("\\noindent **粗體**後面。\n", "**", 7),
        ("清單如下：\n- 甲\n- 乙\n", "清單", 8),
        ("步驟如下：\n1. 甲\n2. 乙\n", "清單", 8),
        ("段落在此。\n### 小節\n", "標題", 8),
        ("前言。\n\n罰鍰共 1{,}234 件。\n", "千分位", 9),
        ("前言。\n\n公式 $ x + y $ 在此。\n", "數學式", 9),
        ("前言。\n\n指令 `make build 少了結尾。\n", "反引號", 9),
        ("| 甲 | 乙 |\n|---|---|\n| 1{,}000 | 二 |\n", "千分位", 9),
    ],
)
def test_markdown_that_pandoc_prints_literally(repo: Path, lib: Path, body: str, message: str, line: int):
    r = check(repo, lib, "unparsed-markdown", body)
    assert r.returncode == 1, r.stdout
    assert message in r.stderr and f"01-a.qmd:{line} " in r.stderr, r.stderr


@needs_pandoc
@pytest.mark.parametrize(
    "body",
    [
        "清單如下：\n\n- 甲\n  - 內層\n- **乙**，見 [別篇](02-b.qmd)。\n\n1. 丙\n2. 丁\n",
        "費用 $100 到 $200、NT$ 300；單一符號 $ 也可以。\n",
        "跳脫 \\*\\*星號\\*\\*、\\$ x \\$、\\` 與 1\\{,\\}000。\n",
        "數學 $1{,}234$、行內程式 `1{,}234`，檔名樣式 `**/*.md`。\n\n```text\n- 甲 1{,}234\n```\n",
        "這一段在原始檔換行，\n2026. 年起不是清單。\n",
        "::: {.callout-note}\n**提示**：內文。\n:::\n",
    ],
)
def test_well_formed_markdown_passes(repo: Path, lib: Path, body: str):
    r = check(repo, lib, "unparsed-markdown", body)
    assert r.returncode == 0, r.stderr


# ---- l/c/r 欄裡的 \newline ----


def table(spec: str, row: str, env: str = "tabular") -> str:
    width = "{\\linewidth}" if env != "tabular" else ""
    return raw(f"\\begin{{{env}}}{width}{{{spec}}}\n{row} \\\\\n\\end{{{env}}}")


@pytest.mark.parametrize(
    "body",
    [
        table("l l", "甲\\newline 乙 & 丙"),
        table("l c", "甲 & 乙\\newline 丙"),
        table("X r", "甲 & 乙\\newline 丙", env="tabularx"),
        table("@{}>{\\bfseries}l X@{}", "甲\\newline 乙 & 丙", env="xltabular"),
        table("X X X", "甲 & \\multicolumn{2}{c}{乙\\newline 丙}", env="tabularx"),
    ],
)
def test_newline_in_an_lcr_cell_does_nothing(repo: Path, lib: Path, body: str):
    r = check(repo, lib, "table-columns", body)
    assert r.returncode == 1, r.stdout
    assert "前後的字接成一行" in r.stderr and "01-a.qmd:9 " in r.stderr, r.stderr


@pytest.mark.parametrize(
    "body",
    [
        table("X l", "甲\\newline 乙 & 丙", env="tabularx"),
        table("p{3cm}", "甲\\newline 乙"),
        table("l", "\\parbox{3cm}{甲\\newline 乙}"),
        table("l", "\\begin{minipage}{3cm}甲\\newline 乙\\end{minipage}"),
        table("l", "\\begin{tabularx}{3cm}{X}甲\\newline 乙\\end{tabularx}"),
        table("l X", "\\multicolumn{2}{p{5cm}}{甲\\newline 乙}", env="tabularx"),
        table("L{3cm} X", "甲\\newline 乙 & 丙", env="tabularx"),  # 自訂欄型，看不出換不換行
    ],
)
def test_newline_where_it_works_passes(repo: Path, lib: Path, body: str):
    r = check(repo, lib, "table-columns", body)
    assert "前後的字接成一行" not in r.stderr, r.stderr


# ---- algorithm2e 的空行號 ----


def algorithm(body: str) -> str:
    return raw(f"\\begin{{algorithm}}[H]\n{body}\n\\end{{algorithm}}")


@pytest.mark.parametrize(
    "body",
    [
        "\\lIf{$x$}{回傳 $y$ \\tcp*{說明}}",
        "\\lElse{回傳 $y$ \\tcc*{說明}}",
        "\\lForEach{$i \\in \\{1,2\\}$}{累加 \\tcp*[r]{說明}}",
        "\\lIf{$x$}{回傳 $y$} \\tcp*{說明}",
        "$s \\gets 0$ \\tcp*{初值}\\;",
        "$s \\gets 0$ \\tcp*{含 $\\{a\\}$ 的說明}\n\\;",
        "\\SetKwComment{Note}{// }{}\n\\lIf{$x$}{$y$ \\Note*{說明}}",
    ],
)
def test_algorithm_comment_that_adds_an_empty_numbered_line(repo: Path, lib: Path, body: str):
    r = check(repo, lib, "algorithm-comments", algorithm(body))
    assert r.returncode == 1, r.stdout
    assert "空行號" in r.stderr and "01-a.qmd" in r.stderr, r.stderr


@pytest.mark.parametrize(
    "body",
    [
        "\\lIf{$x$}{回傳 $y$ \\tcp*[f]{說明}}",
        "\\lIf(\\tcp*[f]{說明}){$x$}{回傳 $y$}",
        "$s \\gets 0$ \\tcp*{初值}",
        "$s \\gets 0$ \\tcp*[f]{初值}\\;",
        "$s \\gets 0$\\; \\tcp{整行註解}",
        "\\uIf{$x$}{ $y$ \\tcp*{區塊裡的行尾註解} }",
        "% $s$ \\tcp*{停用}\\;",
        "\\lIf{$x$}{$y$}\n$z$ \\tcp*{下一行的註解}",
    ],
)
def test_algorithm_comments_that_keep_the_line_count_pass(repo: Path, lib: Path, body: str):
    r = check(repo, lib, "algorithm-comments", algorithm(body))
    assert r.returncode == 0, r.stderr


# ---- 《篇名》\S N ----


OTHER = "---\ntitle: 03-01-別篇\n---\n\n## 1. 一\n\n## 2. 二\n\n### 2.1 二之一\n"


@pytest.mark.parametrize(
    "body",
    [
        raw("見《別篇》\\S 9 的做法。"),
        raw("見《別篇》\\S{}9 的做法。"),
        raw("見《03-01-別篇》\\S 1、\\S 9。"),
        raw("見《別篇》 \\S 1 至 \\S 9。"),
        "見《別篇》§9。\n",
        "見《別篇》§2.7。\n",
        raw("本文 \\S 7.7 的門檻。"),
        "見《別篇》\\S 9。\n",
    ],
)
def test_stale_section_number_behind_a_title_or_latex_sign(repo: Path, lib: Path, body: str):
    write(lib / "02-b.qmd", OTHER)
    r = check(repo, lib, "section-numbering", body)
    assert r.returncode == 1, r.stdout
    assert "無此節" in r.stderr and "01-a.qmd" in r.stderr, r.stderr


@pytest.mark.parametrize(
    "body",
    [
        raw("見《別篇》\\S 2、\\S 2.1 的做法。"),
        "見《別篇》§2.1，\n《別篇》 §1、§2。\n",  # 不是本檔的 §2.1
        raw("依《廢棄物清理法》\\S 28 與《ISO 42001》\\S 6.1 辦理。"),  # 不是本專案的文件
        "依《某標準》§6.1.2 辦理。\n",
        raw("規則 \\texttt{\\textbackslash S+} 與 \\Si{9}。"),
        "舉例：寫成「本篇 \\S 7.7」，或引 `《別篇》\\S 9` 示範寫法。\n",  # 正文裡的 \S 多半是在講寫法
    ],
)
def test_title_references_that_resolve_or_cannot_be_judged_pass(repo: Path, lib: Path, body: str):
    write(lib / "02-b.qmd", OTHER)
    r = check(repo, lib, "section-numbering", body)
    assert r.returncode == 0, r.stderr


def test_a_title_without_numbered_sections_cannot_be_judged(repo: Path, lib: Path):
    write(lib / "02-b.qmd", "---\ntitle: 別篇\n---\n\n## 自動編號的節\n")
    assert check(repo, lib, "section-numbering", raw("見《別篇》\\S 4。")).returncode == 0


# ---- 中文段落在原始檔中途斷行 ----


@pytest.mark.parametrize(
    ("body", "line"),
    [
        ("這一段中文在原始檔\n中途斷行。\n", 7),
        ("中文**粗體**\n後面接字。\n", 7),
        ("中文\n**粗體**在下一行。\n", 7),
        ("詳見\n[《別篇》](02-b.qmd)。\n", 7),
        ("- 清單項目的文字\n  接到下一行。\n", 7),
        ("::: {.callout-note}\n提示內容\n分成兩行。\n:::\n", 8),
        (raw("\\caption{這是一個很長的\n圖說}"), 8),
        (raw("甲乙\n\\textbf{丙丁}"), 8),
    ],
)
def test_a_line_break_between_two_cjk_characters_prints_a_space(repo: Path, lib: Path, body: str, line: int):
    xelatex(lib)
    r = check(repo, lib, "cjk-line-break", body)
    assert r.returncode == 1, r.stdout
    assert f"01-a.qmd:{line} " in r.stderr, r.stderr


@pytest.mark.parametrize(
    "body",
    [
        "全形標點之後換行，\n不會多出空白。\n換行在前（\n甲）也一樣。\n",
        "中文接英文\nAPI 與數字\n12 件。\n",
        "English words\nwrap here.\n",
        "## 1.1 小節標題\n緊接的內文。\n",
        "內文。\n\n- 第一項\n- 第二項\n\n| 甲 | 乙 |\n|----|----|\n| 丙 | 丁 |\n",
        "甲乙  丙丁\n--------  --------\n第一列    第二欄\n第二列    第二欄\n--------  --------\n",
        "```text\n中文\n中文\n```\n\n$$\n中\n文\n$$\n\n<!-- 中文\n中文 -->\n",
        "行末用反斜線強制換行\\\n下一行。\n",
        raw("甲乙%\n丙丁 \\\\\n戊己\n\n庚辛"),
        raw("% 甲乙\n% 丙丁\n\\node {甲};\n\\node {乙};"),
    ],
)
def test_line_breaks_that_add_no_space_pass(repo: Path, lib: Path, body: str):
    xelatex(lib)
    r = check(repo, lib, "cjk-line-break", body)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("metadata", ["format: pdf\n", "format: typst\n", "format: html\n"])
def test_only_xelatex_keeps_the_space(repo: Path, lib: Path, metadata: str):
    """LuaTeX-ja 會吃掉行末的空白，typst 與 html 不走 LaTeX：`format: pdf` 沒寫引擎就是 lualatex。"""
    write(lib / "_metadata.yml", metadata + "doc-lint: {}\n")
    r = check(repo, lib, "cjk-line-break", "中文\n中文。\n")
    assert r.returncode == 0 and "⊘" in r.stdout, r.stderr
