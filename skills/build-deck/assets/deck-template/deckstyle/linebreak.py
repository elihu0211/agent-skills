"""中文斷行：一行放不進方框時，在標點與詞界切成寬度均衡的幾行，規格不必手寫換行。

方框裡的字置中，LibreOffice 與 PowerPoint 的自動換行只看字寬，會把詞切開、或把一兩個字丟到下一行。
這裡只在三種位置斷行：標點旁、空白、斷詞模型（BudouX）認定的詞界；找不到這樣的斷點就原樣回傳，
由呼叫端改字級或停下來要求縮短，不從詞中間硬切。行數取放得下的最少值，再依斷點好壞、最寬行的寬度挑選。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .measure import text_em

#: 不能放行首的字：收尾標點，以及黏著前一個詞的助詞
_NO_START = frozenset("，。、；：！？）」』】》〉％…／的了嗎呢吧等者")
#: 不能放行尾的字：起始標點，以及黏著後一個詞的字
_NO_END = frozenset("（「『【《〈／第")
_AFTER = frozenset("，。、；：！？")  # 這些標點之後是最好的斷點
_BEFORE = frozenset("（「『【《〈")  # 這些標點之前同樣好
_LINKS = frozenset("與或及和")  # 兩種切法一樣寬時，連接詞放下一行的行首
_NUMBER_AT_END = re.compile(r"(?:^|[^A-Za-z0-9_-])[\d.,]+%?$")  # 純數字（不含 L001 這類代號）


@lru_cache(maxsize=1)
def _parser() -> Any:
    import budoux  # 用到才載入：只做檢查的入口（scripts/lint.py）不必裝斷詞模型

    return budoux.load_default_traditional_chinese_parser()


@lru_cache(maxsize=1024)
def _phrase_ends(line: str) -> frozenset[int]:
    """斷詞模型認定的詞界（字元位置）。"""
    ends, at = set(), 0
    for chunk in _parser().parse(line):
        at += len(chunk)
        ends.add(at)
    return frozenset(ends)


def _break_cost(line: str, i: int) -> int | None:
    """在第 `i` 個字之前換行的代價：標點旁 0、空白或詞界 1；不能斷回 `None`。"""
    head = line[:i].rstrip(" ")
    if not head or line[i] == " ":
        return None
    last, first, spaced = head[-1], line[i], line[i - 1] == " "
    if first in _NO_START or last in _NO_END:
        return None
    if spaced and ord(first) > 127 and _NUMBER_AT_END.search(head):  # 「103 組」的數字與單位不分家
        return None
    if last in _AFTER or first in _BEFORE:
        return 0
    if spaced or len(head) in _phrase_ends(line) or i in _phrase_ends(line):
        return 1
    return None


def _wrap(line: str, limit_em: float) -> list[str]:
    """把一行切成都不超過 `limit_em` 的幾行；切不出來就回傳原行。"""
    cuts = {i: cost for i in range(1, len(line)) if (cost := _break_cost(line, i)) is not None}
    # best[j]：切到第 j 個字為止的（行數, 斷點代價, 最寬行, 行尾連接詞數, 上一個斷點）
    best: dict[int, tuple[int, int, float, int, int]] = {0: (0, 0, 0.0, 0, 0)}
    for j in [*cuts, len(line)]:
        for i in sorted(best, reverse=True):  # 同分時取後面的斷點：上面的行較長
            piece = line[i:j].strip(" ")
            width = text_em(piece)
            if len(piece) < 2 or width > limit_em:  # 不讓一個字自成一行
                continue
            lines, cost, widest, links, _ = best[i]
            found = (lines + 1, cost + cuts.get(j, 0), max(widest, width), links + (piece[-1] in _LINKS), i)
            if j not in best or found[:4] < best[j][:4]:
                best[j] = found
    if len(line) not in best:
        return [line]
    out: list[str] = []
    at = len(line)
    while at:
        start = best[at][4]
        out.append(line[start:at].strip(" "))
        at = start
    return out[::-1]


def balance(text: str, size: float, width_in: float) -> str:
    """`text` 在字級 `size` pt、可用寬 `width_in` 英吋裡的斷行結果（以換行字元分行）。

    規格寫的換行照舊；每一段只有放不下時才再切。切不出合理斷點的段落原樣保留，量寬時就會看出它放不下。
    """
    limit = width_in * 72.0 / size + 1e-6
    return "\n".join(
        part for line in text.split("\n") for part in ([line] if text_em(line) <= limit else _wrap(line, limit))
    )
