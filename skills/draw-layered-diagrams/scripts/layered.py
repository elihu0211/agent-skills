"""層帶模式：每層一列等寬方塊（可分兩三欄對照），層與層之間一個說明框；規格沒有 rows 也沒有 edges 時用這個模式。"""

from __future__ import annotations

from dataclasses import dataclass
from xml.sax.saxutils import escape

from base import (
    CANVAS,
    PANEL,
    Canvas,
    Issue,
    canvas_widths,
    draw_band_frame,
    draw_footer,
    draw_title,
    family_issue,
    unknown_key,
    width,
    wrap_svg,
)
from base import (
    is_text as _str,
)
from brand import FAMILIES, Theme
from design import DESIGN

ARROWS = ("none", "down", "up", "both")
BANDS, BOX = DESIGN.bands, DESIGN.box


# ---------- 規格 ----------


def _boxes(raw, where: str, issues: list[Issue]) -> list[list[str]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        issues.append(Issue("schema", where, "要是 1–4 個方塊的清單"))
        return []
    out = []
    for i, box in enumerate(raw, 1):
        lines = [box] if isinstance(box, str) else box
        if not isinstance(lines, list) or not 1 <= len(lines) <= 3 or not all(_str(s) for s in lines):
            issues.append(Issue("schema", f"{where}[{i}]", "方塊是 1–3 行字串：[標題, 重點, 補充]"))
            continue
        out.append([s.strip() for s in lines])
    return out


def validate(spec) -> tuple[dict, list[Issue]]:
    """檢查規格並正規化成繪圖用的結構；有問題就回傳 Issue，不猜使用者的意思。"""
    issues: list[Issue] = []
    if not isinstance(spec, dict):
        return {}, [Issue("schema", "(root)", "規格頂層要是對照表（mapping）")]
    known = {"title", "subtitle", "footer", "label", "columns", "bands"}
    for key in spec.keys() - known:
        issues.append(Issue("schema", key, unknown_key(key, known)))
    if not _str(spec.get("title")):
        issues.append(Issue("schema", "title", "必填：圖的標題"))
    for key in ("subtitle", "footer", "label"):
        if key in spec and not _str(spec[key]):
            issues.append(Issue("schema", key, "要是非空字串"))

    columns = []
    if "columns" in spec:
        raw = spec["columns"]
        if not isinstance(raw, list) or not 1 <= len(raw) <= 3:
            issues.append(Issue("schema", "columns", "要是 1–3 欄的清單"))
        else:
            for i, col in enumerate(raw, 1):
                where = f"columns[{i}]"
                if not isinstance(col, dict) or not _str(col.get("title")):
                    issues.append(Issue("schema", where, "每欄要有 title"))
                    continue
                color = col.get("color", "blue")
                if color not in FAMILIES:
                    issues.append(family_issue(f"{where}.color"))
                if "note" in col and not _str(col["note"]):
                    issues.append(Issue("schema", f"{where}.note", "要是非空字串"))
                columns.append({"title": col["title"], "note": col.get("note", ""), "color": color})

    bands = []
    raw_bands = spec.get("bands")
    if not isinstance(raw_bands, list) or not raw_bands:
        issues.append(Issue("schema", "bands", "必填：至少一層"))
        raw_bands = []
    band_keys = {"color", "name", "en", "note", "dashed", "cells", "boxes", "bridge"}
    for i, band in enumerate(raw_bands, 1):
        where = f"bands[{i}]"
        if not isinstance(band, dict):
            issues.append(Issue("schema", where, "每層要是對照表"))
            continue
        for key in band.keys() - band_keys:
            issues.append(Issue("schema", f"{where}.{key}", unknown_key(key, band_keys)))
        if band.get("color") not in FAMILIES:
            issues.append(family_issue(f"{where}.color", required=True))
        if not _str(band.get("name")):
            issues.append(Issue("schema", f"{where}.name", "必填：層名"))
        for key in ("en", "note"):
            if key in band and not _str(band[key]):
                issues.append(Issue("schema", f"{where}.{key}", "要是非空字串"))
        if "dashed" in band and not isinstance(band["dashed"], bool):
            issues.append(Issue("schema", f"{where}.dashed", "要是 true 或 false"))
        if columns:
            cells = band.get("cells")
            if "boxes" in band or not isinstance(cells, list) or len(cells) != len(columns):
                issues.append(Issue("schema", f"{where}.cells", f"有 columns 時用 cells，且要剛好 {len(columns)} 格"))
                cells = []
            parsed = [_boxes(c, f"{where}.cells[{j}]", issues) for j, c in enumerate(cells, 1)]
        else:
            if "cells" in band:
                issues.append(Issue("schema", f"{where}.cells", "沒有 columns 時改用 boxes"))
            parsed = [_boxes(band.get("boxes"), f"{where}.boxes", issues)]
        bridge = None
        if "bridge" in band:
            b = band["bridge"]
            b = {"text": b} if isinstance(b, str) else b
            if not isinstance(b, dict) or not _str(b.get("text")):
                issues.append(Issue("schema", f"{where}.bridge", "要有 text（或直接寫字串）"))
            elif b.get("arrow", "none") not in ARROWS:
                issues.append(Issue("schema", f"{where}.bridge.arrow", f"只有：{', '.join(ARROWS)}"))
            elif i == len(raw_bands):
                issues.append(Issue("schema", f"{where}.bridge", "最後一層之後沒有下一層，不能放層間說明框"))
            else:
                bridge = {"text": b["text"], "arrow": b.get("arrow", "none")}
        bands.append(
            {
                "color": band.get("color", "gray"),
                "name": band.get("name", ""),
                "en": band.get("en", ""),
                "note": band.get("note", ""),
                "dashed": band.get("dashed", False),
                "cells": parsed,
                "bridge": bridge,
            }
        )
    model = {
        "title": spec.get("title", ""),
        "subtitle": spec.get("subtitle", ""),
        "footer": spec.get("footer", ""),
        "label": spec.get("label", "分層"),
        "columns": columns,
        "bands": bands,
    }
    return model, issues


# ---------- 繪圖 ----------


@dataclass
class Grid:
    w: int
    x0: float
    x1: float
    cx0: float
    col_w: float
    n_cols: int

    @classmethod
    def of(cls, w: int, n_cols: int) -> Grid:
        x0, x1 = CANVAS.margin, w - CANVAS.margin
        cx0, cx1 = x0 + PANEL.width + PANEL.gap, x1 - PANEL.gap
        return cls(w, x0, x1, cx0, (cx1 - cx0 - BANDS.col_gap * (n_cols - 1)) / n_cols, n_cols)

    def col_x(self, i: int) -> float:
        return self.cx0 + i * (self.col_w + BANDS.col_gap)

    def box_w(self, count: int) -> float:
        """一格放 count 個方塊時每個的寬。"""
        return (self.col_w - BANDS.box_gap * (count - 1)) / count


def draw_header(c: Canvas, g: Grid, m: dict) -> float:
    draw_title(c, g.w, m)
    if not m["columns"]:
        return CANVAS.top
    t, y, head = c.theme, CANVAS.top, BANDS.head
    label, title, note = head.label, head.title, head.note
    c.rect(g.x0, y, PANEL.width, head.height, head.radius, t.white, t.tone("gray").border, head.label_stroke)
    c.text(g.x0 + PANEL.width / 2, y + label.baseline, m["label"], label.size, t.ink, label.weight, "label",
           PANEL.width - head.inset)
    for i, col in enumerate(m["columns"]):
        cx, color = g.col_x(i), t.tone(col["color"]).text
        c.rect(cx, y, g.col_w, head.height, head.radius, t.white, color, head.stroke)
        need, room = width(col["title"], title.size, True), g.col_w - head.inset
        tail = ""
        if col["note"]:
            need += note.gap + width(col["note"], note.size, True)
            tail = (f'<tspan font-size="{note.size}" font-weight="{note.weight}" fill="{color}" dx="{note.gap}">'
                    f'{escape(col["note"])}</tspan>')
        if need > room:
            c.issues.append(Issue("overflow", f"columns[{i + 1}]", f"欄標題估 {need:.0f}px，可用 {room:.0f}px"))
        c.parts.append(
            f'<text x="{cx + g.col_w / 2:.1f}" y="{y + title.baseline:.1f}" text-anchor="middle">'
            f'<tspan font-size="{title.size}" font-weight="{title.weight}" fill="{t.ink}">{escape(col["title"])}</tspan>'
            f'{tail}</text>'
        )
    return y + head.height + head.after


def draw_band(c: Canvas, g: Grid, y: float, band: dict, idx: int) -> None:
    t, tone = c.theme, c.theme.tone(band["color"])
    ink, box_line = tone.text, tone.line
    x0 = g.x0
    draw_band_frame(c, x0, g.x1, y, BANDS.row_h, band["color"], band["dashed"])
    lx, where = x0 + PANEL.width / 2, f"bands[{idx}]"
    label = zip((band["name"], band["en"], band["note"]), BANDS.label, (ink, ink, t.mute), strict=True)
    label = [line for line in label if line[0]]
    for (s, style, color), ly in zip(label, BANDS.label_baseline[len(label)], strict=True):
        c.text(lx, y + ly, s, style.size, color, style.weight, f"{where}.label", PANEL.width - BANDS.label_inset)
    for col, boxes in enumerate(band["cells"]):
        if not boxes:
            continue
        cx = g.col_x(col)
        bw = g.box_w(len(boxes))
        by = y + (BANDS.row_h - BANDS.box_h) / 2
        for j, lines in enumerate(boxes):
            bx = cx + j * (bw + BANDS.box_gap)
            c.rect(bx, by, bw, BANDS.box_h, BOX.radius, t.white, box_line, BOX.stroke, BOX.dash if band["dashed"] else None)
            colors = (t.ink, ink, t.mute)
            for k, (s, ly) in enumerate(zip(lines, BANDS.line_baseline[len(lines)], strict=True)):
                style = BANDS.line[k]
                c.text(bx + bw / 2, by + ly, s, style.size, colors[k], style.weight, f"{where}.box", bw - BOX.inset)


def bridge_gap(band: dict) -> float:
    """有箭頭的說明框上下各多留空間，箭頭才不會被層帶框線吃掉。"""
    return BANDS.bridge.room + (BANDS.bridge.arrow_room if band["bridge"]["arrow"] != "none" else 0)


def draw_bridge(c: Canvas, g: Grid, top: float, band: dict) -> None:
    """層間說明框：置於兩層間隙正中，虛線貫穿，可加方向箭頭（尖端頂到層帶邊緣）。"""
    tone, style = c.theme.tone(band["color"]), BANDS.bridge
    border, ink = tone.border, tone.text
    text, arrow = band["bridge"]["text"], band["bridge"]["arrow"]
    span = BANDS.row_gap + bridge_gap(band)
    bottom, mid, cx = top + span, top + span / 2, g.w / 2
    c.parts.append(
        f'<line x1="{cx}" y1="{top}" x2="{cx}" y2="{bottom}" stroke="{border}" stroke-width="{style.stroke}" '
        f'stroke-dasharray="{style.dash}"/>'
    )
    half, length = style.arrow.half, style.arrow.length
    for tip, sign in ((bottom, 1), (top, -1)):
        if arrow == "both" or (arrow == "down" and sign == 1) or (arrow == "up" and sign == -1):
            c.parts.append(
                f'<path d="M{cx - half},{tip - length * sign} L{cx},{tip} L{cx + half},{tip - length * sign} Z" '
                f'fill="{ink}"/>'
            )
    pw = width(text, style.size, True) + style.pad
    c.check("bridge", text, style.size, True, g.w - 2 * CANVAS.margin - style.inset)
    c.rect(cx - pw / 2, mid - style.height / 2, pw, style.height, style.radius, c.theme.white, border, style.box_stroke)
    c.text(cx, mid + style.baseline, text, style.size, ink, style.weight)


def render(m: dict, theme: Theme) -> tuple[str, list[Issue], tuple[int, int]]:
    """從預設寬起放寬，取第一個放得下所有文字的寬；都放不下就回報最寬的那次。"""
    for w in canvas_widths(BANDS.width):
        result = draw(m, w, theme)
        if not result[1]:
            return result
    return result  # 放到最寬還溢出：回報最寬時可用的空間


def draw(m: dict, w: int, theme: Theme) -> tuple[str, list[Issue], tuple[int, int]]:
    g = Grid.of(w, max(1, len(m["columns"])))
    c = Canvas(theme)
    y = draw_header(c, g, m)
    for i, band in enumerate(m["bands"], 1):
        draw_band(c, g, y, band, i)
        y += BANDS.row_h + BANDS.row_gap
        if band["bridge"]:
            draw_bridge(c, g, y - BANDS.row_gap, band)
            y += bridge_gap(band)
    bottom = y - BANDS.row_gap
    h = draw_footer(c, g.w, bottom, m["footer"])
    return wrap_svg(c, g.w, h, m["title"]), c.issues, (g.w, h)
