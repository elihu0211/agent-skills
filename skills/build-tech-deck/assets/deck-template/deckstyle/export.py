"""匯出 PDF：把 `.pptx` 轉成向量 PDF（內嵌字型）。後端先選定再執行，失敗就照實回報，不偷換另一個後端。

PowerPoint 開檔再另存是唯一能忠實呈現品牌字型與圓角形狀的路徑，有裝就用它：macOS 以 AppleScript（`osascript`）、
Windows 以 PowerShell 的 COM 自動化驅動，兩條路徑做的事相同。沒有 PowerPoint 的機器（含 Linux）才用 LibreOffice
（`soffice --headless --convert-to pdf`）。`DECKSTYLE_PDF_BACKEND`（auto｜powerpoint｜libreoffice）可指定後端。
PowerPoint 裝了卻匯出失敗（卡在對話框、檔案壞掉）時照實停下並附處置，不改用 LibreOffice 產出另一種樣子的 PDF。
找工具的位置與安裝方式在資料檔 `platforms.yml`。多個行程同時匯出時以檔案鎖串行，不會互相關掉對方的文件。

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
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from . import platforms

EXPORT_TIMEOUT_S = 180  # 一次匯出的上限：等檔案鎖與驅動匯出程式各自不超過它；PowerPoint 開檔的輪詢上限（20 秒）在腳本內
_PROBE_TIMEOUT_S = 30
BACKEND_ENV = "DECKSTYLE_PDF_BACKEND"
CHOICES = ("auto", "powerpoint", "libreoffice")

# macOS：路徑與檔名以 argv 傳入，不拼進腳本字串（路徑含引號或空白也安全）。只關自己開的那份：
# 以副本的唯一檔名取得 presentation，使用者已開著的簡報（含同名的）不受影響。
_APPLESCRIPT = """
on run argv
    set pptxFile to POSIX file (item 1 of argv)
    set pdfFile to POSIX file (item 2 of argv)
    set deckName to item 3 of argv
    tell application "Microsoft PowerPoint"
        -- 先關掉先前當掉的匯出留下、還開著的副本（檔名都以 deckstyle-export- 開頭，只有 deckstyle 會建；
        -- 呼叫端持有檔案鎖，此刻沒有別的匯出在用）
        repeat 20 times
            try
                close (first presentation whose name starts with "deckstyle-export-") saving no
            on error
                exit repeat
            end try
        end repeat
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
    # 先關掉先前當掉的匯出留下、還開著的副本（檔名以 deckstyle-export- 開頭，只有 deckstyle 會建；呼叫端持有檔案鎖）
    try {{
        foreach ($i in 1..20) {{
            $stale = $null
            foreach ($p in $app.Presentations) {{ if ($p.Name -like 'deckstyle-export-*') {{ $stale = $p; break }} }}
            if ($null -eq $stale) {{ break }}
            $stale.Close()
        }}
    }} catch {{ }}
    # Open(FileName, ReadOnly, Untitled, WithWindow)：MsoTriState 的 msoTrue 是 -1、msoFalse 是 0；唯讀、不開視窗
    # （Microsoft Learn 的 Presentations.Open 與 MsoTriState，2026-12-02 核對）
    $deck = $app.Presentations.Open($env:{_ENV_PPTX}, -1, 0, 0)
    $deck.SaveAs($env:{_ENV_PDF}, 32)  # 32 = ppSaveAsPDF（Microsoft Learn 的 PpSaveAsFileType，2026-12-02 核對）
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
    "仍失敗就結束 PowerPoint（先存好自己的檔案）再重跑；要先拿近似的 PDF 看版面，"
    f"可設 {BACKEND_ENV}=libreoffice（字型與圓角形狀可能與 PowerPoint 不同）。",
    "win32": "PowerPoint 可能停在對話框或卡住了。切到 PowerPoint 關掉對話框與殘留開著的簡報；"
    "仍失敗就在工作管理員結束 POWERPNT.EXE（先存好自己的檔案）再重跑；要先拿近似的 PDF 看版面，"
    f"可設 {BACKEND_ENV}=libreoffice（字型與圓角形狀可能與 PowerPoint 不同）。",
}
_NOT_REGISTERED = "0x80040154"  # REGDB_E_CLASSNOTREG：沒有註冊 PowerPoint.Application，即沒裝桌面版


def _hint(platform: str, stderr: str) -> str:
    """PowerPoint 的錯誤碼屬於已知的一類時附上處置；其餘錯誤原樣，不猜原因。"""
    if platform == "win32" and _NOT_REGISTERED in stderr:
        return f"\n處置：這台 Windows 沒有可供自動化的桌面版 PowerPoint；{platforms.install_hint('powerpoint', platform)}後重跑。"
    if any(code in stderr for code in _STUCK.get(platform, ())):
        return f"\n處置：{_REMEDY[platform]}"
    return ""


