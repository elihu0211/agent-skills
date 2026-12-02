"""品牌檔的位置，與 typography 字型組怎麼填進 LaTeX 的字型欄位：doctor 與 brand-source 檢查共用。

規則與濾鏡 assets/filters/brand-latex.lua 相同，寫在 references/brand.md；兩邊的品牌檔名與通用字型家族
由 tests/test_brand.py 比對，不會各走各的。
"""

from __future__ import annotations

from pathlib import Path

import _brand_common as bc

from lint.files import load_yaml
from lint.project import project_file

#: 濾鏡填的 Pandoc 字型欄位裡，中文的那些；它們的粗體指名「<家族> Bold」
CJK_FIELDS = ("CJKmainfont", "CJKsansfont", "CJKmonofont")


def brand_file(project: Path) -> Path | None:
    """專案的品牌檔，找法同 Quarto：`_quarto.yml` 頂層的 `brand`，再來是 `project.brand`，
    都沒寫就是專案根的 `_brand.yml`（或 `.yaml`、`_brand/` 底下）。

    值是路徑，或 `{light: 路徑, dark: 路徑}` 的 light；`brand: false` 是不用品牌。內嵌在設定裡的品牌定義不支援。
    """
    data = load_yaml(project_file(project))
    proj = data.get("project")
    for value in (data.get("brand"), proj.get("brand") if isinstance(proj, dict) else None):
        if value is None or value is True:
            continue
        if value is False:
            return None
        path = value.get("light") if isinstance(value, dict) else value
        return project / path if isinstance(path, str) and (project / path).is_file() else None
    return next((project / rel for rel in bc.BRAND_FILENAMES if (project / rel).is_file()), None)


def font_stack(value) -> list[str]:
    """typography 的一個角色（字串或 {family: …}）→ 字型家族，去掉 serif、monospace 這類 CSS 通用家族。"""
    return [name for name in bc.parse_font_stack(value) if name.lower() not in bc.GENERIC_FONTS]


def _split(names: list[str]) -> tuple[str, str]:
    """第一個是英數字型、第二個是中文字型，只寫一個就兩者都用它；之後的不用：LaTeX 沒有 CSS 的逐字後備。"""
    return names[0], names[1] if len(names) > 1 else names[0]


def latex_fonts(typography: dict) -> dict[str, str]:
    """濾鏡會填的 Pandoc 字型欄位 → 字型家族。沒寫 base 就什麼都不填。"""
    base = font_stack(typography.get("base"))
    if not base:
        return {}
    head = font_stack(typography.get("headings")) or base
    mono = font_stack(typography.get("monospace"))
    fill = {}
    fill["mainfont"], fill["CJKmainfont"] = _split(base)
    fill["sansfont"], fill["CJKsansfont"] = _split(head)
    if mono:
        fill["monofont"] = mono[0]
    # 等寬字型組只寫一個時，程式碼裡的中文用正文的中文字型
    fill["CJKmonofont"] = mono[1] if len(mono) > 1 else fill["CJKmainfont"]
    return fill
