"""品牌單一真值源：專案有 `_brand.yml` 時，文件與目錄設定不應另寫死字型或顏色。"""

from __future__ import annotations

import re
from pathlib import Path

from lint.finding import (
    Finding,
    Result,
    blank_fences,
    is_raw_latex,
    label,
    library_mark,
    load_yaml,
    project_root,
    read_text,
    sources,
)

NAME = "brand-source"
STAGE = "source"
HINT = (
    "  品牌單一真值：色票與字型只寫在 _brand.yml；移除文件或 _metadata.yml 內的"
    " mainfont／CJKmainfont／\\definecolor／\\setmainfont。"
)

BRAND_FILES = ("_brand.yml", "_brand.yaml", "_brand/_brand.yml", "_brand/_brand.yaml")
HARDCODED_LATEX = re.compile(r"\\(?:definecolor|setmainfont|setsansfont|setmonofont|setCJKmainfont|setCJKsansfont)\b")
COMMENT = re.compile(r"(?<!\\)%[^\n]*")
FONT_KEYS = ("mainfont", "sansfont", "monofont", "CJKmainfont", "CJKsansfont", "CJKmonofont")


def _has_brand(project: Path) -> bool:
    return any((project / rel).is_file() for rel in BRAND_FILES)


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    project = project_root(root)
    if not _has_brand(project):
        res.skipped = "專案根沒有 _brand.yml，略過品牌單一來源檢查"
        return res

    mark = library_mark(root)
    if mark is not None:
        meta = load_yaml(mark)
        fmt_pdf = (meta.get("format") or {}).get("pdf") if isinstance(meta.get("format"), dict) else {}
        for scope in (meta, fmt_pdf if isinstance(fmt_pdf, dict) else {}):
            for k in FONT_KEYS:
                if scope.get(k):
                    res.findings.append(Finding(f"{mark.name} 不應寫死字型欄位 {k}（改寫在 _brand.yml）", mark))

    n = 0
    for path in sources(root):
        raw = read_text(path)
        n += 1
        text = blank_fences(raw, is_raw_latex) if path.suffix == ".qmd" else raw
        masked = COMMENT.sub("", text)
        for i, line in enumerate(masked.splitlines(), 1):
            if m := HARDCODED_LATEX.search(line):
                res.findings.append(Finding(f"寫死品牌指令 {m.group(0)}（改讀 _brand.yml）", path, i))
    res.summary = f"{n} 份遵守品牌單一來源"
    return res
