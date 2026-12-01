"""環境檢查（`deckstyle doctor`）：品牌用到的字型裝了沒，這台機器能不能以 PowerPoint 匯出 PDF、轉逐頁預覽。

PPTX 不內嵌字型，只寫字型家族名稱：檢視或匯出的機器沒裝，PowerPoint 就換成別的字型，字寬一變，版面與零折行
檢查的結論都跟著失準。所以換一台機器第一次建置前先跑這個檢查；缺字型以結束碼 1 停下並列出要裝什麼。

字型以 fontTools 讀作業系統字型目錄裡每個字型檔的名稱表（name ID 1 家族名、16 印刷家族名，含 .ttc 集合），
不靠 fc-list 或系統字型 API 這類只有某個平台才有的工具，三個平台判斷方式相同。PowerPoint 只能依平台各自探測：
macOS 問 Launch Services（不會啟動它），Windows 查 COM 類別 `PowerPoint.Application` 有沒有註冊。
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import export, preview
from .brand import Brand

FONT_SUFFIXES = frozenset({".ttf", ".otf", ".ttc", ".otc"})
_COLLECTIONS = frozenset({".ttc", ".otc"})
_FAMILY_IDS = (1, 16)  # 家族名與印刷家族名：粗體、細體等字重的 ID 1 常帶字重，ID 16 才是共同的家族名
_PROBE_TIMEOUT_S = 30


def font_dirs(
    platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> list[Path]:
    """作業系統的字型目錄（系統與使用者兩層）；不存在的目錄由掃描時略過。"""
    home = home or Path.home()
    if platform == "darwin":
        # 系統按需下載的字型（如蘋方）不在 /System/Library/Fonts，而在 AssetsV2 底下各資產目錄
        assets = sorted(Path("/System/Library/AssetsV2").glob("com_apple_MobileAsset_Font*"))
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library" / "Fonts", *assets]
    if platform == "win32":
        dirs = []
        if windir := env.get("WINDIR"):
            dirs.append(Path(windir) / "Fonts")
        if local := env.get("LOCALAPPDATA"):  # 不需系統管理員權限的「為我安裝」
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
        return dirs
    return [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        home / ".local" / "share" / "fonts",
        home / ".fonts",
    ]


def _names(font: Any) -> set[str]:
    """一套字型的家族名稱（casefold，方便不分大小寫比對）。"""
    if "name" not in font:  # 沒有名稱表的字型叫不出家族名，等於沒裝
        return set()
    return {
        rec.toUnicode(errors="replace").strip().casefold() for rec in font["name"].names if rec.nameID in _FAMILY_IDS
    }


def _families_in(path: Path) -> set[str]:
    """一個字型檔的家族名稱；集合檔（.ttc、.otc）含多套字型，逐套讀。"""
    from fontTools.ttLib import TTCollection, TTFont, TTLibError

    try:
        if path.suffix.lower() in _COLLECTIONS:
            with TTCollection(path, lazy=True) as collection:
                return set().union(*map(_names, collection.fonts))
        with TTFont(path, lazy=True) as font:
            return _names(font)
    except (TTLibError, OSError, EOFError, struct.error, KeyError, IndexError, ValueError, AssertionError):
        # 壞檔或 fontTools 讀不懂的格式：略過這個檔，不讓它擋住整個檢查
        return set()


def installed_families(dirs: Iterable[Path]) -> set[str]:
    """掃描目錄（含子目錄）裡所有字型檔的家族名稱（casefold）。"""
    found: set[str] = set()
    for d in dirs:
        if not d.is_dir():
            continue
        for path in d.rglob("*"):
            if path.suffix.lower() in FONT_SUFFIXES and path.is_file():
                found |= _families_in(path)
    return found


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


_PROBES: dict[str, Callable[[], bool]] = {"darwin": _probe_macos, "win32": _probe_windows}


@dataclass(frozen=True)
class Tool:
    """一項外部工具的檢查結果。"""

    ok: bool
    detail: str


def powerpoint(platform: str = sys.platform) -> Tool:
    """這台機器能不能以 PowerPoint 匯出 PDF（`--pdf`、`preview`）。"""
    probe = _PROBES.get(platform) if export.supported(platform) else None
    if probe is None:
        return Tool(False, f"這個平台（{platform}）沒有 PowerPoint，--pdf 與 preview 不能用；.pptx 照常產出")
    if probe():
        return Tool(True, "Microsoft PowerPoint，可用 --pdf 與 preview")
    return Tool(False, "沒找到桌面版 Microsoft PowerPoint，--pdf 與 preview 不能用；裝好 Microsoft 365 或 Office 再試")


def pdftoppm(platform: str = sys.platform) -> Tool:
    """逐頁預覽要的 poppler `pdftoppm`。"""
    exe = shutil.which("pdftoppm")
    if exe:
        return Tool(True, exe)
    return Tool(False, f"找不到 pdftoppm，preview 不能轉圖：{preview.poppler_hint(platform)}")


# 平台 → 安裝字型的方式（裝到上面掃描的目錄）
_INSTALL = {
    "darwin": "在字型檔上按兩下用「字體簿」安裝，或把字型檔放進 ~/Library/Fonts",
    "win32": "在字型檔上按右鍵選「安裝」（或「為所有使用者安裝」）",
}


def install_hint(platform: str = sys.platform) -> str:
    return _INSTALL.get(platform, "把字型檔放進 ~/.local/share/fonts 後執行 fc-cache -f")


@dataclass(frozen=True)
class Report:
    brand: Brand
    dirs: list[Path]
    fonts: dict[str, tuple[list[str], bool]]  # 家族 → (用在哪些角色, 有沒有裝)
    powerpoint: Tool
    pdftoppm: Tool
    platform: str

    @property
    def missing(self) -> list[str]:
        return [family for family, (_, ok) in self.fonts.items() if not ok]

    def as_dict(self) -> dict[str, Any]:
        return {
            "brand": str(self.brand.path) if self.brand.path else self.brand.name,
            "platform": self.platform,
            "font_dirs": [str(d) for d in self.dirs],
            "fonts": [{"family": f, "roles": roles, "installed": ok} for f, (roles, ok) in self.fonts.items()],
            "missing": self.missing,
            "powerpoint": {"available": self.powerpoint.ok, "detail": self.powerpoint.detail},
            "pdftoppm": {"available": self.pdftoppm.ok, "detail": self.pdftoppm.detail},
        }

    def text(self) -> str:
        width = max(map(len, self.fonts), default=0)
        lines = [
            f"品牌：{self.brand.name}（{self.brand.path}）",
            f"字型（掃描 {', '.join(str(d) for d in self.dirs if d.is_dir()) or '找不到任何字型目錄'}）：",
            *(f"  {'✓' if ok else '✗'} {f.ljust(width)}  {'、'.join(roles)}" for f, (roles, ok) in self.fonts.items()),
            f"PDF 匯出：{'✓' if self.powerpoint.ok else '✗'} {self.powerpoint.detail}",
            f"逐頁預覽：{'✓' if self.pdftoppm.ok else '✗'} {self.pdftoppm.detail}",
        ]
        return "\n".join(lines)


def check(brand: Brand, platform: str = sys.platform, dirs: list[Path] | None = None) -> Report:
    """檢查品牌的每個字型家族與 PDF 匯出、預覽要的外部工具。"""
    dirs = font_dirs(platform) if dirs is None else dirs
    have = installed_families(dirs)
    fonts = {family: (roles, family.casefold() in have) for family, roles in brand.families().items()}
    return Report(brand, dirs, fonts, powerpoint(platform), pdftoppm(platform), platform)
