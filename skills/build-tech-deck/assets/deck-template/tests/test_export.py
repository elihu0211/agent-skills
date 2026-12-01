"""PDF 匯出：PowerPoint 只碰唯一檔名的副本（不撞使用者開著的同名簡報）；卡住類錯誤碼附處置，其餘錯誤原樣。

macOS（osascript）與 Windows（PowerShell 的 COM 自動化）兩條路徑都以假的 subprocess 驗證送出的指令；
Windows 這條沒有在真的 Windows 上跑過，這裡只鎖住腳本與參數。
"""

from __future__ import annotations

import base64
import subprocess
from pathlib import Path
from typing import Any

import pytest

from deckstyle import export, pdffonts

PLATFORMS = ("darwin", "win32")


@pytest.fixture(autouse=True)
def compacted(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """假的 subprocess 寫出的不是真 PDF；字型瘦身另有測試（test_pdffonts），這裡只記下對哪個檔做。"""
    calls: list[Path] = []
    monkeypatch.setattr(pdffonts, "compact", calls.append)
    return calls


def _deck(folder: Path) -> Path:
    deck = folder / "a.pptx"
    deck.write_bytes(b"pptx bytes")
    return deck


def _fail_with(monkeypatch: pytest.MonkeyPatch, stderr: str) -> None:
    def fake_run(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr=stderr)

    monkeypatch.setattr(export.subprocess, "run", fake_run)


def _raise(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    def fake_run(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise error

    monkeypatch.setattr(export.subprocess, "run", fake_run)


def _powershell_script(cmd: list[str]) -> str:
    return base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode("utf-16-le")


# ---- macOS：AppleScript ----


@pytest.mark.parametrize("code", ["-9074", "-2700", "-609", "-1712"])
def test_stuck_powerpoint_errors_carry_a_remedy(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str) -> None:
    _fail_with(monkeypatch, f"195:208: execution error: Microsoft PowerPoint 發生錯誤：發生錯誤。 ({code})")
    with pytest.raises(export.ExportError, match="處置：PowerPoint 可能停在儲存對話框") as e:
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="darwin")
    assert code in str(e.value)


def test_other_errors_are_reported_as_is(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fail_with(monkeypatch, "execution error: 找不到應用程式 (-600)")
    with pytest.raises(export.ExportError) as e:
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="darwin")
    assert "處置" not in str(e.value)
    assert "-600" in str(e.value)


def test_powerpoint_only_sees_a_uniquely_named_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, compacted: list[Path]
) -> None:
    """使用者開著同名簡報時，PowerPoint 以檔名找簡報會抓錯；交給它的必須是同資料夾、唯一檔名的副本。"""
    deck, pdf = _deck(tmp_path), tmp_path / "a.pdf"
    seen: dict[str, Path | str | bytes] = {}

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert cmd[:2] == ["osascript", "-"]
        opened, target, name = Path(cmd[2]), Path(cmd[3]), cmd[4]
        seen.update(opened=opened, name=name, bytes=opened.read_bytes())
        target.write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    export.export_pdf(deck, pdf, platform="darwin")
    assert compacted == [pdf]  # 匯出成功後瘦身內嵌字型
    opened = seen["opened"]
    assert isinstance(opened, Path)
    assert opened.parent == deck.parent
    assert opened.name != deck.name
    assert seen["name"] == opened.name
    assert seen["bytes"] == deck.read_bytes()
    assert not opened.exists()
    assert pdf.read_bytes() == b"%PDF"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_the_copy_is_removed_when_export_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    deck = _deck(tmp_path)
    _fail_with(monkeypatch, "execution error: 找不到應用程式 (-600)")
    with pytest.raises(export.ExportError):
        export.export_pdf(deck, tmp_path / "a.pdf", platform=platform)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx"]


# ---- Windows：PowerShell 的 COM 自動化 ----


def test_windows_drives_powerpoint_through_powershell_com(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """PowerShell 以 COM 開副本（唯讀、不開視窗）、另存 PDF（格式 32）、關閉；路徑走環境變數，不拼進腳本。"""
    deck, pdf = _deck(tmp_path), tmp_path / "a.pdf"
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        env = kwargs["env"]
        opened = Path(env["DECKSTYLE_EXPORT_PPTX"])
        seen.update(cmd=cmd, kwargs=kwargs, opened=opened, bytes=opened.read_bytes())
        Path(env["DECKSTYLE_EXPORT_PDF"]).write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    export.export_pdf(deck, pdf, platform="win32")

    cmd, kwargs, opened = seen["cmd"], seen["kwargs"], seen["opened"]
    assert cmd[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert len(cmd) == 5
    script = _powershell_script(cmd)
    assert "New-Object -ComObject PowerPoint.Application" in script
    assert "$app.Presentations.Open($env:DECKSTYLE_EXPORT_PPTX, -1, 0, 0)" in script  # 唯讀、不開視窗
    assert "$deck.SaveAs($env:DECKSTYLE_EXPORT_PDF, 32)" in script  # ppSaveAsPDF
    assert "$deck.Close()" in script
    assert "$app.Presentations.Count -eq 0" in script  # 使用者還開著簡報時不結束 PowerPoint
    assert str(tmp_path) not in script and "a.pptx" not in script
    assert kwargs["env"]["DECKSTYLE_EXPORT_PDF"] == str(pdf.resolve())
    assert kwargs["timeout"] == export.EXPORT_TIMEOUT_S
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["encoding"] == "utf-8"
    assert opened.parent == deck.parent.resolve()
    assert opened.name != deck.name and opened.name.startswith("deckstyle-export-")
    assert seen["bytes"] == deck.read_bytes()
    assert not opened.exists()
    assert pdf.read_bytes() == b"%PDF"


def test_windows_without_desktop_powerpoint_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fail_with(monkeypatch, "Retrieving the COM class factory for component failed: Class not registered (0x80040154)")
    with pytest.raises(export.ExportError, match="桌面版") as e:
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="win32")
    assert "0x80040154" in str(e.value)
    assert "powershell 結束碼 1" in str(e.value)


@pytest.mark.parametrize("code", ["0x80010001", "0x8001010A", "0x800706BA", "0x800706BE"])
def test_windows_stuck_powerpoint_errors_carry_a_remedy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str
) -> None:
    _fail_with(monkeypatch, f"Call was rejected by callee. ({code})")
    with pytest.raises(export.ExportError, match="POWERPNT.EXE"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="win32")


def test_windows_other_errors_are_reported_as_is(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fail_with(monkeypatch, "The file is corrupt. (0x80004005)")
    with pytest.raises(export.ExportError) as e:
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="win32")
    assert "處置" not in str(e.value)
    assert "0x80004005" in str(e.value)


# ---- 兩個平台共通 ----


@pytest.mark.parametrize(("platform", "exe"), [("darwin", "osascript"), ("win32", "powershell")])
def test_missing_driver_is_explained(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str, exe: str) -> None:
    _raise(monkeypatch, FileNotFoundError(exe))
    with pytest.raises(export.ExportError, match=f"找不到 {exe}"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform=platform)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx"]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_timeout_names_the_copy_to_close(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    _raise(monkeypatch, subprocess.TimeoutExpired(cmd="x", timeout=export.EXPORT_TIMEOUT_S))
    with pytest.raises(export.ExportError, match=r"逾時.*deckstyle-export-"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform=platform)


@pytest.mark.parametrize("platform", PLATFORMS)
def test_success_without_a_pdf_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    with pytest.raises(export.ExportError, match="沒有產出"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform=platform)


def test_other_platforms_stop_and_keep_the_pptx(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """沒有 PowerPoint 與 LibreOffice 的平台不碰 subprocess、不留副本，訊息說明 .pptx 已照常產出。"""
    monkeypatch.setattr(export, "has_libreoffice", lambda: None)
    _raise(monkeypatch, AssertionError("不該呼叫 subprocess"))
    with pytest.raises(export.ExportError, match=r"macOS 或 Windows.*linux.*a\.pptx 已照常產出"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="linux")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx"]
    assert export.supported("darwin") and export.supported("win32") and not export.supported("linux")


def test_libreoffice_fallback_runs_on_linux(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, compacted: list[Path]
) -> None:
    deck, pdf = _deck(tmp_path), tmp_path / "a.pdf"
    monkeypatch.setattr(export.shutil, "which", lambda name: "/usr/bin/soffice" if name == "soffice" else None)

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert "--convert-to" in cmd and "pdf" in cmd
        out_dir = Path(cmd[cmd.index("--outdir") + 1])
        src = Path(cmd[-1])
        (out_dir / f"{src.stem}.pdf").write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    export.export_pdf(deck, pdf, platform="linux")
    assert compacted == [pdf]
    assert pdf.read_bytes() == b"%PDF"
