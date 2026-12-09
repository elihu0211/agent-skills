"""產物層：欄被壓成一兩字寬、內容印到紙張右外側或下外側。

這一類缺陷**無法從原始碼可靠判定**：會不會爆取決於「固定欄總寬 + X 欄最低可讀
寬」是否超出版面，而版面寬度隨字級、邊界、是否 landscape 而異。以原始碼啟發式
掃描，命中的表多半其實沒壞——誤報為主的守門沒有人會理它。產物層則是確定的：
逐字直排在 pdftotext 下就是連續的單字行。

紙外的判定受限於 pdftotext：起點整個落在紙外的字它不輸出，抓得到的是跨在紙張邊緣的字。右緣的長行必然有字
跨在邊緣；下緣只有剛好跨線的那一行抓得到。旋轉頁（landscape）的紙寬高要依 pdfinfo 的旋轉角度對調，
`-bbox` 寫的是旋轉前的值。（2026-12-09 於 poppler 26.12 實測）

跑之前先驗 PDF 有沒有落後原始碼。驗過期的產物全綠也不代表什麼，故不同步時直接
判為「跑不起來」而非通過。
"""

from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from lint import pdf, thresholds
from lint.files import Blocked
from lint.project import label
from lint.result import Finding, Result
from lint.text import CJK_START, display_width
from lint.tools import run_tool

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

#: XML 1.0 不收的控制字元；字型沒有對照表時 pdftotext 會原樣印出來
_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_ROTATION = re.compile(r"^Page\s+(\d+)\s+rot:\s+(\d+)", re.MULTILINE)
_SIZE = re.compile(r"^Page\s+(\d+)\s+size:\s+([\d.]+) x ([\d.]+)", re.MULTILINE)


def _cjk_only(s: str) -> bool:
    return bool(s) and all(ord(c) > CJK_START or c.isspace() for c in s)


def _pdftotext(exe: str, *args: str) -> str:
    return run_tool([exe, "-enc", "UTF-8", *args])


def _rotated_pages(pdftotext: str, path: Path) -> dict[int, bool]:
    """轉了 90 或 270 度的頁（從 1 起）→ 旋轉前是不是橫的。pdfinfo 與 pdftotext 同屬 poppler，先找同一個目錄。"""
    exe = shutil.which("pdfinfo", path=str(Path(pdftotext).parent)) or shutil.which("pdfinfo")
    if exe is None:
        raise Blocked("找不到 pdfinfo（與 pdftotext 同屬 poppler），讀不到頁面的旋轉角度")
    info = run_tool([exe, "-enc", "UTF-8", "-f", "1", "-l", "999999", str(path)])
    wide = {page: float(w) > float(h) for page, w, h in _SIZE.findall(info)}
    return {int(page): wide.get(page, False) for page, angle in _ROTATION.findall(info) if int(angle) % 180 == 90}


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


def _offpage(pdf: Path, bbox: str, rotated: dict[int, bool]) -> list[Finding]:
    """內容印到紙張右外側或下外側（使用標準 XML parser，避免正則刮標籤失誤）。

    `bbox` 是帶 XHTML namespace 的文件，所以用 `{*}` 比對；讀不懂或一頁都沒有是檢查跑不起來，不是通過。
    """
    out: list[Finding] = []
    try:
        root = ET.fromstring(_ILLEGAL_XML.sub("", bbox))
    except ET.ParseError as e:
        raise Blocked(f"{pdf.name}: 讀不懂 pdftotext -bbox 的輸出（{e}）") from e
    pages = root.findall(".//{*}page")
    if not pages:
        raise Blocked(f"{pdf.name}: pdftotext -bbox 的輸出裡沒有任何一頁")
    for i, page in enumerate(pages, 1):
        try:
            pw = float(page.attrib["width"])
            ph = float(page.attrib["height"])
        except (KeyError, ValueError):
            continue
        if i in rotated and (pw > ph) == rotated[i]:  # -bbox 寫的仍是旋轉前的方向
            pw, ph = ph, pw
        right: list[tuple[float, str]] = []
        bottom: list[tuple[float, str]] = []
        for word in page.findall(".//{*}word"):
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
    if (ready := pdf.prepare(root, res)) is None:
        return res
    exe, printed = ready
    limits = thresholds.of(root, NAME)
    # 只驗現有來源對應的 PDF：來源已改名或刪除而留在輸出目錄的舊 PDF 不是這個庫的產物
    pdfs = sorted({pdf.pdf_for(doc) for docs in printed.values() for doc in docs})
    for path in pdfs:
        res.findings += _crushed(path, _pdftotext(exe, str(path), "-"), limits)
        res.findings += _offpage(path, _pdftotext(exe, "-bbox", str(path), "-"), _rotated_pages(exe, path))
    res.summary = f"{len(pdfs)} 份無壓扁欄位、無內容印到紙外"
    return res


