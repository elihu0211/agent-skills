"""文體標注：frontmatter 的 type 與文件實際文體相符。

文體混雜不會讓 render 失敗，只會讓論文庫慢慢稀釋成工程文檔堆放處。合法詞彙
分庫寫在各庫 `_metadata.yml` 的 `doc-lint.types`／`doc-lint.paper-type`——共用一套會兩頭不對，
且分庫本身就擋得住跨庫誤放。沒宣告詞彙的庫不驗文體。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint import thresholds
from lint.files import body_start, frontmatter, read_text
from lint.library import sources
from lint.project import label
from lint.result import Finding, Result
from lint.settings import config, crossref_types
from lint.text import NUMBERED_SECTION, not_crossref

NAME = "doc-type"
STAGE = "source"
HINT = "  文體標注：type 必須是該庫宣告的詞彙之一（見該庫 _metadata.yml 的 doc-lint.types）。"

#: 月份不是作者：「May 2025」是日期，不是引用
MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
    "|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
)
# 文獻引用：Author 2024 / Author et al., 2024 / Author & Other, 2024
CITE = re.compile(
    rf"(?!(?:{MONTHS})\b)[A-Z][A-Za-zé'-]+(?:\s+(?:et\s+al\.|&|\\&)\s*[A-Za-zé'-]*)*,?\s*\(?(?:19|20)\d{{2}}"
)


def _pandoc_cite(types: tuple[str, ...]) -> re.Pattern:
    """pandoc 引用鍵：[@key]、[@a; @b]、@key；Quarto 交叉引用（@fig-x 等）不算文獻。

    只認純文字作者年份的話，走 bibliography 的文件會被判成零引用。
    """
    return re.compile(rf"(?<![\w.])@{not_crossref(types)}[A-Za-z][\w:-]*")


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    limits = thresholds.of(root, NAME)
    cfg = config(root)
    allowed = cfg.types
    if not allowed:
        res.skipped = "本庫未宣告文體詞彙"
        return res
    n = 0
    for path in sources(root):
        if any(part.startswith("_") for part in path.relative_to(root).parts):
            continue  # include 片段不單獨成文，文體跟著 include 它的文件
        text = read_text(path)
        n += 1
        t = str(frontmatter(text).get("type") or "")
        if not t:
            res.findings.append(Finding(f"frontmatter 缺少 type（應為 {' / '.join(allowed)}）", path))
            continue
        if t not in allowed:
            res.findings.append(Finding(f'未知的 type "{t}"（本庫應為 {" / ".join(allowed)}）', path))
            continue
        if t != cfg.paper_type:
            continue
        body = text[body_start(text) :]  # frontmatter 的 nocite 等不是正文引用
        cites = CITE.findall(body) + _pandoc_cite(crossref_types(root, text)).findall(body)
        if len(cites) < limits["min-citations"]:
            res.findings.append(Finding(f"宣稱為 {t} 但文獻引用僅 {len(cites)} 處（至少 {limits['min-citations']}）", path))
        if not NUMBERED_SECTION.search(body):
            res.findings.append(Finding(f"宣稱為 {t} 但沒有編號章節（## N.）", path))
    res.summary = f"{n} 份標注與內容相符"
    return res


