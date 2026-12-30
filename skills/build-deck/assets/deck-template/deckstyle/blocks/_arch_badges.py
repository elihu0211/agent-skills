"""`arch-graph` 的徽章：`badge`、`badges` 哪些畫成圓形、哪些畫成膠囊，佔多少位置，畫在哪裡，以及規格的檢查。

圓形的圓心在方框左上角；膠囊騎在方框上緣，會伸進上面的列距，也可能擋在箭頭的落點上。佈局（`_arch_layout`）留的高度與
箭頭的停點都問這裡，不各自判斷。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import badge, badge_look, pill, pill_kind, pill_w
from ..flowlayout import Rect
from ..measure import text_em
from ..spec import KINDS, SpecError
from ..theme import Theme
from ..units import Pt

BADGE_DOT_CHARS = 2  # 圓形徽章最多放的字數：圓徑只容得下一、兩個字，再長就畫成膠囊

Node = Mapping[str, Any]


# ---- 量測 ----


def dot_fits(t: Theme, text: str) -> bool:
    """`badges` 的一項放不放得進圓形：一個中文字或兩個半形字可以，兩個中文字太寬，改畫成膠囊。"""
    return text_em(text) * t.type.label * (1 + t.lint.bold_extra) <= t.box.badge_d * 72


def badge_items(nd: Node) -> list[tuple[str, str | None]]:
    """節點 `badges` 的每個徽章 →（文字, kind）；只寫文字的 kind 為 None，沿用節點的顏色。"""
    return [(str(b[0]), b[1]) if isinstance(b, list) else (str(b), None) for b in nd.get("badges") or ()]


def badge_is_pill(nd: Node) -> bool:
    """節點的 `badge` 畫成膠囊：三個字以上，或寫了欄位清單（不論字數都畫膠囊）。"""
    text = str(nd.get("badge") or "")
    return len(text) > BADGE_DOT_CHARS or bool(text and nd.get("fields"))


def has_pill(t: Theme, nd: Node) -> bool:
    """方框上緣騎著膠囊：`badge` 那一個，或 `badges` 裡放不進圓形的。"""
    return badge_is_pill(nd) or any(not dot_fits(t, text) for text, _ in badge_items(nd))


def badge_drop(t: Theme, nd: Node) -> float:
    """徽章伸進方框上緣的深度（英吋）：膠囊與圓形並用時取較深的；沒有徽章是 0。"""
    half = t.diagram.pill_h / 2 if badge_is_pill(nd) else 0.0
    dot = nd.get("badges") or (nd.get("badge") and not badge_is_pill(nd))
    return max(half, t.diagram.badge_inset + t.box.badge_d / 2 if dot else 0.0)


def badge_rise(t: Theme, nd: Node) -> float:
    """徽章突出方框上緣的高度（英吋）：膠囊騎在框線上，圓形的圓心在框線附近；沒有徽章是 0。"""
    half = t.diagram.pill_h / 2 if has_pill(t, nd) else 0.0
    if not nd.get("badges") and (badge_is_pill(nd) or not nd.get("badge")):
        return half
    return max(half, t.box.badge_d / 2 - (0.0 if nd.get("shape") == "decision" else t.diagram.badge_inset))


# ---- 繪製 ----


def draw_badges(t: Theme, slide: Any, nd: Node, box: Rect) -> None:
    """一個節點的徽章列（`badges`）與單一徽章（`badge`）：膠囊在左上、徽章列靠右上，只有徽章列時從左上排起；
    判斷菱形放在外框左上角的空白處，不擋上方頂點進出的連線與標籤。"""
    nx, ny, _, _ = box
    if nd.get("shape") == "decision":
        cx, cy = nx + t.box.badge_d / 2, ny
    else:
        cx, cy = nx + t.diagram.badge_inset, ny + t.diagram.badge_inset
    _draw_dots(t, slide, nd, box, cy)
    if badge_is_pill(nd):
        _draw_pill(t, slide, nd, box)
    elif nd.get("badge"):
        look = badge_look(t, nd.get("kind", "dark"))
        badge(t, slide, cx, cy, str(nd["badge"]), d=t.box.badge_d, fs=t.type.label, **look)


def _dots_beside_pill(t: Theme, nd: Node, box: Rect, dots: Sequence[tuple[str, str | None]]) -> float:
    """徽章列和膠囊並用時徽章列左緣的 x：整列靠方框右緣，內縮與膠囊離左緣相同；碰到膠囊就停在建置時。"""
    nx, _, nw, _ = box
    pill_x, _, pill_width, _ = _pill_box(t, nd, box)
    gap = t.diagram.badge_row_gap
    left = nx + nw - (pill_x - nx) - sum(_dot_w(t, text) for text, _ in dots) - (len(dots) - 1) * gap
    if left < pill_x + pill_width + gap - 1e-6:
        raise SpecError(
            f"節點「{nd['title']}」的上緣排不下徽章「{nd['badge']}」和 {len(dots)} 個 badges："
            "縮短 badge、減少 badges，或用 col-span 加寬"
        )
    return left


def _dot_w(t: Theme, text: str) -> float:
    """徽章列一項的寬：圓形是直徑，放不進圓形的是膠囊寬。"""
    return t.box.badge_d if dot_fits(t, text) else pill_w(t, text)


def _dot_spans(t: Theme, nd: Node, box: Rect) -> list[tuple[float, float]]:
    """`badges` 每一項的（左緣, 寬）：由左往右排；和膠囊 `badge` 並用時整列靠方框右緣，判斷菱形從外框左緣排起。"""
    dots = badge_items(nd)
    if nd.get("shape") == "decision":
        x = box[0]
    elif dots and nd.get("badge"):
        x = _dots_beside_pill(t, nd, box, dots)
    else:
        x = box[0] + t.diagram.badge_inset - t.box.badge_d / 2
    spans = []
    for text, _ in dots:
        w = _dot_w(t, text)
        spans.append((x, w))
        x = x + w + t.diagram.badge_row_gap
    return spans


def _draw_dots(t: Theme, slide: Any, nd: Node, box: Rect, cy: float) -> None:
    """`badges`：圓形的圓心在 cy，放不進圓形的畫成膠囊、騎在方框上緣；各自取 kind 的顏色，沒寫的沿用節點的 `kind`。"""
    kind = nd.get("kind", "dark")
    for (text, own), (left, w) in zip(badge_items(nd), _dot_spans(t, nd, box), strict=True):
        if not dot_fits(t, text):
            h = t.diagram.pill_h
            look = {"kind": pill_kind(own or kind), "fs": t.size("arch-graph", "pill")}
            pill(t, slide, left, box[1] - h / 2, w, h, text, **look)
            continue
        look = badge_look(t, own or kind)
        dot = badge(
            t,
            slide,
            left + w / 2,
            cy,
            text,
            d=t.box.badge_d,
            fs=t.type.label,
            **look,
        )
        # 白色外圈把徽章和卡片隔開：同色的徽章壓在同色卡片或框線上也看得出圓形；白底的徽章留墨色外框
        if look["fill"] != t.white:
            dot.line.color.rgb = t.white
            dot.line.width = Pt(t.line_strong)


def _pill_box(t: Theme, nd: Node, box: Rect) -> Rect:
    """`badge` 畫成膠囊時的框：壓在方框上緣的左側；判斷菱形從外框左緣起、寬不過半，讓出上方的頂點。"""
    nx, ny, nw, _ = box
    left, room = (0.0, nw / 2 - 0.08) if nd.get("shape") == "decision" else (0.06, nw - 0.16)
    h = t.diagram.pill_h
    return nx + left, ny - h / 2, max(0.62, min(room, pill_w(t, str(nd["badge"])))), h


def _draw_pill(t: Theme, slide: Any, nd: Node, box: Rect) -> None:
    look = {"kind": pill_kind(nd.get("kind", "dark")), "fs": t.size("arch-graph", "pill")}
    pill(t, slide, *_pill_box(t, nd, box), str(nd["badge"]), **look)


def badge_boxes(t: Theme, nd: Node, box: Rect) -> list[Rect]:
    """節點 `nd` 上緣會擋到箭頭的徽章外框：`badges` 的每一項，與畫成膠囊的 `badge`；單一圓形只在左上角，不擋。"""
    d, cy = t.box.badge_d, box[1] + (0.0 if nd.get("shape") == "decision" else t.diagram.badge_inset)
    boxes = []
    for (text, _), (x, w) in zip(badge_items(nd), _dot_spans(t, nd, box), strict=True):
        mid, h = (cy, d) if dot_fits(t, text) else (box[1], t.diagram.pill_h)
        boxes.append((x, mid - h / 2, w, h))
    return [*boxes, _pill_box(t, nd, box)] if badge_is_pill(nd) else boxes


# ---- 規格檢查 ----


def check_badges(at: str, nd: Node) -> None:
    """`badge` 與 `badges` 並用時 `badge` 要是膠囊；`badges` 每項是一兩個字的文字或 [文字, kind]。"""
    if "badges" not in nd:
        return
    seq = nd["badges"]
    if "badge" in nd and nd.get("shape", "box") != "box":
        raise SpecError(f"{at}：只有方框能並用 badge 與 badges，{nd['shape']} 請擇一")
    if "badge" in nd and len(str(nd["badge"] or "")) <= BADGE_DOT_CHARS:
        raise SpecError(
            f"{at}：badge 與 badges 並用時，badge 要三個字以上（畫成左上的膠囊）；一兩個字的一起寫進 badges"
        )
    if not isinstance(seq, list) or not seq:
        raise SpecError(f"{at}：badges 須為非空清單，每項是文字或 [文字, kind]：{seq!r}")
    for j, b in enumerate(seq):
        if isinstance(b, list) and (len(b) != 2 or b[1] not in KINDS):
            raise SpecError(f"{at}：badges 第 {j + 1} 項的 [文字, kind] 不合法：{b!r}（kind 可用：{', '.join(KINDS)}）")
        text = b[0] if isinstance(b, list) else b
        if not isinstance(text, (str, int)) or isinstance(text, bool) or not str(text):
            raise SpecError(f"{at}：badges 第 {j + 1} 項須為文字或 [文字, kind]：{b!r}")
        if len(str(text)) > BADGE_DOT_CHARS:
            raise SpecError(
                f"{at}：badges 第 {j + 1} 項「{text}」超過 {BADGE_DOT_CHARS} 個字；改用一兩個字的代號，在圖例或備註說明"
            )
