"""匯出 PDF：以 Microsoft PowerPoint 把 `.pptx` 轉成向量 PDF（內嵌字型，與投影所見一致）。

PowerPoint 開檔再另存是唯一能忠實呈現品牌字型與圓角形狀的路徑。macOS 以 AppleScript（`osascript`）、Windows 以
PowerShell 的 COM 自動化驅動它，兩條路徑做的事相同；其他平台沒有 PowerPoint，以 `ExportError` 停下，`.pptx` 照常產出。
匯出失敗或逾時以 `ExportError` 停下，不是警告後繼續。多個行程同時匯出時以檔案鎖串行，不會互相關掉對方的文件。

PowerPoint 以檔名辨認開著的簡報：使用者若開著同名的 `.pptx`（同一份或別的資料夾），`open` 不會重讀磁碟上的
新內容，`presentation 名稱` 也會指到使用者那份，結果匯出舊內容，還把使用者的簡報不存檔關掉。所以匯出前先在同一個
資料夾複製一份唯一檔名的副本，只開、只存、只關這份副本，結束後刪掉；同資料夾也沿用 PowerPoint 已有的檔案存取權。
"""

from __future__ import annotations

import base64
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

EXPORT_TIMEOUT_S = 180  # 一次匯出的上限：等檔案鎖與驅動 PowerPoint 各自不超過它；開檔的輪詢上限（20 秒）在腳本內

# macOS：路徑與檔名以 argv 傳入，不拼進腳本字串（路徑含引號或空白也安全）。只關自己開的那份：
# 以副本的唯一檔名取得 presentation，使用者已開著的簡報（含同名的）不受影響。
_APPLESCRIPT = """
on run argv
    set pptxFile to POSIX file (item 1 of argv)
    set pdfFile to POSIX file (item 2 of argv)
    set deckName to item 3 of argv
    tell application "Microsoft PowerPoint"
        open pptxFile
        repeat 40 times
            if exists presentation deckName then exit repeat
            delay 0.5
        end repeat
        if not (exists presentation deckName) then error "PowerPoint 20 秒內沒有開啟 " & deckName
        set deck to presentation deckName
        try
            save deck in pdfFile as save as PDF
        on error msg
            close deck saving no
            error msg
        end try
        close deck saving no
    end tell
end run
"""