def _run_macos(exe: str, copy: Path, pdf: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [exe, "-", str(copy), str(pdf), copy.name],
        input=_APPLESCRIPT,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=EXPORT_TIMEOUT_S,
        check=False,
    )


def _run_windows(exe: str, copy: Path, pdf: Path) -> subprocess.CompletedProcess[str]:
    # -EncodedCommand 收 UTF-16LE 文字的 Base64（Microsoft Learn 的 about_PowerShell_exe，2026-12-02 核對）
    script = base64.b64encode(_POWERSHELL.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
        env={**os.environ, _ENV_PPTX: str(copy), _ENV_PDF: str(pdf)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=EXPORT_TIMEOUT_S,
        check=False,
    )


def _run_libreoffice(
    exe: str, copy: Path, pdf: Path, env: Mapping[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """`soffice --headless --convert-to pdf`，另用一份暫存的使用者設定檔：使用者開著 LibreOffice 時，共用設定檔的
    無頭轉檔會把工作交給那個行程、自己不轉檔就以 0 結束。`env` 是資料檔為這個平台加的環境變數（macOS 要指定原生
    繪圖後端才讀得到已安裝的品牌字型）。輸出依副本檔名落在同資料夾，再搬到目標檔名。"""
    produced = copy.with_suffix(".pdf")
    with tempfile.TemporaryDirectory(prefix="deckstyle-soffice-") as profile:
        run = subprocess.run(
            [
                exe,
                f"-env:UserInstallation={Path(profile).as_uri()}",
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(copy.parent),
                str(copy),
            ],
            env={**os.environ, **(env or {})},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=EXPORT_TIMEOUT_S,
            check=False,
        )
    if produced.is_file():
        if run.returncode == 0:
            produced.replace(pdf)
        else:
            produced.unlink()
    return run


def _probe_macos() -> bool:
    # 查應用程式的 id 不會啟動它，也不靠固定的安裝路徑：Launch Services 找得到就有裝
    try:
        r = subprocess.run(
            ["osascript", "-e", 'id of application "Microsoft PowerPoint"'],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def _probe_windows() -> bool:
    # PowerShell 以 COM 的 PowerPoint.Application 驅動它；登錄檔有這個類別才建得出來
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"PowerPoint.Application\CLSID"):
            return True
    except OSError:
        return False


@dataclass(frozen=True)
class _Driver:
    run: Callable[[str, Path, Path], subprocess.CompletedProcess[str]]
    exe: str  # 作業系統內建的自動化入口，以名稱從 PATH 執行
    missing: str  # 找不到 exe 時的說明
    probe: Callable[[], bool]  # 這台有沒有裝 PowerPoint（不啟動它）


# PowerPoint 只有 macOS 與 Windows 的桌面版能自動化；驅動方式綁著各自的腳本，所以寫在程式裡
_DRIVERS = {
    "darwin": _Driver(_run_macos, "osascript", "macOS 內建的 osascript 不在 PATH 上", _probe_macos),
    "win32": _Driver(
        _run_windows, "powershell", "Windows 內建的 PowerShell（powershell.exe）不在 PATH 上", _probe_windows
    ),
}


@dataclass(frozen=True)
class Backend:
    """選定的匯出後端。"""

    name: str  # powerpoint｜libreoffice
    exe: str  # 執行的程式：osascript、powershell 或 soffice 的路徑
    label: str  # 給人看的名稱

    @property
    def detail(self) -> str:
        """名稱，LibreOffice 另附找到的位置（可能不在 PATH 上）。"""
        return self.label if self.name == "powerpoint" else f"{self.label}（{self.exe}）"

    def run(self, platform: str, copy: Path, pdf: Path) -> subprocess.CompletedProcess[str]:
        if self.name == "libreoffice":
            return _run_libreoffice(self.exe, copy, pdf, platforms.env("libreoffice", platform))
        return _DRIVERS[platform].run(self.exe, copy, pdf)


def choose(platform: str = sys.platform, choice: str | None = None) -> Backend:
    """選匯出後端：`choice`（預設讀 `DECKSTYLE_PDF_BACKEND`，再預設 auto）。auto 時 PowerPoint 優先、其次 LibreOffice；
    指定了就只看那一個。都沒有就丟 `ExportError`，說明這個平台要裝什麼。"""
    chosen = (choice or os.environ.get(BACKEND_ENV) or "auto").strip().lower()
    if chosen not in CHOICES:
        raise ExportError(f"{BACKEND_ENV}={chosen} 不是可用的後端（{'、'.join(CHOICES)}）。")
    missing: list[str] = []
    if chosen in ("auto", "powerpoint"):
        if (driver := _DRIVERS.get(platform)) is None:
            missing.append(f"這個平台（{platform}）沒有 Microsoft PowerPoint")
        elif chosen == "powerpoint" or driver.probe():
            return Backend("powerpoint", driver.exe, "Microsoft PowerPoint")
        else:
            missing.append(f"沒有 Microsoft PowerPoint（{platforms.install_hint('powerpoint', platform)}）")
    if chosen in ("auto", "libreoffice"):
        if exe := platforms.find("libreoffice", platform):
            return Backend("libreoffice", exe, "LibreOffice")
        missing.append(f"沒有 LibreOffice（{platforms.install_hint('libreoffice', platform)}）")
    via = "" if chosen == "auto" else f"（{BACKEND_ENV}={chosen}）"
    raise ExportError(f"找不到能匯出 PDF 的程式{via}：{'；'.join(missing)}。")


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
    """跨行程的檔案鎖：同時匯出的行程輪流用匯出程式；等太久就停，不無限期卡住。"""
    lock = Path(tempfile.gettempdir()) / "deckstyle-pdf-export.lock"
    deadline = time.monotonic() + timeout
    with lock.open("w") as fh:
        while True:
            try:
                _try_lock(fh)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ExportError(
                        f"等了 {timeout:g} 秒，另一個 deckstyle 行程還在匯出 PDF：等它結束再重跑。"
                    ) from None
                time.sleep(0.5)
        try:
            yield
        finally:
            _unlock(fh)


_STALE_AFTER_S = 2 * EXPORT_TIMEOUT_S + 60  # 副本活得比「等鎖＋匯出」的上限久，就是上次匯出被強制中止留下的


def _sweep_stale(folder: Path) -> None:
    """清掉同資料夾裡上次匯出被強制中止（行程被殺、斷電）留下的 `deckstyle-export-*` 副本與半成品 PDF。
    只清超過 `_STALE_AFTER_S` 的：還在等鎖的另一個行程的副本不受影響。"""
    cutoff = time.time() - _STALE_AFTER_S
    for path in folder.glob("deckstyle-export-*"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            continue  # 別的行程剛好刪掉、或被占用：下次再清


def _discard(path: Path) -> None:
    """刪掉副本。Windows 上 PowerPoint 剛關檔時可能還沒放開檔案，稍等重試；仍刪不掉就留著（逾時訊息會點名它）。"""
    for _ in range(10):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.5)


def export_pdf(pptx: Path, pdf: Path, *, platform: str = sys.platform, backend: str | None = None) -> None:
    """匯出向量 PDF：以 `choose` 選定的後端跑一次；失敗或逾時丟 `ExportError`，`.pptx` 不受影響。"""
    try:
        chosen = choose(platform, backend)
    except ExportError as e:
        raise ExportError(f"{e}{pptx.name} 已照常產出，不加 --pdf 就不需要它。") from None
    pdf.unlink(missing_ok=True)
    pptx = pptx.resolve()
    _sweep_stale(pptx.parent)
    copy = pptx.with_name(f"deckstyle-export-{secrets.token_hex(6)}{pptx.suffix}")
    shutil.copyfile(pptx, copy)
    try:
        with _exclusive(EXPORT_TIMEOUT_S):
            run = chosen.run(platform, copy, pdf.resolve())
    except FileNotFoundError:
        missing = _DRIVERS[platform].missing if chosen.name == "powerpoint" else "LibreOffice 已不在原位置"
        raise ExportError(f"找不到 {chosen.exe}：{missing}；{pptx.name} 已照常產出，不加 --pdf 就不需要它。") from None
    except subprocess.TimeoutExpired:
        raise ExportError(
            f"PDF 匯出 {pptx.name} 逾時（{EXPORT_TIMEOUT_S} 秒）：確認沒有對話框卡住，"
            f"並關掉殘留開著的 {copy.name} 後重試。"
        ) from None
    finally:
        _discard(copy)
    if run.returncode != 0:
        stderr = run.stderr.strip()
        hint = _hint(platform, stderr) if chosen.name == "powerpoint" else ""
        raise ExportError(
            f"{chosen.label} 匯出 {pptx.name} 失敗（{Path(chosen.exe).name} 結束碼 {run.returncode}）：{stderr}{hint}"
        )
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise ExportError(f"PDF 匯出回報成功，但沒有產出 {pdf}。")
    from . import pdffonts  # 用到才載入：命令列的 lint 入口（scripts/lint.py）不帶 fontTools 與 pikepdf

    if missing := pdffonts.substituted(pptx, pdf):
        pdf.unlink(missing_ok=True)  # 版面不是品牌的樣子，不留一份看起來像成品的 PDF
        raise ExportError(
            f"{chosen.label} 匯出的 {pdf.name} 沒有內嵌 {'、'.join(missing)}：這台機器找不到它們，"
            f"匯出程式改用了別的字型，版面會跑掉。先安裝（{platforms.install_hint('fonts', platform)}）再重跑；"
            f"{pptx.name} 已照常產出。"
        )
    pdffonts.restore_ideographs(pdf, pptx)  # 畫面不變，搜尋與複製對得上（見 pdffonts 的說明）
    pdffonts.compact(pdf)  # PowerPoint for Mac 每頁各嵌一份帶整套字形程式的 CFF 子集（實測見 pdffonts 的說明）
