"""`chart`：原生圖表（直條、橫條、折線、圓餅、瀑布），可在 PowerPoint 裡編輯資料，可帶右側卡片欄。

瀑布圖驗證規格時勾稽：總計須等於前面的累加（`waterfall_steps`）。`highlight` 讓重點類別保留系列色、其餘淡化。

橫條圖的繪圖區由引擎釘位：左側類別標籤欄、右側資料標籤，同頁疊放的橫條圖共用最寬的標籤欄（`Context.label_min`）。
繪圖區位置已知，橫條圖與直條圖因此能在指定數值畫貫穿全部長條的參考線（`refs`，如及格門檻）：數值軸範圍須由 `vmax` 釘死。"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
    XL_MARKER_STYLE,
    XL_TICK_LABEL_POSITION,
)
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement

from ..chartdata import StableChartData, stable
from ..draw import alt_text, badge_reserve, best_ink, kind_head, kind_line, seg, text_box
from ..measure import line_height, text_em, wrap_count
from ..outline import md_parts, md_table
from ..schema import BOOL, NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ..units import Inches, Pt
from ._base import TXT, Context, side_col, side_floor
from ._plot import REFS, Plot, box_of, chart_block, draw_refs, format_value, put_side

_CHART_TYPES = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
    "waterfall": XL_CHART_TYPE.COLUMN_STACKED,  # 隱形的基準系列墊底、增減疊在上面；資料在 PowerPoint 仍可編輯
}

_CHART_NAMES = {"column": "直條圖", "bar": "橫條圖", "line": "折線圖", "pie": "圓餅圖", "waterfall": "瀑布圖"}

#: 用長條長度代表數值的圖表種類：數值軸須從 0 起算（折線圖可以不從 0 起算）、可用 `highlight` 淡化其餘長條，
#: 印資料標籤時不畫數值軸與格線（每根長條的值已直接標在旁邊）
_BARS = ("column", "bar", "waterfall")

#: 圓餅圖最多幾類：再多就比不出扇形大小（英國政府 Analysis Function 的上限）
_PIE_MAX = 5


def _series_colors(t: Theme, series: Sequence[Mapping[str, Any]]) -> list[Any]:
    """各系列的顏色：`gray` 是對照用的背景資料，取輔助灰；其他語義 kind 取該色。

    沒寫 kind 的依 `series_cycle` 輪替；輪到的顏色已有別的系列在用，就從頭找第一個沒用過的，整輪都用過才重複。
    從頭找而不是往後找：後面是紅色，讀者會當成警示。
    """
    kinds = [it.get("kind") for it in series]
    colors = [None if not kind else t.muted if kind == "gray" else kind_line(t, kind) for kind in kinds]
    n = len(t.series_cycle)
    for k, color in enumerate(colors):
        if color is None:
            turn = (t.series_cycle[k % n], *t.series_cycle)
            colors[k] = next((c for c in turn if c not in colors), turn[0])
    return colors


def waterfall_steps(
    categories: Sequence[str], values: Sequence[float], totals: Sequence[str]
) -> list[tuple[float, float, str]]:
    """瀑布圖每根長條的（底, 高, 角色）；角色是 `total`、`up` 或 `down`。

    第一個與最後一個類別須列在 `totals`：第一個是起點，之後每個總計的值都要等於前面累加的結果（勾稽），
    不合就停下並寫出差額；中間不在 `totals` 的類別是增減。累計值全程須 ≥ 0（長條從零軸往上疊）。
    """
    marked = set(totals)
    if unknown := [c for c in totals if c not in categories]:
        raise SpecError(f"totals 有不在 categories 的類別：{'、'.join(unknown)}")
    if categories[0] not in marked or categories[-1] not in marked:
        raise SpecError("瀑布圖的第一個與最後一個類別須列在 totals（起點與終點），中間的類別才是增減")
    run, out = 0.0, []
    for i, (cat, raw) in enumerate(zip(categories, values, strict=True)):
        v = float(raw)
        if cat in marked:
            if i and not math.isclose(v, run, rel_tol=1e-9, abs_tol=1e-9):
                raise SpecError(
                    f"瀑布圖不勾稽：「{cat}」寫 {v:g}，前面累加是 {run:g}（差 {v - run:+g}）；改數字或補上漏掉的增減"
                )
            run = v
            out.append((0.0, v, "total"))
        else:
            lo, hi = sorted((run, run + v))
            run += v
            out.append((lo, hi - lo, "up" if v >= 0 else "down"))
        if run < 0 or out[-1][0] < 0:
            raise SpecError(f"瀑布圖的累計值須保持 ≥ 0：到「{cat}」是 {run:g}")
    return out


def _signed(v: float, fmt: str) -> str:
    """增減的資料標籤：正數帶「+」，負數用減號「−」。"""
    return ("+" if v >= 0 else "−") + format_value(abs(v), fmt)


def _check_data(
    *,
    categories: Sequence[str],
    series: Sequence[dict[str, Any]],
    type: str = "column",
    labels: bool = True,
    vmin: float | None = None,
    vmax: float | None = None,
    highlight: Sequence[str] | None = None,
    totals: Sequence[str] | None = None,
    refs: Sequence[dict[str, Any]] | None = None,
    **_: Any,
) -> None:
    """圖表的資料與軸合不合規則（各欄位的意思見 `plot`）；瀑布圖連同勾稽。"""
    for it in series:
        if len(it["values"]) != len(categories):
            raise SpecError(f"系列「{it['name']}」有 {len(it['values'])} 個值，但有 {len(categories)} 個類別")
    if type in ("pie", "waterfall") and len(series) != 1:
        raise SpecError(f"{_CHART_NAMES[type]}只收一個系列，拿到 {len(series)} 個")
    if vmin is not None and vmax is not None and vmin >= vmax:
        raise SpecError(f"vmin（{vmin}）須小於 vmax（{vmax}）")
    if vmin is not None and vmin > 0 and type in _BARS:
        raise SpecError(
            f"{_CHART_NAMES[type]}的長度就是數值，軸要從 0 起算（vmin 拿到 {vmin}）；"
            "差異太小看不出來時改用折線圖（type: line），或把差額畫成瀑布圖"
        )
    if type == "pie" and len(categories) > _PIE_MAX:
        raise SpecError(
            f"圓餅圖有 {len(categories)} 類，超過 {_PIE_MAX} 類就比不出大小；改用依數值排序的橫條圖（type: bar）"
        )
    if highlight and type not in _BARS:
        raise SpecError(f"highlight 只用在 {', '.join(_BARS)}；折線圖要突顯一條線，其餘系列寫 kind: gray")
    if unknown := [c for c in highlight or () if c not in categories]:
        raise SpecError(f"highlight 有不在 categories 的類別：{'、'.join(unknown)}")
    if (type == "waterfall") != bool(totals):
        raise SpecError("totals 只用在瀑布圖，而瀑布圖一定要寫 totals（起點、終點與小計的類別）")
    check_refs(type, refs, vmin, vmax, labels)
    if type == "waterfall":
        waterfall_steps(categories, series[0]["values"], totals or ())


def _check(where: str, kw: Mapping[str, Any]) -> None:
    try:
        _check_data(**kw)
    except SpecError as e:
        raise SpecError(f"{where}：{e}") from None


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    side: Sequence[dict[str, Any]] | None = None,
    **chart: Any,
) -> float:
    """原生圖表（欄位見 `plot`），可帶右側卡片欄；`side` 與 arch_graph 的 side_thesis 同形。"""
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    plot(t, slide, t.layout.left, y, area_w, box_h, ctx, **chart)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def plot(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    area_w: float,
    box_h: float,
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
    highlight: Sequence[str] | None = None,
    totals: Sequence[str] | None = None,
    refs: Sequence[dict[str, Any]] | None = None,
) -> None:
    """在 (x, y) 起、寬 area_w、高 box_h 的框裡畫一張原生圖表（可在 PowerPoint 裡編輯資料）：直條（column）、橫條（bar）、
    折線（line）、圓餅（pie）、瀑布（waterfall）；`draw` 與 `bench-chart` 共用。

    series：`{"name": 系列名, "values": [數字…], "kind": 語義色（選填，省略則依色票輪替）}`，值的個數須等於類別數；
    圓餅只收一個系列，每個類別依色票輪替上色。`fmt` 是資料標籤與數值軸的數字格式（如 `0.0%`、`#,##0`）；
    `legend` 省略時，多系列或圓餅才顯示。
    `highlight` 列出要強調的類別（直條、橫條、瀑布）：其餘類別的長條改淡灰，視線落在重點上。
    瀑布圖只收一個系列：`totals` 列出總計的類別（至少第一個與最後一個），其餘是增減；總計須與前面累加相符
    （`waterfall_steps`），總計長條用墨色、增減用系列色，資料標籤印總計值與帶正負號的增減。
    橫條圖的繪圖區位置由引擎算定：左側留類別標籤欄、右側留資料標籤，不交給 PowerPoint 自動排，
    同頁疊放的橫條圖因此長條起點對齊：類別標籤欄取自己所需與 `ctx.label_min`（同頁其他區塊的欄寬）的較寬者。
    `refs` 用在橫條圖與直條圖：`{"at": 數值, "label": 標籤, "kind": 語義色（預設 red）}`，在該數值畫一條貫穿所有長條的虛線：
    橫條圖是垂直線、標籤印在線頂；直條圖是水平線、標籤是線右端的徽章（右側留出徽章的寬度）。繪圖區位置由引擎釘死，
    數值軸必須也釘死，所以要寫 `vmax`（`vmin` 省略時為 0），`at` 須落在軸的範圍內；直條圖另須印資料標籤（`labels` 不可關）。
    資料標籤印在長條外側，數值貼近參考線的長條，標籤可能壓到線，調 `vmax` 前先看成品。
    """
    steps = waterfall_steps(categories, series[0]["values"], totals or ()) if type == "waterfall" else []
    top = y
    if title:
        text_box(t, slide, x, y, area_w, 0.28, title, size=t.size("chart", "title"), color=t.ink, bold=True)
        top += t.chart.title_h
    data = StableChartData()
    data.categories = list(categories)
    if steps:
        data.add_series("基準", [stable(base) for base, _, _ in steps])  # 隱形墊底，讓增減浮在累計值上
        data.add_series(series[0]["name"], [stable(h) for _, h, _ in steps])
    else:
        for it in series:
            data.add_series(it["name"], [stable(float(v)) for v in it["values"]])
    gf = slide.shapes.add_chart(
        _CHART_TYPES[type], Inches(x), Inches(top), Inches(area_w), Inches(box_h - (top - y)), data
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
    if steps:
        ch.has_legend = False  # 圖例只會多出隱形的「基準」
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(t.size("chart", "text"))
    plot = ch.plots[0]
    if type != "pie":
        va, ca = ch.value_axis, ch.category_axis
        bare = labels and type in _BARS  # 每根長條都印了數值：數值軸與格線只是重複，拿掉
        va.has_major_gridlines = not bare
        if bare:
            va.tick_label_position = XL_TICK_LABEL_POSITION.NONE
        else:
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
            # 類別標籤欄已算好寬度，不讓 PowerPoint 折行
            ca._element.find(qn("c:txPr")).find(qn("a:bodyPr")).set("wrap", "none")
    if type in _BARS:
        plot.gap_width = round(t.chart.bar_gap)
        if len(series) > 1:
            plot.overlap = -round(t.chart.series_overlap)
    if steps:
        _draw_waterfall(t, plot, steps, series[0], set(highlight or ()), categories, fmt, labels)
    pairs = [] if steps else list(zip(series, plot.series, strict=True))  # 瀑布圖的兩個系列上面已畫好
    for (_, s), color in zip(pairs, _series_colors(t, [it for it, _ in pairs]), strict=True):
        if type == "line":
            s.format.line.color.rgb = color
            s.format.line.width = Pt(t.chart.line_pt)
            s.smooth = False
            s.marker.style = XL_MARKER_STYLE.CIRCLE
            s.marker.size = round(t.chart.marker)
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
            for i in [i for i, cat in enumerate(categories) if highlight and cat not in highlight]:
                pt = s.points[i]
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = t.dim
        if labels:
            dl = s.data_labels
            dl.show_value = True
            dl.number_format, dl.number_format_is_linked = fmt, False
            dl.font.size = Pt(t.size("chart", "value"))
            dl.font.color.rgb = t.ink
            dl.position = XL_LABEL_POSITION.ABOVE if type == "line" else XL_LABEL_POSITION.OUTSIDE_END
    frame_h = box_h - (top - y)
    if type == "bar":
        label_w = max(bar_label_need(t, categories), ctx.label_min)
        value_w = max((text_em(format_value(float(v), fmt)) for it in series for v in it["values"]), default=0.0)
        value_w = value_w * t.size("chart", "value") / 72 + t.chart.pad if labels else t.chart.pad
        bottom = t.chart.legend_h if ch.has_legend else t.chart.pad
        pad_top = t.chart.pad if labels else t.chart.axis_h
        if refs:
            pad_top = max(pad_top, t.chart.ref_label_h)  # 參考線的標籤印在繪圖區上緣之上
        _plot_layout(gf, area_w, frame_h, label_w, pad_top, value_w, bottom)
        if refs and vmax is not None:
            px, pw = x + label_w, area_w - label_w - value_w
            at = [px + (float(r["at"]) - (vmin or 0.0)) / (vmax - (vmin or 0.0)) * pw for r in refs]
            _draw_bar_refs(t, slide, refs, at, (x, top, area_w), top + frame_h - bottom)
    elif type == "column" and refs and vmax is not None:
        tag_w = max(badge_reserve(t, r["label"], t.size("chart", "text"))[0] for r in refs) + t.chart.pad
        left, plot_w = t.chart.pad, area_w - t.chart.pad - tag_w
        cat_size = t.size("chart", "text")
        cat_lines = max(wrap_count(c, cat_size, plot_w / len(categories) - 0.12) for c in categories)
        bottom = cat_lines * line_height(cat_size, t.type.line_em, 1.0) + 2 * t.chart.pad
        if ch.has_legend:
            bottom += t.chart.legend_h
        pad_top = t.size("chart", "value") / 72 * 1.8 + t.chart.pad  # 最高長條的資料標籤要放得下
        _plot_layout(gf, area_w, frame_h, left, pad_top, tag_w, bottom)
        area = Plot(x + left, top + pad_top, plot_w, frame_h - bottom - pad_top)
        draw_refs(t, slide, area, refs, vmin or 0.0, vmax)


def check_refs(
    type: str, refs: Sequence[dict[str, Any]] | None, vmin: float | None, vmax: float | None, labels: bool = True
) -> None:
    """`refs` 的規則：只用在橫條圖與直條圖、數值軸要由 `vmax` 釘死、每條線落在軸的範圍內。不合就停在建置並說出改法。"""
    if not refs:
        return
    if type not in ("bar", "column"):
        raise SpecError(
            f"refs（參考線）只用在橫條圖與直條圖（type: bar、column），拿到 {type!r}；其他圖的軸位置不由引擎釘死"
        )
    if type == "column" and not labels:
        raise SpecError("直條圖的 refs 要印資料標籤（labels 不可關）：關掉後數值軸標籤會佔位，繪圖區位置就對不準")
    if vmax is None:
        raise SpecError("refs 要寫 vmax：參考線的位置由數值軸範圍換算，軸不釘死就和長條對不上")
    lo = vmin if vmin is not None else 0.0
    for r in refs:
        if not lo <= float(r["at"]) <= vmax:
            raise SpecError(f"參考線「{r['label']}」的 at {r['at']} 不在軸的範圍 {lo:g}–{vmax:g} 內；調 vmax 或改 at")


def _draw_bar_refs(
    t: Theme,
    slide: Any,
    refs: Sequence[dict[str, Any]],
    xs: Sequence[float],
    frame: tuple[float, float, float],
    bottom: float,
) -> None:
    """橫條圖的參考線：在各個橫向位置 `xs` 畫貫穿長條的垂直虛線到 `bottom`，標籤（同色粗體）置中在線頂；
    標籤靠近圖框邊緣時往內縮，不出框。`frame` 是圖框的（左, 上, 寬）。"""
    fx, ftop, fw = frame
    line_top, size = ftop + t.chart.ref_label_h - 0.04, t.size("chart", "text")
    for r, lx in zip(refs, xs, strict=True):
        kind = r.get("kind", "red")
        seg(t, slide, lx, line_top, lx, bottom, color=kind_line(t, kind), weight=t.plot.ref_pt, dash=True, arrow=False)
        lw = text_em(r["label"]) * size * (1 + t.lint.bold_extra) / 72 / t.lint.safety + 0.05  # 與零折行檢查同一個估寬
        bx = min(max(lx - lw / 2, fx), fx + fw - lw)
        text_box(
            t, slide, bx, ftop, lw, t.chart.ref_label_h - 0.06, r["label"],
            size=size, color=kind_head(t, kind), bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM,
        )  # fmt: skip


def _draw_waterfall(
    t: Theme,
    plot: Any,
    steps: Sequence[tuple[float, float, str]],
    it: Mapping[str, Any],
    highlight: set[str],
    categories: Sequence[str],
    fmt: str,
    labels: bool,
) -> None:
    """瀑布圖的兩個系列：基準不填色、不加標籤；長條依角色上色（總計墨色、增減系列色、未強調的淡灰），
    資料標籤逐點寫字：總計印值，增減印帶正負號的差額，放在長條內側頂端（堆疊圖沒有外側位置）。"""
    base, bars = plot.series
    base.format.fill.background()
    base.format.line.fill.background()
    color = _series_colors(t, [it])[0]
    for i, ((_, h, role), cat) in enumerate(zip(steps, categories, strict=True)):
        pt = bars.points[i]
        fill = t.ink if role == "total" else (t.dim if highlight and cat not in highlight else color)
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = fill
        if not labels:
            continue
        signed = h if role != "down" else -h
        dl = pt.data_label
        dl.position = XL_LABEL_POSITION.INSIDE_END
        dl.text_frame.text = format_value(h, fmt) if role == "total" else _signed(signed, fmt)
        run = dl.text_frame.paragraphs[0].runs[0]  # 逐點的文字是 rich text：字級與顏色要寫在 run 上才生效
        run.font.size = Pt(t.size("chart", "value"))
        run.font.bold = True
        run.font.color.rgb = best_ink(t, fill)  # 壓在長條上


def bar_label_need(t: Theme, categories: Sequence[str]) -> float:
    """橫條圖左側類別標籤欄的寬度（英吋）：最長一個標籤不折行，照 lint 的估寬（略寬於實際字形）。"""
    size = t.size("chart", "text")
    return max((text_em(str(c)) for c in categories), default=0.0) * size / 72 + t.chart.label_pad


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


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["", *(s["name"] for s in kw["series"])]] + [
        [c, *(str(s["values"][i]) for s in kw["series"])] for i, c in enumerate(kw["categories"])
    ]
    title = f"**{kw['title']}**" if kw.get("title") else ""
    refs = "\n".join(f"- 參考線「{r['label']}」：{r['at']:g}" for r in kw.get("refs") or ())
    return md_parts(title, md_table(rows), refs, side=kw.get("side"))


def _own_floor(t: Theme, kw: Mapping[str, Any]) -> tuple[float, str]:
    """圖自己最矮能畫到多高（英吋）才讀得清楚，與算法的說明：橫條圖每根長條至少 `chart-min-row-h`、
    多系列每多一條再加一條的高；其餘圖的繪圖區至少 `chart-min-plot-h`。不含右側卡片欄。"""
    kind, cats, series = kw.get("type", "column"), kw["categories"], kw["series"]
    legend = kw.get("legend")
    legend = (len(series) > 1 or kind == "pie") if legend is None else legend
    bottom = t.chart.legend_h if legend and kind != "waterfall" else t.chart.pad
    head = t.chart.title_h if kw.get("title") else 0.0
    if kind == "bar":
        top = t.chart.ref_label_h if kw.get("refs") else (t.chart.pad if kw.get("labels", True) else t.chart.axis_h)
        band = t.limits.chart_min_row_h + (len(series) - 1) * 0.24
        return head + top + band * len(cats) + bottom, f"{len(cats)} 個類別，每個類別至少 {band:.2f} 吋"
    axis = t.size("chart", "text") / 72 * t.type.line_em + 0.04 + t.chart.pad  # 繪圖區下方的類別標籤列
    return head + t.limits.chart_min_plot_h + axis + bottom, f"繪圖區至少 {t.limits.chart_min_plot_h:.2f} 吋"


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """卡片欄疊起來的高度與圖自己的最矮高度取大者；圖自己就比整頁還高，點名類別數並說出改法。"""
    own, how = _own_floor(t, kw)
    if own > ctx.avail + 1e-6:
        kind = _CHART_NAMES[kw.get("type", "column")]
        raise SpecError(
            f"{kind}要讀得清楚至少 {own:.2f} 吋（{how}），整頁只有 {ctx.avail:.2f} 吋："
            "減少類別（合併成「其他」）、改成直條圖或拆成兩頁"
        )
    return max(side_floor(t, kw.get("side"), side_col(t, kw.get("side"), ctx.side_min), avail=ctx.avail), own)


BLOCK = chart_block(
    name="chart",
    fields={
        "req": ("categories", "series"),
        "opt": ("type", "title", "fmt", "legend", "labels", "vmin", "vmax", "side", "highlight", "totals", "refs"),
        "enums": {"type": tuple(_CHART_TYPES)},
        "lists": {
            "series": {"req": ("name", "values"), "opt": ("kind",), "kinds": ("kind",)},
            "side": TXT,
            "refs": REFS,
        },
    },
    types={
        **dict.fromkeys(("name", "label"), STR),
        **dict.fromkeys(("legend", "labels"), BOOL),
        **dict.fromkeys(("categories", "highlight", "totals"), STRS),
        "values": {"type": "array", "items": NUM},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
    label=lambda t, kw: bar_label_need(t, kw["categories"]) if kw.get("type") == "bar" else 0.0,
)
