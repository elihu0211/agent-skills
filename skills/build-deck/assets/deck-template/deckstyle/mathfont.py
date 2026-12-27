"""邏輯與集合符號指定數學字型。

品牌字型大多沒有 ∀、⊑、⊓ 這類字，簡報沒指名時由開啟或匯出的程式自己找替代字型：同一條公式混到好幾套字型，
換一個程式開還可能缺字或變形。存檔前把這些字切成獨立的字段、指名同一套數學字型；匯出 PDF 後 `pdffonts`
照指名檢查它有沒有嵌進去。箭頭、比較符號與減號不在此列：品牌字型或其中日韓字型本來就有，換掉反而和前後文不一致。
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable
from typing import Any

from pptx.oxml.ns import qn

SYMBOLS = "∀∃∄∧∨¬∈∉∋∪∩⊂⊃⊆⊇⊄⊅⊏⊐⊑⊒⊓⊔≡⊢⊨⊤⊥∅"
#: 隨 Office 安裝（Windows 與 Mac 版都有）；`typography.fonts` 宣告了名稱以 Math 結尾的字型就改用它
DEFAULT_FACE = "Cambria Math"
_SPLIT = re.compile(f"([{re.escape(SYMBOLS)}]+)")
#: `a:rPr` 裡排在字型宣告之後的子元素（OOXML 的順序）
_AFTER_FACES = ("a:hlinkClick", "a:hlinkMouseOver", "a:rtl", "a:extLst")
_FACE_TAGS = ("a:latin", "a:ea", "a:cs", "a:sym")


def face_of(families: Iterable[str]) -> str:
    """品牌宣告的字型裡第一套數學字型；沒有就用預設。"""
    return next((f for f in families if f.endswith(" Math")), DEFAULT_FACE)


def _name_face(run: Any, face: str) -> None:
    rpr = run.find(qn("a:rPr"))
    if rpr is None:
        rpr = run.makeelement(qn("a:rPr"), {})
        run.insert(0, rpr)
    for tag in _FACE_TAGS:
        for old in rpr.findall(qn(tag)):
            rpr.remove(old)
    later = {qn(tag) for tag in _AFTER_FACES}
    at = next((i for i, child in enumerate(rpr) if child.tag in later), len(rpr))
    # 四個欄位都寫：匯出程式依字元類別挑欄位，這些字可能被歸到任何一欄
    for offset, tag in enumerate(_FACE_TAGS):
        rpr.insert(at + offset, rpr.makeelement(qn(tag), {"typeface": face}))


def apply(prs: Any, face: str) -> None:
    """把每一頁文字裡的符號切成獨立字段並指名 `face`；字的內容與其他格式不變，重跑結果相同。"""
    for slide in prs.slides:
        for run in list(slide._element.iter(qn("a:r"))):
            text = run.findtext(qn("a:t")) or ""
            if not _SPLIT.search(text):
                continue
            for part in filter(None, _SPLIT.split(text)):
                piece = copy.deepcopy(run)
                piece.find(qn("a:t")).text = part
                if _SPLIT.fullmatch(part):
                    _name_face(piece, face)
                run.addprevious(piece)
            run.getparent().remove(run)
