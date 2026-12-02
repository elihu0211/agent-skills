"""產物層的共用：來源對應的 PDF 在哪、是否比來源舊，以及兩支 PDF 檢查共用的前置。

PDF 沒產出或舊於來源時判為「跑不起來」而不是通過：驗過期的產物全綠也不代表什麼。
在 Quarto 的 post-render 裡執行時，只驗這次編出的 PDF：只編一份文件時，別份還沒編不是這次的問題。
"""

from __future__ import annotations

import os
from pathlib import Path

from lint.files import frontmatter, read_text
from lint.library import printed_in
from lint.project import output_dir, project_root
from lint.result import Finding, Result
from lint.settings import config
from lint.tools import locate, missing_tool


def pdf_for(src: Path) -> Path:
    """來源檔對應的 PDF：Quarto 依來源相對於專案根的路徑，鏡射到輸出根底下；frontmatter 的 output-file 改檔名。"""
    project = project_root(src)
    rel = src.resolve().relative_to(project)
    name = frontmatter(read_text(src)).get("output-file")
    target = rel.with_name(str(name)) if name else rel
    return output_dir(project) / target.with_suffix(".pdf")


def stale_outputs(printed: dict[Path, list[Path]]) -> list[Finding]:
    """`printed_in` 的結果裡，哪些地方讓產物層沒得驗：PDF 沒產出、舊於原始碼，或片段沒人 include。
    一份文件還沒編只報一次，不逐個片段重複。"""
    out: list[Finding] = []
    missing: set[Path] = set()
    for src, docs in printed.items():
        if not docs:
            out.append(Finding("沒有任何文件 include 它，沒有 PDF 可驗", src))
        for doc in docs:
            pdf = pdf_for(doc)
            if not pdf.exists():
                if doc not in missing:
                    missing.add(doc)
                    out.append(Finding("尚未產出 PDF", doc))
            elif src.stat().st_mtime > pdf.stat().st_mtime:
                out.append(Finding("PDF 舊於原始碼", src))
    return out


#: Quarto 在 post-render 時把這次編出的檔案（相對專案根、一行一個）放在這個環境變數
#: （2026-12-02 核對 https://quarto.org/docs/projects/scripts.html，並於 Quarto 1.11.9 實測）
RENDERED = "QUARTO_PROJECT_OUTPUT_FILES"
#: 這些檢查適用的 PDF 引擎：Unicode 的 TeX 引擎（門檻以 xelatex 編的文件校準）
ENGINES = ("xelatex", "lualatex")


def rendered_pdfs(project: Path) -> set[Path] | None:
    """在 Quarto 的 post-render 裡：這次編出的 PDF；不是由 Quarto 呼叫時回 None（驗全部）。"""
    listed = os.environ.get(RENDERED)
    if listed is None:
        return None
    return {(project / line).resolve() for line in listed.splitlines() if line.strip().endswith(".pdf")}


def prepare(root: Path, res: Result) -> tuple[str, dict[Path, list[Path]]] | None:
    """PDF 檢查開始前的共同條件：引擎適用、有 pdftotext、要驗的 PDF 都比來源新。

    不成立時把原因寫進 `res`（skipped 或 blocked）並回 None；成立時回（pdftotext 路徑, 要驗的 `printed_in` 結果）。
    """
    engine = config(root).pdf_engine
    if engine is None:
        res.skipped = "本庫的輸出格式沒有 pdf（LaTeX），沒有這些版面問題"
        return None
    if engine not in ENGINES:
        res.skipped = f"本庫的 PDF 引擎是 {engine}；這些檢查只適用 {'／'.join(ENGINES)}"
        return None
    exe = locate("pdftotext")
    if exe is None:
        res.blocked = missing_tool("pdftotext")
        return None
    printed = printed_in(root)
    if (rendered := rendered_pdfs(project_root(root))) is not None:
        kept = {src: [d for d in docs if pdf_for(d).resolve() in rendered] for src, docs in printed.items()}
        printed = {src: docs for src, docs in kept.items() if docs}
        if not printed:
            res.skipped = "這次 quarto render 沒有編到本庫的 PDF"
            return None
    if stale := stale_outputs(printed):
        res.blocked = f"PDF 與原始碼不同步（{len(stale)} 處），先 render 再驗：{stale[0].human()}"
        return None
    return exe, printed
