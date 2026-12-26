"""PDF 匯出：先選定後端（PowerPoint 優先、其次 LibreOffice）只跑一次；匯出程式只碰唯一檔名的副本（不撞使用者開著的
同名簡報）；PowerPoint 卡住類錯誤碼附處置，其餘錯誤原樣，也不偷換 LibreOffice 產出另一種樣子的 PDF。
匯出前清掉上次被強制中止留下的副本（檔案與 PowerPoint 裡還開著的）；匯出後確認品牌字型真的內嵌，
被換成別的字型就停下、不留一份像成品的 PDF。

macOS（osascript）、Windows（PowerShell 的 COM 自動化）與 LibreOffice 都以假的 subprocess 驗證送出的指令；
Windows 這條沒有在真的 Windows 上跑過，這裡只鎖住腳本與參數。
"""

from __future__ import annotations

import base64
import os
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from deckstyle import cfffonts, export, pdffonts, platforms

PLATFORMS = ("darwin", "win32")


@pytest.fixture(autouse=True)
def compacted(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """假的 subprocess 寫出的不是真 PDF；字型瘦身另有測試（test_pdffonts），這裡只記下對哪個檔做。"""
    calls: list[Path] = []
    monkeypatch.setattr(pdffonts, "compact", calls.append)
    monkeypatch.setattr(pdffonts, "restore_ideographs", lambda *_a: 0)
    return calls


@pytest.fixture(autouse=True)
def fonts_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    """假的 subprocess 寫出的不是真 PDF；品牌字型有沒有內嵌另有測試（test_pdffonts），這裡預設都在。
    假的 .pptx 也不是真簡報、測試不碰這台機器的字型：字型替身另有測試（test_cfffonts）。"""
    monkeypatch.setattr(pdffonts, "substituted", lambda *_a: [])
    monkeypatch.setattr(cfffonts, "prepare", lambda *_a: {})


@pytest.fixture(autouse=True)
def powerpoint_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """預設是裝了 PowerPoint、沒有 LibreOffice 的機器，不看測試機器實際裝了什麼。"""
    _powerpoint(monkeypatch, installed=True)
    monkeypatch.setattr(platforms, "find", lambda *_a, **_k: None)
    monkeypatch.delenv(export.BACKEND_ENV, raising=False)


def _powerpoint(monkeypatch: pytest.MonkeyPatch, *, installed: bool) -> None:
    for key, driver in list(export._DRIVERS.items()):
        monkeypatch.setitem(export._DRIVERS, key, replace(driver, probe=lambda: installed))


def _libreoffice(monkeypatch: pytest.MonkeyPatch, exe: str = "/opt/lo/program/soffice") -> None:
    monkeypatch.setattr(platforms, "find", lambda tool, *_a, **_k: exe if tool == "libreoffice" else None)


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
    """沒有 PowerPoint 與 LibreOffice 的平台不碰 subprocess、不留副本，訊息說明要裝什麼、.pptx 已照常產出。"""
    _raise(monkeypatch, AssertionError("不該呼叫 subprocess"))
    with pytest.raises(export.ExportError, match=r"這個平台（linux）沒有 Microsoft PowerPoint；沒有 LibreOffice") as e:
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="linux")
    assert platforms.install_hint("libreoffice", "linux") in str(e.value) and "a.pptx 已照常產出" in str(e.value)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx"]


