"""品牌單一來源：專案有品牌檔時，設定與文件不另寫死字型或顏色。

字型與色碼只寫在品牌檔，濾鏡 brand-latex 在編譯時填進 LaTeX；任何一層另寫一份，品牌一改它就走散。
所以 Quarto 套到本庫的每一層設定（`_quarto.yml` 與各層 `_metadata.yml`）、每份文件的 frontmatter，
與正文裡的 LaTeX 字型、色彩指令都要乾淨。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.brand import brand_file
from lint.files import frontmatter, read_text
from lint.library import sources
from lint.project import label, project_root
from lint.result import Finding, Result
from lint.settings import quarto_settings
from lint.text import blank_fences, is_raw_latex, strip_latex_comments

NAME = "brand-source"
STAGE = "source"
HINT = (
    "  品牌單一來源：色票與字型只寫在品牌檔（_brand.yml）；移除設定檔與文件 frontmatter 的"
    " mainfont／CJKmainfont 等欄位，以及正文的 \\definecolor／\\setmainfont／\\setCJKmainfont 等指令。"
)

HARDCODED_LATEX = re.compile(
    r"\\(?:definecolor|setmainfont|setsansfont|setmonofont|setCJKmainfont|setCJKsansfont|setCJKmonofont)\b"
)
#: brand-latex 會填的 Pandoc 字型欄位
FONT_KEYS = ("mainfont", "sansfont", "monofont", "CJKmainfont", "CJKsansfont", "CJKmonofont")


def _font_keys(data: dict) -> list[str]:
    """設定（或 frontmatter）頂層與各格式底下寫了值的字型欄位。"""
    fmt = data.get("format")
    scopes = [data, *(v for v in fmt.values() if isinstance(v, dict))] if isinstance(fmt, dict) else [data]
    return [k for scope in scopes for k in FONT_KEYS if scope.get(k)]


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    project = project_root(root)
    if brand_file(project) is None:
        res.skipped = "專案沒有品牌檔，略過品牌單一來源檢查"
        return res

    for path, data in quarto_settings(root):
        for key in _font_keys(data):
            res.findings.append(Finding(f"{path.name} 不應寫死字型欄位 {key}（改寫在品牌檔）", path))

    n = 0
    for path in sources(root):
        n += 1
        text = read_text(path)
        for key in _font_keys(frontmatter(text)):
            res.findings.append(Finding(f"frontmatter 不應寫死字型欄位 {key}（改寫在品牌檔）", path))
        masked = strip_latex_comments(blank_fences(text, is_raw_latex))
        for i, line in enumerate(masked.splitlines(), 1):
            if m := HARDCODED_LATEX.search(line):
                res.findings.append(Finding(f"寫死品牌指令 {m.group(0)}（改讀品牌檔）", path, i))
    res.summary = f"{n} 份遵守品牌單一來源"
    return res
