"""從專案的 `_brand.yml` 取配色與字型；沒有品牌檔就用預設。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from schedulestyle._brand_common import (
    derive_text_color,
    find_brand,
    mix_srgb,
    normalize_hex,
    parse_font_stack,
    split_latin_cjk,
)

DEFAULTS = {
    "foreground": "#1E293B",
    "secondary": "#475569",
    "tertiary": "#F1F5F9",
    "primary": "#2563EB",
    "success": "#047857",
    "warning": "#B45309",
    "danger": "#BE123C",
}
# 品牌檔沒寫語義色時改取的色票，與簡報引擎同一套；色票也沒有才用 DEFAULTS
PALETTE_NAMES = {
    "foreground": "ink",
    "secondary": "slate",
    "tertiary": "slate-lite",
    "primary": "blue",
    "success": "green",
    "warning": "amber",
    "danger": "rose",
}
STATUS = ("success", "warning", "danger")
FONT = "Microsoft JhengHei"


@dataclass(frozen=True)
class Brand:
    ink: str
    muted: str
    panel: str
    primary: str
    success: str
    warning: str
    danger: str
    font: str

    @property
    def rule(self) -> str:
        return mix_srgb(self.muted, "#FFFFFF", 0.3)

    @staticmethod
    def tint(color: str) -> str:
        return mix_srgb(color, "#FFFFFF", 0.16)

    def streams(self, count: int) -> list[str]:
        base = [self.primary, self.warning, self.success, "#6D28D9", "#0F766E", self.danger]
        return [mix_srgb(base[i % len(base)], "#FFFFFF", 0.75) for i in range(count)]


def load(spec: Path) -> Brand:
    colors, font = dict(DEFAULTS), FONT
    path = find_brand(spec)
    if path:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        color = data.get("color") or {}
        palette = color.get("palette") or {}
        for key in DEFAULTS:
            name = color.get(key)
            if name is None:
                name = PALETTE_NAMES[key]
                if name not in palette:
                    continue
            source = next((n for n in (f"{name}-text", name) if n in palette), None)
            where = f"color.palette.{source}" if source else f"color.{key}"
            colors[key] = normalize_hex(palette.get(source, name), f"{path.name} {where}")
            # 狀態字要在自己的淡底上讀得清楚：色票沒寫 `<名稱>-text` 就照簡報引擎的做法往內文色加深
            if key in STATUS and source != f"{name}-text":
                colors[key] = derive_text_color(colors[key], Brand.tint(colors[key]), colors["foreground"])
        _, cjk = split_latin_cjk(parse_font_stack((data.get("typography") or {}).get("base")))
        font = cjk or font
    return Brand(
        ink=colors["foreground"],
        muted=colors["secondary"],
        panel=colors["tertiary"],
        primary=colors["primary"],
        success=colors["success"],
        warning=colors["warning"],
        danger=colors["danger"],
        font=font,
    )
