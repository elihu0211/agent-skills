"""圖例：`deck.yml` 最上層的 `legend`，整份宣告一次「哪個顏色代表什麼」，每頁只畫那一頁用到的幾項。

C4 model 的圖示建議每張圖都有圖例（https://c4model.com/diagrams/notation）。逐頁手寫會漏、會寫得不一樣，所以只宣告
一次：頁上用了哪些顏色由引擎看方框的 `kind` 決定，用了沒說明的語義色就停在建置。圖例排在眉標同一行的右側，每頁同
一位置，不占內容區的高度；一頁只有一種有說明的顏色時，顏色沒有在區分東西，不畫。
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from itertools import combinations
from math import dist
from typing import TYPE_CHECKING, Any

from .spec import KINDS, SEMANTIC, SpecError, kebab

if TYPE_CHECKING:  # 驗證規格與輸出 schema 時不載入 python-pptx
    from .theme import Theme

#: 可以說明的顏色：淡底版和原色是同一個意思，不分開寫
LEGEND_KINDS = tuple(k for k in KINDS if not k.endswith("_fill"))
#: 有了圖例之後，頁上用到就一定要說明的顏色；中性的灰、白與強調用的實心墨底不強制
_MUST_EXPLAIN = (*SEMANTIC, "dark")
_ROUNDING = 0.01  # 英吋：座標存成整數單位時的取整餘裕


def check(legend: Any) -> None:
    """驗 `legend`：顏色 → 說明的對應表，至少兩種。"""
    if not isinstance(legend, Mapping):
        raise SpecError(f"legend 須為對應表（顏色: 說明），拿到 {type(legend).__name__}")
    if unknown := [str(k) for k in legend if k not in LEGEND_KINDS]:
        raise SpecError(f"legend：{'、'.join(unknown)} 不是可以說明的顏色（可用：{'、'.join(LEGEND_KINDS)}）")
    if empty := [k for k, text in legend.items() if not isinstance(text, str) or not text.strip()]:
        raise SpecError(f"legend：{'、'.join(empty)} 的說明須為非空字串")
    if len(legend) < 2:
        raise SpecError("legend：至少兩種顏色才需要圖例")


def check_page(where: str, legend: Mapping[str, str], blocks: Sequence[tuple[str, Mapping[str, Any]]]) -> None:
    """這一頁用到的語義色都要在圖例裡說明。"""
    if missing := [k for k in _kinds_on(blocks) if k in _MUST_EXPLAIN and k not in legend]:
        raise SpecError(
            f"{where}：方框用了 {'、'.join(missing)}，但 legend 沒有說明它代表什麼；補上說明，或改用已說明的顏色"
        )


def _kind_fields(obj: Mapping[str, Any], schema: Mapping[str, Any]) -> Iterator[str]:
    """物件與巢狀元素裡的卡片 kind，依欄位表找；連線的 kind 是另一套（EDGE_KINDS），不算。"""
    for field in schema.get("kinds", ()):
        if kind := obj.get(field):
            # 帶欄位清單的方框名稱列是淡底，圖例照著畫淡底
            yield f"{kind}_fill" if kind in SEMANTIC and obj.get("fields") else kind
    for field, item in schema.get("lists", {}).items():
        for child in obj.get(field) or ():
            if isinstance(child, Mapping):
                yield from _kind_fields(child, item)


def _kinds_on(blocks: Sequence[tuple[str, Mapping[str, Any]]]) -> dict[str, str]:
    """這一頁用到的顏色 → 圖例要照著畫的樣式；同一色有淡底也有白底時畫淡底，比較好認。"""
    from .blocks import REGISTRY  # 延後匯入：區塊登記表跟繪圖程式在一起（需要 python-pptx）

    found: dict[str, str] = {}
    for name, kw in blocks:
        for kind in _kind_fields(kw, REGISTRY[name].fields):
            base = kind.removesuffix("_fill")
            if base not in found or kind.endswith("_fill"):
                found[base] = kind
    return found


def outline(legend: Mapping[str, str]) -> str:
    return "圖例：" + "、".join(f"{text}（{kebab(kind)}）" for kind, text in legend.items())


def _lab(rgb: Sequence[int]) -> tuple[float, float, float]:
    """sRGB → CIELAB（D65）：兩色在這個空間的距離接近人眼看到的差別。"""
    r, g, b = (c / 255 / 12.92 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb)
    xyz = (
        (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047,
        0.2126 * r + 0.7152 * g + 0.0722 * b,
        (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883,
    )
    x, y, z = (v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def _check_distinct(t: Theme, items: Sequence[tuple[str, str]]) -> None:
    """同一頁的兩種方框要一眼分得出來：品牌的藍是深海軍藍時，藍框和墨框看起來一樣。"""
    for (a, text_a), (b, text_b) in combinations(items, 2):
        one, two = t.cards[a], t.cards[b]
        delta = dist(_lab(one.line), _lab(two.line)) + dist(_lab(one.fill), _lab(two.fill))
        if delta < t.lint.legend_min_delta:
            raise SpecError(
                f"圖例的「{text_a}」（{a}）和「{text_b}」（{b}）畫出來太像（色差 {delta:.0f}，至少要 "
                f"{t.lint.legend_min_delta:g}）：其中一種改用淡底（如 blue_fill）或換一色"
            )


def draw(t: Theme, slide: Any, legend: Mapping[str, str], blocks: Sequence[tuple[str, Any]], ref: str) -> float | None:
    """在眉標那一行靠右畫出這一頁用到的幾項，順序照宣告；會碰到眉標就停。

    回傳眉標框最多可以多寬（英吋）；沒畫圖例就是 None，眉標框照版面的寬。
    """
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR

    from .draw import outline as shape
    from .draw import text_box
    from .measure import text_width_in

    used = _kinds_on(blocks)
    items = [(used[kind], text) for kind, text in legend.items() if kind in used]
    if len(items) < 2:
        return None
    _check_distinct(t, items)
    fr, size = t.frame, t.type.legend
    widths = [
        text_width_in(text, size) / t.lint.single_line + _ROUNDING for _, text in items
    ]  # 單行框要留的餘裕，與零折行檢查同一個值
    total = sum(widths) + len(items) * (fr.legend_swatch_w + fr.legend_pad) + (len(items) - 1) * fr.legend_gap
    x = t.layout.right - total
    ref_room = x - fr.legend_gap - t.layout.left
    if text_width_in(ref, t.type.slide_ref) * (1 + t.lint.bold_extra) > ref_room * t.lint.safety:
        raise SpecError(f"圖例要 {total:.2f} 吋，會碰到眉標「{ref}」；縮短 legend 的說明或眉標")
    line_h = t.type.slide_ref * t.type.line_em / 72
    for (kind, text), w in zip(items, widths, strict=True):
        y = fr.ref_y + (line_h - fr.legend_swatch_h) / 2
        box = shape(t, slide, MSO_SHAPE.RECTANGLE, x, y, fr.legend_swatch_w, fr.legend_swatch_h, kind)
        box.name = f"圖例色塊：{text}"
        x += fr.legend_swatch_w + fr.legend_pad
        label = text_box(
            t, slide, x, fr.ref_y, w, line_h, text, size=size, color=t.gray, anchor=MSO_ANCHOR.MIDDLE, line_spacing=1.0
        )
        label.text_frame.word_wrap = False
        label.name = f"圖例文字：{text}"
        x += w + fr.legend_gap
    return ref_room