# ---- 選後端 ----


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_powerpoint_wins_when_installed(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    _libreoffice(monkeypatch)
    assert export.choose(platform).name == "powerpoint"


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_libreoffice_when_powerpoint_is_missing(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    _powerpoint(monkeypatch, installed=False)
    _libreoffice(monkeypatch)
    backend = export.choose(platform)
    assert (backend.name, backend.exe) == ("libreoffice", "/opt/lo/program/soffice")


def test_missing_powerpoint_names_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    _powerpoint(monkeypatch, installed=False)
    with pytest.raises(export.ExportError) as e:
        export.choose("darwin")
    assert platforms.install_hint("powerpoint", "darwin") in str(e.value)
    assert platforms.install_hint("libreoffice", "darwin") in str(e.value)


def test_the_environment_variable_picks_the_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    _libreoffice(monkeypatch)
    monkeypatch.setenv(export.BACKEND_ENV, "LibreOffice")
    assert export.choose("darwin").name == "libreoffice"
    _powerpoint(monkeypatch, installed=False)
    assert export.choose("darwin", "powerpoint").name == "powerpoint"  # 指定了就不探測，讓 PowerPoint 自己報錯


def test_an_unknown_backend_stops(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(export.BACKEND_ENV, "keynote")
    _raise(monkeypatch, AssertionError("不該呼叫 subprocess"))
    with pytest.raises(export.ExportError, match="DECKSTYLE_PDF_BACKEND=keynote 不是可用的後端"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="darwin")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx"]


def test_a_requested_backend_that_is_missing_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(export.ExportError, match=r"（DECKSTYLE_PDF_BACKEND=libreoffice）：沒有 LibreOffice"):
        export.choose("darwin", "libreoffice")
    with pytest.raises(export.ExportError, match=r"這個平台（linux）沒有 Microsoft PowerPoint。"):
        export.choose("linux", "powerpoint")


def test_a_failing_powerpoint_is_not_swapped_for_libreoffice(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """PowerPoint 卡在對話框是要處理的事；改用 LibreOffice 會默默產出字型與形狀都不同的 PDF。"""
    _libreoffice(monkeypatch)
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="執行錯誤 (-9074)")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    with pytest.raises(export.ExportError, match="處置：PowerPoint 可能停在儲存對話框"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="darwin")
    assert [c[0] for c in calls] == ["osascript"]


# ---- LibreOffice ----


def test_libreoffice_converts_the_copy_with_its_own_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, compacted: list[Path]
) -> None:
    _powerpoint(monkeypatch, installed=False)
    _libreoffice(monkeypatch)
    deck, pdf = _deck(tmp_path), tmp_path / "out" / "a.pdf"
    pdf.parent.mkdir()
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        src = Path(cmd[-1])
        seen.update(cmd=cmd, kwargs=kwargs, src=src, bytes=src.read_bytes())
        (Path(cmd[cmd.index("--outdir") + 1]) / f"{src.stem}.pdf").write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    export.export_pdf(deck, pdf, platform="linux")
    cmd, src = seen["cmd"], seen["src"]
    assert cmd[0] == "/opt/lo/program/soffice"
    assert cmd[1].startswith("-env:UserInstallation=file://")  # 不共用使用者開著的 LibreOffice 的設定檔
    assert {"--headless", "--norestore", "--convert-to", "pdf"} <= set(cmd)
    assert src.parent == deck.parent.resolve() and src.name.startswith("deckstyle-export-")
    assert seen["bytes"] == deck.read_bytes() and seen["kwargs"]["stdin"] is subprocess.DEVNULL
    assert seen["kwargs"]["env"] == dict(os.environ)  # Linux 不另加環境變數
    assert compacted == [pdf] and pdf.read_bytes() == b"%PDF"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx", "out"]


def test_libreoffice_on_macos_gets_the_environment_from_the_data_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _powerpoint(monkeypatch, installed=False)
    _libreoffice(monkeypatch)
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        (Path(cmd[cmd.index("--outdir") + 1]) / f"{Path(cmd[-1]).stem}.pdf").write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="darwin")
    assert seen["env"]["SAL_USE_VCLPLUGIN"] == platforms.env("libreoffice", "darwin")["SAL_USE_VCLPLUGIN"]
    assert seen["env"]["PATH"] == os.environ["PATH"]  # 是加上去，不是取代整個環境


def test_libreoffice_failure_keeps_nothing_behind(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _libreoffice(monkeypatch)

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        (Path(cmd[cmd.index("--outdir") + 1]) / f"{Path(cmd[-1]).stem}.pdf").write_bytes(b"half")
        return subprocess.CompletedProcess(args=cmd, returncode=81, stdout="", stderr="source file could not be loaded")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    with pytest.raises(export.ExportError, match=r"LibreOffice 匯出 a\.pptx 失敗（soffice 結束碼 81）"):
        export.export_pdf(_deck(tmp_path), tmp_path / "a.pdf", platform="linux")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.pptx"]


# ---- PowerPoint 探測 ----


def test_macos_probe_asks_launch_services_without_launching(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="com.microsoft.Powerpoint\n", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    assert export._probe_macos()
    assert seen == [["osascript", "-e", 'id of application "Microsoft PowerPoint"']]


def test_macos_probe_without_osascript(monkeypatch: pytest.MonkeyPatch) -> None:
    _raise(monkeypatch, FileNotFoundError("osascript"))
    assert not export._probe_macos()


# ---- 強健性：換字型、當掉留下的副本 ----


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_substituted_brand_font_stops_the_export_and_removes_the_pdf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str
) -> None:
    """找不到字型時匯出程式會悄悄換成別的、畫面照樣出得來：照實停下，並且不留一份看起來像成品的 PDF。"""
    deck, pdf = _deck(tmp_path), tmp_path / "a.pdf"

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        target = Path(kwargs["env"]["DECKSTYLE_EXPORT_PDF"]) if platform == "win32" else Path(cmd[3])
        target.write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    monkeypatch.setattr(pdffonts, "substituted", lambda *_a: ["Noto Sans CJK TC"])
    with pytest.raises(export.ExportError, match=r"沒有內嵌 Noto Sans CJK TC.*先安裝.*a\.pptx 已照常產出"):
        export.export_pdf(deck, pdf, platform=platform)
    assert not pdf.exists()
    assert deck.exists()


def test_the_powerpoint_remedy_offers_libreoffice_as_an_approximation() -> None:
    """卡住時只能等使用者處理：另給一條近似但不同的出路，並說明它不是同一種樣子。"""
    for platform in PLATFORMS:
        hint = export._hint(platform, "x (-9074)" if platform == "darwin" else "x (0x80010001)")
        assert f"{export.BACKEND_ENV}=libreoffice" in hint
        assert "可能與 PowerPoint 不同" in hint


def test_stale_copies_from_a_killed_export_are_swept(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """行程被殺留下的副本與半成品，下次匯出就清掉；還在等鎖的別個行程的新副本與使用者的檔案不動。"""
    deck = _deck(tmp_path)
    old = [tmp_path / "deckstyle-export-aaaa.pptx", tmp_path / "deckstyle-export-aaaa.pdf"]
    fresh = tmp_path / "deckstyle-export-bbbb.pptx"
    other = tmp_path / "notes.pdf"
    for f in (*old, fresh, other):
        f.write_bytes(b"x")
    long_ago = time.time() - export._STALE_AFTER_S - 10
    for f in old:
        os.utime(f, (long_ago, long_ago))

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        Path(cmd[3]).write_bytes(b"%PDF")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    export.export_pdf(deck, tmp_path / "a.pdf", platform="darwin")
    assert not any(f.exists() for f in old)
    assert fresh.exists() and other.exists()


def test_the_drivers_close_copies_left_open_by_a_crashed_export() -> None:
    """PowerPoint 還開著上次當掉的副本時，新匯出會卡在它後面：兩個平台的驅動都先關掉 deckstyle-export- 開頭的簡報
    （只有 deckstyle 會建這種檔名；呼叫端持有檔案鎖，此刻沒有別的匯出在用）。"""
    assert 'name starts with "deckstyle-export-"' in export._APPLESCRIPT
    assert "-like 'deckstyle-export-*'" in export._POWERSHELL
