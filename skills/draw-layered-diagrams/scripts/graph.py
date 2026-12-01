"""節點圖模式：層帶裡的節點照格線擺放，連線以直角折線接在節點邊上。

規格宣告結構（節點在哪一層、哪一列、哪幾欄，誰連到誰、接哪一邊）；版面由引擎算（見〈自動版面〉一節）：
畫布寬、長標題斷行、折線中段、回路深度、標籤位置與層內外的留白。擺不乾淨（線穿過方塊、標籤壓到東西、
兩條線疊在一起）就逐條列出並停下。無法避免的交叉在橫線上畫跳線弧，讀者才分得出兩條線沒有相接。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import pairwise
from xml.sax.saxutils import escape

from base import (
    HEAD_Y,
    INK,
    LABEL_GAP,
    LABEL_W,
    MARGIN,
    MUTE,
    PALETTE,
    Canvas,
    Issue,
    draw_band_frame,
    draw_footer,
    draw_title,
    is_text,
    width,
    wrap_svg,
)

GRID = 48
MAX_LINES, EXTRA_LINE_H = 6, 27
NODE_LINE_Y = {1: (42,), 2: (37, 66), 3: (36, 66, 93)}
# 節點內各行的字級與字重：標題、說明（灰）、accent 時最後一行改用節點色加粗
TITLE_STYLE, DETAIL_STYLE, ACCENT_STYLE = (22, 800), (17, 600), (17, 800)
# 旁註：每一行同字級，不分標題
CALLOUT_LINE_H, CALLOUT_PAD = 27, 22
GROUP_TITLE_H, GROUP_TITLE_SIZE = 48, 22
# 分隔線多占的高度；靠左對齊時文字離框的距離
DIVIDER_H, TEXT_INSET = 14, 28
# 側欄寬、側欄和層帶的間距（雙向箭頭要放得下）、層內標題版型的左右內距
RAIL_W, RAIL_GAP, OPEN_INSET = 260, 64, 26
# 條列面板：膠囊標題列高、每個條目的基本與最大行距
PANEL_HEAD_H, PANEL_ITEM_H, PANEL_ITEM_MAX, PANEL_TAIL = 82, 80, 96, 6
PANEL_PILL_SIZE, PANEL_HEAD_SIZE, PANEL_DETAIL_SIZE = 20, 18, 16
# 大型方向箭頭：身寬、頭寬、頭高
BLOCK_SHAFT, BLOCK_HEAD_W, BLOCK_HEAD_H = 32, 64, 46
ROW_GAP, BAND_PAD, BAND_GAP, BAND_MIN_H = 52, 24, 52, 132
NAME_SIZE, EN_SIZE, NOTE_SIZE = 28, 20, 17
SIDES = ("top", "bottom", "left", "right")
EDGE_INK, EDGE_PILL_LINE = "#2F3A4C", "#CBD2DC"
# 線寬、箭頭長、箭頭半寬
WEIGHTS = {"normal": (2.4, 13, 7), "thick": (6.0, 20, 11)}
# 群組框內距由最長的箭頭推得：從外面接到成員的箭頭要整支落在框線內，和框線之間還看得到一小段線身
GROUP_PAD = max(head for _, head, _ in WEIGHTS.values()) + 8
# 標籤和層框邊線至少隔這麼遠（壓在邊線上就分不出屬於哪一層）；建議的位移超過上限時改建議讓出空間
FRAME_GAP, FRAME_FIX_MAX = 4, 100
PILL_SIZE, PILL_LINE_H, PILL_PAD = 18, 24, 26
CORNER, HOP = 10, 9
DEPTH = 46

TOP_KEYS = {"title", "subtitle", "footer", "width", "grid", "labels", "rails", "bands", "edges"}
BAND_KEYS = {"id", "color", "name", "title_align", "en", "note", "dashed", "rows", "groups", "pad", "row_gap", "gap"}
NODE_KEYS = {"id", "at", "text", "color", "dashed", "strong", "accent", "accent_color", "callout", "divider", "fill", "align", "title_lines", "bullets", "block"}
EDGE_KEYS = {
    "from", "to", "label", "label_color", "style", "weight", "arrow", "color", "channel", "depth", "label_at", "shift"
}
GROUP_KEYS = {"id", "title", "wraps", "color", "dashed"}
RAIL_KEYS = {"id", "side", "bands", "color", "text", "title_lines"}


def is_graph(spec) -> bool:
    if not isinstance(spec, dict):
        return False
    bands = spec.get("bands")
    return "edges" in spec or (isinstance(bands, list) and any(isinstance(b, dict) and "rows" in b for b in bands))


# ---------- 規格 ----------


def _num(v, low: float, high: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high


def _unknown(raw: dict, known: set[str], where: str, issues: list[Issue]) -> None:
    for key in raw.keys() - known:
        issues.append(Issue("schema", f"{where}.{key}", f"不認得的鍵；可用：{', '.join(sorted(known))}"))


def _lines(v, most: int) -> list[str] | None:
    """字串或 1–most 行的字串清單。"""
    lines = [v] if isinstance(v, str) else v
    if isinstance(lines, list) and 1 <= len(lines) <= most and all(is_text(s) for s in lines):
        return [s.strip() for s in lines]
    return None


def _valid_id(v) -> bool:
    return is_text(v) and not any(ch in v for ch in ".@ ")


def _bullets(raw, where: str, issues: list[Issue]) -> list[tuple] | None:
    """條列面板的條目：[重點]、[重點, 說明] 或 [重點, 說明, 說明的色票]。"""
    ok = isinstance(raw, list) and 1 <= len(raw) <= 6
    out = []
    for item in raw if ok else []:
        parts = [item] if isinstance(item, str) else item
        good = isinstance(parts, list) and 1 <= len(parts) <= 3 and all(is_text(s) for s in parts)
        if not good or (len(parts) == 3 and parts[2] not in PALETTE):
            ok = False
            break
        out.append((parts[0], parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else None))
    if not ok:
        issues.append(Issue("schema", where, "要是 1–6 個條目：[重點, 說明?, 色票?]"))
        return None
    return out


def _rail(raw, where: str, count: int, issues: list[Issue]) -> dict | None:
    if not isinstance(raw, dict):
        issues.append(Issue("schema", where, "側欄要是對照表：{id, side, bands, text}"))
        return None
    _unknown(raw, RAIL_KEYS, where, issues)
    text = _lines(raw.get("text"), 8)
    span = raw.get("bands")
    title_lines = raw.get("title_lines")
    color = raw.get("color", "gray")
    ok = True
    for good, key, message in (
        (_valid_id(raw.get("id")), "id", "必填：不含空白、「.」與「@」的字串"),
        (raw.get("side") in ("left", "right"), "side", "只有：left, right"),
        (
            isinstance(span, list) and len(span) == 2 and all(isinstance(n, int) for n in span)
            and 1 <= span[0] <= span[1] <= count,
            "bands", f"要是 [起始層, 結束層]，層從 1 起、最多 {count}",
        ),
        (text is not None, "text", "必填：1–8 行字串"),
        (title_lines is None or isinstance(title_lines, int) and 1 <= title_lines <= len(text or [""]),
         "title_lines", "要是 1 到行數之間的整數"),
        (color in PALETTE, "color", f"色票只有：{', '.join(PALETTE)}"),
    ):
        if not good:
            issues.append(Issue("schema", f"{where}.{key}", message))
            ok = False
    if not ok:
        return None
    return {"id": raw["id"], "side": raw["side"], "bands": span, "color": color, "text": text, "title_lines": title_lines}


def _node(raw, where: str, grid: int, band_color: str, band_dashed: bool, issues: list[Issue]) -> dict | None:
    if not isinstance(raw, dict):
        issues.append(Issue("schema", where, "節點要是對照表：{id, at, text}"))
        return None
    _unknown(raw, NODE_KEYS, where, issues)
    ok = True
    if not _valid_id(raw.get("id")):
        issues.append(Issue("schema", f"{where}.id", "必填：不含空白、「.」與「@」的字串"))
        ok = False
    at = raw.get("at")
    if not (isinstance(at, list) and len(at) == 2 and _num(at[0], 1, grid + 1) and _num(at[1], 1, grid)):
        issues.append(Issue("schema", f"{where}.at", f"必填：[起始欄, 欄寬]，格線共 {grid} 欄、從 1 起"))
        ok = False
    elif at[0] + at[1] > grid + 1:
        issues.append(Issue("schema", f"{where}.at", f"超出格線：起始欄加欄寬最多 {grid + 1}"))
        ok = False
    block = raw.get("block")
    if block is not None:
        color = raw.get("color", band_color)
        if block not in ("down", "up"):
            issues.append(Issue("schema", f"{where}.block", "只有：down, up"))
            ok = False
        if "text" in raw or "bullets" in raw:
            issues.append(Issue("schema", f"{where}.block", "大型箭頭不放文字；說明寫在旁邊的節點"))
            ok = False
        if color not in PALETTE:
            issues.append(Issue("schema", f"{where}.color", f"色票只有：{', '.join(PALETTE)}"))
            ok = False
        return {"id": raw["id"], "at": raw["at"], "block": block, "color": color, "text": []} if ok else None
    bullets = _bullets(raw["bullets"], f"{where}.bullets", issues) if "bullets" in raw else []
    ok = ok and bullets is not None
    text = _lines(raw.get("text"), 1 if "bullets" in raw else MAX_LINES)
    if text is None:
        rule = "條列面板的 text 只放一行標題" if "bullets" in raw else f"必填：1–{MAX_LINES} 行字串，第一行是標題"
        issues.append(Issue("schema", f"{where}.text", rule))
        ok = False
    title_lines = raw.get("title_lines")
    if title_lines is not None and not (isinstance(title_lines, int) and 1 <= title_lines <= max(1, len(text or []))):
        issues.append(Issue("schema", f"{where}.title_lines", "要是 1 到行數之間的整數"))
        ok = False
    accent = raw.get("accent", False)
    if accent is True:
        accent = [len(text or [])]
    elif accent is False:
        accent = []
    elif not isinstance(accent, list):
        accent = [accent]
    if text and not all(isinstance(n, int) and 1 <= n <= len(text) for n in accent):
        issues.append(Issue("schema", f"{where}.accent", "要是 true、行號或行號清單（從 1 起，不超過行數）"))
        ok = False
    color = raw.get("color", band_color)
    if color not in PALETTE:
        issues.append(Issue("schema", f"{where}.color", f"色票只有：{', '.join(PALETTE)}"))
        ok = False
    for key in ("dashed", "strong", "callout"):
        if key in raw and not isinstance(raw[key], bool):
            issues.append(Issue("schema", f"{where}.{key}", "要是 true 或 false"))
    align_choices = ("left", "right") if "bullets" in raw else ("center", "left")
    for key, allowed in (("fill", ("white", "tint")), ("align", align_choices)):
        if key in raw and raw[key] not in allowed:
            issues.append(Issue("schema", f"{where}.{key}", f"只有：{', '.join(allowed)}"))
            ok = False
    if "accent_color" in raw and raw["accent_color"] not in PALETTE:
        issues.append(Issue("schema", f"{where}.accent_color", f"色票只有：{', '.join(PALETTE)}"))
        ok = False
    divider = raw.get("divider")
    if divider is not None and not (isinstance(divider, int) and text and 1 <= divider < len(text)):
        issues.append(Issue("schema", f"{where}.divider", "要是行號：分隔線畫在這一行下面（不能是最後一行）"))
        ok = False
    if not ok:
        return None
    return {
        "id": raw["id"],
        "at": at,
        "text": text,
        "block": None,
        "bullets": bullets or [],
        "title_lines": title_lines,
        "color": color,
        "dashed": bool(raw.get("dashed", band_dashed)),
        "strong": bool(raw.get("strong", False)),
        "accent": accent,
        "callout": bool(raw.get("callout", False)),
        "divider": divider,
        "fill": raw.get("fill", "tint" if raw.get("callout") else "white"),
        "align": raw.get("align", "left" if bullets else "center"),
        "accent_color": raw.get("accent_color", color),
    }


def _group(raw, where: str, members_here: set[str], band_color: str, issues: list[Issue]) -> dict | None:
    if not isinstance(raw, dict):
        issues.append(Issue("schema", where, "群組要是對照表：{id, title, wraps}"))
        return None
    _unknown(raw, GROUP_KEYS, where, issues)
    wraps = raw.get("wraps")
    color = raw.get("color", band_color)
    if not is_text(raw.get("id")) or not is_text(raw.get("title")):
        issues.append(Issue("schema", where, "群組要有 id 與 title"))
    elif not isinstance(wraps, list) or not wraps or not all(w in members_here for w in wraps):
        issues.append(Issue("schema", f"{where}.wraps", "要是同一層裡的節點 id 清單"))
    elif color not in PALETTE:
        issues.append(Issue("schema", f"{where}.color", f"色票只有：{', '.join(PALETTE)}"))
    else:
        return {"id": raw["id"], "title": raw["title"], "wraps": wraps, "color": color,
                "dashed": raw.get("dashed") is True}
    return None


def _port(v, where: str, ids: set[str], issues: list[Issue]) -> tuple[str, str | None, float | None] | None:
    """解析「節點」、「節點.邊」或「節點.邊@位置」。"""
    if not is_text(v):
        issues.append(Issue("schema", where, "必填：節點 id，可接 .top／.bottom／.left／.right 與 @0–1"))
        return None
    head, _, frac = v.partition("@")
    node, _, side = head.partition(".")
    t = None
    if frac:
        try:
            t = float(frac)
        except ValueError:
            t = -1.0
    if node not in ids:
        issues.append(Issue("schema", where, f"沒有這個節點：{node}"))
    elif side and side not in SIDES:
        issues.append(Issue("schema", where, f"邊只有：{', '.join(SIDES)}"))
    elif t is not None and (not side or not 0 <= t <= 1):
        issues.append(Issue("schema", where, "@ 後面是 0–1 的位置，且要先寫是哪一邊"))
    else:
        return node, side or None, t
    return None


def _edge(raw, where: str, ids: set[str], issues: list[Issue]) -> dict | None:
    if not isinstance(raw, dict):
        issues.append(Issue("schema", where, "每條連線要是對照表：{from, to}"))
        return None
    _unknown(raw, EDGE_KEYS, where, issues)
    start = _port(raw.get("from"), f"{where}.from", ids, issues)
    end = _port(raw.get("to"), f"{where}.to", ids, issues)
    ok = start is not None and end is not None
    if ok and start[0] == end[0]:
        issues.append(Issue("schema", f"{where}.to", "起點和終點不能是同一個節點"))
        ok = False
    choices = {"style": ("solid", "dashed"), "weight": tuple(WEIGHTS), "arrow": ("end", "both", "none")}
    for key, allowed in choices.items():
        if raw.get(key, allowed[0]) not in allowed:
            issues.append(Issue("schema", f"{where}.{key}", f"只有：{', '.join(allowed)}"))
            ok = False
    for key in ("color", "label_color"):
        if key in raw and raw[key] not in PALETTE:
            issues.append(Issue("schema", f"{where}.{key}", f"色票只有：{', '.join(PALETTE)}"))
            ok = False
    for key, low, high in (("channel", 0, 1), ("label_at", 0, 1), ("depth", 16, 400)):
        if key in raw and not _num(raw[key], low, high):
            issues.append(Issue("schema", f"{where}.{key}", f"要是 {low}–{high} 的數字"))
            ok = False
    shift = raw.get("shift")
    if shift is not None and not (isinstance(shift, list) and len(shift) == 2 and all(_num(v, -600, 600) for v in shift)):
        issues.append(Issue("schema", f"{where}.shift", "要是 [橫移, 縱移]（像素）"))
        ok = False
    label = None
    if "label" in raw:
        label = _lines(raw["label"], 3)
        if label is None:
            issues.append(Issue("schema", f"{where}.label", "要是字串或 1–3 行字串清單"))
            ok = False
    if not ok:
        return None
    return {
        "from": start,
        "to": end,
        "label": label,
        "dashed": raw.get("style") == "dashed",
        "weight": raw.get("weight", "normal"),
        "arrow": raw.get("arrow", "end"),
        "color": raw.get("color"),
        "label_color": raw.get("label_color", raw.get("color")),
        # 下列四個是覆寫：省略（None）時由引擎決定中段、回路深度與標籤位置
        "channel": raw.get("channel"),
        "depth": raw.get("depth"),
        "label_at": raw.get("label_at"),
        "shift": shift,
        "where": where,
    }


def validate(spec: dict) -> tuple[dict, list[Issue]]:
    issues: list[Issue] = []
    _unknown(spec, TOP_KEYS, "(root)", issues)
    if not is_text(spec.get("title")):
        issues.append(Issue("schema", "title", "必填：圖的標題"))
    for key in ("subtitle", "footer"):
        if key in spec and not is_text(spec[key]):
            issues.append(Issue("schema", key, "要是非空字串"))
    w = spec.get("width")
    if w is not None and (not isinstance(w, int) or not 1200 <= w <= 4000):
        issues.append(Issue("schema", "width", "要是 1200–4000 的整數（畫布寬，像素；PNG 再乘倍率）"))
        w = None
    grid = spec.get("grid", GRID)
    if not isinstance(grid, int) or not 6 <= grid <= 96:
        issues.append(Issue("schema", "grid", "要是 6–96 的整數"))
        grid = GRID

    labels = spec.get("labels", "side")
    if labels not in ("side", "top"):
        issues.append(Issue("schema", "labels", "只有：side（左側層名面板）, top（層名寫在層內上方）"))
        labels = "side"

    bands, ids = [], set()
    raw_bands = spec.get("bands")
    if not isinstance(raw_bands, list) or not raw_bands:
        issues.append(Issue("schema", "bands", "必填：至少一層"))
        raw_bands = []
    for i, band in enumerate(raw_bands, 1):
        where = f"bands[{i}]"
        if not isinstance(band, dict):
            issues.append(Issue("schema", where, "每層要是對照表"))
            continue
        _unknown(band, BAND_KEYS, where, issues)
        color = band.get("color")
        if color not in PALETTE:
            issues.append(Issue("schema", f"{where}.color", f"必填，色票只有：{', '.join(PALETTE)}"))
            color = "gray"
        name = _lines(band.get("name"), 2)
        if name is None and (labels == "side" or "name" in band):
            issues.append(Issue("schema", f"{where}.name", "必填：層名（字串或 2 行清單）"))
        if band.get("title_align", "left") not in ("left", "center"):
            issues.append(Issue("schema", f"{where}.title_align", "只有：left, center"))
        if "title_align" in band and labels != "top":
            issues.append(Issue("schema", f"{where}.title_align", "只在 labels: top 時有效"))
        band_id = band.get("id")
        if band_id is not None:
            if not _valid_id(band_id) or band_id in ids:
                issues.append(Issue("schema", f"{where}.id", "要是全圖唯一、不含空白、「.」與「@」的字串"))
            else:
                ids.add(band_id)
        en = _lines(band["en"], 2) if "en" in band else []
        if en is None:
            issues.append(Issue("schema", f"{where}.en", "要是字串或 2 行清單"))
        if "note" in band and not is_text(band["note"]):
            issues.append(Issue("schema", f"{where}.note", "要是非空字串"))
        pad = band.get("pad")
        if pad is not None and not (isinstance(pad, list) and len(pad) == 2 and all(_num(v, 8, 400) for v in pad)):
            issues.append(Issue("schema", f"{where}.pad", "要是 [上留白, 下留白]（8–400 像素）"))
            pad = None
        for key in ("row_gap", "gap"):
            if key in band and not _num(band[key], 8, 400):
                issues.append(Issue("schema", f"{where}.{key}", "要是 8–400 的數字"))
        rows = []
        raw_rows = band.get("rows")
        if not isinstance(raw_rows, list) or not raw_rows:
            issues.append(Issue("schema", f"{where}.rows", "節點圖模式的每一層都要有 rows"))
            raw_rows = []
        for r, raw_row in enumerate(raw_rows, 1):
            if not isinstance(raw_row, list) or not raw_row:
                issues.append(Issue("schema", f"{where}.rows[{r}]", "每一列是節點清單"))
                continue
            row = []
            for j, raw_node in enumerate(raw_row, 1):
                at_where = f"{where}.rows[{r}][{j}]"
                node = _node(raw_node, at_where, grid, color, band.get("dashed") is True, issues)
                if node is None:
                    continue
                if node["id"] in ids:
                    issues.append(Issue("schema", f"{at_where}.id", f"id 重複：{node['id']}"))
                ids.add(node["id"])
                row.append(node)
            rows.append(row)
        groups = []
        members_here = {n["id"] for row in rows for n in row}
        raw_groups = band.get("groups", [])
        if not isinstance(raw_groups, list):
            issues.append(Issue("schema", f"{where}.groups", "要是群組清單"))
            raw_groups = []
        for j, raw_group in enumerate(raw_groups, 1):
            group = _group(raw_group, f"{where}.groups[{j}]", members_here, color, issues)
            if group:
                if group["id"] in ids:
                    issues.append(Issue("schema", f"{where}.groups[{j}].id", f"id 重複：{group['id']}"))
                ids.add(group["id"])
                groups.append(group)
        bands.append(
            {
                "id": band_id,
                "color": color,
                "name": name or ([""] if labels == "side" else []),
                "title_align": band.get("title_align", "left"),
                "en": en or [],
                "note": band.get("note", ""),
                "dashed": band.get("dashed") is True,
                "rows": rows,
                "groups": groups,
                # 覆寫：省略（None）時由引擎依層內與層間要放的東西算出
                "pad": pad,
                "row_gap": band.get("row_gap"),
                "gap": band.get("gap"),
            }
        )

    rails = []
    raw_rails = spec.get("rails", [])
    if not isinstance(raw_rails, list):
        issues.append(Issue("schema", "rails", "要是側欄清單"))
        raw_rails = []
    for i, raw_rail in enumerate(raw_rails, 1):
        rail = _rail(raw_rail, f"rails[{i}]", len(bands), issues)
        if rail:
            if rail["id"] in ids:
                issues.append(Issue("schema", f"rails[{i}].id", f"id 重複：{rail['id']}"))
            ids.add(rail["id"])
            rails.append(rail)

    raw_edges = spec.get("edges", [])
    if not isinstance(raw_edges, list):
        issues.append(Issue("schema", "edges", "要是連線清單"))
        raw_edges = []
    edges = [_edge(e, f"edges[{i}]", ids, issues) for i, e in enumerate(raw_edges, 1)]
    model = {
        "title": spec.get("title", ""),
        "subtitle": spec.get("subtitle", ""),
        "footer": spec.get("footer", ""),
        "width": w,
        "grid": grid,
        "labels": labels,
        "rails": rails,
        "bands": bands,
        "edges": [e for e in edges if e],
    }
    return model, issues


# ---------- 幾何 ----------


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def hits(self, other: Box, gap: float = 0.0) -> bool:
        return (
            self.x < other.x + other.w + gap
            and other.x < self.x + self.w + gap
            and self.y < other.y + other.h + gap
            and other.y < self.y + self.h + gap
        )

    def crossed_by(self, p, q, gap: float) -> bool:
        """水平或垂直線段是否進到「外擴 gap」的方框內部（gap 為負代表內縮）。"""
        left, right = self.x - gap, self.x + self.w + gap
        top, bottom = self.y - gap, self.y + self.h + gap
        (ax, ay), (bx, by) = p, q
        return min(ax, bx) < right and max(ax, bx) > left and min(ay, by) < bottom and max(ay, by) > top

    def port(self, side: str, t: float) -> tuple[float, float]:
        if side in ("top", "bottom"):
            return self.x + self.w * t, self.y if side == "top" else self.y + self.h
        return self.x if side == "left" else self.x + self.w, self.y + self.h * t


def _auto_sides(a: Box, b: Box) -> tuple[str, str]:
    # 上下有重疊、左右分開就是左右相接；群組外框因為有標題，中心不會和同列節點同高
    level = min(a.y + a.h, b.y + b.h) - max(a.y, b.y) > min(a.h, b.h) / 2
    if level and (a.x + a.w < b.x or b.x + b.w < a.x):
        return ("right", "left") if a.cx < b.cx else ("left", "right")
    return ("bottom", "top") if a.cy < b.cy else ("top", "bottom")


def plan(edge: dict, boxes: dict[str, Box]) -> tuple[str, tuple, tuple, object]:
    """解析兩端接在哪一點，回傳走法：straight（一段）、corner（轉一次彎）、z（三段，中段位置待定）、
    loop（ㄩ字回路，深度待定），以及待定那一段的方向資訊。"""
    (a_id, a_side, a_t), (b_id, b_side, b_t) = edge["from"], edge["to"]
    a, b = boxes[a_id], boxes[b_id]
    auto_a, auto_b = _auto_sides(a, b)
    a_side, b_side = a_side or auto_a, b_side or auto_b
    vertical_a, vertical_b = a_side in ("top", "bottom"), b_side in ("top", "bottom")
    start = a.port(a_side, 0.5 if a_t is None else a_t)
    end = b.port(b_side, 0.5 if b_t is None else b_t)

    if vertical_a == vertical_b and a_side != b_side:
        # 能拉直就拉直：沒指定位置的那一端移到另一端正對面
        axis = 0 if vertical_a else 1
        lo_a, len_a = (a.x, a.w) if vertical_a else (a.y, a.h)
        lo_b, len_b = (b.x, b.w) if vertical_a else (b.y, b.h)
        inset = 18
        target = None
        if a_t is None and b_t is None:
            low, high = max(lo_a, lo_b) + inset, min(lo_a + len_a, lo_b + len_b) - inset
            if low <= high:
                target = (max(lo_a, lo_b) + min(lo_a + len_a, lo_b + len_b)) / 2
        elif a_t is None and lo_a + inset <= end[axis] <= lo_a + len_a - inset:
            target = end[axis]
        elif b_t is None and lo_b + inset <= start[axis] <= lo_b + len_b - inset:
            target = start[axis]
        if target is not None:
            start = (target, start[1]) if vertical_a else (start[0], target)
            end = (target, end[1]) if vertical_a else (end[0], target)
        if abs(start[axis] - end[axis]) < 0.5:
            return "straight", start, end, None
        return "z", start, end, vertical_a

    if a_side == b_side:
        sign = 1 if a_side in ("bottom", "right") else -1
        return "loop", start, end, (sign, vertical_a)
    return "corner", start, end, vertical_a


def shape(kind: str, start, end, info, value: float | None) -> list[tuple[float, float]]:
    """依走法畫出折線頂點；z 的 value 是中段的絕對座標，loop 的 value 是往外凸出的深度。"""
    if kind == "straight":
        return [start, end]
    if kind == "corner":
        return [start, (start[0], end[1]) if info else (end[0], start[1]), end]
    if kind == "z":
        if info:
            return [start, (start[0], value), (end[0], value), end]
        return [start, (value, start[1]), (value, end[1]), end]
    sign, vertical = info
    axis = 1 if vertical else 0
    far = (max if sign == 1 else min)(start[axis], end[axis]) + sign * value
    if vertical:
        return [start, (start[0], far), (end[0], far), end]
    return [start, (far, start[1]), (far, end[1]), end]


def route(edge: dict, boxes: dict[str, Box]) -> list[tuple[float, float]]:
    """照規格的覆寫值（或預設值）走線：相對的兩邊走一或三段，相鄰的兩邊轉一次彎，同一邊繞成ㄩ字形。"""
    kind, start, end, info = plan(edge, boxes)
    value = None
    if kind == "z":
        axis = 1 if info else 0
        channel = 0.5 if edge["channel"] is None else edge["channel"]
        value = start[axis] + (end[axis] - start[axis]) * channel
    elif kind == "loop":
        value = DEPTH if edge["depth"] is None else edge["depth"]
    return shape(kind, start, end, info, value)


def _segments(points):
    return list(pairwise(points))


def _length(p, q) -> float:
    return abs(p[0] - q[0]) + abs(p[1] - q[1])


def _horizontal(p, q) -> bool:
    return abs(p[1] - q[1]) < 0.5


def pill_size(edge: dict) -> tuple[float, float]:
    return max(width(s, PILL_SIZE, True) for s in edge["label"]) + PILL_PAD, len(edge["label"]) * PILL_LINE_H + 10


def at_length(points, along: float) -> tuple[float, float]:
    """沿折線走 along 像素後的位置。"""
    for p, q in _segments(points):
        size = _length(p, q)
        if along <= size:
            f = along / size if size else 0
            return p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f
        along -= size
    return points[-1]


def default_spot(points) -> float:
    """沒有覆寫時的起點偏好：最長那一段的中點（以沿線距離表示）。"""
    best, offset, spot = -1.0, 0.0, 0.0
    for p, q in _segments(points):
        size = _length(p, q)
        if size > best:
            best, spot = size, offset + size / 2
        offset += size
    return spot


def pill_box(edge: dict, points) -> Box:
    """照覆寫放標籤：label_at 是整條線的比例位置（省略時用最長那一段的中點），shift 再平移。"""
    total = sum(_length(*s) for s in _segments(points))
    along = default_spot(points) if edge["label_at"] is None else edge["label_at"] * total
    x, y = at_length(points, along)
    w, h = pill_size(edge)
    sx, sy = edge["shift"] or (0, 0)
    return Box(x + sx - w / 2, y + sy - h / 2, w, h)


def _same_port(a: dict, pa, b: dict, pb) -> bool:
    """兩條線從同一點出發或進到同一點：分岔與匯流，允許共用線段。"""
    ends_a, ends_b = (pa[0], pa[-1]), (pb[0], pb[-1])
    return any(_length(p, q) < 1 for p in ends_a for q in ends_b)


def _overlap_length(p, q, r, s) -> float:
    """兩條平行線段幾乎重疊時的重疊長度。"""
    for axis, other in ((0, 1), (1, 0)):
        if abs(p[other] - q[other]) < 0.5 and abs(r[other] - s[other]) < 0.5 and abs(p[other] - r[other]) < 6:
            return min(max(p[axis], q[axis]), max(r[axis], s[axis])) - max(min(p[axis], q[axis]), min(r[axis], s[axis]))
    return 0.0


def _tips(edge: dict, points) -> list:
    """每個箭頭給「進到箭尖的那一段」：(起點, 箭尖)。"""
    ends = [points[-2:]] if edge["arrow"] != "none" else []
    return ends + ([points[1::-1]] if edge["arrow"] == "both" else [])


def _head_box(edge: dict, tail, tip) -> Box:
    """箭頭三角形的外框。"""
    _, size, half = WEIGHTS[edge["weight"]]
    ux, uy = _unit(tail, tip)
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    xs, ys = (tip[0], bx - uy * half, bx + uy * half), (tip[1], by + ux * half, by - ux * half)
    return Box(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def _clear_of_frame(pill: Box, frame: Box, gap: float = FRAME_GAP) -> bool:
    """整個在層框內或整個在層框外，兩者都離邊線至少 gap（守門用 FRAME_GAP）。"""
    inside = (
        pill.x >= frame.x + gap
        and pill.x + pill.w <= frame.x + frame.w - gap
        and pill.y >= frame.y + gap
        and pill.y + pill.h <= frame.y + frame.h - gap
    )
    return inside or not pill.hits(frame, gap)


def _frame_fix(edge: dict, pill: Box, frames: list[Box]) -> str:
    """只看層框時，能讓標籤離開所有邊線的最小 shift；和其他東西壓疊仍由別條守門回報。"""
    if edge["label_at"] is None and edge["shift"] is None:
        return "引擎找不到不壓線的位置：拉開兩端節點（at）、換接點（@），或把標籤拆成多行"
    moves = []
    for f in frames:
        for y in (f.y, f.y + f.h):
            moves += [(0, math.floor(y - FRAME_GAP - pill.y - pill.h)), (0, math.ceil(y + FRAME_GAP - pill.y))]
        for x in (f.x, f.x + f.w):
            moves += [(math.floor(x - FRAME_GAP - pill.x - pill.w), 0), (math.ceil(x + FRAME_GAP - pill.x), 0)]
    for dx, dy in sorted(moves, key=lambda move: abs(move[0]) + abs(move[1])):
        if abs(dx) + abs(dy) > FRAME_FIX_MAX:
            break
        if all(_clear_of_frame(Box(pill.x + dx, pill.y + dy, pill.w, pill.h), f) for f in frames):
            sx, sy = edge["shift"] or (0, 0)
            return f"改成 shift: [{sx + dx:g}, {sy + dy:g}] 可離開邊線，或刪掉 label_at、shift 交給引擎"
    return "刪掉 label_at、shift 交給引擎，或加大 gap、pad"


def _label_fix(edge: dict) -> str:
    if edge["label_at"] is None and edge["shift"] is None:
        return "拉開兩端節點（at）、換接點（@），或把標籤拆成多行"
    return "刪掉 label_at、shift 交給引擎找位置，或拉開兩端節點"


def lint(
    m: dict, boxes: dict[str, Box], members: dict, paths: list, pills: list, panel_right: float, area: Box,
    frames: list[Box],
) -> list[Issue]:
    """版面守門：任何一條不過就不出圖。members 是「群組 id → 成員 id」，群組和自己的成員不算重疊；
    area 是層帶區域，連線與標籤不能跑出去；frames 是由上而下的層框。自動版面找位置用的是同一套規則。"""
    issues: list[Issue] = []
    names = list(boxes)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if b not in members.get(a, ()) and a not in members.get(b, ()) and boxes[a].hits(boxes[b], 8):
                issues.append(Issue("layout", a, f"節點和 {b} 重疊或間距不到 8px：調整 at"))
    for edge, points in zip(m["edges"], paths, strict=True):
        where, ends = edge["where"], (edge["from"][0], edge["to"][0])
        for p, q in _segments(points):
            for name, box in boxes.items():
                # 連到群組成員的線本來就要穿過群組外框
                if name not in ends and set(ends) & set(members.get(name, ())):
                    continue
                if box.crossed_by(p, q, -2 if name in ends else 5):
                    issues.append(Issue("layout", where, f"連線穿過或貼到節點 {name}：改接別邊、調 @，或移動節點"))
            if min(p[0], q[0]) < panel_right + 4:
                issues.append(Issue("layout", where, "連線進到左側層名面板"))
            if min(p[1], q[1]) < area.y or max(p[1], q[1]) > area.y + area.h:
                issues.append(Issue("layout", where, "連線跑出層帶區域（會壓到標題或結論）：刪掉固定的 pad、depth 交給引擎"))
        _, head, _ = WEIGHTS[edge["weight"]]
        if any(_length(p, q) < head + 5 for p, q in _tips(edge, points)):
            issues.append(Issue("layout", where, "箭頭前的線段太短：拉開兩端節點，或刪掉固定的 channel、depth、間距"))
    for i, (ea, pa) in enumerate(zip(m["edges"], paths, strict=True)):
        for eb, pb in list(zip(m["edges"], paths, strict=True))[i + 1 :]:
            twins = {(round(p[0]), round(p[1])) for p in (pa[0], pa[-1])} == {(round(p[0]), round(p[1])) for p in (pb[0], pb[-1])}
            if twins and any(_overlap_length(p, q, r, s) > 6 for p, q in _segments(pa) for r, s in _segments(pb)):
                issues.append(Issue("layout", eb["where"], f"和 {ea['where']} 兩端接在同一點、整條疊成一條線：改用 arrow: both，或用 @ 錯開接點"))
                continue
            if _same_port(ea, pa, eb, pb):
                continue
            if any(_overlap_length(p, q, r, s) > 6 for p, q in _segments(pa) for r, s in _segments(pb)):
                issues.append(Issue("layout", eb["where"], f"和 {ea['where']} 有一段疊在一起：錯開 @，或刪掉固定的 channel、depth"))
    labelled = [(i, pill) for i, pill in enumerate(pills) if pill]
    for n, (i, pill) in enumerate(labelled):
        edge = m["edges"][i]
        where, text = edge["where"], "／".join(edge["label"])
        for name, box in boxes.items():
            if pill.hits(box, 3):
                issues.append(Issue("layout", where, f"標籤「{text}」壓到節點 {name}：{_label_fix(edge)}"))
        if not _inside(pill, panel_right, area):
            issues.append(Issue("layout", where, f"標籤「{text}」超出可用範圍"))
        for j, other in labelled[n + 1 :]:
            if pill.hits(other, 4):
                issues.append(Issue("layout", where, f"標籤「{text}」和 {m['edges'][j]['where']} 的標籤重疊"))
        for n_frame, frame in enumerate(frames, 1):
            if not _clear_of_frame(pill, frame):
                fix = _frame_fix(edge, pill, frames)
                issues.append(Issue("layout", where, f"標籤「{text}」壓到第 {n_frame} 層的層框邊線：{fix}"))
                break
        for j, points in enumerate(paths):
            other = m["edges"][j]
            if any(pill.hits(_head_box(other, tail, tip), 2) for tail, tip in _tips(other, points)):
                whose = "自己" if j == i else f" {other['where']} "
                issues.append(Issue("layout", where, f"標籤「{text}」蓋住{whose}的箭頭：{_label_fix(edge)}"))
                continue
            if j == i or _same_port(m["edges"][i], paths[i], other, points):
                continue
            if any(pill.crossed_by(p, q, 2) for p, q in _segments(points)):
                issues.append(Issue("layout", where, f"標籤「{text}」壓到 {other['where']} 的線"))
    return issues


def _inside(pill: Box, panel_right: float, area: Box) -> bool:
    return (
        pill.x >= panel_right + 4 and pill.x + pill.w <= area.w and pill.y >= area.y and pill.y + pill.h <= area.y + area.h
    )


def crossings(edges: list, paths: list) -> list[list[tuple[float, float]]]:
    """每條線的橫段上，要畫跳線弧的點。"""
    hops: list[list[tuple[float, float]]] = [[] for _ in paths]
    for i, pa in enumerate(paths):
        for p, q in _segments(pa):
            if not _horizontal(p, q):
                continue
            for j, pb in enumerate(paths):
                if i == j or _same_port(edges[i], pa, edges[j], pb):
                    continue
                for r, s in _segments(pb):
                    if _horizontal(r, s):
                        continue
                    x, y = r[0], p[1]
                    if min(p[0], q[0]) + HOP + 2 < x < max(p[0], q[0]) - HOP - 2 and min(r[1], s[1]) < y < max(r[1], s[1]):
                        hops[i].append((x, y))
    return hops


# ---------- 繪圖 ----------


def _unit(p, q) -> tuple[float, float]:
    size = _length(p, q) or 1
    return (q[0] - p[0]) / size, (q[1] - p[1]) / size


def path_data(points, hops) -> str:
    """圓角折線；橫段上的 hops 畫成向上拱的半圓。"""
    d = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for k, (p, q) in enumerate(_segments(points)):
        ux, uy = _unit(p, q)
        if _horizontal(p, q):
            for x, y in sorted((h for h in hops if abs(h[1] - p[1]) < 0.5), reverse=ux < 0):
                if min(p[0], q[0]) < x < max(p[0], q[0]):
                    sweep = 1 if ux > 0 else 0
                    d.append(f"L{x - ux * HOP:.1f},{y:.1f} A{HOP},{HOP} 0 0 {sweep} {x + ux * HOP:.1f},{y:.1f}")
        if k + 2 < len(points):
            after = points[k + 2]
            radius = min(CORNER, _length(p, q) / 2, _length(q, after) / 2)
            vx, vy = _unit(q, after)
            d.append(f"L{q[0] - ux * radius:.1f},{q[1] - uy * radius:.1f}")
            d.append(f"Q{q[0]:.1f},{q[1]:.1f} {q[0] + vx * radius:.1f},{q[1] + vy * radius:.1f}")
        else:
            d.append(f"L{q[0]:.1f},{q[1]:.1f}")
    return " ".join(d)


def _arrow_head(c: Canvas, tail, tip, color: str, weight: str) -> None:
    _, size, half = WEIGHTS[weight]
    ux, uy = _unit(tail, tip)
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    c.parts.append(
        f'<path d="M{bx - uy * half:.1f},{by + ux * half:.1f} L{tip[0]:.1f},{tip[1]:.1f} '
        f'L{bx + uy * half:.1f},{by - ux * half:.1f} Z" fill="{color}"/>'
    )


def draw_edge(c: Canvas, edge: dict, points, hops) -> None:
    color = PALETTE[edge["color"]][3] if edge["color"] else EDGE_INK
    stroke, size, _ = WEIGHTS[edge["weight"]]
    shaft = list(points)
    # 線身縮到箭頭底部，粗線的方頭才不會從箭尖冒出來
    heads = []
    if edge["arrow"] != "none":
        heads.append((points[-2], points[-1]))
        ux, uy = _unit(points[-2], points[-1])
        shaft[-1] = (points[-1][0] - ux * (size - 2), points[-1][1] - uy * (size - 2))
    if edge["arrow"] == "both":
        heads.append((points[1], points[0]))
        ux, uy = _unit(points[1], points[0])
        shaft[0] = (points[0][0] - ux * (size - 2), points[0][1] - uy * (size - 2))
    dash = ""
    if edge["dashed"]:
        dash = ' stroke-dasharray="9 6"'
        # 虛線從終點起算，匯流到同一點的線在共用段上節奏才會對齊，不會疊成一條實線
        shaft.reverse()
    c.parts.append(
        f'<path d="{path_data(shaft, hops)}" fill="none" stroke="{color}" stroke-width="{stroke}"{dash}/>'
    )
    for tail, tip in heads:
        _arrow_head(c, tail, tip, color, edge["weight"])


def draw_pill(c: Canvas, edge: dict, box: Box) -> None:
    tone = edge["label_color"]
    ink = PALETTE[tone][3] if tone else EDGE_INK
    line = PALETTE[tone][2] if tone else EDGE_PILL_LINE
    c.rect(box.x, box.y, box.w, box.h, min(17, box.h / 2), "#FFFFFF", line)
    for k, s in enumerate(edge["label"]):
        c.text(box.cx, box.y + 23 + k * PILL_LINE_H, s, PILL_SIZE, ink, 700)


def node_height(node: dict) -> int:
    if node["block"]:
        return 0  # 箭頭跟著同列其他節點的高度
    if node["bullets"]:
        return PANEL_HEAD_H + PANEL_ITEM_H * len(node["bullets"]) + PANEL_TAIL
    count = len(node["text"])
    extra = DIVIDER_H if node["divider"] else 0
    if node["callout"]:
        return count * CALLOUT_LINE_H + CALLOUT_PAD + extra
    return {1: 68, 2: 88}.get(count, 110 + (count - 3) * EXTRA_LINE_H) + extra


def _line_ys(node: dict) -> list[float]:
    """各行相對於內容頂端的基線；分隔線以下的行往下讓出 DIVIDER_H。"""
    count = len(node["text"])
    if node["callout"]:
        ys = [CALLOUT_PAD / 2 + k * CALLOUT_LINE_H + 19 for k in range(count)]
    else:
        ys = list(NODE_LINE_Y.get(count) or NODE_LINE_Y[3] + tuple(
            NODE_LINE_Y[3][-1] + EXTRA_LINE_H * n for n in range(1, count - 2)
        ))
    return [y + DIVIDER_H if node["divider"] and k >= node["divider"] else y for k, y in enumerate(ys)]


def _text_at(c: Canvas, x: float, y: float, s: str, size: int, weight: int, color: str, where: str, room: float,
             anchor: str) -> None:
    """靠左或靠右對齊的一行字。"""
    c.check(where, s, size, weight >= 600, room)
    c.parts.append(
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{color}" '
        f'text-anchor="{anchor}">{escape(s)}</text>'
    )


def draw_panel(c: Canvas, node: dict, box: Box) -> None:
    """條列面板：膠囊標題加數個「● 重點／說明」條目，整體靠左或靠右。"""
    _, label_fill, soft, ink, _ = PALETTE[node["color"]]
    c.rect(box.x, box.y, box.w, box.h, 18, "#FFFFFF", soft, 3)
    right = node["align"] == "right"
    edge = box.x + box.w - 22 if right else box.x + 22
    title, name = node["text"][0], node["id"]
    pill_w = min(box.w - 36, width(title, PANEL_PILL_SIZE, True) + 52)
    c.check(name, title, PANEL_PILL_SIZE, True, box.w - 36 - 30)
    px = box.x + box.w - 18 - pill_w if right else box.x + 18
    c.rect(px, box.y + 18, pill_w, 44, 22, label_fill, ink, 2)
    c.text(px + pill_w / 2, box.y + 47, title, PANEL_PILL_SIZE, ink, 800)
    pitch = min(PANEL_ITEM_MAX, (box.h - PANEL_HEAD_H - PANEL_TAIL) / len(node["bullets"]))
    anchor, room = "end" if right else "start", box.w - 44
    for k, (head, detail, tone) in enumerate(node["bullets"]):
        top = box.y + PANEL_HEAD_H + k * pitch
        _text_at(c, edge, top + 28, f"● {head}", PANEL_HEAD_SIZE, 800, INK, name, room, anchor)
        if detail:
            color = PALETTE[tone][3] if tone else MUTE
            _text_at(c, edge, top + 57, detail, PANEL_DETAIL_SIZE, 700 if tone else 600, color, name, room, anchor)


def draw_block(c: Canvas, node: dict, box: Box) -> None:
    """大型方向箭頭：表達一整段資料流的方向。"""
    label_fill, ink = PALETTE[node["color"]][1], PALETTE[node["color"]][3]
    cx, top, bottom = box.cx, box.y, box.y + box.h
    s, h, d = BLOCK_SHAFT / 2, BLOCK_HEAD_W / 2, BLOCK_HEAD_H
    if node["block"] == "down":
        points = [(cx - s, top), (cx + s, top), (cx + s, bottom - d), (cx + h, bottom - d), (cx, bottom),
                  (cx - h, bottom - d), (cx - s, bottom - d)]
    else:
        points = [(cx, top), (cx + h, top + d), (cx + s, top + d), (cx + s, bottom), (cx - s, bottom),
                  (cx - s, top + d), (cx - h, top + d)]
    path = " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    c.parts.append(f'<path d="M{path} Z" fill="{label_fill}" stroke="{ink}" stroke-width="3" stroke-linejoin="round"/>')


def draw_rail(c: Canvas, rail: dict, box: Box) -> None:
    """跨多層的側欄：淡色直欄，中央一張白卡寫它是誰。"""
    fill, _, soft, _, line = PALETTE[rail["color"]]
    c.rect(box.x, box.y, box.w, box.h, 18, fill, line, 2.5)
    sizes = [(TITLE_STYLE, 36) if k < rail["title_lines"] else (DETAIL_STYLE, 30) for k in range(len(rail["text"]))]
    card_h = sum(step for _, step in sizes) + 44
    cx, cy, cw = box.x + 20, box.cy - card_h / 2, box.w - 40
    c.rect(cx, cy, cw, card_h, 14, "#FFFFFF", soft, 2)
    y = cy + 22
    for k, (s, ((size, weight), step)) in enumerate(zip(rail["text"], sizes, strict=True)):
        if k == rail["title_lines"]:
            y += 6
        c.text(box.cx, y + step * 0.72, s, size, INK if k < rail["title_lines"] else MUTE, weight, rail["id"], cw - 14)
        y += step


def draw_node(c: Canvas, node: dict, box: Box) -> None:
    if node["block"]:
        draw_block(c, node, box)
        return
    if node["bullets"]:
        draw_panel(c, node, box)
        return
    fill, _, soft, ink, line = PALETTE[node["color"]]
    strong_ink = PALETTE[node["accent_color"]][3]
    dash = "8 6" if node["dashed"] else None
    background = fill if node["fill"] == "tint" else "#FFFFFF"
    if node["callout"]:
        c.rect(box.x, box.y, box.w, box.h, 14, background, soft, 2, dash)
    else:
        stroke = ink if node["strong"] else line
        c.rect(box.x, box.y, box.w, box.h, 12, background, stroke, 3.2 if node["strong"] else 2.5, dash)
    offset = box.y + (box.h - node_height(node)) / 2
    ys = _line_ys(node)
    if node["divider"]:
        # 分隔線置中於上下兩行之間
        gap_y = offset + (ys[node["divider"] - 1] + ys[node["divider"]]) / 2 - 5
        c.parts.append(
            f'<line x1="{box.x + 36:.1f}" y1="{gap_y:.1f}" x2="{box.x + box.w - 36:.1f}" y2="{gap_y:.1f}" '
            f'stroke="{soft}" stroke-width="1.5"/>'
        )
    left = node["align"] == "left"
    for k, (s, ly) in enumerate(zip(node["text"], ys, strict=True)):
        accented = k + 1 in node["accent"]
        if node["callout"]:
            (size, weight), color = (DETAIL_STYLE[0], 700), strong_ink if accented else INK
        elif k < node["title_lines"]:
            (size, weight), color = TITLE_STYLE, strong_ink if accented else INK
        elif accented:
            (size, weight), color = ACCENT_STYLE, strong_ink
        else:
            (size, weight), color = DETAIL_STYLE, MUTE
        if left:
            c.check(node["id"], s, size, True, box.w - TEXT_INSET - 14)
            c.parts.append(
                f'<text x="{box.x + TEXT_INSET:.1f}" y="{offset + ly:.1f}" font-size="{size}" '
                f'font-weight="{weight}" fill="{color}">{escape(s)}</text>'
            )
        else:
            c.text(box.cx, offset + ly, s, size, color, weight, node["id"], box.w - 20)


def group_box(group: dict, boxes: dict[str, Box]) -> Box:
    inner = [boxes[name] for name in group["wraps"]]
    left, right = min(b.x for b in inner), max(b.x + b.w for b in inner)
    top, bottom = min(b.y for b in inner), max(b.y + b.h for b in inner)
    return Box(left - GROUP_PAD, top - GROUP_TITLE_H, right - left + 2 * GROUP_PAD, bottom - top + GROUP_TITLE_H + GROUP_PAD)


def draw_group(c: Canvas, group: dict, box: Box) -> None:
    line = PALETTE[group["color"]][4]
    c.rect(box.x, box.y, box.w, box.h, 14, "#FFFFFF", line, 3, "8 6" if group["dashed"] else None)
    c.text(box.cx, box.y + 31, group["title"], GROUP_TITLE_SIZE, INK, 800, group["id"], box.w - 20)


def _label_lines(band: dict) -> list[tuple[str, int, str, int, int]]:
    """層名面板的各行：文字、字級、顏色、字重、行高。"""
    ink = PALETTE[band["color"]][3]
    lines = [(s, NAME_SIZE, ink, 800, 38) for s in band["name"]]
    for k, s in enumerate(band["en"]):
        lines.append((s, EN_SIZE, ink, 700, 34 if k == len(band["en"]) - 1 else 27))
    if band["note"]:
        lines.append((band["note"], NOTE_SIZE, MUTE, 600, 30))
    return lines


def header_lines(band: dict) -> list[tuple[str, int, int, float]]:
    """層內標題版型的各行：文字、字級、字重、相對層頂的基線。"""
    lines = [(s, NAME_SIZE - 2, 800, 40 + 34 * k) for k, s in enumerate(band["name"])]
    start = 40 + 34 * len(band["name"]) + 2
    return lines + [(s, EN_SIZE - 1, 700, start + 28 * k) for k, s in enumerate(band["en"])]


def header_box(band: dict, x0: float, x1: float, y: float) -> Box:
    lines = header_lines(band)
    w = max(width(s, size, True) for s, size, _, _ in lines)
    left = (x0 + x1 - w) / 2 if band["title_align"] == "center" else x0 + OPEN_INSET + 4
    return Box(left, y + 12, w, lines[-1][3] - 4)


def draw_open_band(c: Canvas, band: dict, x0: float, x1: float, y: float, height: float) -> None:
    """層內標題版型的層框：沒有左側面板，有層名的層用較深的框線。"""
    fill, _, soft, ink, line = PALETTE[band["color"]]
    c.rect(x0, y, x1 - x0, height, 18, fill, line if band["name"] else soft, 2.5 if band["name"] else 2,
           "10 7" if band["dashed"] else None)
    center = band["title_align"] == "center"
    x = (x0 + x1) / 2 if center else x0 + OPEN_INSET + 4
    for s, size, weight, ly in header_lines(band):
        _text_at(c, x, y + ly, s, size, weight, ink, "header", x1 - x0 - 2 * OPEN_INSET, "middle" if center else "start")


# ---------- 自動版面 ----------
#
# 作者只決定節點在哪一層、哪一列、哪幾欄（at）與誰連到誰、接哪一邊；下列由引擎算：
# 畫布寬（放得下所有文字的最小寬）、長標題斷行、三段折線的中段（channel）、ㄩ字回路的深度（depth）、
# L 形線沒寫 @ 那一端的接點、標籤沿線的位置（label_at／shift），以及層內上下留白、列距與層間距（pad／row_gap／gap）。
# 規格寫了這些鍵就照寫的值，不再調整。找位置用的是守門的同一套規則，守門仍是最後一道關。

# 平行的線至少相隔、走線離層框邊線至少、每個交叉的代價、走線貼著節點的代價
LANE, FRAME_AIR, CROSS_COST, HUG_COST = 28, 20, 40, 10
# 引擎替沒寫 @ 的一端選接點時，離別條線的端點至少這麼遠
PORT_AIR = 60
# ㄩ字回路外側到層框、層內標題到下方節點、群組外框到層框或鄰列的空氣
LOOP_AIR, HEADER_AIR, GROUP_AIR = 20, 28, 16
# 沒有連線經過的層間距；放不下時每次至少加大多少；最多重排幾輪
EMPTY_GAP, GROW_MIN, PASSES = 24, 12, 16
# 畫布寬：省略時從預設寬起、每次加 WIDTH_STEP，找放得下所有文字的最小寬，最多到 WIDTH_MAX
WIDTH, WIDTH_STEP, WIDTH_MAX = 2200, 100, 3000
# 找標籤位置的步距；中段與回路深度先粗找、再在最佳值附近細找
LABEL_STEP, COARSE, LOOP_MAX = 4, 6, 200
# 自動放標籤時比守門多留的空氣；標籤離自己這條線的轉角至少多遠
COMFORT, CORNER_AIR = 6, 6
# 標籤偏好：兩側各留多少就算寬裕；離預設位置每像素扣多少
ROOM_CAP, DRIFT = 30, 0.02
# 斷行：不放在行首的標點、不放在行尾的標點
NO_START = set("）」』、，。：；／・)]},.:;!?")
NO_END = set("（「『([{")
JOINERS = set("與和及或的")


def wrap_title(s: str, size: int, room: float) -> list[str]:
    """標題一行放不下時斷成兩行。斷點分三級：空白與標點、「與和及或的」之後、任兩個中文字之間；
    取放得下的最高一級，同級裡挑兩行較寬那行最窄的。兩行還是放不下就維持一行，交給溢字守門。"""
    if width(s, size, True) <= room:
        return [s]
    best = None
    for i in range(1, len(s)):
        prev, nxt = s[i - 1], s[i]
        if nxt in NO_START or prev in NO_END:
            continue
        if " " in (prev, nxt) or prev in NO_START or nxt in NO_END:
            tier = 0
        elif prev in JOINERS:
            tier = 1
        elif ord(prev) >= 0x2E80 or ord(nxt) >= 0x2E80:
            tier = 2
        else:
            continue  # 英數字中間不斷
        a, b = s[:i].rstrip(), s[i:].lstrip()
        wa, wb = width(a, size, True), width(b, size, True)
        if not a or not b or max(wa, wb) > room:
            continue
        # 同樣寬時讓上行長一點
        cost = (tier, max(wa, wb), wa < wb)
        if best is None or cost < best[0]:
            best = (cost, [a, b])
    return best[1] if best else [s]


def columns(m: dict, w: int) -> tuple[float, float, float, float]:
    """層框左右緣、內容區起點與每欄寬。"""
    sides = {rail["side"] for rail in m["rails"]}
    x0 = MARGIN + (RAIL_W + RAIL_GAP if "left" in sides else 0)
    x1 = w - MARGIN - (RAIL_W + RAIL_GAP if "right" in sides else 0)
    open_style = m["labels"] == "top"
    cx0 = x0 + (OPEN_INSET if open_style else LABEL_W + LABEL_GAP)
    unit = (x1 - (OPEN_INSET if open_style else LABEL_GAP) - cx0) / m["grid"]
    return x0, x1, cx0, unit


def _wrapped(node: dict, room: float) -> dict:
    """沒寫 title_lines 的節點：標題放不下就斷成兩行，accent 與 divider 的行號跟著往後移。"""
    if node["block"] or node["bullets"] or node["callout"] or node["title_lines"] is not None:
        return {**node, "title_lines": node.get("title_lines") or 1}
    lines = wrap_title(node["text"][0], TITLE_STYLE[0], room)
    if len(lines) == 1:
        return {**node, "title_lines": 1}
    accent = ([1, 2] if 1 in node["accent"] else []) + [k + 1 for k in node["accent"] if k > 1]
    divider = node["divider"] + 1 if node["divider"] else None
    return {**node, "text": lines + node["text"][1:], "title_lines": 2, "accent": accent, "divider": divider}


def prepare(m: dict, w: int) -> dict:
    """依畫布寬斷好長標題，回傳繪圖用的模型副本。"""
    _, _, _, unit = columns(m, w)
    bands = []
    for band in m["bands"]:
        rows = []
        for row in band["rows"]:
            out = []
            for node in row:
                inset = TEXT_INSET + 14 if node.get("align") == "left" else 20
                out.append(_wrapped(node, node["at"][1] * unit - inset))
            rows.append(out)
        bands.append({**band, "rows": rows})
    rails = []
    for rail in m["rails"]:
        if rail["title_lines"] is None:
            lines = wrap_title(rail["text"][0], TITLE_STYLE[0], RAIL_W - 54)
            rail = {**rail, "text": lines + rail["text"][1:], "title_lines": len(lines)}
        rails.append(rail)
    return {**m, "width": w, "bands": bands, "rails": rails}


@dataclass
class Layout:
    w: int
    x0: float
    x1: float
    open_style: bool
    boxes: dict  # 節點、群組、側欄與層內標題：連線與標籤都要避開
    ports: dict  # 層框：只當連線的接點，不擋線
    nodes: dict
    members: dict  # 群組 id → 成員 id
    groups: list
    frames: list  # (頂, 高, 層, 層號)
    regions: list  # (空間鍵, 上緣, 下緣)：pad、列距與層間距；節點列的鍵是 None
    bottom: float
    pinned: list = field(default_factory=list)  # 位置寫死的標籤框：自動走線要避開

    @property
    def area(self) -> Box:
        return Box(0, HEAD_Y, self.w, self.bottom + 14 - HEAD_Y)

    @property
    def band_frames(self) -> list[Box]:
        return [Box(self.x0, top, self.x1 - self.x0, height) for top, height, _, _ in self.frames]

    @property
    def panel_right(self) -> float:
        return -1e9 if self.open_style else self.x0 + LABEL_W

    def region(self, y: float):
        return next((r for r in self.regions if r[1] <= y <= r[2]), None)


def _owners(m: dict) -> dict[str, int]:
    """節點、群組與層 id 各在第幾層（從 0 起）；側欄跨多層，不列。"""
    owner = {}
    for i, band in enumerate(m["bands"]):
        if band["id"]:
            owner[band["id"]] = i
        for row in band["rows"]:
            for node in row:
                owner[node["id"]] = i
        for group in band["groups"]:
            owner[group["id"]] = i
    return owner


def _above(i: int, r: int) -> tuple:
    return ("pad", i, 0) if r == 0 else ("row", i, r - 1)


def _below(i: int, r: int, rows: int) -> tuple:
    return ("pad", i, 1) if r == rows - 1 else ("row", i, r)


def _slot(slots: list[dict], key: tuple) -> float:
    kind, i, *rest = key
    return slots[i]["gap"] if kind == "gap" else slots[i][kind][rest[0]]


def _grow(slots: list[dict], key: tuple, value: float) -> bool:
    """把空間加大到 value；覆寫的不動，不縮小，上限 400。"""
    kind, i, *rest = key
    if slots[i]["fixed"][kind]:
        return False
    value = min(400, math.ceil(value))
    if value <= _slot(slots, key) + 0.5:
        return False
    if kind == "gap":
        slots[i]["gap"] = value
    else:
        slots[i][kind][rest[0]] = value
    return True


def initial_slots(m: dict) -> list[dict]:
    """各層可調的空間：覆寫值固定，其餘從預設起；群組外框的標題列與內距先讓出來，其他放不下的再逐輪加大。"""
    owner = _owners(m)
    spans = [
        (min(owner[e["from"][0]], owner[e["to"][0]]), max(owner[e["from"][0]], owner[e["to"][0]]))
        for e in m["edges"] if e["from"][0] in owner and e["to"][0] in owner
    ]
    slots = []
    for i, band in enumerate(m["bands"]):
        crossed = any(lo <= i < hi for lo, hi in spans)
        slots.append({
            "pad": list(band["pad"] or (BAND_PAD, BAND_PAD)),
            "row": [band["row_gap"] or ROW_GAP] * max(0, len(band["rows"]) - 1),
            "gap": band["gap"] if band["gap"] is not None else (BAND_GAP if crossed else EMPTY_GAP),
            "fixed": {"pad": band["pad"] is not None, "row": band["row_gap"] is not None, "gap": band["gap"] is not None},
        })
    for i, band in enumerate(m["bands"]):
        row_of = {node["id"]: r for r, row in enumerate(band["rows"]) for node in row}
        for group in band["groups"]:
            rows = sorted(row_of[n] for n in group["wraps"])
            _grow(slots, _above(i, rows[0]), GROUP_TITLE_H + GROUP_AIR)
            _grow(slots, _below(i, rows[-1], len(band["rows"])), GROUP_PAD + GROUP_AIR)
    return slots


def arrange(m: dict, slots: list[dict]) -> Layout:
    """照各層的空間由上而下擺節點、群組、側欄與層內標題。"""
    w = m["width"]
    x0, x1, cx0, unit = columns(m, w)
    open_style = m["labels"] == "top"
    boxes: dict[str, Box] = {}
    nodes: dict[str, dict] = {}
    members: dict[str, tuple] = {}
    groups, frames, regions = [], [], []
    y = HEAD_Y
    count = len(m["bands"])
    for i, band in enumerate(m["bands"], 1):
        slot = slots[i - 1]
        heights = [max(node_height(n) for n in row) if row else 0 for row in band["rows"]]
        content = sum(heights) + sum(slot["row"][: max(0, len(heights) - 1)])
        top, bottom = slot["pad"]
        if open_style:
            label_height = header_lines(band)[-1][3] + 24 if band["name"] else 0
        else:
            label_height = sum(line[4] for line in _label_lines(band)) + 24
        height = max(0 if open_style else BAND_MIN_H, content + top + bottom, label_height)
        if open_style and band["name"]:
            boxes[f"header:{i}"] = header_box(band, x0, x1, y)
        ry = y + top + (height - content - top - bottom) / 2
        edge_y = y
        for r, (row, row_h) in enumerate(zip(band["rows"], heights, strict=True)):
            regions.append((_above(i - 1, r), edge_y, ry))
            regions.append((None, ry, ry + row_h))
            for node in row:
                col, span = node["at"]
                # 旁註照自己的行數取高，不跟著同列的方塊拉高
                height_here = node_height(node) if not node["block"] and node["callout"] else row_h
                boxes[node["id"]] = Box(cx0 + (col - 1) * unit, ry + (row_h - height_here) / 2, span * unit, height_here)
                nodes[node["id"]] = node
            edge_y = ry + row_h
            ry += row_h + (slot["row"][r] if r < len(heights) - 1 else 0)
        regions.append((("pad", i - 1, 1), edge_y, y + height))
        for group in band["groups"]:
            boxes[group["id"]] = group_box(group, boxes)
            members[group["id"]] = tuple(group["wraps"])
            groups.append((group, boxes[group["id"]]))
        frames.append((y, height, band, i))
        if i < count:
            regions.append((("gap", i - 1), y + height, y + height + slot["gap"]))
            y += height + slot["gap"]
        else:
            y += height
    # 層框不是障礙物，只當連線的接點
    ports = {band["id"]: Box(x0, top, x1 - x0, height) for top, height, band, _ in frames if band["id"]}
    for rail in m["rails"]:
        first, last = frames[rail["bands"][0] - 1], frames[rail["bands"][1] - 1]
        rx = MARGIN if rail["side"] == "left" else w - MARGIN - RAIL_W
        boxes[rail["id"]] = Box(rx, first[0], RAIL_W, last[0] + last[1] - first[0])
    return Layout(w, x0, x1, open_style, boxes, ports, nodes, members, groups, frames, regions, y)


def _seg_box(p, q) -> Box:
    return Box(min(p[0], q[0]), min(p[1], q[1]), abs(p[0] - q[0]), abs(p[1] - q[1]))


def _span(values) -> tuple[float, float]:
    return min(values), max(values)


class _RouteContext:
    """替一條線找走法時用到的周遭：只收它可能經過的範圍附近的節點、線與層框。"""

    def __init__(self, i: int, m: dict, lay: Layout, paths: list, reach: Box, strict: bool = False):
        edge = m["edges"][i]
        self.ends = (edge["from"][0], edge["to"][0])
        self.boxes = []
        for name, box in lay.boxes.items():
            if not box.hits(reach, 16):
                continue
            # 連到群組成員的線本來就要穿過群組外框
            if name not in self.ends and set(self.ends) & set(lay.members.get(name, ())):
                continue
            self.boxes.append((name in self.ends, box))
        self.others = []
        for j, other in enumerate(paths):
            if j == i:
                continue
            # strict：接點還沒定，不能先當成和別條線共用一點
            same = not strict and _same_port(edge, paths[i], m["edges"][j], other)
            segs = [s for s in _segments(other) if _seg_box(*s).hits(reach, LANE)]
            if segs:
                self.others.append((same, segs))
        self.frames = [f for f in lay.band_frames if f.hits(reach, FRAME_AIR)]
        self.pills = [p for p in lay.pinned if p.hits(reach, 4)]
        self.panel_right = lay.panel_right
        _, head, _ = WEIGHTS[edge["weight"]]
        self.edge, self.head = edge, head


def _route_cost(ctx: _RouteContext, points) -> tuple[int, float]:
    """(硬傷數, 軟代價)：硬傷是守門會擋的（穿過節點、疊線、箭頭前太短、進到層名面板），
    軟代價是交叉、平行線太近、貼著節點或層框邊線。"""
    hard, soft = 0, 0.0
    segs = _segments(points)
    for p, q in segs:
        for is_end, box in ctx.boxes:
            if box.crossed_by(p, q, -2 if is_end else 5):
                hard += 1
            elif not is_end and box.crossed_by(p, q, 14):
                soft += HUG_COST
        if min(p[0], q[0]) < ctx.panel_right + 4:
            hard += 1
        hard += sum(1 for pill in ctx.pills if pill.crossed_by(p, q, 2))
        flat = _horizontal(p, q)
        for f in ctx.frames:
            if flat and min(p[0], q[0]) < f.x + f.w and max(p[0], q[0]) > f.x:
                d = min(abs(p[1] - f.y), abs(p[1] - f.y - f.h))
            elif not flat and min(p[1], q[1]) < f.y + f.h and max(p[1], q[1]) > f.y:
                d = min(abs(p[0] - f.x), abs(p[0] - f.x - f.w))
            else:
                continue
            soft += max(0.0, FRAME_AIR - d) * 4
        for same, others in ctx.others:
            for r, s in others:
                if same:
                    continue
                if _overlap_length(p, q, r, s) > 6:
                    hard += 1
                    continue
                other_flat = _horizontal(r, s)
                if flat == other_flat:
                    axis, other = (0, 1) if flat else (1, 0)
                    overlap = min(max(p[axis], q[axis]), max(r[axis], s[axis])) - max(
                        min(p[axis], q[axis]), min(r[axis], s[axis]))
                    d = abs(p[other] - r[other])
                    if overlap > 0 and d < LANE:
                        soft += (LANE - d) * 3
                else:
                    h, v = ((p, q), (r, s)) if flat else ((r, s), (p, q))
                    if (min(h[0][0], h[1][0]) + 1 < v[0][0] < max(h[0][0], h[1][0]) - 1
                            and min(v[0][1], v[1][1]) + 1 < h[0][1] < max(v[0][1], v[1][1]) - 1):
                        soft += CROSS_COST
    if any(_length(p, q) < ctx.head + 5 for p, q in _tips(ctx.edge, points)):
        hard += 1
    return hard, soft


def _search(evaluate, low: float, high: float) -> float:
    """在 [low, high] 先每 COARSE 像素粗找，再在最佳值附近逐像素細找；evaluate 回傳可比較的代價。"""
    count = max(1, int((high - low) // COARSE))
    coarse = [low + (high - low) * k / count for k in range(count + 1)]
    best = min(coarse, key=evaluate)
    fine = [v for v in range(math.floor(best - COARSE), math.ceil(best + COARSE) + 1) if low <= v <= high]
    return min([best, *fine], key=evaluate)


def _lane_cost(lay: Layout, value: float, flat: bool, a: float, b: float) -> float:
    """三段折線的中段偏好：橫的中段放在層間距、列距或留白的正中，不穿過節點列；直的中段放在兩端中間。"""
    if not flat:
        return abs(value - (a + b) / 2) * 0.05
    region = lay.region(value)
    if region is None:
        return 0.0
    key, y0, y1 = region
    penalty = 24 if key is None else 6 if key[0] == "pad" else 0
    return penalty + abs(value - (y0 + y1) / 2) * 0.15


def best_route(i: int, the_plan, m: dict, lay: Layout, paths: list) -> list:
    """沒有覆寫 channel、depth 的三段折線與ㄩ字回路：在可行範圍裡找守門擋不到、交叉最少、間距最勻的走法。"""
    edge = m["edges"][i]
    kind, start, end, info = the_plan
    _, head, _ = WEIGHTS[edge["weight"]]
    tip = head + 5 if edge["arrow"] != "none" else 14
    tail = head + 5 if edge["arrow"] == "both" else 14
    if kind == "z":
        axis = 1 if info else 0
        a, b = start[axis], end[axis]
        d = 1 if b > a else -1
        low, high = sorted((a + d * tail, b - d * tip))
        if (b - d * tip - (a + d * tail)) * d < 0:
            return paths[i]
        legacy = (a + b) / 2
        # 有標籤的橫向中段離層框要留得下半個標籤，標籤才能放在中段上
        air = pill_size(edge)[1] / 2 + FRAME_GAP + COMFORT + 2 if edge["label"] and info else FRAME_AIR

        def extra(v):
            near = min((abs(v - y) for f in ctx.frames for y in (f.y, f.y + f.h)), default=air)
            return _lane_cost(lay, v, info, a, b) + abs(v - legacy) * DRIFT + max(0.0, air - near) * 4
    else:
        pill_h = pill_size(edge)[1] if edge["label"] else 0
        low, high = max(tip, tail, pill_h / 2 + 6), LOOP_MAX
        prefer = max(DEPTH, pill_h / 2 + 24)

        def extra(v):
            return abs(v - prefer) * 0.6
    shapes = [shape(kind, start, end, info, v) for v in (low, high)]
    xs, ys = _span([p[0] for s in shapes for p in s]), _span([p[1] for s in shapes for p in s])
    ctx = _RouteContext(i, m, lay, paths, Box(xs[0], ys[0], xs[1] - xs[0], ys[1] - ys[0]))
    cache = {}

    def evaluate(v):
        if v not in cache:
            hard, soft = _route_cost(ctx, shape(kind, start, end, info, v))
            cache[v] = (hard, soft + extra(v))
        return cache[v]

    return shape(kind, start, end, info, _search(evaluate, low, high))


def _free_ends(edge: dict, boxes: dict[str, Box]) -> list[tuple[Box, str, int]]:
    """轉一次彎的線上，沒寫 @ 的那一端：(方框, 邊, 0 起點／1 終點)。"""
    (a_id, a_side, a_t), (b_id, b_side, b_t) = edge["from"], edge["to"]
    a, b = boxes[a_id], boxes[b_id]
    auto_a, auto_b = _auto_sides(a, b)
    ends = [(a, a_side or auto_a, 0, a_t), (b, b_side or auto_b, 1, b_t)]
    return [(box, side, k) for box, side, k, t in ends if t is None]


def best_corner(i: int, the_plan, m: dict, lay: Layout, paths: list) -> list:
    """轉一次彎、有一端或兩端沒寫 @ 的線：沿著那一邊找接點，讓轉彎落在空處、不穿過節點也不和別的線疊在一起。"""
    edge = m["edges"][i]
    _, start, end, info = the_plan
    free = _free_ends(edge, {**lay.boxes, **lay.ports})
    if not free:
        return paths[i]

    def ends(values):
        points = [start, end]
        for (box, side, k), v in zip(free, values, strict=True):
            points[k] = (v, points[k][1]) if side in ("top", "bottom") else (points[k][0], v)
        return points

    ranges = []
    for box, side, _ in free:
        lo, size = (box.x, box.w) if side in ("top", "bottom") else (box.y, box.h)
        ranges.append((lo + 18, lo + size - 18))
    corners = [shape("corner", *ends(v), info, None) for v in ((r[0] for r in ranges), (r[1] for r in ranges))]
    xs, ys = _span([p[0] for s in corners for p in s]), _span([p[1] for s in corners for p in s])
    ctx = _RouteContext(i, m, lay, paths, Box(xs[0], ys[0], xs[1] - xs[0], ys[1] - ys[0]), strict=True)
    defaults = [(lo + hi) / 2 for lo, hi in ranges]
    # 別條線的端點：自己選的接點離它們遠一點，箭頭才不會擠在一起或併成一個
    taken = [p for j, other in enumerate(paths) if j != i for p in (other[0], other[-1])]
    cache = {}

    def evaluate(values):
        values = tuple(values)
        if values not in cache:
            points = shape("corner", *ends(values), info, None)
            hard, soft = _route_cost(ctx, points)
            for _, _, k in free:
                for q in taken:
                    d = _length(points[-1 if k else 0], q)
                    soft += max(0.0, PORT_AIR - d) * 3
            flat = points[0] if info is False else points[1]
            soft += _lane_cost(lay, flat[1], True, 0, 0) + sum(abs(v - d) for v, d in zip(values, defaults)) * DRIFT
            cache[values] = (hard, soft)
        return cache[values]

    best = list(defaults)
    for _ in range(2):
        for k, (lo, hi) in enumerate(ranges):
            best[k] = _search(lambda v, k=k: evaluate(best[:k] + [v] + best[k + 1:]), lo, hi)
    return shape("corner", *ends(best), info, None)


def route_all(m: dict, lay: Layout) -> tuple[list, list]:
    """先照覆寫值或預設值走每條線，再輪流替沒有覆寫的線找更好的中段與深度，直到不再變動。"""
    boxes = {**lay.boxes, **lay.ports}
    edges = m["edges"]
    plans = [plan(e, boxes) for e in edges]
    paths = [route(e, boxes) for e in edges]
    # 標籤位置寫死（label_at、shift）的線照原本的走法：寫死的位置是對著那條走法量的；其他線要避開這些標籤
    pinned = [e["label"] and (e["label_at"] is not None or e["shift"] is not None) for e in edges]
    lay.pinned = [pill_box(e, p) for e, p, pin in zip(edges, paths, pinned, strict=True) if pin]
    free = [
        i for i, (e, the_plan) in enumerate(zip(edges, plans, strict=True))
        if not pinned[i] and (
            (the_plan[0] == "z" and e["channel"] is None) or (the_plan[0] == "loop" and e["depth"] is None)
            or (the_plan[0] == "corner" and _free_ends(e, boxes)))
    ]
    for _ in range(3):
        moved = False
        for i in free:
            search = best_corner if plans[i][0] == "corner" else best_route
            better = search(i, plans[i], m, lay, paths)
            if better != paths[i]:
                paths[i], moved = better, True
        if not moved:
            break
    return plans, paths


def _pill_ok(pill: Box, boxes, heads, segs, frames, pills, corners, panel_right: float, area: Box, slack: float) -> bool:
    """標籤放在這裡守門會不會擋：slack 為 0 時和 lint 的標籤規則逐條相同；自動找位置先多留 slack 的空氣，
    也不蓋住自己這條線的轉角（corners），讀者才看得出線往哪裡轉。"""
    return (
        not any(pill.hits(b, 3 + slack) for b in boxes)
        and _inside(pill, panel_right + slack, area)
        and all(_clear_of_frame(pill, f, FRAME_GAP + slack) for f in frames)
        and not any(pill.hits(h, 2 + slack) for h in heads)
        and not any(pill.crossed_by(p, q, 2 + slack) for p, q in segs)
        and not any(pill.hits(o, 4 + slack) for o in pills)
        and not any(pill.hits(c, CORNER_AIR) for c in corners)
    )


def _label_runs(i: int, m: dict, lay: Layout, paths: list, heads: list, placed: list, slack: float,
                corners: bool) -> list:
    """沿著線每 LABEL_STEP 像素試放標籤（中心落在線上），回傳連續可放的區段：(沿線起點, 段起點, 段終點, [s0, s1])。"""
    edge, points = m["edges"][i], paths[i]
    w, h = pill_size(edge)
    area, panel_right = lay.area, lay.panel_right
    # 從同一點分岔或匯流的線共用一段：標籤放在共用段上就分不出是哪一條的，所以 corners 時也要避開它們
    others = [
        segs for j, segs in enumerate(_segments(p) for p in paths)
        if j != i and (corners or not _same_port(edge, points, m["edges"][j], paths[j]))
    ]
    bends = [Box(x, y, 0, 0) for x, y in points[1:-1]] if corners else []
    runs, offset = [], 0.0
    for p, q in _segments(points):
        size = _length(p, q)
        if size < 1:
            continue
        ux, uy = _unit(p, q)
        zone = Box(min(p[0], q[0]) - w / 2, min(p[1], q[1]) - h / 2, abs(q[0] - p[0]) + w, abs(q[1] - p[1]) + h)
        reach = 6 + slack
        near_boxes = [b for b in lay.boxes.values() if b.hits(zone, reach)]
        near_heads = [b for b in heads if b.hits(zone, reach)]
        near_segs = [s for segs in others for s in segs if _seg_box(*s).hits(zone, reach)]
        near_frames = [f for f in lay.band_frames if f.hits(zone, FRAME_GAP + reach)]
        near_pills = [b for b in placed if b.hits(zone, reach + 4)]
        near_bends = [b for b in bends if b.hits(zone, CORNER_AIR + 1)]
        steps = [k * LABEL_STEP for k in range(int(size // LABEL_STEP) + 1)]
        if size - steps[-1] > 0.5:
            steps.append(size)
        current = None
        for s in steps:
            cx, cy = p[0] + ux * s, p[1] + uy * s
            pill = Box(cx - w / 2, cy - h / 2, w, h)
            if _pill_ok(pill, near_boxes, near_heads, near_segs, near_frames, near_pills, near_bends, panel_right,
                        area, slack):
                current = [s, s] if current is None else [current[0], s]
            elif current:
                runs.append((offset, p, q, current))
                current = None
        if current:
            runs.append((offset, p, q, current))
        offset += size
    return runs


def _pick(edge: dict, points, runs: list) -> Box:
    """挑最寬裕、離預設位置（最長那一段的中點）最近的區段，標籤放在區段正中，前後留白一樣多。"""
    spot = default_spot(points)

    def score(run):
        offset, _, _, (s0, s1) = run
        a0, a1 = offset + s0, offset + s1
        drift = 0 if a0 <= spot <= a1 else min(abs(spot - a0), abs(spot - a1))
        return min((s1 - s0) / 2, ROOM_CAP) - DRIFT * drift

    _, p, q, (s0, s1) = max(runs, key=score)
    ux, uy = _unit(p, q)
    s = (s0 + s1) / 2
    w, h = pill_size(edge)
    return Box(p[0] + ux * s - w / 2, p[1] + uy * s - h / 2, w, h)


# 自動找標籤位置的三個層級：先要寬裕（守門間距再加 COMFORT，不蓋自己的轉角，也不放在和別條線共用的段上），
# 再退到守門的最低間距，最後才放寬轉角與共用段；沒在第一級放下的標籤會讓所在的空間加大
TIERS = ((COMFORT, True), (0, True), (0, False))


def place_labels(m: dict, lay: Layout, paths: list) -> tuple[list, list[int]]:
    """有覆寫的標籤照寫的位置；其餘由選擇最少的先放，各自挑沿線最寬裕的位置；放不下時試著把擋住它的
    另一個標籤挪到別處。回傳每條線的標籤框，以及沒能放得寬裕的標籤（給下一輪加大空間用）。"""
    edges = m["edges"]
    heads = [_head_box(e, tail, tip) for e, points in zip(edges, paths, strict=True) for tail, tip in _tips(e, points)]
    pills: list = [None] * len(edges)
    free = []
    for i, edge in enumerate(edges):
        if not edge["label"]:
            continue
        if edge["label_at"] is None and edge["shift"] is None:
            free.append(i)
        else:
            pills[i] = pill_box(edge, paths[i])
    fixed = [p for p in pills if p]
    options = {}
    for i in free:
        runs = _label_runs(i, m, lay, paths, heads, fixed, *TIERS[0])
        options[i] = (len(runs), sum(s1 - s0 for _, _, _, (s0, s1) in runs))

    def place(i, tier):
        placed = [p for k, p in enumerate(pills) if p and k != i]
        runs = _label_runs(i, m, lay, paths, heads, placed, *TIERS[tier])
        pills[i] = _pick(edges[i], paths[i], runs) if runs else None
        return pills[i] is not None

    order = sorted(free, key=lambda i: (*options[i], i))
    tight = [i for i in order if not place(i, 0)]
    for i in list(tight):
        for j in free:
            if j == i or pills[j] is None:
                continue
            saved = pills[j]
            pills[j] = None
            if place(i, 0) and place(j, 0):
                tight.remove(i)
                break
            pills[i], pills[j] = None, saved
    for i in tight:
        if not (place(i, 1) or place(i, 2)):
            pills[i] = pill_box(edges[i], paths[i])  # 交給守門逐條回報
    return pills, tight


def _label_room(i: int, m: dict, lay: Layout, paths: list, fixed) -> tuple | None:
    """找不到位置的標籤，加大哪個空間最可能放得下：沿線經過的層間距、列距或留白裡，
    左右不碰層名面板、節點與別條直線的那些，挑要加最少的（同樣多時挑層間距）。回傳 (空間鍵, 現高, 需高, 標籤高)。"""
    edge, points = m["edges"][i], paths[i]
    w, h = pill_size(edge)
    _, head, _ = WEIGHTS[edge["weight"]]
    uprights_and_lanes = [
        (r, s) for j, other in enumerate(paths) if j != i for r, s in _segments(other)
    ]
    uprights = [
        (r, s) for j, other in enumerate(paths)
        if j != i and not _same_port(edge, points, m["edges"][j], other)
        for r, s in _segments(other) if not _horizontal(r, s)
    ]
    options = []
    for p, q in _segments(points):
        if _horizontal(p, q):
            region = lay.region(p[1])
            if region is None or region[0] is None or fixed(region[0]):
                continue
            key, y0, y1 = region
            lo, hi = sorted((p[0], q[0]))
            if max(lo, lay.panel_right + 4 + w / 2) > min(hi, lay.w - w / 2):
                continue
            hosts = [(key, y0, y1, 0)]
        else:
            lo, hi = sorted((p[1], q[1]))
            hosts = []
            for key, y0, y1 in lay.regions:
                if key is None or fixed(key) or y0 < lo - 0.5 or y1 > hi + 0.5:
                    continue
                # 上下緣是節點或層框；只看左右會不會碰到東西
                mid = (y0 + y1) / 2
                slab = Box(p[0] - w / 2, min(y0 + 4, mid), w, max(1, y1 - y0 - 8))
                if (slab.x < lay.panel_right + 4 or slab.x + slab.w > lay.w
                        or any(b.hits(slab, 3) for b in lay.boxes.values())
                        or any(slab.crossed_by(r, s, 2) and min(r[1], s[1]) <= y0 and max(r[1], s[1]) >= y1
                               for r, s in uprights)):
                    continue
                arrows = sum(1 for _, tip in _tips(edge, points) if abs(tip[0] - p[0]) < 1 and min(
                    abs(tip[1] - y0), abs(tip[1] - y1)) < 1)
                hosts.append((key, y0, y1, head * arrows))
        for key, y0, y1, extra in hosts:
            need = h + 2 * (FRAME_GAP + COMFORT) + 4 + extra
            have = y1 - y0
            lanes = sum(1 for r, s in uprights_and_lanes if _horizontal(r, s) and y0 < r[1] < y1)
            options.append((max(need - have, GROW_MIN), key[0] != "gap", key, have, need, need + h * (1 + lanes)))
    if not options:
        return None
    _, _, key, have, need, cap = min(options)
    return key, have, need, cap


def _demands(m: dict, lay: Layout, plans: list, paths: list, failed: list[int], slots: list[dict]) -> dict[tuple, float]:
    """這一輪放不下的東西各要哪個空間加大多少：層內標題壓到節點、ㄩ字回路超出所在空間、找不到位置的標籤。"""
    wants: dict[tuple, float] = {}

    def want(key, amount):
        wants[key] = max(wants.get(key, 0.0), amount)

    for i, (_, _, band, n) in enumerate(lay.frames):
        header = lay.boxes.get(f"header:{n}")
        for r, row in enumerate(band["rows"] if header else []):
            ids = {node["id"] for node in row}
            # 群組外框比成員高出一截標題列，也要讓在層名下方
            boxes = [lay.boxes[n] for n in ids] + [lay.boxes[g["id"]] for g in band["groups"] if ids & set(g["wraps"])]
            if any(b.x < header.x + header.w + 8 and header.x < b.x + b.w + 8 for b in boxes):
                deficit = header.y + header.h + HEADER_AIR - min(b.y for b in boxes)
                if deficit > 0.5:
                    want(_above(i, r), deficit)
                break
    for edge, (kind, start, end, info), points in zip(m["edges"], plans, paths, strict=True):
        if kind != "loop" or not info[1]:
            continue
        sign = info[0]
        base = (max if sign == 1 else min)(start[1], end[1])
        region = lay.region(base + sign)
        if region is None or region[0] is None:
            continue
        key, y0, y1 = region
        far = points[1][1]
        air = pill_size(edge)[1] / 2 + FRAME_GAP + 8 if edge["label"] else LOOP_AIR
        deficit = (far + air - y1) if sign == 1 else (y0 - (far - air))
        if deficit > 0.5:
            want(key, deficit)
    for i in failed:
        best = _label_room(i, m, lay, paths, lambda key: slots[key[1]]["fixed"][key[0]])
        if best:
            key, have, need, cap = best
            # 夠高卻還是放不下（被別的標籤或橫線擋住）時，一次加大一點，最多加到每條橫線各讓出一個標籤高
            if have < need:
                want(key, need - have)
            elif have < cap:
                want(key, GROW_MIN)
    return wants


def settle(m: dict) -> tuple[Layout, list, list, list[int]]:
    """擺節點 → 走線 → 放標籤；有東西放不下就加大它所在的空間再重排，直到放得下或空間都已固定。"""
    slots = initial_slots(m)
    for _ in range(PASSES):
        lay = arrange(m, slots)
        plans, paths = route_all(m, lay)
        pills, failed = place_labels(m, lay, paths)
        grown = False
        for key, amount in _demands(m, lay, plans, paths, failed, slots).items():
            grown |= _grow(slots, key, _slot(slots, key) + amount)
        if not grown:
            break
    return lay, paths, pills, failed


def paint(c: Canvas, m: dict, lay: Layout) -> None:
    """層框與層名；溢字檢查也在這裡。"""
    for top, height, band, i in lay.frames:
        if lay.open_style:
            draw_open_band(c, band, lay.x0, lay.x1, top, height)
            continue
        draw_band_frame(c, lay.x0, lay.x1, top, height, band["color"], band["dashed"])
        lines = _label_lines(band)
        ly = top + (height - sum(line[4] for line in lines)) / 2
        for s, size, color, weight, line_h in lines:
            c.text(lay.x0 + LABEL_W / 2, ly + line_h * 0.72, s, size, color, weight, f"bands[{i}].label", LABEL_W - 16)
            ly += line_h


def overflows(m: dict, w: int) -> bool:
    """畫布寬 w 時有沒有字放不下（只看文字，不走線）。"""
    pm = prepare(m, w)
    lay = arrange(pm, initial_slots(pm))
    c = Canvas()
    draw_title(c, w, pm)
    draw_footer(c, w, lay.bottom, pm["footer"])
    paint(c, pm, lay)
    for group, box in lay.groups:
        draw_group(c, group, box)
    for rail in pm["rails"]:
        draw_rail(c, rail, lay.boxes[rail["id"]])
    for name, node in lay.nodes.items():
        draw_node(c, node, lay.boxes[name])
    return bool(c.issues)


def draw(m: dict, w: int) -> tuple[str, list[Issue], tuple[int, int]]:
    pm = prepare(m, w)
    lay, paths, pills, _ = settle(pm)
    c = Canvas()
    draw_title(c, w, pm)
    paint(c, pm, lay)
    h = draw_footer(c, w, lay.bottom, pm["footer"])
    c.issues.extend(lint(pm, lay.boxes, lay.members, paths, pills, lay.panel_right, lay.area, lay.band_frames))
    for group, box in lay.groups:
        draw_group(c, group, box)
    for rail in pm["rails"]:
        draw_rail(c, rail, lay.boxes[rail["id"]])
    # 虛線先畫：虛線匯進實線主幹時，共用段看到的是實線
    drawn = zip(pm["edges"], paths, crossings(pm["edges"], paths), strict=True)
    for edge, points, hops in sorted(drawn, key=lambda item: not item[0]["dashed"]):
        draw_edge(c, edge, points, hops)
    for name, node in lay.nodes.items():
        draw_node(c, node, lay.boxes[name])
    for edge, pill in zip(pm["edges"], pills, strict=True):
        if pill:
            draw_pill(c, edge, pill)
    return wrap_svg(c, w, h, pm["title"]), c.issues, (w, h)


def render(m: dict) -> tuple[str, list[Issue], tuple[int, int]]:
    """有 width 就照寫的畫；沒有就取放得下所有文字的最小寬，版面仍不乾淨時再試寬幾級。"""
    if m["width"] is not None:
        return draw(m, m["width"])
    sizes = range(WIDTH, WIDTH_MAX + 1, WIDTH_STEP)
    fit = next((w for w in sizes if not overflows(m, w)), WIDTH)
    first = draw(m, fit)
    if not first[1] or any(i.rule == "overflow" for i in first[1]):
        return first
    for w in range(fit + WIDTH_STEP, min(fit + 4 * WIDTH_STEP, WIDTH_MAX) + 1, WIDTH_STEP):
        wider = draw(m, w)
        if not wider[1]:
            return wider
    return first
