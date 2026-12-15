"""環境檢查（`deckstyle doctor`）：品牌用到的字型裝了沒，這台機器能不能以 PowerPoint 匯出 PDF、轉逐頁預覽。

PPTX 不內嵌字型，只寫字型家族名稱：檢視或匯出的機器沒裝，PowerPoint 就換成別的字型，字寬一變，版面與零折行
檢查的結論都跟著失準。所以換一台機器第一次建置前先跑這個檢查；缺字型以結束碼 1 停下並列出要裝什麼。

字型以 fontTools 讀作業系統字型目錄裡每個字型檔的名稱表（name ID 1 家族名、16 排版家族名、21 WWS 家族名，含 .ttc 集合），
不靠 fc-list 或系統字型 API 這類只有某個平台才有的工具，三個平台判斷方式相同；系統字型目錄與讀法是各技能共用的 `_machine`。
匯出後端是 PowerPoint 時，另掃它自帶、只有它讀得到的字型目錄（`platforms.yml` 的 `powerpoint.fonts`）。
外部工具的位置與安裝方式在資料檔 `platforms.yml`；PDF 匯出回報的是 `export.choose` 實際會選的後端，與 `--pdf` 的行為一致。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import _machine, export, platforms
from .brand import Brand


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
            f"字型（掃描 {', '.join(map(str, self.dirs)) or '找不到任何字型目錄'}）：",
            *(f"  {'✓' if ok else '✗'} {f.ljust(width)}  {'、'.join(roles)}" for f, (roles, ok) in self.fonts.items()),
            f"PDF 匯出：{'✓' if self.pdf.ok else '✗'} {self.pdf.detail}",
            f"逐頁預覽：{'✓' if self.pdftoppm.ok else '✗'} {self.pdftoppm.detail}",
        ]
        return "\n".join(lines)


def font_dirs(platform: str = sys.platform) -> list[Path]:
    """匯出時讀得到的字型目錄：系統目錄，後端是 PowerPoint 時加上它自帶的。"""
    dirs = _machine.font_dirs(platform)
    try:
        backend = export.choose(platform).name
    except export.ExportError:
        return dirs
    return dirs + platforms.powerpoint_font_dirs(platform) if backend == "powerpoint" else dirs


def check(brand: Brand, platform: str = sys.platform, dirs: list[Path] | None = None) -> Report:
    """檢查品牌的每個字型家族與 PDF 匯出、預覽要的外部工具。"""
    dirs = font_dirs(platform) if dirs is None else dirs
    families = brand.families()
    have = _machine.installed(families, dirs)
    fonts = {family: (roles, have[family]) for family, roles in families.items()}
    return Report(brand, dirs, fonts, pdf_export(platform), pdftoppm(platform), platform)
