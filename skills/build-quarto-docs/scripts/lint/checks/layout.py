"""產物層：欄被壓成一兩字寬、內容印到紙張右外側或下外側。

這一類缺陷**無法從原始碼可靠判定**：會不會爆取決於「固定欄總寬 + X 欄最低可讀
寬」是否超出版面，而版面寬度隨字級、邊界、是否 landscape 而異。以原始碼啟發式
掃描曾命中 22 張表而實際壞掉只有 5 張——誤報 21 張的守門沒有人會理它。產物層
則是確定的：逐字直排在 pdftotext 下就是連續的單字行。

跑之前先驗 PDF 有沒有落後原始碼。驗過期的產物全綠也不代表什麼，故不同步時直接
判為「跑不起來」而非通過。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

<<<<<<< HEAD
from lint import thresholds
=======
from lint import finding as _finding
>>>>>>> 7c0e773 (refactor(skills): unify shared libs, cross-harness hooks, and portable defaults)
from lint.finding import (
    CJK_START,
    Finding,
    Result,
    config,
    display_width,
    label,
    missing_tool,
    pdf_for,
    printed_in,
    run_tool,
    stale_outputs,
)

NAME = "layout"
STAGE = "pdf"
HINT = """  [欄位被壓成一兩字寬] 同一張表裡的 l / c / r 欄裝了長文字或長識別碼。
    那些欄不換行，吃光版面寬度後 X 欄只剩一兩個字。
    → 把裝敘述文字的固定欄改成 X，並配平 \\hsize 係數使其總和等於 X 欄數。
    → 表頭是長識別碼的矩陣型表格，用 \\rotatebox{90}{...} 把表頭轉直。

  [內容印到紙外] 有東西無法斷行且比剩餘行寬長，或表格衝出頁面下緣。
    → 長路徑／URL 寫在 \\texttt{} 裡（不可分割盒子）：改用 \\nolinkurl{}。
    → 過寬的數學式：行內式改行間式，並排式改用 aligned 拆行。
    → 下緣溢出通常是前一項的連帶結果：欄被壓窄使列變高，整表撐破版心。"""

# 壓扁的判定（連續幾行、每行多寬）是門檻（thresholds.yml 的 layout）。
#: 不同步清單印幾筆就夠交代，其餘只報數量。
STALE_PREVIEW = 5


def _cjk_only(s: str) -> bool:
    return bool(s) and all(ord(c) > CJK_START or c.isspace() for c in s)


def _pdftotext(exe: str, *args: str) -> str:
    return run_tool([exe, "-enc", "UTF-8", *args])


def _crushed(pdf: Path, text: str, limits: dict | None = None) -> list[Finding]:
    """欄被壓成一兩字寬：逐字直排在 pdftotext 下就是連續的單字行。"""
    limits = limits or thresholds.defaults()[NAME]
    min_run, width = limits["crush-run"], limits["crush-width"]
    run_len = worst = 0
    cur: list[str] = []
    sample: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if _cjk_only(s) and display_width(s.replace(" ", "")) <= width:
            run_len += 1
            cur.append(s)
            if run_len > worst:
                worst, sample = run_len, cur[-run_len:]
        else:
            run_len, cur = 0, []
    if worst >= min_run:
        return [Finding(f"欄被壓成一兩字寬：連續 {worst} 行 {sample[:6]}", pdf)]
    return []


def _offpage(pdf: Path, bbox: str) -> list[Finding]:
    """內容印到紙張右外側或下外側（使用標準 XML parser，避免正則刮標籤失誤）。"""
    out: list[Finding] = []
    try:
        root = ET.fromstring(f"<pages>{bbox}</pages>") if "<doc" not in bbox else ET.fromstring(bbox)
    except ET.ParseError:
        return out
    for i, page in enumerate(root.iter("page"), 1):
        try:
            pw = float(page.attrib["width"])
            ph = float(page.attrib["height"])
        except (KeyError, ValueError):
            continue
        right: list[tuple[float, str]] = []
        bottom: list[tuple[float, str]] = []
        for word in page.iter("word"):
            txt = (word.text or "").strip()
            try:
                x = float(word.attrib["xMax"])
                y = float(word.attrib["yMax"])
            except (KeyError, ValueError):
                continue
            if x > pw:
                right.append((x, txt))
            if y > ph:
                bottom.append((y, txt))
        if right:
            x, txt = max(right)
            out.append(Finding(f"頁 {i}: {txt!r} 右緣 {x:.0f} > 紙寬 {pw:.0f}", pdf))
        if bottom:
            y, txt = max(bottom)
            out.append(Finding(f"頁 {i}: {txt!r} 下緣 {y:.0f} > 紙高 {ph:.0f}", pdf))
    return out


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    if not config(root).xelatex:
        res.skipped = "本庫不是 xelatex／lualatex，沒有這些版面問題"
        return res
    exe = _finding.find_tool("pdftotext")
    if exe is None:
        res.blocked = missing_tool("pdftotext")
        return res

    # 先驗新鮮度：驗過期的產物全綠也不代表什麼，故不同步時判為「跑不起來」。
    printed = printed_in(root)
    if stale := stale_outputs(printed):
        head = "；".join(f.human() for f in stale[:STALE_PREVIEW])
        more = f"（另 {len(stale) - STALE_PREVIEW} 份）" if len(stale) > STALE_PREVIEW else ""
        res.blocked = f"PDF 與原始碼不同步，先 render 再驗：{head}{more}"
        return res

    limits = thresholds.of(root, NAME)
    # 只驗現有來源對應的 PDF：來源已改名或刪除而留在輸出目錄的舊 PDF 不是這個庫的產物
    pdfs = sorted({pdf_for(doc) for docs in printed.values() for doc in docs})
    for pdf in pdfs:
        res.findings += _crushed(pdf, _pdftotext(exe, str(pdf), "-"), limits)
        res.findings += _offpage(pdf, _pdftotext(exe, "-bbox", str(pdf), "-"))
    res.summary = f"{len(pdfs)} 份無壓扁欄位、無內容印到紙外"
    return res


