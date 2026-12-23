"""各支檢查：各一組好檔與壞檔，以 hook 呼叫的方式（腳本加檔案）跑，驗結束碼與訊息。"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import bbox_doc, bbox_page, run_check, write
from lint import tools
from lint.checks import float_adjacency, layout
from lint.files import Blocked
from lint.tools import locate

GOOD = "---\ntitle: 別篇\ntype: spec\n---\n\n## 1. 本篇界定的事\n\n本篇說明一件事，見 [別篇](02-b.qmd)。\n"
#: 不需要任何宣告就會在每個庫上跑的來源層檢查。
SOURCE_CHECKS = (
    "links",
    "forbidden-chars",
    "punctuation",
    "section-numbering",
    "table-columns",
    "table-template",
    "tikz-layout",
    "mermaid",
    "unparsed-markdown",
    "algorithm-comments",
)


def lint(repo: Path, check: str, doc: Path, *args: str):
    return run_check(repo, check, *args, str(doc.relative_to(repo)))


def declare(lib: Path, text: str) -> None:
    """改寫文件庫的 `_metadata.yml`：庫的守門設定都在這裡，不在 hook。沒寫 doc-lint 的補上空宣告（仍是文件庫）。"""
    write(lib / "_metadata.yml", text if "doc-lint" in text else text + "doc-lint: {}\n")


def test_a_clean_document_passes_the_source_checks(repo: Path, lib: Path):
    write(lib / "02-b.qmd", GOOD)
    doc = write(lib / "01-a.qmd", GOOD)
    for check in SOURCE_CHECKS:
        r = lint(repo, check, doc)
        assert r.returncode == 0, (check, r.stderr)
    declare(lib, "doc-lint:\n  types: [spec, reference]\n")
    assert lint(repo, "doc-type", doc).returncode == 0


@pytest.mark.parametrize(
    ("check", "bad", "message"),
    [
        ("links", "見 [不存在](missing-file.qmd)。\n", "死連結"),
        ("forbidden-chars", "步驟 ① 先做。\n", "禁用字元"),
        ("punctuation", "中文,半形逗號。\n", "半形"),
        ("section-numbering", "## 3. 跳號\n", "缺少"),
        ("table-columns", "\\begin{tabular}{p{3cm}}a\\end{tabular}\n", "p{固定寬度}"),
        ("table-template", "\\begin{tabularx}{\\linewidth}{X}a\\\\\\end{tabularx}\n", "無 \\caption"),
        ("unparsed-markdown", "```{=latex}\n**重點**\n```\n", "粗體"),
        ("algorithm-comments", "```{=latex}\n\\begin{algorithm}\n$x$ \\tcp*{y}\\;\n\\end{algorithm}\n```\n", "空行號"),
        ("tikz-layout", "\\begin{tikzpicture}[x]\n\\node at (1,2) {a};\n\\end{tikzpicture}\n", "絕對座標"),
        (
            "mermaid",
            "```mermaid\nflowchart LR\n    subgraph 現場\n        A --> B\n    end\n```\n",
            "fill:transparent",
        ),
    ],
)
def test_each_source_check_fails_on_its_violation(repo: Path, lib: Path, check: str, bad: str, message: str):
    doc = write(lib / "01-a.qmd", GOOD + "\n" + bad)
    r = lint(repo, check, doc)
    assert r.returncode == 1, r.stdout
    assert message in r.stderr
    assert "01-a.qmd" in r.stderr


def test_a_check_reads_the_whole_library_not_just_the_passed_file(repo: Path, lib: Path):
    write(lib / "01-a.qmd", GOOD)
    bad = write(lib / "02-b.qmd", GOOD + "\n步驟 ② 先做。\n")
    # 只傳一份好檔，仍會整庫檢查而報出另一份的違規
    r = lint(repo, "forbidden-chars", lib / "01-a.qmd")
    assert r.returncode == 1
    assert bad.name in r.stderr


def test_files_outside_any_library_are_not_checked(repo: Path):
    stray = write(repo / "demo" / "notes" / "x.qmd", "步驟 ① 先做。\n")
    r = lint(repo, "forbidden-chars", stray)
    assert r.returncode == 0
    assert "不屬於任何文件庫" in r.stdout


def test_doc_type_rejects_unknown_and_missing_type(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [spec, reference]\n")
    write(lib / "01-a.qmd", GOOD.replace("type: spec", "type: blog"))
    r = run_check(repo, "doc-type", str(lib))
    assert r.returncode == 1
    assert "未知的 type" in r.stderr

    write(lib / "01-a.qmd", "---\ntitle: x\n---\n\n## 1. a\n")
    r = run_check(repo, "doc-type", str(lib))
    assert "缺少 type" in r.stderr


def test_doc_type_paper_needs_citations_and_numbered_sections(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [paper, spec]\n  paper-type: paper\n")
    write(lib / "01-a.qmd", GOOD.replace("type: spec", "type: paper"))
    r = run_check(repo, "doc-type", str(lib))
    assert r.returncode == 1
    assert "文獻引用僅" in r.stderr
    cited = GOOD.replace("type: spec", "type: paper") + "\n見 [@a; @b; @c]。\n"
    write(lib / "01-a.qmd", cited)
    r = run_check(repo, "doc-type", str(lib))
    assert r.returncode == 0, r.stderr


def test_citations_need_keys_in_the_bibliography(repo: Path, lib: Path):
    declare(lib, "bibliography: references.bib\n")
    write(lib / "references.bib", "@article{known,\n  title={x},\n}\n")
    doc = write(lib / "01-a.qmd", GOOD + "\n已知 [@known]，未知 [@unknown]。\n")
    r = lint(repo, "citations", doc)
    assert r.returncode == 1
    assert "unknown" in r.stderr

    write(lib / "01-a.qmd", GOOD + "\n已知 [@known]。\n")
    assert lint(repo, "citations", doc).returncode == 0


def test_citations_without_a_bibliography_file_is_blocked_not_a_content_failure(repo: Path, lib: Path):
    declare(lib, "bibliography: references.bib\n")
    doc = write(lib / "01-a.qmd", GOOD)
    r = lint(repo, "citations", doc)
    assert r.returncode == 2


# ---- 守門範圍由庫自己決定 ----


def test_checks_whose_premise_is_missing_skip_themselves(repo: Path, lib: Path):
    """沒有 bibliography、沒宣告文體詞彙、不編 LaTeX PDF：該庫沒有這些檢查要守的東西，略過而不是失敗。"""
    declare(lib, "format: typst\n")
    doc = write(lib / "01-a.qmd", "---\ntitle: x\n---\n\n沒有 type，也沒有書目 [@nowhere]。\n")
    for check in ("citations", "doc-type", "layout", "float-adjacency"):
        r = lint(repo, check, doc)
        assert r.returncode == 0, (check, r.stderr)
        assert "⊘" in r.stdout, check


def test_a_new_library_is_covered_without_any_registration(repo: Path):
    """範本：新目錄放一個 _metadata.yml，通用檢查就套用，不需動 hook。"""
    fresh = repo / "demo" / "notes"
    write(fresh / "_metadata.yml", "doc-lint: {}  # 新庫只要宣告\n")
    doc = write(fresh / "a.qmd", "中文,半形逗號。\n")
    r = lint(repo, "punctuation", doc)
    assert r.returncode == 1
    assert "半形" in r.stderr


def test_a_library_can_skip_a_check_it_declares_inapplicable(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", "中文,半形逗號。\n")
    assert lint(repo, "punctuation", doc).returncode == 1
    declare(lib, "doc-lint:\n  skip: [punctuation]  # 理由寫這裡\n")
    r = lint(repo, "punctuation", doc)
    assert r.returncode == 0
    assert "宣告略過" in r.stdout


@pytest.mark.parametrize(
    "bad",
    [
        "doc-lint:\n  chekcs: [links]\n",  # 鍵拼錯：寧可擋下，不讓檢查悄悄少跑
        "doc-lint:\n  skip: [no-such-check]\n",
        "doc-lint:\n  types: [a]\n  paper-type: b\n",
        "doc-lint:\n  types: a, b\n",
        "doc-lint:\n  types: [a]\ndoc-lint:\n  types: [b]\n",  # 重複的鍵：Quarto 也讀不了
        "bibliography: {a: b.bib}\n",
    ],
)
def test_a_misspelled_library_config_is_blocked_not_ignored(repo: Path, lib: Path, bad: str):
    declare(lib, bad)
    doc = write(lib / "01-a.qmd", GOOD)
    r = lint(repo, "links", doc)
    assert r.returncode == 2
    assert "設定有誤" in r.stderr or "重複的鍵" in r.stderr  # 重複的鍵在找庫時就擋下


def test_a_markdown_only_library_is_checked_for_links_and_punctuation(repo: Path):
    docs = repo / "demo" / "plain"
    write(docs / "_metadata.yml", "doc-lint: {}  # 純 Markdown 文件庫\n")
    write(docs / "README.md", "索引見 [甲](a.md)。\n")
    bad = write(docs / "a.md", "中文,半形逗號，見 [乙](missing.md)。\n")
    r = lint(repo, "punctuation", bad)
    assert r.returncode == 1
    assert "a.md" in r.stderr
    assert lint(repo, "links", bad).returncode == 1


def test_markdown_code_is_literal_and_qmd_code_fences_are_skipped(repo: Path):
    """.md 與 .qmd 的程式圍欄與行內程式碼都不當正文標點；僅保留 .qmd 的 raw LaTeX 圍欄（```{=latex}）。"""
    docs = repo / "demo" / "plain"
    write(docs / "_metadata.yml", "doc-lint: {}  # 純 Markdown 文件庫\n")
    code = "說明\n\n```mermaid\n未上工 --> 工作中: 掃卡\n```\n\n呼叫 `judge(烘乾分鐘, 重量)` 即可。\n"
    assert lint(repo, "punctuation", write(docs / "a.md", code)).returncode == 0
    assert lint(repo, "punctuation", write(docs / "b.qmd", code)).returncode == 0
    raw_tex = "```{=latex}\n\\caption{中文,測試}\n```\n"
    assert lint(repo, "punctuation", write(docs / "c.qmd", raw_tex)).returncode == 1


def test_links_ignore_file_declared_by_the_project(repo: Path, lib: Path):
    write(lib / "02-b.qmd", GOOD)
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [舊文](retired/old.qmd)。\n")
    assert lint(repo, "links", doc).returncode == 1
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  link-ignore: tools/link-ignore.txt\n")
    assert lint(repo, "links", doc).returncode == 2  # 宣告了卻找不到清單：設定錯，不是內容違規
    write(repo / "tools" / "link-ignore.txt", "# 已退役\nretired/\n")
    assert lint(repo, "links", doc).returncode == 0


def test_links_check_link_text_and_section_of_the_target(repo: Path, lib: Path):
    write(lib / "02-b.qmd", '---\ntitle: "01-02-乙篇"\ntype: spec\n---\n\n## 1. 乙\n')
    doc = write(lib / "01-a.qmd", GOOD.replace("[別篇](02-b.qmd)", "[錯的名稱](02-b.qmd) §5"))
    r = lint(repo, "links", doc)
    assert r.returncode == 1
    assert "與目標標題" in r.stderr
    assert "無此節" in r.stderr


@pytest.mark.parametrize("check", SOURCE_CHECKS)
def test_an_unreadable_file_blocks_every_source_check(repo: Path, lib: Path, check: str):
    """非法 UTF-8：不默默替換字元而放行，也不報成內容違規。"""
    write(lib / "02-b.qmd", GOOD)
    bad = lib / "01-a.qmd"
    bad.write_bytes(b"\xff\xfe" + GOOD.encode())
    r = lint(repo, check, bad)
    assert r.returncode == 2, (check, r.stdout, r.stderr)
    assert "非法 UTF-8" in r.stderr


def test_outside_a_quarto_project_is_blocked(tmp_path: Path):
    doc = write(tmp_path / "demo" / "docs" / "a.qmd", "x")
    r = run_check(tmp_path, "links", str(doc))
    assert r.returncode == 2
    assert "_quarto.yml" in r.stderr


# ---- 產物層 ----


def test_product_checks_are_blocked_until_the_pdf_exists(repo: Path, lib: Path):
    if shutil.which("pdftotext") is None:
        pytest.skip("無 pdftotext")
    doc = write(lib / "01-a.qmd", GOOD)
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    for check in ("layout", "float-adjacency"):
        r = lint(repo, check, doc)
        assert r.returncode == 2, (check, r.stdout)
        assert "render" in r.stderr


def test_layout_detects_crushed_columns_and_off_page_text():
    crushed = "正文\n" + "\n".join(["欄", "被", "壓", "扁", "了"]) + "\n正文\n"
    assert layout._crushed(Path("x.pdf"), crushed)
    assert not layout._crushed(Path("x.pdf"), "一行很長的正常中文句子，不會被判成壓扁。\n" * 6)

    bbox = bbox_doc(bbox_page((600.0, 20.0, "跑出去"), (100.0, 900.0, "掉下去")))
    msgs = " ".join(f.message for f in layout._offpage(Path("x.pdf"), bbox, {}))
    assert "跑出去" in msgs
    assert "掉下去" in msgs


def test_layout_measures_rotated_pages_by_their_turned_size():
    """pdftotext 對旋轉頁（landscape）回報未旋轉的紙寬高，字的座標卻是轉過的。"""
    bbox = bbox_doc(bbox_page((700.0, 20.0, "橫頁行尾")), bbox_page((700.0, 600.0, "橫頁掉下去")))
    msgs = [f.message for f in layout._offpage(Path("x.pdf"), bbox, {1: False, 2: False})]
    assert len(msgs) == 1 and "頁 2" in msgs[0] and "下緣 600 > 紙高 595" in msgs[0], msgs
    turned = bbox_doc(bbox_page((700.0, 20.0, "橫頁行尾"), width=841.89, height=595.28))
    assert not layout._offpage(Path("x.pdf"), turned, {1: False})  # 已經寫轉過的尺寸就不再對調


@pytest.mark.parametrize("output", ["", "<html><body>沒收尾", "<html><body><doc></doc></body></html>"])
def test_layout_unreadable_bbox_output_is_blocked_not_passed(output: str):
    with pytest.raises(Blocked):
        layout._offpage(Path("x.pdf"), output, {})


def test_layout_tolerates_control_characters_in_the_text_layer():
    bbox = bbox_doc(bbox_page((600.0, 20.0, "a\x01\x0cb")))
    assert layout._offpage(Path("x.pdf"), bbox, {})


def _tiny_pdf(path: Path, *pages: tuple[int, str]) -> None:
    """手寫的最小 PDF（A4、Helvetica），每頁給 (旋轉角度, 內容串流)；不需要 TeX。"""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, (rotate, stream) in enumerate(pages):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Rotate {rotate} "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode("ascii")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii")
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode("ascii")
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    path.write_bytes(out)


def test_poppler_pdftotext_wins_over_an_earlier_xpdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    exe = "pdftotext.exe" if os.name == "nt" else "pdftotext"
    for flavour in ("xpdf", "poppler"):
        (tmp_path / flavour).mkdir()
        (tmp_path / flavour / exe).write_bytes(b"")
        (tmp_path / flavour / exe).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join(str(tmp_path / d) for d in ("xpdf", "poppler")))
    monkeypatch.setattr(tools, "_is_poppler", lambda found: Path(found).parent.name == "poppler")
    assert Path(tools.locate("pdftotext")).parent.name == "poppler"
    # 只有 xpdf 時照樣回它，錯誤留給執行時說明
    monkeypatch.setenv("PATH", str(tmp_path / "xpdf"))
    monkeypatch.setattr(tools, "platforms", lambda: {"tools": {}})
    assert Path(tools.locate("pdftotext")).parent.name == "xpdf"


def test_layout_reads_what_the_real_pdftotext_prints(tmp_path: Path):
    exe = locate("pdftotext")
    # xpdf 的 pdftotext（Git for Windows 附的那種）沒有 -bbox
    if exe is None or shutil.which("pdfinfo") is None or "Poppler" not in subprocess.run(
            [exe, "-v"], capture_output=True, encoding="utf-8", errors="replace", check=False).stderr:
        pytest.skip("無 poppler")
    doc = tmp_path / "t.pdf"
    _tiny_pdf(
        doc,
        (0, "BT /F1 12 Tf 560 700 Td (OFFTHEPAPER) Tj ET"),
        # 旋轉 90 度的頁：文字矩陣跟著轉，寫在橫向紙面 x=700 處，仍在紙內
        (90, "BT /F1 12 Tf 0 1 -1 0 100 700 Tm (INSIDE) Tj ET"),
    )
    bbox = layout._pdftotext(exe, "-bbox", str(doc), "-")
    findings = layout._offpage(doc, bbox, layout._rotated_pages(exe, doc))
    assert len(findings) == 1 and "頁 1" in findings[0].message and "右緣" in findings[0].message, findings


def test_shared_bibliography_is_a_settings_file(repo: Path, lib: Path):
    """書目放在庫外讓幾個庫共用時，只改它也要驗到引用它的庫。"""
    bib = write(repo / "bib" / "shared.bib", "@article{known,\n  title={x},\n}\n")
    declare(lib, "bibliography: ../../bib/shared.bib\n")
    write(lib / "01-a.qmd", "見 [@known]。\n")
    assert lint(repo, "citations", bib).returncode == 0
    write(bib, "@article{renamed,\n  title={x},\n}\n")
    r = lint(repo, "citations", bib)
    assert r.returncode == 1 and "known" in r.stderr, (r.stdout, r.stderr)


def test_float_adjacency_fingerprints_ignore_latex_noise():
    assert float_adjacency._plain(r"\textbf{甲}與\texttt{EMS\_P\_46} [乙](u.qmd)") == "甲與EMS_P_46乙"
    text = (
        "## 1. 標題\n\n導入段落在這裡。\n\n"
        "\\begin{table}\n\\caption{表的標題文字很長很長}\\label{tbl:x}\n\\end{table}\n"
    )
    ((line, label, cap, leads),) = float_adjacency._floats(text)
    assert (line, label) == (5, "tbl:x")
    assert cap == "表的標題文字很長很長"
    assert leads


def test_mermaid_checks_theme_colors_and_sequence_rect(repo: Path, lib: Path):
    good = write(
        lib / "01-good.md",
        "# 圖\n\n```mermaid\nflowchart LR\n"
        '    subgraph S1["接入"]\n        A --> B\n    end\n'
        "    style S1 fill:transparent,stroke:#2563EB,stroke-width:1.5px\n```\n",
    )
    assert lint(repo, "mermaid", good).returncode == 0

    bad = write(
        lib / "02-bad.md",
        "# 壞圖\n\n```mermaid\n%%{init: {'theme': 'base'}}%%\nsequenceDiagram\n"
        "    rect rgb(248, 250, 252)\n        A->>B: 呼叫\n    end\n```\n",
    )
    r = lint(repo, "mermaid", bad)
    assert r.returncode == 1
    assert "init" in r.stderr
    assert "rect rgb" in r.stderr
