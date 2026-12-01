"""環境檢查（`deckstyle doctor`）：品牌用到的字型裝了沒，這台機器能不能以 PowerPoint 匯出 PDF、轉逐頁預覽。

PPTX 不內嵌字型，只寫字型家族名稱：檢視或匯出的機器沒裝，PowerPoint 就換成別的字型，字寬一變，版面與零折行
檢查的結論都跟著失準。所以換一台機器第一次建置前先跑這個檢查；缺字型以結束碼 1 停下並列出要裝什麼。

字型以 fontTools 讀作業系統字型目錄裡每個字型檔的名稱表（name ID 1 家族名、16 印刷家族名，含 .ttc 集合），
不靠 fc-list 或系統字型 API 這類只有某個平台才有的工具，三個平台判斷方式相同。字型目錄、外部工具的位置與安裝方式
在資料檔 `platforms.yml`；PDF 匯出回報的是 `export.choose` 實際會選的後端，與 `--pdf` 的行為一致。
"""

from __future__ import annotations

import struct
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import export, platforms
from .brand import Brand

FONT_SUFFIXES = frozenset({".ttf", ".otf", ".ttc", ".otc"})
_COLLECTIONS = frozenset({".ttc", ".otc"})
_FAMILY_IDS = (1, 16)  # 家族名與印刷家族名：粗體、細體等字重的 ID 1 常帶字重，ID 16 才是共同的家族名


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


@dataclass(frozen=True)
class Tool:
    """一項外部工具的檢查結果。"""

    ok: bool
    detail: str


def pdf_export(platform: str = sys.platform) -> Tool:
    """這台機器能不能匯出 PDF（`--pdf`、`preview`）：回報 `export.choose` 會選的後端。"""
    try:
        backend = export.choose(platform)
    except export.ExportError as e:
        return Tool(False, f"{e}--pdf 與 preview 不能用，.pptx 照常產出")
    return Tool(True, f"{backend.detail}，可用 --pdf 與 preview")


def pdftoppm(platform: str = sys.platform) -> Tool:
    """逐頁預覽要的 poppler `pdftoppm`。"""
    if exe := platforms.find("pdftoppm", platform):
        return Tool(True, exe)
    return Tool(False, f"找不到 pdftoppm，preview 不能轉圖：{platforms.install_hint('pdftoppm', platform)}")


@dataclass(frozen=True)
class Report:
    brand: Brand
    dirs: list[Path]
    fonts: dict[str, tuple[list[str], bool]]  # 家族 → (用在哪些角色, 有沒有裝)
    pdf: Tool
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
            "pdf": {"available": self.pdf.ok, "detail": self.pdf.detail},
            "pdftoppm": {"available": self.pdftoppm.ok, "detail": self.pdftoppm.detail},
        }

    def text(self) -> str:
        width = max(map(len, self.fonts), default=0)
        lines = [
            f"品牌：{self.brand.name}（{self.brand.path}）",
            f"字型（掃描 {', '.join(str(d) for d in self.dirs if d.is_dir()) or '找不到任何字型目錄'}）：",
            *(f"  {'✓' if ok else '✗'} {f.ljust(width)}  {'、'.join(roles)}" for f, (roles, ok) in self.fonts.items()),
            f"PDF 匯出：{'✓' if self.pdf.ok else '✗'} {self.pdf.detail}",
            f"逐頁預覽：{'✓' if self.pdftoppm.ok else '✗'} {self.pdftoppm.detail}",
        ]
        return "\n".join(lines)


def check(brand: Brand, platform: str = sys.platform, dirs: list[Path] | None = None) -> Report:
    """檢查品牌的每個字型家族與 PDF 匯出、預覽要的外部工具。"""
    dirs = platforms.font_dirs(platform) if dirs is None else dirs
    have = installed_families(dirs)
    fonts = {family: (roles, family.casefold() in have) for family, roles in brand.families().items()}
    return Report(brand, dirs, fonts, pdf_export(platform), pdftoppm(platform), platform)
