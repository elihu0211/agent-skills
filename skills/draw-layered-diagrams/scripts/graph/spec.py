"""節點圖規格：判斷規格是不是節點圖模式，檢查並正規化成繪圖用的結構；有問題就回傳 Issue，不猜作者的意思。"""

from __future__ import annotations

from base import Issue, family_issue, is_text, unknown_key
from brand import FAMILIES
from design import DESIGN

G = DESIGN.graph
SIDES = ("top", "bottom", "left", "right")

TOP_KEYS = {"title", "subtitle", "footer", "grid", "labels", "rails", "bands", "edges"}
BAND_KEYS = {"id", "color", "name", "title_align", "en", "note", "dashed", "rows", "groups"}
NODE_KEYS = {"id", "at", "text", "color", "dashed", "strong", "accent", "accent_color", "callout", "divider", "fill", "align", "bullets", "block"}
EDGE_KEYS = {"from", "to", "label", "label_color", "style", "weight", "arrow", "color"}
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
        issues.append(Issue("schema", f"{where}.{key}", unknown_key(key, known)))


def _lines(v, most: int) -> list[str] | None:
    """字串或 1–most 行的字串清單。"""
    lines = [v] if isinstance(v, str) else v
    if isinstance(lines, list) and 1 <= len(lines) <= most and all(is_text(s) for s in lines):
        return [s.strip() for s in lines]
    return None


def _valid_id(v) -> bool:
    return is_text(v) and not any(ch in v for ch in ".@ ")


def _bullets(raw, where: str, issues: list[Issue]) -> list[tuple] | None:
    """條列面板的條目：[重點]、[重點, 說明] 或 [重點, 說明, 說明的色族]。"""
    ok = isinstance(raw, list) and 1 <= len(raw) <= 6
    out = []
    for item in raw if ok else []:
        parts = [item] if isinstance(item, str) else item
        good = isinstance(parts, list) and 1 <= len(parts) <= 3 and all(is_text(s) for s in parts)
        if not good or (len(parts) == 3 and parts[2] not in FAMILIES):
            ok = False
            break
        out.append((parts[0], parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else None))
    if not ok:
        issues.append(Issue("schema", where, "要是 1–6 個條目：[重點, 說明?, 色族?]"))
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
        (color in FAMILIES, "color", f"色族只有：{', '.join(FAMILIES)}"),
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
        if color not in FAMILIES:
            issues.append(family_issue(f"{where}.color"))
            ok = False
        return {"id": raw["id"], "at": raw["at"], "block": block, "color": color, "text": []} if ok else None
    bullets = _bullets(raw["bullets"], f"{where}.bullets", issues) if "bullets" in raw else []
    ok = ok and bullets is not None
    text = _lines(raw.get("text"), 1 if "bullets" in raw else G.node.max_lines)
    if text is None:
        rule = "條列面板的 text 只放一行標題" if "bullets" in raw else f"必填：1–{G.node.max_lines} 行字串，第一行是標題"
        issues.append(Issue("schema", f"{where}.text", rule))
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
    if color not in FAMILIES:
        issues.append(family_issue(f"{where}.color"))
        ok = False
    for key in ("dashed", "strong", "callout"):
        if key in raw and not isinstance(raw[key], bool):
            issues.append(Issue("schema", f"{where}.{key}", "要是 true 或 false"))
    align_choices = ("left", "right") if "bullets" in raw else ("center", "left")
    for key, allowed in (("fill", ("white", "tint")), ("align", align_choices)):
        if key in raw and raw[key] not in allowed:
            issues.append(Issue("schema", f"{where}.{key}", f"只有：{', '.join(allowed)}"))
            ok = False
    if "accent_color" in raw and raw["accent_color"] not in FAMILIES:
        issues.append(family_issue(f"{where}.accent_color"))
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
    elif color not in FAMILIES:
        issues.append(family_issue(f"{where}.color"))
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
    choices = {"style": ("solid", "dashed"), "weight": G.edge.weight._fields, "arrow": ("end", "both", "none")}
    for key, allowed in choices.items():
        if raw.get(key, allowed[0]) not in allowed:
            issues.append(Issue("schema", f"{where}.{key}", f"只有：{', '.join(allowed)}"))
            ok = False
    for key in ("color", "label_color"):
        if key in raw and raw[key] not in FAMILIES:
            issues.append(family_issue(f"{where}.{key}"))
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
    grid = spec.get("grid", G.grid)
    if not isinstance(grid, int) or not 6 <= grid <= 96:
        issues.append(Issue("schema", "grid", "要是 6–96 的整數"))
        grid = G.grid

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
        if color not in FAMILIES:
            issues.append(family_issue(f"{where}.color", required=True))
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
        "grid": grid,
        "labels": labels,
        "rails": rails,
        "bands": bands,
        "edges": [e for e in edges if e],
    }
    return model, issues

