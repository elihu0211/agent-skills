"""區塊的登記格式（`Block`）、Deck 帶給區塊的同頁值（`Context`），與幾個區塊共用的尺寸與排版輔助。

一個區塊在自己的模組裡宣告一次 `BLOCK = Block(...)`：欄位表（驗證與 JSON Schema 都讀它）、繪圖函式、大綱文字，
需要時再加欄位表以外的驗證、排版前的高度估算、右側卡片欄寬與類別標籤欄寬。區塊內的局部尺寸（卡片內距、圖內間距）
留在各模組，跨區塊共用的版面、字級與高度上限在設計參數（`design.yml`）。"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pptx.enum.text import PP_ALIGN

from ..draw import badge_reserve, card_text_height, stack_need, stack_too_tall
from ..flowlayout import Point, Rect, overlaps
from ..measure import text_em, text_line_h, wrap_count
from ..spec import SpecError, as_lines
from ..theme import Theme


@dataclass(frozen=True)
class Context:
    """Deck 帶給同一頁每個區塊、規格不寫的值。"""

    assets: Path  # 簡報目錄：規格裡的圖片路徑相對於它
    side_min: float = 0.0  # 同頁疊放的區塊共用的右側卡片欄寬：取最寬者，卡片左緣上下對齊
    label_min: float = 0.0  # 同頁橫條圖共用的類別標籤欄寬：取最寬者，長條起點上下對齊
    avail: float = math.inf  # 這一頁內容區的可用高度：區塊的下限比它還高，是區塊自己放不下，由區塊說出具體的改法


#: 繪圖函式：`(t, slide, y, height, ctx, **欄位) -> 實際佔用的高度`；height 是頁面配給它的高度上限
Draw = Callable[..., float]


@dataclass(frozen=True)
class Block:
    """一種區塊的全部宣告。`name` 是內部的 snake_case 名稱（規格寫 kebab-case）。"""

    name: str
    #: 欄位表：req 必填、opt 選填、lists「欄位 → 元素的欄位表」（可巢狀）、kinds 值須為卡片 kind、enums 值須在名單內
    fields: Mapping[str, Any]
    draw: Draw
    #: 規格 → Markdown 大綱的一段
    outline: Callable[[Mapping[str, Any]], str]
    #: JSON Schema：本區塊欄位（含巢狀元素）的型別；共用的欄位名（title、body、kind…）在 schema.py
    types: Mapping[str, Any] = field(default_factory=dict)
    #: 欄位表以外的驗證 `(where, 欄位)`，不合就丟 SpecError
    check: Callable[[str, Mapping[str, Any]], None] | None = None
    #: 配到高度 share 時實際會畫多高（Deck 據以分配與置中）；None 表示撐滿配額
    height: Callable[[Theme, Mapping[str, Any], float], float] | None = None
    #: 右側卡片欄需要多寬（英吋）；None 表示沒有卡片欄，或卡片欄另有算法
    side: Callable[[Theme, Mapping[str, Any]], float] | None = None
    #: 最矮能畫到多高（英吋）而不壓疊、不截字，例如右側卡片欄疊起來的高度；None 表示沒有下限。引擎分配高度時先保證它，
    #: 同頁其他區塊再也讓不出來就停在建置，不畫出重疊的頁面（`engine._shares`）
    floor: Callable[[Theme, Mapping[str, Any], Context], float] | None = None
    #: 橫條圖左側類別標籤欄需要多寬（英吋）
    label: Callable[[Theme, Mapping[str, Any]], float] | None = None
    #: flow 依序疊放、分高度；fixed 先拿自己的高度（banner）；bottom 釘在內容區底部、不參與分配（note）
    placement: Literal["flow", "fixed", "bottom"] = "flow"
    #: 畫的是量測或統計數據（圖表、大數字）：所在的頁該寫 `source`，故事線（`outline --titles`）缺了會標出
    data: bool = False
    #: 能當一頁主圖的圖、表或圖解；文字區塊（卡片、欄位、步驟、大數字、橫幅、註記）只當輔助，
    #: 一頁只有文字區塊時故事線（`outline --titles`）會標出
    exhibit: bool = False
    #: 節點加連線的圖解。同頁疊兩張時，引擎把兩張的間距拉到不小於圖內的列距，才看得出是兩張圖
    links: bool = False


def check_unique(what: str, names: Sequence[Any]) -> None:
    """名稱或代號不重複；`what` 是錯誤訊息開頭的「哪一塊的什麼」。"""
    seen = [str(n) for n in names]
    if dup := sorted({n for n in seen if seen.count(n) > 1}):
        raise SpecError(f"{what}重複：{'、'.join(dup)}")


#: 帶標題的卡片（右側論證欄、泳道圖下方的論證卡片）；`badge` 是標題右側的判定徽章（如「未達標」），顏色跟著 `kind`
TXT = {"req": ("title",), "opt": ("kind", "body", "badge"), "kinds": ("kind",)}
#: 圖框區塊（流程、拓撲、時序圖）方框內文字的水平對齊
NODE_ALIGNS = ("left", "center")


ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}


def pad_top_below_badge(
    t: Theme, what: str, w: float, h: float, drop: float, pad_x: float, pad_y: float, **text: Any
) -> float | None:
    """卡片上緣疊著徽章、徽章伸進卡片 `drop` 英吋時，文字框該用的上邊界（英吋）；不必調整回傳 None。

    垂直置中的文字離上緣原本是（卡高 − 文字高）／2：夠遠就維持原樣；不夠就把整塊文字推到剛好離開徽章。
    推了仍放不下就停在建置時，讓作者少放一行或加高，不把標題交給徽章蓋住。`text` 是 `card_text_height` 的文字參數。
    """
    need = card_text_height(t, w, pad_x=pad_x, **text)
    clear = drop + t.box.badge_clear
    if need + clear + pad_y > h:
        raise SpecError(
            f"{what}放不下徽章：文字約 {need:.2f} 吋，徽章占掉卡片上緣 {clear:.2f} 吋，只剩 {h - clear - pad_y:.2f} 吋。"
            "少放一行（如拿掉英文名稱 en）或縮短說明。"
        )
    gap = (h - need) / 2
    return None if gap >= clear else pad_y + 2 * (clear - gap)


def stop_at_pill(points: Sequence[Point], start: Rect | None, end: Rect | None, gap: float) -> list[Point]:
    """直向的線從上緣進出帶膠囊徽章的節點時，端點退到膠囊上方：箭頭不刺進徽章，線也不壓在字上。
    `start`、`end` 是起點與終點那個節點的膠囊（沒有就是 None），`gap` 是端點與膠囊之間的距離。"""
    out = list(points)
    for i, inner, box in ((0, 1, start), (-1, -2, end)):
        (x, y), (nx, ny) = out[i], out[inner]
        near = (x - gap, y - gap, 2 * gap, 2 * gap)  # 線旁也要留白，擦邊也算碰到
        if box is not None and abs(x - nx) < 1e-6 and ny < box[1] and overlaps(near, box):
            out[i] = (x, box[1] - gap)
    return out


def content_box_h(
    t: Theme, items: Sequence[dict[str, Any]], w: float, tfs: float, bfs: float, air: float, **text: Any
) -> float:
    """一排等寬方框依字最多的那格取高度：文字高加上下各 `air` 的留白（平常取 `box.air`，擠的時候取 `box.air-min`）。
    `text` 是 `card_text_height` 的其餘參數。"""
    bullet = text.pop("bullet", False)
    need = max(
        card_text_height(t, w, title=it["title"], body=it.get("body"), tfs=tfs, bfs=bfs, bullet=bullet, **text)
        for it in items
    )
    return need + 2 * air


def text_need(t: Theme, cols: Iterable[Sequence[str]], size: float, w: float, space: float) -> float:
    """等寬並排的幾欄文字放得下行數最多的那一欄所需的高（英吋）：折行與段距 `space`（pt）照 `text_box` 的排法估。"""
    lh = text_line_h(t, size)
    heights = (sum(wrap_count(p, size, w) for p in ps) * lh + max(0, len(ps) - 1) * space / 72.0 for ps in cols)
    return max(heights, default=0.0)


def side_col(
    t: Theme, side: Sequence[dict[str, Any]] | None, side_min: float = 0.0, bullet: bool = False, min_w: float = 0.0
) -> float:
    """右側卡片欄的寬（英吋）：卡片文字所需、同頁最寬的卡片欄 `side_min`（`Context.side_min`）與 `min_w` 取最寬者，
    圖表拿走其餘；沒有卡片回 0。區塊畫卡片欄與向引擎宣告下限（`side_floor`）用同一個寬，估出來的高才與畫出來的一樣。

    卡片欄最寬只到內容寬的 `limits.side-max-frac`：再寬圖就被擠成一小塊看不清楚，停在建置並點名最長的一行。"""
    if not side:
        return 0.0
    own = side_width(t, side, bullet=bullet)
    w = max(own, side_min, min_w)
    cap = t.limits.side_max_frac * t.layout.width
    if w > cap + 1e-6:
        text, need = side_longest(t, side, bullet=bullet)
        fix = (
            f"縮短最長的一行（「{text}」要 {need:.2f} 吋）或把說明移到講稿備註"
            if own >= w - 1e-6
            else f"同頁疊放的區塊共用最寬的卡片欄（{w:.2f} 吋），縮短同頁其他卡片最長的一行"
        )
        raise SpecError(
            f"右側卡片欄需要 {w:.2f} 吋，超過內容寬 {t.layout.width:.2f} 吋的 {t.limits.side_max_frac:.0%}（{cap:.2f} 吋），"
            f"圖只剩 {t.layout.width - w - t.layout.side_gap:.2f} 吋、看不清楚：{fix}"
        )
    return w


def side_floor(
    t: Theme,
    side: Sequence[dict[str, Any]] | None,
    w: float,
    bullet: bool = False,
    extra: float = 0.0,
    avail: float = math.inf,
) -> float:
    """寬 w 的右側卡片欄疊起來至少要多高（英吋），加上同一個區塊裡卡片欄之外占的高度 `extra`（如大圖的圖說列）；
    沒有卡片回 0。給 `Block.floor` 用，與 `card_stack` 放不下就停的判斷同一個算法（`draw.stack_need`）。
    比整頁可用高度 `avail` 還高就是卡片自己放不下，與 `card_stack` 同一句錯誤說出改法。"""
    if not side:
        return 0.0
    need = stack_need(t, w, side, bullet) + extra
    if need > avail + 1e-6:
        raise stack_too_tall(need, avail)
    return need


def _side_lines(
    t: Theme, side: Sequence[dict[str, Any]], it: dict[str, Any] | None = None, bullet: bool = False
) -> list[tuple[float, str]]:
    """卡片欄每一行（卡片標題、說明與大圖圖說）不折行所需的估寬（英吋，未除安全係數）與原文。"""
    bold = 1 + t.lint.bold_extra
    out: list[tuple[float, str]] = []
    for item in side:
        mark = "・" if bullet else ""
        cut = badge_reserve(t, item["badge"], t.type.panel_title)[2] if item.get("badge") else 0.0  # 標題右側讓給徽章
        title = str(item.get("title", ""))
        out.append((text_em(title) * t.type.panel_title * bold / 72 + 2 * t.box.side_pad + cut, title))
        for line in as_lines(item.get("body")):
            em = text_em(mark + line.replace("**", "")) * t.type.panel_body
            out.append(
                (
                    em * ((1 + t.lint.bold_extra) if "**" in line else 1) / 72 + 2 * t.box.side_pad,
                    line.replace("**", ""),
                )
            )
    if it is not None:
        cap = t.size("shots", "caption")
        title = str(it.get("title", ""))
        out.append((text_em(title) * cap * bold / 72, title))
        out += [(text_em(line) * cap / 72, line) for line in as_lines(it.get("body"))]
    return out


def side_width(
    t: Theme, side: Sequence[dict[str, Any]], it: dict[str, Any] | None = None, bullet: bool = False
) -> float:
    """卡片欄放得下每一行（卡片標題、說明與大圖圖說）不折行的最小寬度（英吋），照 lint 的估寬與安全係數算。"""
    widths = [w for w, _ in _side_lines(t, side, it, bullet)]
    return max(t.box.side_min, max(widths, default=0.0) / t.lint.safety + 0.05)


def side_of(t: Theme, kw: Mapping[str, Any]) -> float:
    """`Block.side`：`side` 欄的卡片欄寬，沒寫就沒有卡片欄。"""
    return side_width(t, kw["side"]) if kw.get("side") else 0.0


def side_longest(t: Theme, side: Sequence[dict[str, Any]], bullet: bool = False) -> tuple[str, float]:
    """決定卡片欄寬的那一行：`(原文, 需要的欄寬英吋)`，卡片欄太寬時用來點名要縮短哪一行。"""
    w, text = max(_side_lines(t, side, None, bullet), key=lambda p: p[0], default=(0.0, ""))
    return text, w / t.lint.safety + 0.05
