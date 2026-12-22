"""統計圖共用的繪圖區：座標換算、好讀的刻度、軸與格線、右側卡片欄，以及規格裡常見的數值檢查。

統計圖區塊（區間圖、直方圖、箱形圖、折線帶圖、目標達成圖、熱圖、診斷散佈圖）與 `scatter` 用形狀畫：每個形狀的位置
都由規格裡的數值換算，不手擺，所以刻度、參考線與資料點永遠對得上。這裡只放「換算與畫軸」，各區塊自己決定畫什麼；
原生圖表（`chart`）也用這裡的卡片欄版面、數字寫法與參考線。字級讀 `design.yml` 的 `blocks.stat`（`axis`、`tick`、
`label`、`value`），留白、粗細與列高讀 `plot`。
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import alt_text, badge_reserve, card_stack, kind_line, line, pill, pill_kind, rect, seg, text_box
from ..measure import one_line_w
from ..schema import NUM, STR
from ..spec import SpecError
from ..theme import Theme
from ._base import Context, side_col, side_floor

_INTERVALS = 5  # 數值軸大約分成幾段：間距取不小於「範圍除以它」的好讀數字
_TICK_PAD = 0.1  # 刻度字框比字寬多的留白（左右合計）：相鄰兩框相接時，字與字之間仍有這麼遠
_REFS_HEAD = 0.1  # 有水平參考線時，繪圖區上緣多留的高：線端的徽章比線高
_REF_REACH = 0.08  # 水平參考線伸出繪圖區右緣多少，再接徽章


@dataclass(frozen=True)
class Plot:
    """繪圖區（英吋）：左上角 `(x, y)`、寬 `w`、高 `h`，加上由數值換算位置的方法。"""

    x: float
    y: float
    w: float
    h: float

    def px(self, v: float, lo: float, hi: float) -> float:
        return self.x + self.w * (v - lo) / (hi - lo)

    def py(self, v: float, lo: float, hi: float) -> float:
        return self.y + self.h * (1 - (v - lo) / (hi - lo))

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


def line_h(t: Theme, size: float) -> float:
    """一行 `size` pt 的字所需的文字框高度（英吋）。"""
    return size / 72 * t.type.line_em + 0.04


def text_w(t: Theme, text: str, size: float, bold: bool = False) -> float:
    """一段字畫出來所需的框寬（英吋）：與零折行檢查同一個估法，框寬照此給就不會折行。"""
    return one_line_w(t, text, size, bold) + 0.04


def color_of(t: Theme, kind: str | None) -> Any:
    """資料的線色與填色：語義色取本色、`dark` 取墨色，`gray` 是淡化的資料。"""
    if kind == "dark":
        return t.ink
    if kind is not None and kind in t.tones:
        return t.tones[kind].line
    return t.muted


def tint_of(t: Theme, kind: str | None) -> Any:
    """資料的淡底色（區間帶、箱體）。"""
    return t.tones[kind].tint if kind is not None and kind in t.tones else t.gray_fill


def head_of(t: Theme, kind: str | None) -> Any:
    """白底上的小字色。"""
    if kind == "dark":
        return t.ink
    return t.tones[kind].text if kind is not None and kind in t.tones else t.gray


def nice_step(raw: float) -> float:
    """不小於 raw 的「好讀」刻度間距：1、2、5 乘 10 的次方。"""
    if raw <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(raw))
    return next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw - 1e-12)


def nice_range(lo: float, hi: float) -> tuple[float, float, float]:
    """把資料範圍外擴成好讀的刻度範圍，回 `(軸下限, 軸上限, 刻度間距)`。"""
    if hi <= lo:
        hi = lo + 1.0
    step = nice_step((hi - lo) / _INTERVALS)
    return math.floor(lo / step + 1e-9) * step, math.ceil(hi / step - 1e-9) * step, step


def ticks_of(lo: float, hi: float, step: float) -> list[float]:
    """軸範圍內、間距 `step` 的刻度值（含兩端對齊的整數倍）。"""
    first = math.ceil(lo / step - 1e-9)
    last = math.floor(hi / step + 1e-9)
    return [round(k * step, 10) for k in range(first, last + 1)]


def resolve_axis(values: Sequence[float], vmin: float | None, vmax: float | None) -> tuple[float, float, float]:
    """數值軸的 `(下限, 上限, 刻度間距)`：規格寫了 `vmin`、`vmax` 就照寫的（再取好讀的間距），沒寫就由資料外擴。"""
    lo, hi = min(values), max(values)
    if hi == lo:
        hi = lo + 1.0
    lo2, hi2, _step = nice_range(lo, hi + (hi - lo) * 0.04)
    if vmin is not None:
        lo2 = float(vmin)
    if vmax is not None:
        hi2 = float(vmax)
    if not lo2 < hi2:
        raise SpecError(f"數值軸的範圍 {lo2:g}–{hi2:g} 不成立：vmin 須小於 vmax")
    return lo2, hi2, nice_step((hi2 - lo2) / _INTERVALS)


def check_axis_args(where: str, kw: Mapping[str, Any]) -> None:
    """`vmin`、`vmax` 的共通檢查。"""
    lo, hi = kw.get("vmin"), kw.get("vmax")
    if lo is not None and hi is not None and not float(lo) < float(hi):
        raise SpecError(f"{where}：vmin 須小於 vmax（{lo}、{hi}）")


def check_numbers(where: str, name: str, values: Sequence[Any], *, allow_none: bool = False) -> None:
    for v in values:
        if v is None and allow_none:
            continue
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            raise SpecError(f"{where}：{name} 只能是數字（拿到 {v!r}）；位置由數值算出，不手擺")


#: 散佈圖的軸：名稱（含單位）與選填的範圍
AXIS = {
    "type": "object",
    "properties": {"title": STR, "range": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2}},
    "required": ["title"],
    "additionalProperties": False,
}


def check_axis(where: str, kw: Mapping[str, Any], key: str) -> None:
    """`x_axis`、`y_axis` 的寫法（同 `AXIS`）；範圍須由小到大。"""
    axis, name = kw[key], key.replace("_", "-")
    if not isinstance(axis, Mapping) or not isinstance(axis.get("title"), str) or set(axis) - {"title", "range"}:
        raise SpecError(f"{where}：{name} 須寫成 {{title: 軸名（含單位）, range: [下限, 上限]（選填）}}")
    if "range" in axis and not (len(axis["range"]) == 2 and axis["range"][0] < axis["range"][1]):
        raise SpecError(f"{where}：{name}.range 須為 [下限, 上限] 且下限小於上限：{axis['range']!r}")


def check_refs(where: str, refs: Sequence[Mapping[str, Any]] | None, lo: float, hi: float) -> None:
    """參考線必須落在軸的範圍內。"""
    for r in refs or ():
        if not lo <= float(r["at"]) <= hi:
            raise SpecError(
                f"{where}：參考線「{r['label']}」的 at {r['at']} 不在軸的範圍 {lo:g}–{hi:g} 內；調 vmin、vmax 或改 at"
            )


REFS = {"req": ("at", "label"), "opt": ("kind",), "kinds": ("kind",)}


def refs_reserve(t: Theme, refs: Sequence[Mapping[str, Any]] | None) -> float:
    """水平參考線右端的判定徽章要占的寬（英吋）：繪圖區右緣要讓出來。"""
    if not refs:
        return 0.0
    size = t.size("chart", "text")
    return max(badge_reserve(t, r["label"], size)[0] for r in refs) + 2 * _REF_REACH


def draw_refs(t: Theme, slide: Any, plot: Plot, refs: Sequence[Mapping[str, Any]] | None, lo: float, hi: float) -> None:
    """水平參考線：依數值換算高度，畫橫跨繪圖區的虛線，線的右端接一枚同色判定徽章寫標籤。"""
    size = t.size("chart", "text")
    for r in refs or ():
        y, x = plot.py(float(r["at"]), lo, hi), plot.right + _REF_REACH
        kind = r.get("kind", "red")
        bw, bh, _ = badge_reserve(t, r["label"], size)
        seg(t, slide, plot.x, y, x, y, color=kind_line(t, kind), weight=t.plot.ref_pt, dash=True, arrow=False)
        pill(t, slide, x, y - bh / 2, bw, bh, r["label"], kind=pill_kind(kind), fs=min(t.type.label, size))


def refs_outline(refs: Sequence[Mapping[str, Any]], what: str = "參考線") -> str:
    """大綱裡的參考線（或標線）：名稱與數值。"""
    return f"{what}：" + "、".join(f"{r['label']}（{r['at']}）" for r in refs)


# ---- 版面：圖與右側卡片欄 ----


def box_of(
    t: Theme, height: float, ctx: Context, side: Sequence[Mapping[str, Any]] | None
) -> tuple[float, float, float]:
    """`(圖高, 圖區寬, 卡片欄寬)`：有 `side` 時圖區讓出卡片欄與間距。"""
    side_w = side_col(t, [dict(c) for c in side] if side else None, ctx.side_min)
    area_w = t.layout.width - ((side_w + t.layout.side_gap) if side else 0.0)
    return min(height, t.limits.chart_max_h), area_w, side_w


def put_side(
    t: Theme, slide: Any, y: float, box_h: float, area_w: float, side_w: float, side: Sequence[dict[str, Any]] | None
) -> None:
    if side:
        card_stack(t, slide, t.layout.left + area_w + t.layout.side_gap, y, side_w, box_h, side, bullet=False)


def floor_of(t: Theme, kw: Mapping[str, Any], ctx: Context, own: float = 0.0) -> float:
    """最矮高度：卡片欄疊起來的高度與圖自己讀得清楚的最小高度 `own` 取大者（沒有卡片欄就只有 `own`）。
    `own` 比整頁可用高度還高時停在建置並說出改法，不讓圖被壓扁。"""
    if own > ctx.avail + 1e-6:
        raise SpecError(f"圖要讀得清楚至少 {own:.2f} 吋，整頁只有 {ctx.avail:.2f} 吋：減少同頁區塊、去掉卡片欄或拆頁")
    side = kw.get("side")
    return max(side_floor(t, side, side_col(t, side, ctx.side_min), avail=ctx.avail) if side else 0.0, own)


def height_of(t: Theme, _kw: Mapping[str, Any], share: float) -> float:
    return min(share, t.limits.chart_max_h)


# ---- 單行字 ----


def row_text(
    t: Theme,
    slide: Any,
    x: float,
    cy: float,
    w: float,
    text: str,
    size: float,
    *,
    color: Any = None,
    bold: bool = True,
    align: PP_ALIGN = PP_ALIGN.LEFT,
) -> None:
    """一行字，垂直置中在 `cy`：列名、數字與線尾名稱都這樣對齊它們旁邊的圖形。"""
    h = line_h(t, size)
    text_box(
        t, slide, x, cy - h / 2, w, h, text, size=size, color=color, bold=bold, align=align, anchor=MSO_ANCHOR.MIDDLE
    )


def tick_w(t: Theme, text: str) -> float:
    """橫軸一個刻度字框的寬（英吋）。"""
    return text_w(t, text, t.size("stat", "tick")) + _TICK_PAD


def below_tick(t: Theme, slide: Any, plot: Plot, left: float, w: float, text: str) -> None:
    """繪圖區下緣的刻度字，置中在 `(left, w)`。"""
    tick = t.size("stat", "tick")
    y = plot.bottom + t.plot.tick_gap
    text_box(t, slide, left, y, w, line_h(t, tick), text, size=tick, color=t.gray, align=PP_ALIGN.CENTER)


def tick_mark(t: Theme, slide: Any, plot: Plot, cx: float, text: str) -> None:
    """橫軸的一個刻度字，置中在 `cx`。"""
    w = tick_w(t, text)
    below_tick(t, slide, plot, cx - w / 2, w, text)


# ---- 軸與格線 ----


def x_axis_h(t: Theme, title: Any = None) -> float:
    """繪圖區下方要留的高（英吋）：刻度列，有軸名時再加軸名列。"""
    return t.plot.tick_gap + line_h(t, t.size("stat", "tick")) + (t.plot.title_h if title else 0.0)


def y_head_h(t: Theme, title: Any, refs: Any) -> float:
    """繪圖區上方要留的高（英吋）：縱軸名稱列與水平參考線的徽章。"""
    return (t.plot.title_h if title else 0.0) + (_REFS_HEAD if refs else 0.0)


def y_axis(
    t: Theme,
    slide: Any,
    plot: Plot,
    lo: float,
    hi: float,
    step: float,
    fmt: str,
    label_w: float,
) -> None:
    """縱向數值軸：每個刻度一條淡格線，刻度值靠右對齊貼在繪圖區左側。"""
    tick = t.size("stat", "tick")
    th = line_h(t, tick)
    for v in ticks_of(lo, hi, step):
        yy = plot.py(v, lo, hi)
        line(t, slide, plot.x, yy, plot.w)
        text_box(
            t,
            slide,
            plot.x - t.plot.pad - label_w,
            yy - th / 2,
            label_w,
            th,
            value_text(v, fmt),
            size=tick,
            color=t.gray,
            align=PP_ALIGN.RIGHT,
            anchor=MSO_ANCHOR.MIDDLE,
        )


def fit_step(t: Theme, plot: Plot, lo: float, hi: float, step: float, fmt: str) -> float:
    """橫軸刻度間距：從 `step` 起往上換成下一個好讀的間距（1、2、5 乘 10 的次方），直到相鄰兩個刻度字不互壓。

    刻度字的寬由數值與格式決定、繪圖區的寬要等版面算完才知道（列名與數字欄先占掉），所以間距在畫的當下依實際寬度選，
    而不是畫完再靠 lint 抓。剩兩個刻度時不再往上換（兩端的字距由繪圖區寬決定，不是刻度太密）。
    """

    def collides(s: float) -> bool:
        spans = []
        for v in ticks_of(lo, hi, s):
            half = tick_w(t, value_text(v, fmt)) / 2
            spans.append((plot.px(v, lo, hi) - half, plot.px(v, lo, hi) + half))
        return any(nxt[0] < cur[1] for cur, nxt in itertools.pairwise(spans))

    while len(ticks_of(lo, hi, step)) > 2 and collides(step):
        step = nice_step(step * 1.01)
    return step


def x_axis(t: Theme, slide: Any, plot: Plot, lo: float, hi: float, step: float, fmt: str) -> float:
    """橫向數值軸：刻度值置中在每個刻度下方，回傳刻度列的底（軸名稱接在它下面）。

    繪圖區窄到相鄰刻度字會互壓時，自動改用較大的刻度間距（`fit_step`），刻度變少但每個都讀得到。
    """
    for v in ticks_of(lo, hi, fit_step(t, plot, lo, hi, step, fmt)):
        tick_mark(t, slide, plot, plot.px(v, lo, hi), value_text(v, fmt))
    return plot.bottom + x_axis_h(t)


def axis_title(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    text: str,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    size: float | None = None,
) -> None:
    """軸名列；`size` 省略時取統計圖的軸名字級。"""
    size = size or t.size("stat", "axis")
    text_box(t, slide, x, y, w, t.plot.title_h - 0.04, text, size=size, color=t.ink, bold=True, align=align)


def label_text(v: float, fmt: str) -> str:
    """PowerPoint 照數字格式 `fmt` 大約會印成的字：看小數位、百分比與千分位。"""
    if fmt == "General":
        return f"{v:g}"
    head = fmt.split(";")[0]
    decimals = len(head.split(".")[1].rstrip("%").replace("#", "0")) if "." in head else 0
    pct = "%" in fmt
    return f"{v * 100 if pct else v:{',' if ',' in head else ''}.{decimals}f}" + ("%" if pct else "")


def value_text(v: float, fmt: str) -> str:
    """統計圖上的數字：負號用「−」（與全簡報一致），格式以 `+` 開頭時正數帶 `+`；位數與千分位照 `fmt`。"""
    text = label_text(v, fmt)
    if not text.strip("-+0.,%"):
        return text.lstrip("-+")  # 四捨五入成 0 的不帶正負號
    if text.startswith("-"):
        return "−" + text[1:]
    return "+" + text if fmt.lstrip().startswith("+") and v > 0 else text


def x_axis_title(t: Theme, slide: Any, plot: Plot, y: float, text: str, left: float, right: float) -> None:
    """橫軸名稱：以繪圖區中心置中，寬度取左右離邊界較近的一側的兩倍，所以繪圖區窄時也不折行。"""
    cx = plot.x + plot.w / 2
    half = max(plot.w / 2, min(cx - left, right - cx))
    axis_title(t, slide, cx - half, y, 2 * half, text, PP_ALIGN.CENTER)


def tick_label_w(t: Theme, values: Sequence[float], fmt: str) -> float:
    """縱軸刻度欄需要多寬（英吋）。"""
    tick = t.size("stat", "tick")
    return max(text_w(t, value_text(v, fmt), tick) for v in values)


def frame(t: Theme, slide: Any, plot: Plot, alt: str) -> Any:
    """白底繪圖區外框，並寫上替代文字。"""
    box = rect(t, slide, plot.x, plot.y, plot.w, plot.h, fill=t.white, line_color=t.rule, weight=t.line_hair)
    alt_text(box, alt)
    return box


def plot_min_h(t: Theme, lo: float, hi: float, step: float) -> float:
    """繪圖區的最矮高度：不低於 `limits.chart-min-plot-h`（再矮就看不清楚），縱軸每個刻度要有一行字的位置，
    刻度多時再往上加，否則相鄰刻度字互壓。"""
    gaps = len(ticks_of(lo, hi, step)) - 1
    return max(t.limits.chart_min_plot_h, gaps * line_h(t, t.size("stat", "tick")))


def need_height(where: str, plot_h: float, minimum: float = 0.6) -> None:
    if plot_h < minimum - 1e-6:
        raise SpecError(f"{where}：繪圖區只剩 {plot_h:.2f} 吋；減少同頁區塊、去掉卡片欄或拆頁")


def mix(a: Any, b: Any, f: float) -> Any:
    """兩個 RGBColor 依比例 f（0＝a、1＝b）混色。"""
    return type(a)(*(round(x + (y - x) * f) for x, y in zip(tuple(a), tuple(b), strict=True)))


def alt_summary(rows: Sequence[str], limit: int = 12) -> str:
    """替代文字用的資料摘要：太多筆只列前幾筆。"""
    head = list(rows[:limit])
    return "；".join(head) + (f"；…共 {len(rows)} 筆" if len(rows) > limit else "")


# ---- 無碰撞標註配置與繪製 ----

_CALLOUT_MARGIN = 0.06  # 標註框與繪圖區邊緣
_CALLOUT_LINE_PAD = 0.05  # 標註框與資料線


def _seg_hits_box(x1: float, y1: float, x2: float, y2: float, box: tuple[float, float, float, float]) -> bool:
    """Liang–Barsky 線段與軸對齊矩形相交判定。"""
    bx0, by0, bx1, by1 = box
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - bx0), (dx, bx1 - x1), (-dy, y1 - by0), (dy, by1 - y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return t0 <= t1


def _segs_cross(ax: float, ay: float, bx: float, by: float, cx: float, cy: float, dx: float, dy: float) -> bool:
    """兩線段是否相交。"""
    if max(ax, bx) < min(cx, dx) or max(cx, dx) < min(ax, bx):
        return False
    if max(ay, by) < min(cy, dy) or max(cy, dy) < min(ay, by):
        return False

    def cross(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    d1 = cross(cx, cy, dx, dy, ax, ay)
    d2 = cross(cx, cy, dx, dy, bx, by)
    d3 = cross(ax, ay, bx, by, cx, cy)
    d4 = cross(ax, ay, bx, by, dx, dy)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return True
    eps = 1e-12
    on = lambda px, py, qx, qy, rx, ry: (
        min(px, qx) - eps <= rx <= max(px, qx) + eps and min(py, qy) - eps <= ry <= max(py, qy) + eps
    )
    return (
        (abs(d1) <= eps and on(cx, cy, dx, dy, ax, ay))
        or (abs(d2) <= eps and on(cx, cy, dx, dy, bx, by))
        or (abs(d3) <= eps and on(ax, ay, bx, by, cx, cy))
        or (abs(d4) <= eps and on(ax, ay, bx, by, dx, dy))
    )


def _nearest_anchor(bx: float, by: float, bw: float, bh: float, tx: float, ty: float) -> tuple[float, float]:
    """從標註框四邊中點選離目標最近者作為導引箭頭起點。"""
    mids = (
        (bx + bw / 2, by),
        (bx + bw / 2, by + bh),
        (bx, by + bh / 2),
        (bx + bw, by + bh / 2),
    )
    return min(mids, key=lambda p: math.hypot(p[0] - tx, p[1] - ty))


def callout_size(t: Theme, lines: Sequence[str]) -> tuple[float, float]:
    """依統計圖字級計算標註框的 `(寬, 高)`（英吋），確保零折行與不溢出。"""
    fs = t.size("stat", "tick")
    inner_w = max(text_w(t, ln, fs, bold=True) for ln in lines)
    line_step = fs / 72.0 * t.type.line_em
    return inner_w + 2 * t.plot.callout_pad_x, len(lines) * line_step + 2 * t.plot.callout_pad_y + 0.02


def place_callout(
    plot: Plot,
    box_w: float,
    box_h: float,
    target: tuple[float, float],
    *,
    gap: float,
    segments: Sequence[tuple[float, float, float, float]],
    band_spans: Sequence[tuple[float, float, float]] = (),
    occupied: Sequence[tuple[float, float, float, float]] = (),
) -> tuple[float, float] | None:
    """在繪圖區內找不遮擋資料線、色帶與既有標註的標註框位置 `(bx, by)`。

    框一定留在繪圖區內、離它指的點至少 `gap`：框比繪圖區大就停下，每個位置都蓋到點則回 `None`。
    """
    margin = _CALLOUT_MARGIN
    if box_w > plot.w - 2 * margin or box_h > plot.h - 2 * margin:
        raise SpecError(
            f"標註框 {box_w:.2f}×{box_h:.2f} 吋放不進 {plot.w:.2f}×{plot.h:.2f} 吋的繪圖區：縮短 label 或換行"
        )
    xmin, xmax = plot.x + margin, plot.right - margin - box_w
    ymin, ymax = plot.y + margin, plot.bottom - margin - box_h
    tx, ty = target

    def clamp(cx: float, cy: float) -> tuple[float, float]:
        return min(max(cx, xmin), xmax), min(max(cy, ymin), ymax)

    cands: list[tuple[float, float]] = []
    for ox, oy in (
        (0.28, -box_h / 2),
        (-box_w - 0.28, -box_h / 2),
        (0.24, -box_h - 0.20),
        (-box_w - 0.24, -box_h - 0.20),
        (0.24, 0.20),
        (-box_w - 0.24, 0.20),
        (-box_w / 2, -box_h - 0.25),
        (-box_w / 2, 0.25),
    ):
        cands.append(clamp(tx + ox, ty + oy))
    nx, ny = 13, 9
    for ix in range(nx):
        fx = xmin + (xmax - xmin) * ix / max(1, nx - 1)
        for iy in range(ny):
            fy = ymin + (ymax - ymin) * iy / max(1, ny - 1)
            cands.append((fx, fy))

    # 預先過濾與目標點直接相接的線段，避免導引線因連到目標點而被當作穿線
    non_target_segs = [
        s for s in segments if math.hypot(s[0] - tx, s[1] - ty) > 0.06 and math.hypot(s[2] - tx, s[3] - ty) > 0.06
    ]
    occ_pad, line_pad = 0.06, _CALLOUT_LINE_PAD
    cands = [
        (bx, by) for bx, by in cands if not (bx - gap < tx < bx + box_w + gap and by - gap < ty < by + box_h + gap)
    ]

    def cost(pos: tuple[float, float]) -> float:
        bx, by = pos
        occ_pen = 0.0
        for ox0, oy0, ox1, oy1 in occupied:
            iw = min(bx + box_w, ox1 + occ_pad) - max(bx, ox0 - occ_pad)
            ih = min(by + box_h, oy1 + occ_pad) - max(by, oy0 - occ_pad)
            if iw > 0 and ih > 0:
                occ_pen += 1e6 + iw * ih * 1e6

        safe_box = (bx - line_pad, by - line_pad, bx + box_w + line_pad, by + box_h + line_pad)
        hit_pen = sum(1e4 for x1, y1, x2, y2 in segments if _seg_hits_box(x1, y1, x2, y2, safe_box))

        band_pen = 0.0
        if band_spans:
            inside = [
                max(0.0, min(by + box_h, y_lo) - max(by, y_hi)) / max(1e-6, box_h)
                for sx, y_hi, y_lo in band_spans
                if bx <= sx <= bx + box_w
            ]
            if inside:
                band_pen = 15.0 * (sum(inside) / len(inside))

        ax, ay = _nearest_anchor(bx, by, box_w, box_h, tx, ty)
        crossings = sum(1 for x1, y1, x2, y2 in non_target_segs if _segs_cross(ax, ay, tx, ty, x1, y1, x2, y2))
        dist = math.hypot(ax - tx, ay - ty)
        return occ_pen + hit_pen + band_pen + 150.0 * crossings + 25.0 * dist

    return min(cands, key=cost, default=None)


def callout_clear(
    box: tuple[float, float, float, float],
    segments: Sequence[tuple[float, float, float, float]],
    occupied: Sequence[tuple[float, float, float, float]] = (),
) -> bool:
    """標註框 `(x0, y0, x1, y1)` 是否不壓任何資料線、也不壓其他標註框。"""
    x0, y0, x1, y1 = box
    pad = _CALLOUT_LINE_PAD
    safe = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    return not any(_seg_hits_box(*s, safe) for s in segments) and not any(
        min(x1, ox1) > max(x0, ox0) and min(y1, oy1) > max(y0, oy0) for ox0, oy0, ox1, oy1 in occupied
    )


def draw_callout(
    t: Theme,
    slide: Any,
    bx: float,
    by: float,
    bw: float,
    bh: float,
    target: tuple[float, float],
    lines: Sequence[str],
    kind: str | None,
) -> tuple[float, float, float, float]:
    """繪製白底細框標註與導引箭頭，回傳占用的 `(x0, y0, x1, y1)` 矩形。"""
    col = color_of(t, kind)
    text_col = head_of(t, kind)
    ax, ay = _nearest_anchor(bx, by, bw, bh, target[0], target[1])
    seg(t, slide, ax, ay, target[0], target[1], color=col, weight=t.line_normal, arrow=True)
    rect(t, slide, bx, by, bw, bh, fill=t.white, line_color=col, weight=t.line_hair)
    text_box(
        t,
        slide,
        bx + t.plot.callout_pad_x,
        by + t.plot.callout_pad_y,
        bw - 2 * t.plot.callout_pad_x,
        bh - 2 * t.plot.callout_pad_y,
        list(lines),
        size=t.size("stat", "tick"),
        color=text_col,
        bold=True,
        align=PP_ALIGN.LEFT,
        anchor=MSO_ANCHOR.MIDDLE,
        space=0,
    )
    return (bx, by, bx + bw, by + bh)
