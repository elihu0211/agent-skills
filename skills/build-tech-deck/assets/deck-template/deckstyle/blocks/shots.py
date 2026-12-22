"""`shots`：實際畫面截圖列，可帶右側卡片欄；`figure: true` 放一張撐滿區塊高度的大圖。

圖片只收相對簡報目錄（`Context.assets`）的路徑，不內嵌進引擎；缺檔就在建置時停下，不留空框。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches

from ..draw import alt_text, card_stack, rect, split, stack_need, text_box
from ..measure import text_line_h
from ..outline import md_titled
from ..schema import BOOL, NUM, STR
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_col, side_floor, side_width


def _image_aspect(path: Path) -> float:
    """高／寬。圖片只收路徑，不內嵌進引擎；缺檔就在建置時停下，不留空框。"""
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
    return h / w


def _asset(assets: Path, rel: str) -> Path:
    p = (assets / rel).resolve()
    if not p.is_file():
        raise SpecError(f"簡報圖片不存在：{rel}（相對於 {assets}）")
    return p


def _shot_label(it: dict[str, Any]) -> str:
    return f"**{it['title']}**　{it['body']}" if it.get("body") else f"**{it['title']}**"


def _shot_trim(it: dict[str, Any]) -> tuple[float, float]:
    """`trim: [上, 下]`：依原圖高度的比例裁掉上、下緣（如圖檔自帶的標題與頁尾），只影響投影片、不改圖檔。"""
    trim = it.get("trim")
    if trim is None:
        return 0.0, 0.0
    if len(trim) != 2 or any(not 0 <= float(v) < 1 for v in trim) or float(trim[0]) + float(trim[1]) >= 1:
        raise SpecError(f"shots 的 trim 要寫成 [上, 下] 兩個 0 到 1 之間的比例、相加小於 1，這裡是 {trim}")
    return float(trim[0]), float(trim[1])


def _shot_aspect(path: Path, it: dict[str, Any]) -> tuple[float, float]:
    """（原圖高／寬, 畫出的高／寬）；先依 `trim` 裁上下緣，`crop` 再只取剩下畫面的上緣、使高／寬等於該值。"""
    full = _image_aspect(path)
    top, bottom = _shot_trim(it)
    visible = full * (1.0 - top - bottom)
    return full, (min(visible, float(it["crop"])) if it.get("crop") else visible)


def _shot_picture(
    t: Theme,
    slide: Any,
    path: Path,
    it: dict[str, Any],
    box: tuple[float, float, float, float],
    aspect: float,
    full: float,
) -> None:
    """放一張圖（外加一圈細框）並寫替代文字；依 `trim` 裁上緣，畫出的高／寬小於剩下的畫面時再裁下緣。"""
    x, y, w, h = box
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    alt_text(pic, it.get("alt") or "：".join(v for v in (it["title"], it.get("body")) if v))
    top, _ = _shot_trim(it)
    if top or aspect < full:
        pic.crop_top = top
        pic.crop_bottom = 1.0 - top - aspect / full
        pic.height = Inches(h)
    rect(t, slide, x, y, w, h, line_color=t.rule, weight=t.line_hair)


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
    side: Sequence[dict[str, Any]] | None = None,
    cap_h: float | None = None,
    figure: bool = False,
    cap_below: bool = False,
) -> float:
    """實際畫面截圖列：每張圖外加一圈細框，圖下一行「**標題**　說明」；可在右側放語義卡片。

    items：`{"image": 相對簡報目錄的路徑, "title": 標題, "body": 說明, "crop": 高／寬（選填）, "trim": [上, 下]（選填）}`；
    多張圖等寬並排，依各自長寬比縮放；`crop` 只取畫面上緣、使高／寬等於該值（扁長版面用，不另存裁好的圖）；
    `trim` 依原圖高度比例裁掉上下緣（圖檔自帶的標題、頁尾與投影片標題重複時用），裁掉後圖照樣撐滿可用空間。
    side：右側卡片（`kind`、`title`、`body`），與 arch_graph 的 side_thesis 同形。
    figure：單張大圖撐滿整個區塊高度，見 `_figure`。
    cap_below：只配 `figure` 與 `side`：圖說改放圖正下方置中（與沒有卡片欄的大圖一致），卡片欄與圖等高。
    卡片欄取文字所需與 `ctx.side_min`（同頁其他區塊的卡片欄寬）的較寬者：疊放的區塊共用最寬的一欄，卡片左緣對齊。
    """
    if cap_below and not (figure and side):
        raise SpecError("shots 的 cap-below 要和 figure、side 一起寫：沒有卡片欄的大圖，圖說本來就在圖下")
    if figure:
        if len(items) != 1:
            raise SpecError(f"shots 的 figure 只放一張圖，這裡有 {len(items)} 張；多張圖並排拿掉 figure")
        return _figure(t, slide, y, items[0], side, cap_h, height, ctx.assets, cap_below)
    has_side = bool(side)
    side_w = side_col(t, side, ctx.side_min)  # 卡片欄取文字所需與同頁最寬者，截圖拿走其餘
    gap_side = t.layout.side_gap if has_side else 0.0
    area_w = t.layout.width - (side_w + gap_side if has_side else 0.0)
    cap = cap_h or (t.shots.caption_h_dense if len(items) >= 3 else t.shots.caption_h)
    used = 0.0
    for (ix, cw), it in zip(split(t.layout.left, area_w, len(items), t.gaps.shots), items, strict=True):
        path = _asset(ctx.assets, it["image"])
        full, aspect = _shot_aspect(path, it)
        iw = cw
        ih = iw * aspect
        if ih + cap > height:
            ih = height - cap
            iw = ih / aspect
        _shot_picture(t, slide, path, it, (ix, y, iw, ih), aspect, full)
        text_box(
            t,
            slide,
            ix,
            y + ih + t.shots.caption_gap,
            iw,
            cap - t.shots.caption_gap,
            _shot_label(it),
            size=t.size("shots", "caption"),
            color=t.gray,
        )
        used = max(used, ih + cap)
    if has_side:
        used = max(used, stack_need(t, side_w, side, False))  # 圖比卡片矮時，區塊畫到卡片疊完
        card_stack(t, slide, t.layout.left + area_w + gap_side, y, side_w, used, side, bullet=False)
    return used


def _figure_caption_lines(it: dict[str, Any]) -> list[str]:
    return [f"**{it['title']}**", *([it["body"]] if it.get("body") else [])]


def _figure_cap_h(t: Theme, it: dict[str, Any], cap_h: float | None) -> float:
    """有卡片欄的大圖，圖說在卡片欄底部：`cap_h` 有寫就用它，否則依圖說行數算（段距 4 pt，與 text_box 預設相同）。"""
    if cap_h is not None:
        return cap_h
    n = len(_figure_caption_lines(it))
    return n * text_line_h(t, t.size("shots", "caption")) + (n - 1) * 4.0 / 72.0


def figure_caption_h(t: Theme, cap_h: float | None = None) -> float:
    """沒有側欄的大圖，圖說占的高度：與圖的距離加一行圖說。`cap_h` 有寫就用它。"""
    if cap_h is not None:
        return cap_h
    return t.shots.caption_gap + text_line_h(t, t.size("shots", "caption"))


def figure_slot(
    t: Theme, formula: Mapping[str, Any] | None = None, cap_h: float | None = None, lede: bool = False
) -> tuple[float, float]:
    """沒有側欄的大圖，畫進投影片時的寬與高（吋）。

    同頁有公式時，公式只拿面板包住算式的高度，其餘給圖；圖說只留一行。少 0.02 吋，
    避免四捨五入讓圖比格子高一點、又被縮小而左右留白。同頁寫了 `lede`（標題下資料列）時傳 `lede=True`，高度少 `layout.lede-h`。
    程式先依這個尺寸畫圖，再交給 `shots`。
    """
    from .formula import formula_box_h

    lay = t.layout
    used = figure_caption_h(t, cap_h)
    if formula is not None:
        used += lay.gap + formula_box_h(t, formula)
    return lay.width, lay.bottom - lay.top - (lay.lede_h if lede else 0.0) - used - 0.02


def _figure_cap_gap(t: Theme) -> float:
    """圖說與最後一張卡片之間的距離：卡片間距再加一行圖說高。

    圖說沒有上緣線，只隔一個卡片間距會被讀成最後一張卡片的內文；多留一行才看得出它是圖的說明。
    """
    return t.layout.stack_gap + text_line_h(t, t.size("shots", "caption"))


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """卡片欄疊起來的高度；大圖另加圖說列與它和卡片之間的距離（圖撐滿區塊高度，卡片欄只拿圖高扣掉這兩項）。"""
    side = kw.get("side")
    if not side:
        return 0.0
    if kw.get("figure"):
        it = kw["items"][0]
        if kw.get("cap_below"):  # 圖說在圖下，卡片欄不必讓位給它，只是圖少一行高
            return side_floor(t, side, side_width(t, side), extra=figure_caption_h(t, kw.get("cap_h")), avail=ctx.avail)
        return side_floor(
            t,
            side,
            side_width(t, side, it),
            extra=_figure_cap_h(t, it, kw.get("cap_h")) + _figure_cap_gap(t),
            avail=ctx.avail,
        )
    return side_floor(t, side, side_col(t, side, ctx.side_min), avail=ctx.avail)


def _figure(
    t: Theme,
    slide: Any,
    y: float,
    it: dict[str, Any],
    side: Sequence[dict[str, Any]] | None,
    cap_h: float | None,
    height: float,
    assets: Path,
    cap_below: bool = False,
) -> float:
    """單張大圖（密集的架構圖、流程圖）：圖撐滿區塊高度，不讓圖下的說明列吃掉高度。

    有 side 時圖靠左，卡片欄接在圖的右緣、吃掉剩下的寬度，圖說（標題一行、說明一行）放在卡片欄底部、與圖底對齊；
    卡片欄寬由卡片與圖說最長一行算出（`side_width`），大圖拿走其餘。
    沒有 side 時圖水平置中，圖說在圖下，高度只留一行（`cap_h` 有寫才用那個高度）。
    `cap_below` 讓有 side 的大圖也把圖說放在圖下置中：圖高少一行圖說，卡片欄與圖等高，圖說不再占卡片欄的寬。
    """
    lay = t.layout
    path = _asset(assets, it["image"])
    full, aspect = _shot_aspect(path, it)
    if side and cap_below:
        cap = figure_caption_h(t, cap_h)
        iw = min((height - cap) / aspect, lay.width - lay.side_gap - side_width(t, side))
        ih = iw * aspect
        _shot_picture(t, slide, path, it, (lay.left, y, iw, ih), aspect, full)
        text_box(
            t,
            slide,
            lay.left,
            y + ih + t.shots.caption_gap,
            iw,
            cap - t.shots.caption_gap,
            _shot_label(it),
            size=t.size("shots", "caption"),
            color=t.gray,
            align=PP_ALIGN.CENTER,
        )
        sx = lay.left + iw + lay.side_gap
        card_stack(t, slide, sx, y, lay.right - sx, ih, side, bullet=False)
        return ih + cap
    if side:
        # 卡片欄依字數取最小寬度，大圖拿走其餘；寬圖因此能放大
        need = side_width(t, side, it)
        iw = min(height / aspect, lay.width - lay.side_gap - need)
        ih = iw * aspect
        _shot_picture(t, slide, path, it, (lay.left, y, iw, ih), aspect, full)
        sx = lay.left + iw + lay.side_gap
        sw = lay.right - sx
        lines = _figure_caption_lines(it)
        cap = _figure_cap_h(t, it, cap_h)
        text_box(
            t,
            slide,
            sx,
            y + ih - cap,
            sw,
            cap,
            lines,
            size=t.size("shots", "caption"),
            color=t.gray,
            anchor=MSO_ANCHOR.BOTTOM,
        )
        card_stack(t, slide, sx, y, sw, ih - cap - _figure_cap_gap(t), side, bullet=False)
        return ih
    cap = figure_caption_h(t, cap_h)
    iw = min((height - cap) / aspect, lay.width)
    ih = iw * aspect
    ix = lay.left + (lay.width - iw) / 2
    _shot_picture(t, slide, path, it, (ix, y, iw, ih), aspect, full)
    text_box(
        t,
        slide,
        ix,
        y + ih + t.shots.caption_gap,
        iw,
        cap - t.shots.caption_gap,
        _shot_label(it),
        size=t.size("shots", "caption"),
        color=t.gray,
        align=PP_ALIGN.CENTER,
    )
    return ih + cap


def _side(t: Theme, kw: Mapping[str, Any]) -> float:
    """一般截圖列的卡片欄寬；大圖的卡片欄另依圖的長寬比算，不參與同頁對齊。"""
    return side_width(t, kw["side"]) if kw.get("side") and not kw.get("figure") else 0.0


def _outline(kw: Mapping[str, Any]) -> str:
    out = [
        "\n".join(
            f"- 畫面：**{it['title']}**" + (f"　{it['body']}" if it.get("body") else "") + f"（{it['image']}）"
            for it in kw["items"]
        )
    ]
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


BLOCK = Block(
    name="shots",
    fields={
        "req": ("items",),
        "opt": ("side", "cap_h", "figure", "cap_below"),
        "lists": {"items": {"req": ("image", "title"), "opt": ("body", "crop", "trim", "alt")}, "side": TXT},
    },
    types={
        **dict.fromkeys(("image", "alt"), STR),
        **dict.fromkeys(("cap_h", "crop"), NUM),
        "figure": BOOL,
        "cap_below": BOOL,
        "trim": {
            "type": "array",
            "items": {"type": "number", "minimum": 0, "exclusiveMaximum": 1},
            "minItems": 2,
            "maxItems": 2,
        },
    },
    draw=draw,
    outline=_outline,
    side=_side,
    floor=_floor,
    exhibit=True,
)
