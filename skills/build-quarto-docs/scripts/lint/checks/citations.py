"""文獻引用：正文只以 [@key] 引用，且每個鍵都存在於書目真值源。

書目在 references.bib 定義一次，各篇以 [@key] 引用、由 citeproc 產生參考文獻；
手寫的「（作者, 年）」會讓正文與書目各自漂移——同一篇文獻曾有多達五種寫法。
本檢查擋兩件事：引用了書目沒有的鍵（誤植或杜撰），以及正文出現手寫的作者年份
引用。另核對 arXiv 編號，它是正文中唯一可機器比對的外部識別碼。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.files import read_text
from lint.library import sources
from lint.project import label
from lint.result import Finding, Result
from lint.settings import config
from lint.text import blank_fences, fences, is_raw_latex, line_of, mask_inline_code

NAME = "citations"
STAGE = "source"
HINT = (
    "  文獻引用：改以 [@key] 引用書目檔（bibliography）中的條目；缺條目者補進書目檔，或確認是否為誤植／杜撰。\n"
    "  raw LaTeX 區塊裡的 [@key] 不會被 citeproc 處理：改寫到區塊外，或在區塊內用 \\cite 以外的寫法交代出處。"
)

BIB_KEY = re.compile(r"^@[A-Za-z]+\{([^,\s]+),", re.MULTILINE)
#: eprint = {2301.12345}、"2301.12345"、{arXiv:2301.12345v2}：版本號與 arXiv: 前綴都不算在編號裡
BIB_EPRINT = re.compile(r"eprint\s*=\s*[{\"]\s*(?:arXiv:)?([0-9]{4}\.[0-9]{4,5})(?:v\d+)?\s*[}\"]", re.IGNORECASE)
IN_TEXT_ARXIV = re.compile(r"arXiv:([0-9]{4}\.[0-9]{4,5})")
# [@a; @b, p. 3] 之中的每一個鍵，以及正文裡的敘述式引用 @key（「@key 指出」）。
# @fig-／@tbl-／@sec-／@eq-／@lst- 是 Quarto 交叉引用，不是文獻；前面接字母數字的是 email，接 \\ 的是 LaTeX 內部指令。
CITE_KEY = re.compile(r"(?<![\w\\@])@(?!(?:fig|tbl|sec|eq|lst)-)([A-Za-z0-9_][\w:.-]*)")
# 手寫作者年份：（Kelsen, 1991）、（Robertson \& Zaragoza, 2009）、(Chen et al., 2024)
HANDWRITTEN = re.compile(r"[（(][A-Z][^（）()\n]{0,80}?,\s*(?:19|20)\d{2}[a-z]?[）)]")


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    # 書目真值源就是 Quarto 官方的 `bibliography` 鍵，不另設一份。
    declared = config(root).bibliography
    bib = root / declared if declared else None
    if bib is None:
        res.skipped = "本庫未宣告書目（_metadata.yml 的 bibliography）"
        return res
    if not bib.is_file():
        res.blocked = f"找不到書目檔 {bib.name}"
        return res
    bib_text = read_text(bib)
    keys = set(BIB_KEY.findall(bib_text))
    eprints = set(BIB_EPRINT.findall(bib_text))

    used: set[str] = set()
    for path in sources(root):
        text = read_text(path)
        # 程式碼不是引用：圍欄與行內程式碼換成等長空白，行號照舊
        body = mask_inline_code(blank_fences(text))
        cited = {k.rstrip(".:-") for k in CITE_KEY.findall(body)}
        used |= cited
        missing = sorted(cited - keys)
        if missing:
            res.findings.append(Finding(f"引用了書目沒有的鍵：{', '.join(missing)}", path))
        for m in HANDWRITTEN.finditer(body):
            line = line_of(body, m.start())
            res.findings.append(Finding(f"手寫作者年份引用「{m.group(0)}」，應改為 [@key]", path, line))
        lines = text.split("\n")
        for start, end, info in fences(lines):
            if not is_raw_latex(info):
                continue
            for i in range(start + 1, end):
                if raw := sorted({k.rstrip(".:-") for k in CITE_KEY.findall(mask_inline_code(lines[i]))} & keys):
                    res.findings.append(Finding(f"raw LaTeX 區塊裡的引用不會被處理：{', '.join(raw)}", path, i + 1))
        gap = sorted(set(IN_TEXT_ARXIV.findall(body)) - eprints)
        if gap:
            res.findings.append(Finding(f"引用了書目沒有的 arXiv 編號：{', '.join(gap)}", path))

    orphan = keys - used
    # 未被引用的條目只提醒不擋：書目可先於正文累積。
    note = f"；{len(orphan)} 筆書目未被引用" if orphan else ""
    res.summary = f"{len(used)} 個引用鍵皆有對應書目{note}"
    return res


