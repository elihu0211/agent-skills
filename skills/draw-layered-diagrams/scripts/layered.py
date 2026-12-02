"""層帶模式：每層一列等寬方塊（可分兩三欄對照），層與層之間一個說明框；規格沒有 rows 也沒有 edges 時用這個模式。"""

from __future__ import annotations

from dataclasses import dataclass
from xml.sax.saxutils import escape

from base import (
    BOX_DASH,
    BRIDGE_DASH,
    HEAD_Y,
    LABEL_GAP,
    LABEL_W,
    LINE_STYLE,
    MARGIN,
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

ARROWS = ("none", "down", "up", "both")
WIDTH = 2000  # 層帶模式的畫布寬從這裡起試（節點圖從 2200）

COL_GAP = 34
ROW_H, ROW_GAP, BOX_H, BOX_GAP = 132, 16, 104, 14
BRIDGE_GAP = 40  # 層間說明框另外占用的高度
ARROW_ROOM = 24  # 說明框帶箭頭時再加的高度
HEAD_H = 70
# 方塊內各行（標題、重點、補充）的基線與字級；行數少時整組垂直置中
LINE_Y = {1: (60,), 2: (45, 77), 3: (35, 65, 91)}
# 左側層名面板各行（層名、英文、附註）相對層帶頂端的基線
LABEL_Y = {1: (75,), 2: (58, 92), 3: (46, 80, 112)}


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
        x0, x1 = MARGIN, w - MARGIN
        cx0, cx1 = x0 + LABEL_W + LABEL_GAP, x1 - LABEL_GAP
        return cls(w, x0, x1, cx0, (cx1 - cx0 - COL_GAP * (n_cols - 1)) / n_cols, n_cols)

    def col_x(self, i: int) -> float:
        return self.cx0 + i * (self.col_w + COL_GAP)


def draw_header(c: Canvas, g: Grid, m: dict) -> float:
    draw_title(c, g.w, m)
    if not m["columns"]:
        return HEAD_Y
    t, y = c.theme, HEAD_Y
    c.rect(g.x0, y, LABEL_W, HEAD_H, 16, t.white, t.tone("gray").border)
    c.text(g.x0 + LABEL_W / 2, y + 44, m["label"], 26, t.ink, 800, "label", LABEL_W - 20)
    for i, col in enumerate(m["columns"]):
        cx, color = g.col_x(i), t.tone(col["color"]).text
        c.rect(cx, y, g.col_w, HEAD_H, 16, t.white, color, 2.5)
        need = width(col["title"], 27, True) + (8 + width(col["note"], 21, True) if col["note"] else 0)
        if need > g.col_w - 20:
            c.issues.append(Issue("overflow", f"columns[{i + 1}]", f"欄標題估 {need:.0f}px，可用 {g.col_w - 20:.0f}px"))
        note = (
            f'<tspan font-size="21" font-weight="700" fill="{color}" dx="8">{escape(col["note"])}</tspan>'
            if col["note"]
            else ""
        )
        c.parts.append(
            f'<text x="{cx + g.col_w / 2:.1f}" y="{y + 45:.1f}" text-anchor="middle">'
            f'<tspan font-size="27" font-weight="800" fill="{t.ink}">{escape(col["title"])}</tspan>{note}</text>'
        )
    return y + HEAD_H + 22


def draw_band(c: Canvas, g: Grid, y: float, band: dict, idx: int) -> None:
    t, tone = c.theme, c.theme.tone(band["color"])
    ink, box_line = tone.text, tone.line
    x0 = g.x0
    draw_band_frame(c, x0, g.x1, y, ROW_H, band["color"], band["dashed"])
    lx, where = x0 + LABEL_W / 2, f"bands[{idx}]"
    label = [(band["name"], 29, ink, 800), (band["en"], 20, ink, 700), (band["note"], 17, t.mute, 600)]
    label = [line for line in label if line[0]]
    for (s, size, color, weight), ly in zip(label, LABEL_Y[len(label)], strict=True):
        c.text(lx, y + ly, s, size, color, weight, f"{where}.label", LABEL_W - 20)
    for col, boxes in enumerate(band["cells"]):
        if not boxes:
            continue
        cx = g.col_x(col)
        bw = (g.col_w - BOX_GAP * (len(boxes) - 1)) / len(boxes)
        by = y + (ROW_H - BOX_H) / 2
        for j, lines in enumerate(boxes):
            bx = cx + j * (bw + BOX_GAP)
            c.rect(bx, by, bw, BOX_H, 12, t.white, box_line, 2.5, BOX_DASH if band["dashed"] else None)
            colors = (t.ink, ink, t.mute)
            for k, (s, ly) in enumerate(zip(lines, LINE_Y[len(lines)], strict=True)):
                size, weight = LINE_STYLE[k]
                c.text(bx + bw / 2, by + ly, s, size, colors[k], weight, f"{where}.box", bw - 20)


def bridge_gap(band: dict) -> float:
    """有箭頭的說明框上下各多留空間，箭頭才不會被層帶框線吃掉。"""
    return BRIDGE_GAP + (ARROW_ROOM if band["bridge"]["arrow"] != "none" else 0)


def draw_bridge(c: Canvas, g: Grid, top: float, band: dict) -> None:
    """層間說明框：置於兩層間隙正中，虛線貫穿，可加方向箭頭（尖端頂到層帶邊緣）。"""
    tone = c.theme.tone(band["color"])
    border, ink = tone.border, tone.text
    text, arrow = band["bridge"]["text"], band["bridge"]["arrow"]
    span = ROW_GAP + bridge_gap(band)
    bottom, mid, cx = top + span, top + span / 2, g.w / 2
    c.parts.append(
        f'<line x1="{cx}" y1="{top}" x2="{cx}" y2="{bottom}" stroke="{border}" stroke-width="2" '
        f'stroke-dasharray="{BRIDGE_DASH}"/>'
    )
    for tip, sign in ((bottom, 1), (top, -1)):
        if arrow == "both" or (arrow == "down" and sign == 1) or (arrow == "up" and sign == -1):
            c.parts.append(
                f'<path d="M{cx - 8},{tip - 13 * sign} L{cx},{tip} L{cx + 8},{tip - 13 * sign} Z" fill="{ink}"/>'
            )
    pw = width(text, 19, True) + 56
    c.check("bridge", text, 19, True, g.w - 2 * MARGIN - 40)
    c.rect(cx - pw / 2, mid - 19, pw, 38, 19, c.theme.white, border)
    c.text(cx, mid + 7, text, 19, ink, 700)


def render(m: dict, theme: Theme) -> tuple[str, list[Issue], tuple[int, int]]:
    """從預設寬起放寬，取第一個放得下所有文字的寬；都放不下就回報最寬的那次。"""
    for w in canvas_widths(WIDTH):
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
        y += ROW_H + ROW_GAP
        if band["bridge"]:
            draw_bridge(c, g, y - ROW_GAP, band)
            y += bridge_gap(band)
    bottom = y - ROW_GAP
    h = draw_footer(c, g.w, bottom, m["footer"])
    return wrap_svg(c, g.w, h, m["title"]), c.issues, (g.w, h)
