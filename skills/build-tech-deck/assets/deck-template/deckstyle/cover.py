"""分割封面右側的架構縮影：`deck.yml` 的 `cover-figure` 由上而下宣告幾層，引擎畫成扁平細框的分層示意。

顧問報告與工業軟體白皮書常見的分割封面：左側文字，右側淡底面板放一張極簡的結構示意，把簡報的主張直接畫出來。
全部是細框直角方塊與細線雙向箭頭，不加陰影、漸層與圖示；顏色只取品牌的墨色與中性灰，不用語義色。
每層的長相由內容決定：

- 有 `note` 或 `sub` 的層分兩排：上排是等寬小字（左 `tag` 代號、右 `note` 說明），下排是標題與靠右的 `sub`
  （兩者放不下同一行，`sub` 就換到標題下一行）；
- 只有 `tag` 與 `title` 的層壓成一列（代號｜標題），適合最底層的設備；
- `style: focus` 是焦點層：上排墨色實底反白，可帶 `items` 子方塊；
- `style: boundary` 是邊界（如 IDMZ）：虛線框加斜線底紋，只印置中的 `title`。

相鄰兩層之間畫雙向細箭頭；焦點層有子方塊時，往下一層的箭頭對齊各子方塊。排版的尺寸是本檔的局部常數
（同其他區塊的局部字級），面板寬度與邊距取 `design.yml` 的 `frame.cover-split`、`frame.cover-margin`。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn

from .draw import rect, seg, split, text_box
from .measure import char_em, text_em
from .spec import SpecError, check_fields
from .theme import Theme

STYLES = ("node", "focus", "boundary")
#: `cover-figure` 的欄位表（spec 的格式）：驗證（`check`）與 JSON Schema 共用
FIELDS = {
    "req": ("layers",),
    "opt": ("caption",),
    "lists": {
        "layers": {
            "req": ("title",),
            "opt": ("sub", "tag", "note", "style", "items"),
            "enums": {"style": STYLES},
            "lists": {"items": {"req": ("title",), "opt": ("sub",)}},
        },
    },
}
#: 欄位都是一行字（JSON Schema 用）
TEXT_FIELDS = ("caption", "title", "sub", "tag", "note")
MIN_LAYERS = 2

# 尺寸（英吋）
_GAP = 0.56  # 層與層之間，放雙向箭頭
_PAD = 0.17  # 框內左右內距
_HEAD = 0.33  # 上排（代號與說明）
_BODY = 0.60  # 下排（標題與補充）
_SUB_LINE = 0.24  # 補充換到標題下一行時多出的高度
_ONE_ROW = 0.54  # 壓成一列的層
_BOUNDARY = 0.60
_FOCUS_TITLE = 0.46  # 焦點層的標題列
_ITEM_H = 0.62
_ITEM_GAP = 0.16
_HATCH = 0.17  # 斜線底紋的水平間距
_TRACK, _CAPTION_TRACK = 0.08, 0.14  # 等寬小字與圖說的字距（em）；字級在 design.yml 的 blocks.cover-figure
_MONO_EM = 0.6  # 等寬字型的半形字寬（em）：JetBrains Mono、IBM Plex Mono 都是 600/1000


def check(fig: Any) -> None:
    """驗 `cover-figure`：鍵、必填與 style 照 `FIELDS`；另外至少兩層、字都是非空字串，邊界只放 title，
    只有焦點層放子方塊。"""
    check_fields("cover-figure", fig, FIELDS)
    layers = fig["layers"]
    if len(layers) < MIN_LAYERS:
        raise SpecError(f"cover-figure 的 layers：至少 {MIN_LAYERS} 層，由上而下")
    for i, layer in enumerate(layers, 1):
        where = f"cover-figure 的 layers[{i}]"
        if bad := [k for k in ("title", "sub", "tag", "note") if k in layer and not _text(layer[k])]:
            raise SpecError(f"{where}：{bad[0]} 須為非空字串")
        style = layer.get("style", "node")
        if style == "boundary" and set(layer) - {"title", "style"}:
            raise SpecError(f"{where}：邊界只放 title")
        if layer.get("items") and style != "focus":
            raise SpecError(f"{where}：items 只有 style: focus 的層才放")
        for it in layer.get("items") or ():
            if not _text(it["title"]) or ("sub" in it and not _text(it["sub"])):
                raise SpecError(f"{where}：items 的子方塊是 {{title, sub}}，都是非空字串")
    if "caption" in fig and not _text(fig["caption"]):
        raise SpecError("cover-figure：caption 須為非空字串")


def _size(t: Theme, name: str) -> float:
    """縮影的字級（pt）：`design.yml` 的 `blocks.cover-figure`。"""
    return t.size("cover-figure", name)


def _text(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _width(text: str, size: float, tracking: float = 0.0) -> float:
    """一行字的寬（英吋）：字寬估計加字距。"""
    return text_em(text) * size * (1 + tracking) / 72


def _mono_width(text: str, size: float, tracking: float) -> float:
    """等寬小字一行的寬（英吋）：半形字（含空白）一律 0.6 em，全形 1 em，每字再加字距。"""
    ems = sum(1.0 if char_em(c) == 1.0 else _MONO_EM for c in text)
    return (ems + tracking * len(text)) * size / 72


def _mono(t: Theme, shape: Any, size: float, tracking: float) -> None:
    """文字框改用品牌的等寬字型（英數）、中文沿用內文的中文字型，加字距。"""
    for par in shape.text_frame.paragraphs:
        for r in par.runs:
            rpr = r.font._rPr
            rpr.set("spc", str(round(tracking * size * 100)))
            for tag, face in (("a:latin", t.font_mono), ("a:ea", t.font_base.ea), ("a:cs", t.font_mono)):
                el = rpr.find(qn(tag))
                if el is None:
                    el = rpr.makeelement(qn(tag), {})
                    rpr.append(el)
                el.set("typeface", face)


def _label(
    t: Theme, slide: Any, x: float, y: float, w: float, h: float, text: str, color: RGBColor, size: float | None = None,
    tracking: float = _TRACK, align: PP_ALIGN = PP_ALIGN.LEFT,
) -> Any:  # fmt: skip
    size = _size(t, "tag") if size is None else size
    tb = text_box(t, slide, x, y, w, h, text, size=size, color=color, anchor=MSO_ANCHOR.MIDDLE, align=align)
    tb.text_frame.word_wrap = False  # 代號與圖說一律單行：框寬只用來對齊，不讓它折行
    _mono(t, tb, size, tracking)
    return tb


def _kind(layer: Mapping[str, Any]) -> str:
    style = layer.get("style", "node")
    if style != "node":
        return style
    return "two-row" if layer.get("note") or layer.get("sub") else "one-row"


def _sub_wraps(t: Theme, layer: Mapping[str, Any], inner: float) -> bool:
    """標題與靠右的補充放不下同一行時，補充換到標題下一行。"""
    if not layer.get("sub"):
        return False
    need = _width(layer["title"], _size(t, "title")) + _width(layer["sub"], _size(t, "sub")) + 2 * _PAD
    return need > inner * t.lint.safety


def _height(t: Theme, layer: Mapping[str, Any], inner: float) -> float:
    match _kind(layer):
        case "boundary":
            return _BOUNDARY
        case "one-row":
            return _ONE_ROW
        case "focus":
            return _HEAD + _FOCUS_TITLE + ((_ITEM_H + _PAD) if layer.get("items") else 0.0)
        case _:
            return _HEAD + _BODY + (_SUB_LINE if _sub_wraps(t, layer, inner) else 0.0)


def _hatch(t: Theme, slide: Any, x: float, y: float, w: float, h: float) -> None:
    """斜線底紋：由左下往右上的細線，裁在框內。"""
    k = -h
    while k < w:
        s0, s1 = max(0.0, -k), min(h, w - k)
        if s1 - s0 > 0.02:
            seg(t, slide, x + k + s0, y + h - s0, x + k + s1, y + h - s1, color=t.rule, weight=t.line_hair, arrow=False)
        k += _HATCH


def _header(t: Theme, slide: Any, x: float, y: float, w: float, layer: Mapping[str, Any], ink: RGBColor) -> None:
    if layer.get("tag"):
        _label(t, slide, x + _PAD, y, w / 2, _HEAD, layer["tag"], ink)
    if layer.get("note"):
        _label(t, slide, x + w / 2, y, w / 2 - _PAD, _HEAD, layer["note"], ink, align=PP_ALIGN.RIGHT)


def _node(t: Theme, slide: Any, x: float, y: float, w: float, h: float, layer: Mapping[str, Any]) -> list[float]:
    """畫一層，回傳往下一層連線的 x。"""
    kind, inner = _kind(layer), w - 2 * _PAD
    if kind == "boundary":
        _hatch(t, slide, x, y, w, h)
        box = rect(t, slide, x, y, w, h, fill=None, line_color=t.muted, weight=t.line_hair)
        box.line.dash_style = MSO_LINE.DASH
        lw = _mono_width(layer["title"], _size(t, "boundary"), _TRACK) + 2 * _PAD
        rect(t, slide, x + (w - lw) / 2, y + h / 2 - 0.13, lw, 0.26, fill=t.gray_fill)
        _label(t, slide, x, y, w, h, layer["title"], t.gray, size=_size(t, "boundary"), align=PP_ALIGN.CENTER)
        return [x + w / 2]
    if kind == "one-row":
        rect(t, slide, x, y, w, h, fill=t.white, line_color=t.muted, weight=t.line_hair)
        tx = x + _PAD
        if layer.get("tag"):
            tw = _mono_width(layer["tag"], _size(t, "tag"), _TRACK)
            _label(t, slide, tx, y, tw, h, layer["tag"], t.muted)
            sep = tx + tw + _PAD / 2
            seg(t, slide, sep, y + 0.15, sep, y + h - 0.15, color=t.rule, weight=t.line_hair, arrow=False)
            tx = sep + _PAD / 2 + 0.04
        text_box(t, slide, tx, y, x + w - _PAD - tx, h, layer["title"], size=_size(t, "one_row_title"), color=t.ink, bold=True,
                 anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
        return [x + w / 2]
    focus = kind == "focus"
    rect(t, slide, x, y, w, h, fill=t.white, line_color=t.gray if focus else t.muted,
         weight=t.line_normal if focus else t.line_hair)  # fmt: skip
    if focus:
        rect(t, slide, x, y, w, _HEAD, fill=t.ink, line_color=t.ink, weight=t.line_normal)
        _header(t, slide, x, y, w, layer, t.white)
    else:
        _header(t, slide, x, y, w, layer, t.muted)
        seg(t, slide, x, y + _HEAD, x + w, y + _HEAD, color=t.gray_fill, weight=t.line_hair, arrow=False)
    by = y + _HEAD
    if focus:
        text_box(t, slide, x + _PAD, by, inner, _FOCUS_TITLE, layer["title"], size=_size(t, "title"), color=t.ink, bold=True,
                 anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
        xs = [x + w / 2]
        if items := layer.get("items"):
            iy, xs = by + _FOCUS_TITLE, []
            for (ix, iw), it in zip(split(x + _PAD, inner, len(items), _ITEM_GAP), items, strict=True):
                rect(t, slide, ix, iy, iw, _ITEM_H, fill=t.row_alt, line_color=t.muted, weight=t.line_hair)
                sub = it.get("sub")
                text_box(t, slide, ix, iy + (0.10 if sub else 0), iw, 0.26 if sub else _ITEM_H, it["title"], size=_size(t, "item"),
                         color=t.ink, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
                if sub:
                    _label(
                        t,
                        slide,
                        ix,
                        iy + 0.34,
                        iw,
                        0.18,
                        sub,
                        t.muted,
                        size=_size(t, "item_sub"),
                        align=PP_ALIGN.CENTER,
                    )
                xs.append(ix + iw / 2)
        return xs
    wraps = _sub_wraps(t, layer, inner)
    title_h = _BODY if not wraps else _BODY - 0.12
    text_box(t, slide, x + _PAD, by, inner, title_h, layer["title"], size=_size(t, "title"), color=t.ink, bold=True,
             anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
    if sub := layer.get("sub"):
        if wraps:
            text_box(t, slide, x + _PAD, by + title_h - 0.06, inner, _SUB_LINE + 0.12, sub, size=_size(t, "sub"), color=t.gray,
                     anchor=MSO_ANCHOR.TOP)  # fmt: skip
        else:
            text_box(t, slide, x + _PAD, by, inner, _BODY, sub, size=_size(t, "sub"), color=t.gray, align=PP_ALIGN.RIGHT,
                     anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
    return [x + w / 2]


def draw(t: Theme, slide: Any, x0: float, x1: float, fig: Mapping[str, Any]) -> None:
    """在 x0～x1 的面板裡畫架構縮影：左右各留 cover-margin，整張圖在頁高內垂直置中，圖說靠右、和左下署名底邊對齊。"""
    lay, fr = t.layout, t.frame
    layers: Sequence[Mapping[str, Any]] = fig["layers"]
    x, w = x0 + fr.cover_margin, x1 - x0 - 2 * fr.cover_margin
    hs = [_height(t, layer, w - 2 * _PAD) for layer in layers]
    y = (lay.slide_h - sum(hs) - _GAP * (len(hs) - 1)) / 2
    tops, downs = [], []
    for layer, h in zip(layers, hs, strict=True):
        tops.append(y)
        downs.append(_node(t, slide, x, y, w, h, layer))
        y += h + _GAP
    for a, b in pairwise(range(len(layers))):
        y1, y2 = tops[a] + hs[a] + 0.03, tops[b] - 0.03
        for ax in downs[a]:
            seg(t, slide, ax, y1, ax, y2, color=t.gray, weight=t.line_hair, start_arrow=True)
    if fig.get("caption"):
        bottom = fr.meta_y + fr.meta_h
        _label(t, slide, x, bottom - 0.22, w, 0.22, fig["caption"], t.muted, size=_size(t, "caption"), tracking=_CAPTION_TRACK,
               align=PP_ALIGN.RIGHT)  # fmt: skip
