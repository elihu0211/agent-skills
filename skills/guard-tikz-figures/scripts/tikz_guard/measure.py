"""從編好的 PDF 量出每張圖：記號框圍出圖的範圍，框內的路徑（PyMuPDF get_drawings）與每段字的墨跡外框（rawdict）。

座標以 PDF 點為單位、以記號框左上角為原點；輸出是可存進快取的純資料（清單與數字）。
"""

from __future__ import annotations

import math
import re
from pathlib import Path

# xeCJK 預設把行首開引號、括號空白的那半邊擠掉，PDF 的字框卻仍是一個全形寬
CJK_PUNCT = re.compile("[　-〿！-／：-＠［-｀｛-･‘-‟]")


def _bezier(p0, p1, p2, p3, steps=8):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3
        out.append((a * p0.x + b * p1.x + c * p2.x + d * p3.x, a * p0.y + b * p1.y + c * p2.y + d * p3.y))
    return out


def _subpaths(items) -> list[dict]:
    subs: list[dict] = []
    cur = None
    for it in items:
        op = it[0]
        if op in ("re", "qu"):
            q = it[1].quad if op == "re" else it[1]
            pts = [(p.x, p.y) for p in (q.ul, q.ur, q.lr, q.ll, q.ul)]
            subs.append({"pts": pts, "straight": [True] * 4, "closed": True})
            cur = None
            continue
        start = (it[1].x, it[1].y)
        if cur is None or math.dist(cur["pts"][-1], start) > 0.05:
            cur = {"pts": [start], "straight": [], "closed": False}
            subs.append(cur)
        if op == "l":
            cur["pts"].append((it[2].x, it[2].y))
            cur["straight"].append(True)
        elif op == "c":
            bez = _bezier(*it[1:5])
            cur["pts"] += bez
            cur["straight"] += [False] * len(bez)
    for s in subs:
        if not s["closed"]:
            s["closed"] = len(s["pts"]) >= 4 and math.dist(s["pts"][0], s["pts"][-1]) < 0.05
    return subs


def measure_pdf(pdf: Path) -> dict[int, dict]:
    """每頁找出記號框（圖的外框），只留框內的圖形與文字，座標改成以框左上角為原點。"""
    import pymupdf

    out: dict[int, dict] = {}
    flags = pymupdf.TEXTFLAGS_RAWDICT | getattr(pymupdf, "TEXT_ACCURATE_BBOXES", 0)
    with pymupdf.open(pdf) as doc:
        for page in doc:
            drawings = page.get_drawings()
            marks = [(d, _mark_index(d)) for d in drawings]
            for mark, k in marks:
                if k is None:
                    continue
                frame = mark["rect"]
                if frame.width < 0.5 and frame.height < 0.5:
                    continue
                clip = pymupdf.Rect(frame.x0 - 2, frame.y0 - 2, frame.x1 + 2, frame.y1 + 2)
                ox, oy = frame.x0, frame.y0

                def rel(pts, ox=ox, oy=oy):
                    return [[round(x - ox, 2), round(y - oy, 2)] for x, y in pts]

                paths = []
                for d in drawings:
                    r = d["rect"]  # 水平、垂直線的外框寬或高是 0，Rect.intersects 會當成空的，先撐開一點
                    if _mark_index(d) is not None or not pymupdf.Rect(r.x0 - 0.1, r.y0 - 0.1, r.x1 + 0.1, r.y1 + 0.1).intersects(clip):
                        continue
                    stroke = d.get("color") if d["type"] in ("s", "fs") and (d.get("stroke_opacity") or 1) > 0 and (d.get("width") or 0) > 0 else None
                    fill = d.get("fill") if d["type"] in ("f", "fs") and (d.get("fill_opacity") or 1) > 0 else None
                    if stroke is None and fill is None:
                        continue
                    subs = [{**s, "pts": rel(s["pts"])} for s in _subpaths(d["items"])]
                    paths.append({"seq": d.get("seqno", 0), "stroke": stroke and [round(c, 3) for c in stroke],
                                  "fill": fill and [round(c, 3) for c in fill], "lw": round(d.get("width") or 0, 3),
                                  "dash": bool(d.get("dashes") and d["dashes"] not in ("[] 0", "[] 0.0")),
                                  "subs": subs})
                spans = []
                for block in page.get_text("rawdict", flags=flags, clip=clip)["blocks"]:
                    for n, line in enumerate(block.get("lines", [])):
                        for s in line["spans"]:
                            rect = _ink_rect(s["chars"])
                            if rect:
                                x0, y0, x1, y1 = rect
                                spans.append({"text": "".join(c["c"] for c in s["chars"]),
                                              "rect": [round(x0 - ox, 2), round(y0 - oy, 2), round(x1 - ox, 2), round(y1 - oy, 2)],
                                              "line": f"{block['number']}.{n}"})
                out[k] = {"raw": {"size": [round(frame.width, 2), round(frame.height, 2)], "paths": paths, "spans": spans}}
    return out


def _ink_rect(chars) -> tuple | None:
    """一段字的外框。行首、行尾的全形標點只算有墨跡的那半邊（見 CJK_PUNCT 上方的說明）。"""
    chars = [c for c in chars if c["c"].strip()]
    if not chars:
        return None
    x0 = min(c["bbox"][0] for c in chars)
    x1 = max(c["bbox"][2] for c in chars)
    first, last = chars[0], chars[-1]
    if CJK_PUNCT.match(first["c"]):
        x0 = max(x0, (first["bbox"][0] + first["bbox"][2]) / 2)
    if CJK_PUNCT.match(last["c"]):
        x1 = min(x1, (last["bbox"][0] + last["bbox"][2]) / 2)
    return x0, min(c["bbox"][1] for c in chars), x1, max(c["bbox"][3] for c in chars)


def _mark_index(d) -> int | None:
    c = d.get("color")
    if d["type"] != "s" or not c or abs((d.get("width") or 1) - 0.0996) > 0.02 or round(c[0] * 255) != 1:
        return None
    return round(c[1] * 255) * 256 + round(c[2] * 255)
