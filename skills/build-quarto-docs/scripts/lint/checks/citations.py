"""文獻引用：正文只以 [@key] 引用，且每個鍵都存在於文件吃得到的書目檔。

書目檔定義一次，各篇以 [@key] 引用、由 citeproc 產生參考文獻；手寫的「（作者, 年）」會讓正文與書目各自漂移。
本檢查擋兩件事：引用了書目沒有的鍵（誤植或杜撰），以及正文出現手寫的作者年份引用。另核對 arXiv 編號，
它是正文中唯一可機器比對的外部識別碼。

一份文件吃得到的書目，照 Quarto 把 `bibliography` 串接的方式算：專案 `_quarto.yml`、各層 `_metadata.yml`
與文件自己的 frontmatter，各自相對宣告處的目錄。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint import thresholds
from lint.files import Blocked, read_text
from lint.library import printed_in, sources
from lint.project import label
from lint.result import Finding, Result
from lint.settings import config, crossref_types, document_bibliography
from lint.text import (
    blank_fences,
    fences,
    is_raw_latex,
    line_of,
    mask_inline_code,
    not_crossref,
)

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


def _cite_key(types: tuple[str, ...]) -> re.Pattern:
    """[@a; @b, p. 3] 之中的每一個鍵，以及正文裡的敘述式引用 @key（「@key 指出」）。

    Quarto 交叉引用（@fig-x 等）不是文獻；前面接字母數字的是 email，接 \\ 的是 LaTeX 內部指令。
    """
    return re.compile(rf"(?<![\w\\@])@{not_crossref(types)}([A-Za-z0-9_][\w:.-]*)")


def _handwritten(author_chars: int) -> re.Pattern:
    """手寫作者年份：（Kelsen, 1991）、（Robertson \\& Zaragoza, 2009）、(Chen et al., 2024)；作者部分的長度上限是門檻。"""
    return re.compile(rf"[（(][A-Z][^（）()\n]{{0,{author_chars}}}?,\s*(?:19|20)\d{{2}}[a-z]?[）)]")


class _Bibliographies:
    """書目檔的鍵與 arXiv 編號；同一份檔案只讀一次，找不到就是「跑不起來」。"""

    def __init__(self) -> None:
        self.keys: dict[Path, set[str]] = {}
        self.eprints: dict[Path, set[str]] = {}

    def load(self, files) -> tuple[set[str], set[str]]:
        keys: set[str] = set()
        eprints: set[str] = set()
        for bib in files:
            if bib not in self.keys:
                if not bib.is_file():
                    raise Blocked(f"找不到書目檔 {bib}")
                text = read_text(bib)
                self.keys[bib], self.eprints[bib] = set(BIB_KEY.findall(text)), set(BIB_EPRINT.findall(text))
            keys |= self.keys[bib]
            eprints |= self.eprints[bib]
        return keys, eprints


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    shared = config(root).bibliography
    texts = {path: read_text(path) for path in sources(root)}
    own = {path: document_bibliography(path, text) for path, text in texts.items()}
    if not shared and not any(own.values()):
        res.skipped = "本庫與其中的文件都沒有宣告書目（bibliography）"
        return res
    bibs = _Bibliographies()
    handwritten = _handwritten(thresholds.of(root, NAME)["handwritten-author-chars"])

    used: set[str] = set()
    hosts = printed_in(root)
    for path, text in texts.items():
        # 程式碼不是引用：圍欄與行內程式碼換成等長空白，行號照舊
        body = mask_inline_code(blank_fences(text))
        lines = text.split("\n")
        raw_lines = [
            (i, mask_inline_code(lines[i]))
            for start, end, info in fences(lines)
            if is_raw_latex(info)
            for i in range(start + 1, end)
        ]
        missing: set[str] = set()
        gap: set[str] = set()
        raw: dict[int, set[str]] = {}
        # include 進來的片段用主檔的書目與交叉引用型別；印在幾份文件裡，就要在每一份都查得到
        for doc in hosts[path] or [path]:
            keys, eprints = bibs.load([*shared, *own[path], *own[doc]])
            cite_key = _cite_key(crossref_types(root, text, texts[doc]))
            cited = {k.rstrip(".:-") for k in cite_key.findall(body)}
            used |= cited
            missing |= cited - keys
            gap |= set(IN_TEXT_ARXIV.findall(body)) - eprints
            for i, line in raw_lines:
                raw.setdefault(i, set()).update({k.rstrip(".:-") for k in cite_key.findall(line)} & keys)
        if missing:
            res.findings.append(Finding(f"引用了書目沒有的鍵：{', '.join(sorted(missing))}", path))
        for m in handwritten.finditer(body):
            line = line_of(body, m.start())
            res.findings.append(Finding(f"手寫作者年份引用「{m.group(0)}」，應改為 [@key]", path, line))
        for i, found in raw.items():
            if found:
                res.findings.append(Finding(f"raw LaTeX 區塊裡的引用不會被處理：{', '.join(sorted(found))}", path, i + 1))
        if gap:
            res.findings.append(Finding(f"引用了書目沒有的 arXiv 編號：{', '.join(sorted(gap))}", path))

    orphan = set().union(*bibs.keys.values()) - used
    # 未被引用的條目只提醒不擋：書目可先於正文累積。
    note = f"；{len(orphan)} 筆書目未被引用" if orphan else ""
    res.summary = f"{len(used)} 個引用鍵皆有對應書目{note}"
    return res
