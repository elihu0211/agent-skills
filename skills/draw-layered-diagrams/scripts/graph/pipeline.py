"""節點圖的流程：依畫布寬斷行 → 排版（擺節點、走線、放標籤）→ 守門 → 依先後組出 SVG；畫布寬取放得下所有文字的最小寬。"""

from __future__ import annotations

from base import (
    LABEL_W,
    WIDTH_STEP,
    Canvas,
    Issue,
    canvas_widths,
    draw_band_frame,
    draw_footer,
    draw_title,
    wrap_svg,
)
from brand import Theme

from .geometry import crossings, label_lines, plan
from .guard import lint
from .layout import Layout, arrange, initial_slots, prepare, settle
from .paint import (
    draw_edge,
    draw_group,
    draw_node,
    draw_open_band,
    draw_pill,
    draw_rail,
)

WIDTH = 2200  # 節點圖的畫布寬從這裡起試（層帶模式從 2000）
WIDER_TRIES = 3  # 文字放得下、版面卻不乾淨時，再試寬幾級

def paint_bands(c: Canvas, m: dict, lay: Layout) -> None:
    """層框與層名；溢字檢查也在這裡。"""
    for top, height, band, i in lay.frames:
        if lay.open_style:
            draw_open_band(c, band, lay.x0, lay.x1, top, height)
            continue
        draw_band_frame(c, lay.x0, lay.x1, top, height, band["color"], band["dashed"])
        lines = label_lines(band)
        ly = top + (height - sum(line[4] for line in lines)) / 2
        ink = c.theme.tone(band["color"]).text
        for s, size, tinted, weight, line_h in lines:
            color = ink if tinted else c.theme.mute
            c.text(lay.x0 + LABEL_W / 2, ly + line_h * 0.72, s, size, color, weight, f"bands[{i}].label", LABEL_W - 16)
            ly += line_h


def computed_ports(m: dict, lay: Layout) -> list[Issue]:
    """`@` 只用來決定線從方框的哪一段出發（例如同一邊分出幾條線的先後）。下列兩種位置由引擎算，寫了 `@` 就擋下：
    轉一次彎的線，接點由引擎沿那一邊選；側欄的左右邊接到和它同高的層或節點，引擎把線拉成水平。
    沒寫邊的一端接哪邊看兩端的相對位置，所以要擺好節點才分得出來。"""
    boxes = {**lay.boxes, **lay.ports}
    rails = {rail["id"] for rail in m["rails"]}
    issues = []
    for edge in m["edges"]:
        kind = plan(edge, boxes)[0]
        for key, (name, side, t), (other, _, _) in (("from", edge["from"], edge["to"]), ("to", edge["to"], edge["from"])):
            if t is None:
                continue
            a, b = boxes[name], boxes[other]
            if kind == "corner":
                what = "L 形線的接點位置"
            elif name in rails and side in ("left", "right") and a.y < b.y + b.h and b.y < a.y + a.h:
                what = "側欄對齊同高的層或節點"
            else:
                continue
            issues.append(Issue("schema", f"{edge['where']}.{key}", f"{what}由引擎算，刪掉 @{t:g}"))
    return issues


def compose(c: Canvas, pm: dict, lay: Layout, paths: list | None = None, pills: list | None = None) -> int:
    """依畫的先後把整張圖畫上畫布，回傳畫布高。沒給走線（paths）時只畫和文字有關的部分：量溢字用，不必走線。"""
    w = pm["width"]
    draw_title(c, w, pm)
    paint_bands(c, pm, lay)
    h = draw_footer(c, w, lay.bottom, pm["footer"])
    if paths is not None:
        # 寫了引擎算的 @ 時只回報它：連帶的版面問題要等它刪掉、引擎重新走線後才看得準
        c.issues.extend(computed_ports(pm, lay) or lint(pm, lay, paths, pills))
    for group, box in lay.groups:
        draw_group(c, group, box)
    for rail in pm["rails"]:
        draw_rail(c, rail, lay.boxes[rail["id"]])
    if paths is not None:
        # 虛線先畫：虛線匯進實線主幹時，共用段看到的是實線
        drawn = zip(pm["edges"], paths, crossings(pm["edges"], paths), strict=True)
        for edge, points, hops in sorted(drawn, key=lambda item: not item[0]["dashed"]):
            draw_edge(c, edge, points, hops)
    for name, node in lay.nodes.items():
        draw_node(c, node, lay.boxes[name])
    for edge, pill in zip(pm["edges"], pills or [], strict=False):
        if pill:
            draw_pill(c, edge, pill)
    return h


def overflows(m: dict, w: int, theme: Theme) -> bool:
    """畫布寬 w 時有沒有字放不下（只看文字，不走線）。"""
    pm = prepare(m, w)
    c = Canvas(theme)
    compose(c, pm, arrange(pm, initial_slots(pm)))
    return bool(c.issues)


def draw(m: dict, w: int, theme: Theme) -> tuple[str, list[Issue], tuple[int, int]]:
    pm = prepare(m, w)
    lay, paths, pills, _ = settle(pm)
    c = Canvas(theme)
    h = compose(c, pm, lay, paths, pills)
    return wrap_svg(c, w, h, pm["title"]), c.issues, (w, h)


def render(m: dict, theme: Theme) -> tuple[str, list[Issue], tuple[int, int]]:
    """取放得下所有文字的最小寬；版面仍不乾淨時再試寬 WIDER_TRIES 級（溢字與規格問題放寬也不會消失，直接回報）。"""
    # 放到最寬還溢出時照最寬畫：回報的可用空間是引擎能給的上限
    fit = next((w for w in canvas_widths(WIDTH) if not overflows(m, w, theme)), canvas_widths(WIDTH)[-1])
    first = draw(m, fit, theme)
    if not first[1] or any(i.rule != "layout" for i in first[1]):
        return first
    for w in canvas_widths(fit + WIDTH_STEP)[:WIDER_TRIES]:
        wider = draw(m, w, theme)
        if not wider[1]:
            return wider
    return first