# Windows：路徑以環境變數傳入、腳本以 -EncodedCommand 傳入，路徑含引號、空白或中文都不必跳脫。
# COM 的 Open 回傳的就是這份副本的物件，不必以檔名找簡報；只關它，PowerPoint 沒有別的簡報開著時才結束，
# 使用者自己開著的簡報不受影響。錯誤只印最內層例外的訊息與 HRESULT，處置依 HRESULT 判斷。
_ENV_PPTX, _ENV_PDF = "DECKSTYLE_EXPORT_PPTX", "DECKSTYLE_EXPORT_PDF"
_POWERSHELL = f"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
# 錯誤訊息以不帶 BOM 的 UTF-8 輸出；沒有主控台可設時（設定會丟例外）沿用預設，不擋匯出
try {{ [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) }} catch {{ }}
$app = $null
$deck = $null
try {{
    $app = New-Object -ComObject PowerPoint.Application
    # Open(FileName, ReadOnly, Untitled, WithWindow)：MsoTriState 的 msoTrue 是 -1、msoFalse 是 0；唯讀、不開視窗
    $deck = $app.Presentations.Open($env:{_ENV_PPTX}, -1, 0, 0)
    $deck.SaveAs($env:{_ENV_PDF}, 32)  # 32 = ppSaveAsPDF
}} catch {{
    $e = $_.Exception
    while ($null -ne $e.InnerException) {{ $e = $e.InnerException }}
    [Console]::Error.WriteLine(('{{0}} (0x{{1:X8}})' -f $e.Message.Trim(), $e.HResult))
    exit 1
}} finally {{
    try {{ if ($null -ne $deck) {{ $deck.Close() }} }} catch {{ }}
    try {{ if ($null -ne $app -and $app.Presentations.Count -eq 0) {{ $app.Quit() }} }} catch {{ }}
}}
"""


class ExportError(RuntimeError):
    """PDF 匯出失敗；訊息說明原因與處置。"""


# PowerPoint 卡住時回的錯誤碼。macOS（AppleScript）：-9074（儲存失敗）、-2700（AppleEvent 逾時）、
# -609（連線失效）、-1712（逾時）；實測這些失敗前，PowerPoint 的系統日誌都有儲存對話框
# （openAndSavePanelService），恢復都發生在 PowerPoint 行程重啟之後。Windows（COM 的 HRESULT）：
# 0x80010001（呼叫被拒，PowerPoint 正忙或停在對話框）、0x8001010A（請稍後再試）、0x800706BA（RPC 伺服器
# 無法使用，PowerPoint 已結束）、0x800706BE（遠端程序呼叫失敗）。
_STUCK = {
    "darwin": ("(-9074)", "(-2700)", "(-609)", "(-1712)", " -9074", " -2700", " -609", " -1712"),
    "win32": ("0x80010001", "0x8001010A", "0x800706BA", "0x800706BE"),
}
_REMEDY = {
    "darwin": "PowerPoint 可能停在儲存對話框或卡住了。切到 PowerPoint 關掉對話框與殘留開著的簡報；"
    "仍失敗就結束 PowerPoint（先存好自己的檔案）再重跑。",
    "win32": "PowerPoint 可能停在對話框或卡住了。切到 PowerPoint 關掉對話框與殘留開著的簡報；"
    "仍失敗就在工作管理員結束 POWERPNT.EXE（先存好自己的檔案）再重跑。",
}
_NOT_REGISTERED = "0x80040154"  # REGDB_E_CLASSNOTREG：沒有註冊 PowerPoint.Application，即沒裝桌面版


def _hint(platform: str, stderr: str) -> str:
    """錯誤碼屬於已知的一類時附上處置；其餘錯誤原樣，不猜原因。"""
    if platform == "win32" and _NOT_REGISTERED in stderr:
        return "\n處置：這台 Windows 沒有可供自動化的桌面版 PowerPoint；安裝 Microsoft 365 或 Office 的桌面版後重跑。"
    if any(code in stderr for code in _STUCK.get(platform, ())):
        return f"\n處置：{_REMEDY[platform]}"
    return ""


def _run_macos(copy: Path, pdf: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["osascript", "-", str(copy), str(pdf), copy.name],
        input=_APPLESCRIPT,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=EXPORT_TIMEOUT_S,
        check=False,
    )


def _run_windows(copy: Path, pdf: Path) -> subprocess.CompletedProcess[str]:
    script = base64.b64encode(_POWERSHELL.encode("utf-16-le")).decode("ascii")  # -EncodedCommand 收 UTF-16LE 的 Base64
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
        env={**os.environ, _ENV_PPTX: str(copy), _ENV_PDF: str(pdf)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=EXPORT_TIMEOUT_S,
        check=False,
    )


def _run_libreoffice(copy: Path, pdf: Path) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise FileNotFoundError("soffice")
    out_dir = copy.parent
    r = subprocess.run(
        [exe, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(out_dir), str(copy)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=EXPORT_TIMEOUT_S,
        check=False,
    )
    produced = out_dir / f"{copy.stem}.pdf"
    if r.returncode == 0 and produced.is_file():
        produced.replace(pdf)
    return r


# 平台 → (驅動 PowerPoint 的函式, 執行檔, 找不到執行檔時的說明)
_DRIVERS = {
    "darwin": (_run_macos, "osascript", "macOS 內建的 osascript 不在 PATH 上"),
    "win32": (_run_windows, "powershell", "Windows 內建的 PowerShell（powershell.exe）不在 PATH 上"),
}


def has_libreoffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def supported(platform: str = sys.platform) -> bool:
    """這個平台有沒有匯出 PDF 的原生 PowerPoint 路徑（macOS 與 Windows）；其他平台可選 LibreOffice 後備。"""
    return platform in _DRIVERS


def _try_lock(fh: IO[str]) -> None:
    """不等待地取得排他鎖；拿不到就丟 OSError。"""
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fh: IO[str]) -> None:
    if sys.platform == "win32":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh, fcntl.LOCK_UN)


@contextmanager
def _exclusive(timeout: float) -> Iterator[None]:
    """跨行程的檔案鎖：同時匯出的行程輪流用 PowerPoint；等太久就停，不無限期卡住。"""
    lock = Path(tempfile.gettempdir()) / "deckstyle-powerpoint-export.lock"
    deadline = time.monotonic() + timeout
    with lock.open("w") as fh:
        while True:
            try:
                _try_lock(fh)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ExportError(
                        f"等了 {timeout:g} 秒，另一個 deckstyle 行程還在用 PowerPoint 匯出：等它結束再重跑。"
                    ) from None
                time.sleep(0.5)
        try:
            yield
        finally:
            _unlock(fh)


def _discard(path: Path) -> None:
    """刪掉副本。Windows 上 PowerPoint 剛關檔時可能還沒放開檔案，稍等重試；仍刪不掉就留著（逾時訊息會點名它）。"""
    for _ in range(10):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.5)


def export_pdf(
    pptx: Path,
    pdf: Path,
    *,
    platform: str = sys.platform,
    backend: str | None = None,
) -> None:
    """匯出向量 PDF：依 `backend`（`auto`|`powerpoint`|`libreoffice`，預設讀 `DECKSTYLE_PDF_BACKEND` 或 `auto`）驅動；失敗丟 `ExportError`。"""
    chosen = (backend or os.environ.get("DECKSTYLE_PDF_BACKEND") or "auto").lower()
    use_lo = chosen == "libreoffice" or (chosen == "auto" and platform not in _DRIVERS and has_libreoffice())
    if not use_lo and platform not in _DRIVERS:
        raise ExportError(
            f"PDF 匯出需要 macOS 或 Windows 上的 Microsoft PowerPoint，或安裝 LibreOffice（soffice），這個平台（{platform}）沒有；"
            f"{pptx.name} 已照常產出，要 PDF 就在裝有 PowerPoint 或 LibreOffice 的機器重跑。"
        )
    if use_lo:
        run_driver, exe, missing = _run_libreoffice, "soffice", "請安裝 LibreOffice（soffice 不在 PATH 上）"
    else:
        run_driver, exe, missing = _DRIVERS[platform]
    pdf.unlink(missing_ok=True)
    pptx = pptx.resolve()
    copy = pptx.with_name(f"deckstyle-export-{secrets.token_hex(6)}{pptx.suffix}")
    shutil.copyfile(pptx, copy)
    try:
        with _exclusive(EXPORT_TIMEOUT_S):
            run = run_driver(copy, pdf.resolve())
    except FileNotFoundError:
        if chosen == "auto" and not use_lo and has_libreoffice():
            try:
                with _exclusive(EXPORT_TIMEOUT_S):
                    run = _run_libreoffice(copy, pdf.resolve())
                exe = "soffice"
            except FileNotFoundError:
                raise ExportError(f"找不到 {exe}：{missing}；.pptx 已照常產出，不加 --pdf 就不需要它。") from None
        else:
            raise ExportError(f"找不到 {exe}：{missing}；.pptx 已照常產出，不加 --pdf 就不需要它。") from None
    except subprocess.TimeoutExpired:
        raise ExportError(
            f"PDF 匯出 {pptx.name} 逾時（{EXPORT_TIMEOUT_S} 秒）：確認沒有對話框卡住，"
            f"並關掉殘留開著的 {copy.name} 後重試。"
        ) from None
    finally:
        _discard(copy)
    if run.returncode != 0:
        stderr = run.stderr.strip()
        if chosen == "auto" and not use_lo and has_libreoffice():
            with _exclusive(EXPORT_TIMEOUT_S):
                lo_run = _run_libreoffice(pptx, pdf.resolve())
            if lo_run.returncode == 0 and pdf.is_file() and pdf.stat().st_size > 0:
                from . import pdffonts

                pdffonts.compact(pdf)
                return
        raise ExportError(
            f"PowerPoint 匯出 {pptx.name} 失敗（{exe} 結束碼 {run.returncode}）：{stderr}{_hint(platform, stderr)}"
        )
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise ExportError(f"PDF 匯出回報成功，但沒有產出 {pdf}。")
    from . import pdffonts  # 用到才載入：命令列的 lint 入口（scripts/lint.py）不帶 fontTools 與 pikepdf

    pdffonts.compact(pdf)  # PowerPoint for Mac 每頁各嵌一份帶整套字形程式的 CFF 子集，展開後小一兩個數量級
