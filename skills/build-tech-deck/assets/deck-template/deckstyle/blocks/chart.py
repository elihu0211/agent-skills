"""`chart`：原生圖表（直條、橫條、折線、圓餅），可在 PowerPoint 裡編輯資料，可帶右側卡片欄。

橫條圖的繪圖區由引擎釘位：左側類別標籤欄、右側資料標籤，同頁疊放的橫條圖共用最寬的標籤欄（`Context.label_min`）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
    XL_MARKER_STYLE,
    XL_TICK_LABEL_POSITION,
)
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from .. import design
from ..chartdata import StableChartData, stable
from ..draw import alt_text, card_stack, kind_line, text_box
from ..measure import text_em
from ..outline import md_table, md_titled
from ..schema import BOOL, NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_width

_CHART_TYPES = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
}

_CHART_NAMES = {"column": "直條圖", "bar": "橫條圖", "line": "折線圖", "pie": "圓餅圖"}


def _series_color(t: Theme, it: dict[str, Any], k: int) -> Any:
    """系列色：指定語義 kind 取該色，否則依 SERIES_CYCLE 輪替。"""
    return kind_line(t, it["kind"]) if it.get("kind") else t.series_cycle[k % len(t.series_cycle)]


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    categories: Sequence[str],
    series: Sequence[dict[str, Any]],
    type: str = "column",
    title: str = "",
    fmt: str = "General",
    legend: bool | None = None,
    labels: bool = True,
    vmin: float | None = None,
    vmax: float | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """原生圖表（可在 PowerPoint 裡編輯資料）：直條（column）、橫條（bar）、折線（line）、圓餅（pie）。

    series：`{"name": 系列名, "values": [數字…], "kind": 語義色（選填，省略則依色票輪替）}`，值的個數須等於類別數；
    圓餅只收一個系列，每個類別依色票輪替上色。`fmt` 是資料標籤與數值軸的數字格式（如 `0.0%`、`#,##0`）；
    `legend` 省略時，多系列或圓餅才顯示。`side` 與 arch_graph 的 side_thesis 同形，放在右側。
    橫條圖的繪圖區位置由引擎算定：左側留類別標籤欄、右側留資料標籤，不交給 PowerPoint 自動排，
    同頁疊放的橫條圖因此長條起點對齊：卡片欄與類別標籤欄各取自己所需與 `ctx.side_min`、`ctx.label_min`
    （同頁其他區塊的欄寬）的較寬者。
    """
    if type not in _CHART_TYPES:
        raise SpecError(f"chart 的 type 須為 {', '.join(_CHART_TYPES)}：{type!r}")
    for it in series:
        if len(it["values"]) != len(categories):
            raise SpecError(f"系列「{it['name']}」有 {len(it['values'])} 個值，但有 {len(categories)} 個類別")
    if type == "pie" and len(series) != 1:
        raise SpecError(f"圓餅圖只收一個系列，拿到 {len(series)} 個")
    if vmin is not None and vmax is not None and vmin >= vmax:
        raise SpecError(f"vmin（{vmin}）須小於 vmax（{vmax}）")
    box_h = min(height, t.limits.chart_max_h)
    side_w = max(side_width(t, side), ctx.side_min) if side else 0.0  # 卡片欄取文字所需與同頁最寬者，圖表拿走其餘
    area_w = t.layout.width - ((side_w + t.layout.side_gap) if side else 0.0)
    top = y
    if title:
        text_box(t, slide, t.layout.left, y, area_w, 0.28, title, size=t.size("chart", "title"), color=t.ink, bold=True)
        top += 0.34
    data = StableChartData()
    data.categories = list(categories)
    for it in series:
        data.add_series(it["name"], [stable(float(v)) for v in it["values"]])
    gf = slide.shapes.add_chart(
        _CHART_TYPES[type], Inches(t.layout.left), Inches(top), Inches(area_w), Inches(box_h - (top - y)), data
    )
    alt_text(
        gf,
        f"{title or '圖表'}（{_CHART_NAMES[type]}）：類別 {'、'.join(categories)}；系列 {'、'.join(i['name'] for i in series)}",
    )
    ch = gf.chart
    ch.font.size = Pt(t.size("chart", "text"))  # 字型繼承主題
    ch.font.color.rgb = t.gray
    ch.has_title = False
    ch.has_legend = (len(series) > 1 or type == "pie") if legend is None else legend
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(t.size("chart", "text"))
    plot = ch.plots[0]
    if type != "pie":
        va, ca = ch.value_axis, ch.category_axis
        va.has_major_gridlines = True
        va.major_gridlines.format.line.color.rgb = t.rule
        va.major_gridlines.format.line.width = Pt(t.line_hair)
        va.format.line.fill.background()
        va.tick_labels.font.size = Pt(t.size("chart", "value"))
        va.tick_labels.number_format, va.tick_labels.number_format_is_linked = fmt, False
        if vmin is not None:
            va.minimum_scale = vmin
        if vmax is not None:
            va.maximum_scale = vmax
        ca.format.line.color.rgb = t.rule
        ca.tick_labels.font.size = Pt(t.size("chart", "text"))
        ca.has_major_gridlines = False
        ca.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        if type == "bar":
            ca.reverse_order = True
    if type in ("column", "bar"):
        plot.gap_width = 60
        if len(series) > 1:
            plot.overlap = -5
    for k, (it, s) in enumerate(zip(series, plot.series, strict=True)):
        color = _series_color(t, it, k)
        if type == "line":
            s.format.line.color.rgb = color
            s.format.line.width = Pt(2.25)
            s.smooth = False
            s.marker.style = XL_MARKER_STYLE.CIRCLE
            s.marker.size = 7
            s.marker.format.fill.solid()
            s.marker.format.fill.fore_color.rgb = color
            s.marker.format.line.color.rgb = color
        elif type == "pie":
            for i in range(len(categories)):
                pt = s.points[i]
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = t.series_cycle[i % len(t.series_cycle)]
                pt.format.line.color.rgb = t.white
        else:
            s.format.fill.solid()
            s.format.fill.fore_color.rgb = color
        if labels:
            dl = s.data_labels
            dl.show_value = True
            dl.number_format, dl.number_format_is_linked = fmt, False
            dl.font.size = Pt(t.size("chart", "value"))
            dl.font.color.rgb = t.ink
            dl.position = {
                "line": XL_LABEL_POSITION.ABOVE,
                "pie": XL_LABEL_POSITION.OUTSIDE_END,
            }.get(type, XL_LABEL_POSITION.OUTSIDE_END)
    if type == "bar":
        label_w = max(bar_label_need(categories, t.size("chart", "text")), ctx.label_min)
        value_w = max((text_em(_value_text(float(v), fmt)) for it in series for v in it["values"]), default=0.0)
        value_w = value_w * t.size("chart", "value") / 72 + _CHART_PAD if labels else _CHART_PAD
        frame_h = box_h - (top - y)
        bottom = _CHART_LEGEND_H if ch.has_legend else _CHART_PAD
        _plot_layout(gf, area_w, frame_h, label_w, _CHART_AXIS_H, value_w, bottom)
    if side:
        card_stack(t, slide, t.layout.left + area_w + t.layout.side_gap, y, side_w, box_h, side, bullet=False)
    return box_h


_CHART_PAD = 0.12  # 標籤與繪圖區之間、繪圖區與圖框邊緣的留白（英吋）

_CHART_AXIS_H = 0.3  # 橫條圖上緣的數值軸標籤列高（英吋）

_CHART_LEGEND_H = 0.4  # 圖例列高（英吋）


def bar_label_need(categories: Sequence[str], size: float | None = None) -> float:
    """橫條圖左側類別標籤欄的寬度（英吋）：最長一個標籤不折行，照 lint 的估寬（略寬於實際字形）。

    `size` 是類別標籤的字級（pt），省略時取套件 `design.yml` 的 `blocks.chart.text`。
    """
    size = design.load().size("chart", "text") if size is None else size
    return max((text_em(str(c)) for c in categories), default=0.0) * size / 72 + _CHART_PAD


def _value_text(v: float, fmt: str) -> str:
    """資料標籤大約會印成的字（估寬用）：看數字格式的小數位、百分比與千分位。"""
    pct = "%" in fmt
    head = fmt.split(";")[0]
    decimals = len(head.split(".")[1].rstrip("%").replace("#", "0")) if "." in head else 0
    value = v * 100 if pct else v
    text = f"{value:,.{decimals}f}" if "," in head else f"{value:.{decimals}f}"
    if fmt == "General":
        text = f"{v:g}"
    return text + ("%" if pct else "")


def _plot_layout(gf: Any, frame_w: float, frame_h: float, left: float, top: float, right: float, bottom: float) -> None:
    """把繪圖區（座標軸標籤之內）釘在圖框裡的固定位置；四邊留白以英吋給，換成圖框的比例寫進 manualLayout。"""
    area = gf.chart._chartSpace.chart.plotArea
    layout = area.find(qn("c:layout"))
    if layout is None:
        layout = OxmlElement("c:layout")
        area.insert(0, layout)
    for child in list(layout):
        layout.remove(child)
    manual = OxmlElement("c:manualLayout")
    layout.append(manual)
    w = max(0.05, 1 - (left + right) / frame_w)
    h = max(0.05, 1 - (top + bottom) / frame_h)
    for tag, val in (
        ("c:layoutTarget", "inner"),
        ("c:xMode", "edge"),
        ("c:yMode", "edge"),
        ("c:x", f"{left / frame_w:.4f}"),
        ("c:y", f"{top / frame_h:.4f}"),
        ("c:w", f"{w:.4f}"),
        ("c:h", f"{h:.4f}"),
    ):
        el = OxmlElement(tag)
        el.set("val", val)
        manual.append(el)


#: 圖表種類
CHART_TYPES = tuple(_CHART_TYPES)


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["", *(s["name"] for s in kw["series"])]] + [
        [c, *(str(s["values"][i]) for s in kw["series"])] for i, c in enumerate(kw["categories"])
    ]
    out = ([f"**{kw['title']}**"] if kw.get("title") else []) + [md_table(rows)]
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


BLOCK = Block(
    name="chart",
    fields={
        "req": ("categories", "series"),
        "opt": ("type", "title", "fmt", "legend", "labels", "vmin", "vmax", "side"),
        "enums": {"type": CHART_TYPES},
        "lists": {"series": {"req": ("name", "values"), "opt": ("kind",), "kinds": ("kind",)}, "side": TXT},
    },
    types={
        **dict.fromkeys(("name", "fmt"), STR),
        **dict.fromkeys(("vmin", "vmax"), NUM),
        **dict.fromkeys(("legend", "labels"), BOOL),
        "categories": STRS,
        "values": {"type": "array", "items": NUM},
    },
    draw=draw,
    outline=_outline,
    height=lambda t, kw, share: min(share, t.limits.chart_max_h),
    side=lambda t, kw: side_width(t, kw["side"]) if kw.get("side") else 0.0,
    label=lambda t, kw: bar_label_need(kw["categories"], t.size("chart", "text")) if kw.get("type") == "bar" else 0.0,
)
