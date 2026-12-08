"""分割封面右側的架構縮影：`deck.yml` 的 `cover-figure`，引擎畫成扁平細框的示意圖。

顧問報告與工業軟體白皮書常見的分割封面：左側文字，右側淡底面板放一張極簡的結構示意，把簡報的主張直接畫出來。
全部是細框直角方塊與細線箭頭，不加陰影、漸層與圖示；顏色只取品牌的墨色與中性灰，不用語義色。版型由 `layout` 選：

`layers`（預設）由上而下分層，每層的長相由內容決定：

- 有 `note` 或 `sub` 的層分兩排：上排是等寬小字（左 `tag` 代號、右 `note` 說明），下排是標題與靠右的 `sub`
  （兩者放不下同一行，`sub` 就換到標題下一行）；
- 只有 `tag` 與 `title` 的層壓成一列（代號｜標題），適合最底層的設備；
- `style: focus` 是焦點層：上排墨色實底反白，可帶 `items` 子方塊；子方塊並排放不下就改成一個一列直排；
- `style: boundary` 是邊界（如 IDMZ）：虛線框加斜線底紋，置中的 `title`，左側可帶 `tag`。

相鄰兩層之間預設畫雙向細箭頭，`link` 改方向或不畫；焦點層子方塊並排時，往下一層的箭頭對齊各子方塊。

`mapping` 是左右兩欄的欄位對照：每列左右各一格、中間一支箭頭（預設向右），`headers` 是兩欄的欄名，
`style: focus` 的列墨色實底反白。

整張圖在頁高內垂直置中。放不下時先縮間距、再往上移讓出圖說，仍放不下就停在建置時。排版的尺寸是本檔的局部常數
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
from .outline import md_table
from .spec import SpecError, check_fields
from .theme import Theme

LAYOUTS = ("layers", "mapping")
STYLES = ("node", "focus", "boundary")
ROW_STYLES = ("node", "focus")
LINKS = ("both", "down", "up", "none")  # 分層：這一層與下一層之間
ROW_LINKS = ("right", "left", "both", "none")  # 對照：一列的左右兩格之間
#: `cover-figure` 的欄位表（spec 的格式），一種版型一份：驗證（`check`）與 JSON Schema 共用
FIELDS = {
    "req": ("layers",),
    "opt": ("layout", "caption", "link"),
    "enums": {"layout": ("layers",), "link": LINKS},
    "lists": {
        "layers": {
            "req": ("title",),
            "opt": ("sub", "tag", "note", "style", "items", "link"),
            "enums": {"style": STYLES, "link": LINKS},
            "lists": {"items": {"req": ("title",), "opt": ("sub",)}},
        },
    },
}
MAPPING_FIELDS = {
    "req": ("layout", "rows"),
    "opt": ("caption", "headers", "link"),
    "enums": {"layout": ("mapping",), "link": ROW_LINKS},
    "lists": {
        "rows": {
            "req": ("left", "right"),
            "opt": ("left_sub", "right_sub", "style", "link"),
            "enums": {"style": ROW_STYLES, "link": ROW_LINKS},
        },
    },
}
#: 欄位都是一行字（JSON Schema 用）
TEXT_FIELDS = ("caption", "title", "sub", "tag", "note", "left", "right", "left_sub", "right_sub")
MIN_LAYERS = 2
MIN_ROWS = 2

# 尺寸（英吋）
_EDGE = 0.25  # 圖離頁面上下緣至少這麼遠
_GAP = 0.56  # 層與層之間，放箭頭
_GAP_MIN = 0.22  # 放不下時層距可以縮到這裡，箭頭還看得出方向
_PAD = 0.17  # 框內左右內距
_HEAD = 0.33  # 上排（代號與說明）
_BODY = 0.60  # 下排（標題與補充）
_SUB_LINE = 0.24  # 補充換到標題下一行時多出的高度
_ONE_ROW = 0.54  # 壓成一列的層
_BOUNDARY = 0.60
_FOCUS_TITLE = 0.46  # 焦點層的標題列
_ITEM_H = 0.62
_ITEM_GAP = 0.16
_STACK_ONE, _STACK_TWO = 0.38, 0.54  # 直排子方塊：標題與補充同一行／分兩行
_STACK_GAP = 0.08
_ITEM_PAD = 0.10  # 直排子方塊與對照格的左右內距
_MAP_ARROW = 0.56  # 對照兩欄之間
_MAP_HEAD = 0.34  # 對照的欄名列
_MAP_ROW, _MAP_ROW_SUB = 0.48, 0.64
_MAP_GAP, _MAP_GAP_MIN = 0.14, 0.08
_CAPTION_H, _CAPTION_CLEAR = 0.22, 0.08
_HATCH = 0.17  # 斜線底紋的水平間距
_TRACK, _CAPTION_TRACK = 0.08, 0.14  # 等寬小字與圖說的字距（em）；字級在 design.yml 的 blocks.cover-figure
_MONO_EM = 0.6  # 等寬字型的半形字寬（em）：JetBrains Mono、IBM Plex Mono 都是 600/1000
_ARROWS = {"right": "→", "left": "←", "both": "↔", "none": "—"}
_LINK_WORDS = {"down": "往下一層 ↓", "up": "往下一層 ↑", "none": "與下一層不連線"}


def check(fig: Any) -> None:
    """驗 `cover-figure`：鍵、必填與列舉照版型的欄位表，另外是版型自己的規則。"""
    layout = fig.get("layout", "layers") if isinstance(fig, Mapping) else "layers"
    if layout not in LAYOUTS:
        raise SpecError(f"cover-figure：layout={layout!r} 不合法（可用：{', '.join(LAYOUTS)}）")
    check_fields("cover-figure", fig, MAPPING_FIELDS if layout == "mapping" else FIELDS)
    if "caption" in fig and not _text(fig["caption"]):
        raise SpecError("cover-figure：caption 須為非空字串")
    if layout == "mapping":
        _check_mapping(fig)
    else:
        _check_layers(fig["layers"])


def _check_layers(layers: Sequence[Mapping[str, Any]]) -> None:
    """至少兩層、字都是非空字串，邊界只放 title 與 tag，只有焦點層放子方塊，最後一層沒有往下的連線。"""
    if len(layers) < MIN_LAYERS:
        raise SpecError(f"cover-figure 的 layers：至少 {MIN_LAYERS} 層，由上而下")
    for i, layer in enumerate(layers, 1):
        where = f"cover-figure 的 layers[{i}]"
        if bad := [k for k in ("title", "sub", "tag", "note") if k in layer and not _text(layer[k])]:
            raise SpecError(f"{where}：{bad[0]} 須為非空字串")
        style = layer.get("style", "node")
        if style == "boundary" and set(layer) - {"title", "tag", "style", "link"}:
            raise SpecError(f"{where}：邊界只放 title 與 tag")
        if layer.get("items") and style != "focus":
            raise SpecError(f"{where}：items 只有 style: focus 的層才放")
        if "link" in layer and i == len(layers):
            raise SpecError(f"{where}：link 是這一層與下一層的連線，最後一層不寫")
        for it in layer.get("items") or ():
            if not _text(it["title"]) or ("sub" in it and not _text(it["sub"])):
                raise SpecError(f"{where}：items 的子方塊是 {{title, sub}}，都是非空字串")


def _check_mapping(fig: Mapping[str, Any]) -> None:
    if len(fig["rows"]) < MIN_ROWS:
        raise SpecError(f"cover-figure 的 rows：至少 {MIN_ROWS} 列")
    if "headers" in fig:
        heads = fig["headers"]
        if not isinstance(heads, list) or len(heads) != 2 or not all(map(_text, heads)):
            raise SpecError("cover-figure：headers 是兩欄的欄名，寫兩個非空字串")
    for i, row in enumerate(fig["rows"], 1):
        if bad := [k for k in ("left", "right", "left_sub", "right_sub") if k in row and not _text(row[k])]:
            raise SpecError(f"cover-figure 的 rows[{i}]：{bad[0].replace('_', '-')} 須為非空字串")


def outline(fig: Mapping[str, Any]) -> str:
    """大綱用的 Markdown：圖上的每段文字，非預設的連線方向一併寫出。"""
    head = f"封面圖（{fig['caption']}）：" if fig.get("caption") else "封面圖："
    if fig.get("layout") == "mapping":
        left, right = fig.get("headers", ("左欄", "右欄"))
        rows = [[left, "連線", right]]
        for row in fig["rows"]:
            subs = [(row[k], row.get(f"{k}_sub")) for k in ("left", "right")]
            cells = [f"{text}（{sub}）" if sub else text for text, sub in subs]
            if row.get("style") == "focus":
                cells = [f"**{c}**" for c in cells]
            rows.append([cells[0], _ARROWS[row.get("link", fig.get("link", "right"))], cells[1]])
        return f"{head}\n\n{md_table(rows)}"
    layers, out = fig["layers"], [head, ""]
    for i, layer in enumerate(layers):
        mark = "（邊界）" if layer.get("style") == "boundary" else ""
        body = "；".join(layer[k] for k in ("tag", "note", "sub") if layer.get(k))
        link = layer.get("link", fig.get("link", "both"))
        arrow = f"（{_LINK_WORDS[link]}）" if link in _LINK_WORDS and i < len(layers) - 1 else ""
        out.append(f"- **{layer['title']}**{mark}" + (f"：{body}" if body else "") + arrow)
        for it in layer.get("items") or ():
            out.append(f"  - **{it['title']}**" + (f"：{it['sub']}" if it.get("sub") else ""))
    return "\n".join(out)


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


def _fits_side_by_side(t: Theme, items: Sequence[Mapping[str, Any]], inner: float) -> bool:
    """子方塊並排時每格放不放得下，估法與零折行檢查相同：標題算粗體與安全係數，補充是不折行的單行。"""
    cell = split(0.0, inner, len(items), _ITEM_GAP)[0][1] * 72
    for it in items:
        title = max(map(text_em, it["title"].split("\n"))) * _size(t, "item") * (1 + t.lint.bold_extra)
        if title > cell * t.lint.safety:
            return False
        if "sub" in it and text_em(it["sub"]) * _size(t, "item_sub") > cell * t.lint.single_line:
            return False
    return True


def _stack_row(t: Theme, item: Mapping[str, Any], inner: float) -> float:
    """直排子方塊一列的高：補充和標題放得下同一行就是單行高。"""
    if "sub" not in item:
        return _STACK_ONE
    need = _width(item["title"], _size(t, "item")) + _mono_width(item["sub"], _size(t, "item_sub"), _TRACK)
    return _STACK_ONE if need + 3 * _ITEM_PAD <= inner * t.lint.safety else _STACK_TWO


def _items_height(t: Theme, items: Sequence[Mapping[str, Any]], inner: float) -> float:
    if _fits_side_by_side(t, items, inner):
        return _ITEM_H
    return sum(_stack_row(t, it, inner) for it in items) + _STACK_GAP * (len(items) - 1)


def _height(t: Theme, layer: Mapping[str, Any], inner: float) -> float:
    match _kind(layer):
        case "boundary":
            return _BOUNDARY
        case "one-row":
            return _ONE_ROW
        case "focus":
            items = layer.get("items")
            return _HEAD + _FOCUS_TITLE + ((_items_height(t, items, inner) + _PAD) if items else 0.0)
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


def _boundary(t: Theme, slide: Any, x: float, y: float, w: float, h: float, layer: Mapping[str, Any]) -> None:
    _hatch(t, slide, x, y, w, h)
    box = rect(t, slide, x, y, w, h, fill=None, line_color=t.muted, weight=t.line_hair)
    box.line.dash_style = MSO_LINE.DASH
    lw = _mono_width(layer["title"], _size(t, "boundary"), _TRACK) + 2 * _PAD
    rect(t, slide, x + (w - lw) / 2, y + h / 2 - 0.13, lw, 0.26, fill=t.gray_fill)
    _label(t, slide, x, y, w, h, layer["title"], t.gray, size=_size(t, "boundary"), align=PP_ALIGN.CENTER)
    if tag := layer.get("tag"):
        tw = _mono_width(tag, _size(t, "tag"), _TRACK)
        if _PAD + tw + _PAD / 2 > (w - lw) / 2:
            raise SpecError(f"cover-figure：邊界「{layer['title']}」的 tag 與置中的 title 會重疊；縮短其中一個")
        rect(t, slide, x + _PAD / 2, y + h / 2 - 0.13, tw + _PAD, 0.26, fill=t.gray_fill)
        _label(t, slide, x + _PAD, y, tw, h, tag, t.gray)


def _items(t: Theme, slide: Any, x: float, y: float, w: float, items: Sequence[Mapping[str, Any]]) -> list[float]:
    """焦點層的子方塊，回傳往下一層連線的 x：並排時一格一支，直排時只有中央一支。"""

    def box(bx: float, by: float, bw: float, bh: float) -> None:
        rect(t, slide, bx, by, bw, bh, fill=t.row_alt, line_color=t.muted, weight=t.line_hair)

    def title(bx: float, by: float, bw: float, bh: float, text: str, align: PP_ALIGN = PP_ALIGN.CENTER) -> None:
        text_box(t, slide, bx, by, bw, bh, text, size=_size(t, "item"), color=t.ink, bold=True, align=align,
                 anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip

    def sub(bx: float, by: float, bw: float, bh: float, text: str, align: PP_ALIGN = PP_ALIGN.CENTER) -> None:
        _label(t, slide, bx, by, bw, bh, text, t.muted, size=_size(t, "item_sub"), align=align)

    def two_lines(bx: float, by: float, bw: float, it: Mapping[str, Any], top: float) -> None:
        title(bx, by + top, bw, 0.26, it["title"])
        sub(bx, by + top + 0.24, bw, 0.18, it["sub"])

    inner = w - 2 * _PAD
    if _fits_side_by_side(t, items, inner):
        xs = []
        for (ix, iw), it in zip(split(x + _PAD, inner, len(items), _ITEM_GAP), items, strict=True):
            box(ix, y, iw, _ITEM_H)
            if "sub" in it:
                two_lines(ix, y, iw, it, 0.10)
            else:
                title(ix, y, iw, _ITEM_H, it["title"])
            xs.append(ix + iw / 2)
        return xs
    ix, tx, tw = x + _PAD, x + _PAD + _ITEM_PAD, inner - 2 * _ITEM_PAD
    for it in items:
        h = _stack_row(t, it, inner)
        box(ix, y, inner, h)
        if "sub" not in it:
            title(ix, y, inner, h, it["title"])
        elif h == _STACK_ONE:
            title(tx, y, tw, h, it["title"], PP_ALIGN.LEFT)
            sub(tx, y, tw, h, it["sub"], PP_ALIGN.RIGHT)
        else:
            two_lines(ix, y, inner, it, 0.06)
        y += h + _STACK_GAP
    return [x + w / 2]


def _node(t: Theme, slide: Any, x: float, y: float, w: float, h: float, layer: Mapping[str, Any]) -> list[float]:
    """畫一層，回傳往下一層連線的 x。"""
    kind, inner = _kind(layer), w - 2 * _PAD
    if kind == "boundary":
        _boundary(t, slide, x, y, w, h, layer)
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
        if items := layer.get("items"):
            return _items(t, slide, x, by + _FOCUS_TITLE, w, items)
        return [x + w / 2]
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


def _place(
    t: Theme, fig: Mapping[str, Any], heights: Sequence[float], gap: float, gap_min: float, head: float = 0.0
) -> tuple[float, float]:
    """回傳（圖的上緣, 實際間距）：照 `gap` 垂直置中；放不下先縮間距，再往上移讓出圖說，還放不下就停。"""
    mid = t.layout.slide_h / 2
    bottom = t.frame.meta_y + t.frame.meta_h - _CAPTION_H if fig.get("caption") else t.layout.slide_h - _EDGE
    fixed, n = head + sum(heights), len(heights) - 1
    room = 2 * min(mid - _EDGE, bottom - mid)  # 維持垂直置中時可用的高
    if fixed + gap * n > room:
        if fig.get("caption"):  # 已經得重排：圖說上方另留一點空
            bottom -= _CAPTION_CLEAR
            room = 2 * min(mid - _EDGE, bottom - mid)
        gap = max(gap_min, (room - fixed) / n)
    total = fixed + gap * n
    y = min((t.layout.slide_h - fixed - gap * n) / 2, bottom - total)
    if y < _EDGE - 1e-6:
        raise SpecError(
            f"cover-figure 放不下：間距縮到最小仍高 {total:.2f} in，可用 {bottom - _EDGE:.2f} in；"
            "減少層數、子方塊或列數"
        )
    return y, gap


def _layers(t: Theme, slide: Any, x: float, w: float, fig: Mapping[str, Any]) -> None:
    layers: Sequence[Mapping[str, Any]] = fig["layers"]
    hs = [_height(t, layer, w - 2 * _PAD) for layer in layers]
    y, gap = _place(t, fig, hs, _GAP, _GAP_MIN)
    tops, downs = [], []
    for layer, h in zip(layers, hs, strict=True):
        tops.append(y)
        downs.append(_node(t, slide, x, y, w, h, layer))
        y += h + gap
    for a, b in pairwise(range(len(layers))):
        link = layers[a].get("link", fig.get("link", "both"))
        if link == "none":
            continue
        y1, y2 = tops[a] + hs[a] + 0.03, tops[b] - 0.03
        for ax in downs[a]:
            seg(t, slide, ax, y1, ax, y2, color=t.gray, weight=t.line_hair, arrow=link in ("down", "both"),
                start_arrow=link in ("up", "both"))  # fmt: skip


def _cell(
    t: Theme, slide: Any, x: float, y: float, w: float, h: float, title: str, sub: str | None, focus: bool
) -> None:
    """對照的一格。列高是含補充的高時，沒有補充的一格標題仍排在上排，左右兩格的標題才對齊。"""
    rect(t, slide, x, y, w, h, fill=t.ink if focus else t.white, line_color=t.ink if focus else t.muted,
         weight=t.line_normal if focus else t.line_hair)  # fmt: skip
    tx, tw = x + _ITEM_PAD, w - 2 * _ITEM_PAD
    ty, th = (y + (h - 0.44) / 2, 0.26) if h > _MAP_ROW else (y, h)
    text_box(t, slide, tx, ty, tw, th, title, size=_size(t, "one_row_title"), color=t.white if focus else t.ink, bold=True,
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)  # fmt: skip
    if sub:
        _label(t, slide, tx, ty + 0.26, tw, 0.18, sub, t.white if focus else t.muted, size=_size(t, "item_sub"),
               align=PP_ALIGN.CENTER)  # fmt: skip


def _mapping(t: Theme, slide: Any, x: float, w: float, fig: Mapping[str, Any]) -> None:
    rows: Sequence[Mapping[str, Any]] = fig["rows"]
    heads = fig.get("headers")
    cw = (w - _MAP_ARROW) / 2
    hs = [_MAP_ROW_SUB if r.get("left_sub") or r.get("right_sub") else _MAP_ROW for r in rows]
    head = _MAP_HEAD if heads else 0.0
    y, gap = _place(t, fig, hs, _MAP_GAP, _MAP_GAP_MIN, head)
    columns = (x, x + w - cw)
    if heads:
        for cx, text in zip(columns, heads, strict=True):
            _label(t, slide, cx, y, cw, 0.24, text, t.muted, align=PP_ALIGN.CENTER)
            seg(t, slide, cx, y + 0.27, cx + cw, y + 0.27, color=t.muted, weight=t.line_hair, arrow=False)
        y += head
    for row, h in zip(rows, hs, strict=True):
        focus = row.get("style") == "focus"
        for cx, key in zip(columns, ("left", "right"), strict=True):
            _cell(t, slide, cx, y, cw, h, row[key], row.get(f"{key}_sub"), focus)
        link = row.get("link", fig.get("link", "right"))
        if link != "none":
            seg(t, slide, x + cw + 0.04, y + h / 2, x + w - cw - 0.04, y + h / 2, color=t.gray, weight=t.line_hair,
                arrow=link in ("right", "both"), start_arrow=link in ("left", "both"))  # fmt: skip
        y += h + gap


def draw(t: Theme, slide: Any, x0: float, x1: float, fig: Mapping[str, Any]) -> None:
    """在 x0～x1 的面板裡畫架構縮影：左右各留 cover-margin，整張圖在頁高內垂直置中，圖說靠右、和左下署名底邊對齊。"""
    fr = t.frame
    x, w = x0 + fr.cover_margin, x1 - x0 - 2 * fr.cover_margin
    (_mapping if fig.get("layout") == "mapping" else _layers)(t, slide, x, w, fig)
    if fig.get("caption"):
        bottom = fr.meta_y + fr.meta_h
        _label(t, slide, x, bottom - _CAPTION_H, w, _CAPTION_H, fig["caption"], t.muted, size=_size(t, "caption"),
               tracking=_CAPTION_TRACK, align=PP_ALIGN.RIGHT)  # fmt: skip
