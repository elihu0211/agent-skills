# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Obsidian Canvas（.canvas）離線版面幾何與結構檢查器（純標準函式庫）。

依據 JSON Canvas 1.0 規格與 Obsidian 實際渲染邊界檢查：
- 結構規則：invalid-json、schema-error、broken-edge、missing-file
- 幾何規則：node-overlap、group-overlap、group-containment、
           edge-through-node、label-on-node、label-on-label、label-wider-than-gap

用法：
    python3 scripts/check.py path/to/diagram.canvas
    uv run scripts/check.py vault/ --json --limit 0

結束碼：0 無問題；1 有問題；2 用法或環境錯誤。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

CANVAS_SUFFIX = ".canvas"
SKIP_DIRS = frozenset(
    {".git", ".obsidian", ".venv", "venv", "node_modules", "_output", "__pycache__", ".pytest_cache", ".ruff_cache"}
)
VALID_NODE_TYPES = frozenset({"text", "file", "link", "group"})
VALID_SIDES = frozenset({"top", "right", "bottom", "left"})
VALID_ENDS = frozenset({"none", "arrow"})

DEFAULT_FILE_TITLE_HEIGHT = 40.0
DEFAULT_GROUP_TITLE_HEIGHT = 56.0
DEFAULT_MIN_GAP = 20.0
GROUP_TOP_PAD = 28.0
GROUP_SIDE_PAD = 20.0
LABEL_NODE_PAD = 4.0
LABEL_LABEL_PAD = 8.0
BEZIER_SAMPLES = 50
# 標籤寬度的保守估計：以 Obsidian 1.15.1 zoomToFit 實機截圖校準（估計值只會偏大，寧可多報）
LABEL_GAP_CJK_W = 34.0
LABEL_GAP_ASCII_W = 16.0
LABEL_GAP_PAD_W = 40.0
MAX_BEZIER_HANDLE = 200.0


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _find_vault_root(canvas_path: Path) -> Path:
    resolved = canvas_path.resolve()
    for parent in resolved.parents:
        if (parent / ".obsidian").is_dir() or (parent / ".git").exists():
            return parent
    return resolved.parent


def _id_line_map(text: str) -> dict[str, int]:
    """盡可能對應各 node/edge id 在原始 JSON 文字中的行號（1-based）。"""
    out: dict[str, int] = {}
    pat = re.compile(r'"id"\s*:\s*"([^"]+)"')
    for idx, line in enumerate(text.splitlines(), 1):
        for m in pat.finditer(line):
            out.setdefault(m.group(1), idx)
    return out


def _effective_box(node: dict[str, Any], *, file_title_h: float, group_title_h: float) -> tuple[float, float, float, float]:
    x = float(node["x"])
    y = float(node["y"])
    w = float(node["width"])
    h = float(node["height"])
    ntype = node["type"]
    if ntype == "file":
        return (x, y - file_title_h, x + w, y + h)
    if ntype == "group":
        return (x, y - group_title_h, x + w, y + h)
    return (x, y, x + w, y + h)


def _raw_box(node: dict[str, Any]) -> tuple[float, float, float, float]:
    x = float(node["x"])
    y = float(node["y"])
    return (x, y, x + float(node["width"]), y + float(node["height"]))


def _group_title_box(group: dict[str, Any], *, group_title_h: float) -> tuple[float, float, float, float]:
    x = float(group["x"])
    y = float(group["y"])
    return (x, y - group_title_h, x + float(group["width"]), y)


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _contains(outer: tuple[float, float, float, float], inner: tuple[float, float, float, float]) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def _node_label(node: dict[str, Any]) -> str:
    ntype = node.get("type")
    if ntype == "file":
        return Path(str(node.get("file", ""))).stem or str(node.get("id", ""))
    if ntype == "group":
        return str(node.get("label") or node.get("id") or "")
    if ntype == "link":
        return str(node.get("url") or node.get("id") or "")
    first = str(node.get("text", "")).strip().splitlines()[:1]
    snippet = first[0].lstrip("# ").strip() if first else str(node.get("id", ""))
    return snippet[:20] + ("…" if len(snippet) > 20 else "")


def _auto_sides(src: dict[str, Any], dst: dict[str, Any]) -> tuple[str, str]:
    sx = float(src["x"]) + float(src["width"]) / 2.0
    sy = float(src["y"]) + float(src["height"]) / 2.0
    dx = float(dst["x"]) + float(dst["width"]) / 2.0
    dy = float(dst["y"]) + float(dst["height"]) / 2.0
    vx, vy = dx - sx, dy - sy
    if abs(vx) >= abs(vy):
        return ("right", "left") if vx >= 0 else ("left", "right")
    return ("bottom", "top") if vy >= 0 else ("top", "bottom")


def _anchor(node: dict[str, Any], side: str) -> tuple[float, float]:
    x = float(node["x"])
    y = float(node["y"])
    w = float(node["width"])
    h = float(node["height"])
    if side == "top":
        return (x + w / 2.0, y)
    if side == "bottom":
        return (x + w / 2.0, y + h)
    if side == "left":
        return (x, y + h / 2.0)
    if side == "right":
        return (x + w, y + h / 2.0)
    raise ValueError(side)


def _side_vec(side: str) -> tuple[float, float]:
    return {"top": (0.0, -1.0), "bottom": (0.0, 1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}[side]


def _bezier_point(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u**3 * p0[0] + 3.0 * u**2 * t * p1[0] + 3.0 * u * t**2 * p2[0] + t**3 * p3[0],
        u**3 * p0[1] + 3.0 * u**2 * t * p1[1] + 3.0 * u * t**2 * p2[1] + t**3 * p3[1],
    )


def _estimate_label_box(cx: float, cy: float, label: str) -> tuple[float, float, float, float]:
    cjk = sum(1 for ch in label if ord(ch) > 127)
    asc = len(label) - cjk
    w = 18.0 * cjk + 10.0 * asc + 28.0
    h = 34.0
    return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)


def _conservative_label_width(label: str) -> float:
    cjk = sum(1 for ch in label if ord(ch) > 127)
    asc = len(label) - cjk
    return LABEL_GAP_CJK_W * cjk + LABEL_GAP_ASCII_W * asc + LABEL_GAP_PAD_W


def check_canvas_file(
    path: Path,
    *,
    display_path: str | None = None,
    vault_root: Path | None = None,
    check_files: bool = True,
    file_title_h: float = DEFAULT_FILE_TITLE_HEIGHT,
    group_title_h: float = DEFAULT_GROUP_TITLE_HEIGHT,
    min_gap: float = DEFAULT_MIN_GAP,
) -> tuple[list[dc.Finding], int, int]:
    """檢查單一 `.canvas` 檔，回傳 `(findings, node_count, edge_count)`。"""
    shown = display_path or str(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ([dc.Finding("invalid-json", shown, None, f"無法以 UTF-8 讀取：{exc}")], 0, 0)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return ([dc.Finding("invalid-json", shown, exc.lineno, f"JSON 語法錯誤（第 {exc.colno} 欄）：{exc.msg}")], 0, 0)

    if not isinstance(data, dict):
        return ([dc.Finding("schema-error", shown, 1, "頂層必須為 JSON 物件")], 0, 0)

    line_map = _id_line_map(raw)
    findings: list[dc.Finding] = []
    raw_nodes = data.get("nodes", [])
    raw_edges = data.get("edges", [])
    if not isinstance(raw_nodes, list):
        findings.append(dc.Finding("schema-error", shown, None, "nodes 必須為陣列"))
        raw_nodes = []
    if not isinstance(raw_edges, list):
        findings.append(dc.Finding("schema-error", shown, None, "edges 必須為陣列"))
        raw_edges = []

    seen_ids: set[str] = set()
    valid_nodes: list[dict[str, Any]] = []
    node_map: dict[str, dict[str, Any]] = {}
    root = vault_root.resolve() if vault_root is not None else _find_vault_root(path)

    for idx, node in enumerate(raw_nodes):
        if not isinstance(node, dict):
            findings.append(dc.Finding("schema-error", shown, None, f"nodes[{idx}] 必須為物件"))
            continue
        nid = node.get("id")
        ln = line_map.get(nid) if isinstance(nid, str) else None
        if not isinstance(nid, str) or not nid.strip():
            findings.append(dc.Finding("schema-error", shown, ln, f"nodes[{idx}] 缺少非空字串 id"))
            continue
        if nid in seen_ids:
            findings.append(dc.Finding("schema-error", shown, ln, f"節點 id {nid!r} 重複"))
            continue
        seen_ids.add(nid)

        ntype = node.get("type")
        if ntype not in VALID_NODE_TYPES:
            findings.append(dc.Finding("schema-error", shown, ln, f"節點 {nid!r} 的 type {ntype!r} 不在允許類型內"))
            continue
        if not all(_is_number(node.get(k)) for k in ("x", "y", "width", "height")):
            findings.append(dc.Finding("schema-error", shown, ln, f"節點 {nid!r} 的 x/y/width/height 必須為有限數值"))
            continue
        if float(node["width"]) <= 0 or float(node["height"]) <= 0:
            findings.append(dc.Finding("schema-error", shown, ln, f"節點 {nid!r} 的 width/height 必須大於 0"))
            continue

        if ntype == "text" and not isinstance(node.get("text"), str):
            findings.append(dc.Finding("schema-error", shown, ln, f"text 節點 {nid!r} 缺少字串欄位 text"))
            continue
        if ntype == "link" and (not isinstance(node.get("url"), str) or not node["url"].strip()):
            findings.append(dc.Finding("schema-error", shown, ln, f"link 節點 {nid!r} 缺少非空字串 url"))
            continue
        if ntype == "file":
            fpath = node.get("file")
            if not isinstance(fpath, str) or not fpath.strip():
                findings.append(dc.Finding("schema-error", shown, ln, f"file 節點 {nid!r} 缺少非空字串 file"))
                continue
            if check_files and not (root / fpath).exists():
                findings.append(dc.Finding("missing-file", shown, ln, f"file 節點找不到目標檔案：{fpath}"))

        valid_nodes.append(node)
        node_map[nid] = node

    valid_edges: list[dict[str, Any]] = []
    for idx, edge in enumerate(raw_edges):
        if not isinstance(edge, dict):
            findings.append(dc.Finding("schema-error", shown, None, f"edges[{idx}] 必須為物件"))
            continue
        eid = edge.get("id")
        ln = line_map.get(eid) if isinstance(eid, str) else None
        if not isinstance(eid, str) or not eid.strip():
            findings.append(dc.Finding("schema-error", shown, ln, f"edges[{idx}] 缺少非空字串 id"))
            continue
        if eid in seen_ids:
            findings.append(dc.Finding("schema-error", shown, ln, f"邊 id {eid!r} 與既有節點或邊重複"))
            continue
        seen_ids.add(eid)

        from_id = edge.get("fromNode")
        to_id = edge.get("toNode")
        if not isinstance(from_id, str) or not isinstance(to_id, str):
            findings.append(dc.Finding("schema-error", shown, ln, f"邊 {eid!r} 缺少字串 fromNode/toNode"))
            continue
        for side_key in ("fromSide", "toSide"):
            if side_key in edge and edge[side_key] not in VALID_SIDES:
                findings.append(dc.Finding("schema-error", shown, ln, f"邊 {eid!r} 的 {side_key}={edge[side_key]!r} 無效"))
                break
        else:
            for end_key in ("fromEnd", "toEnd"):
                if end_key in edge and edge[end_key] not in VALID_ENDS:
                    findings.append(dc.Finding("schema-error", shown, ln, f"邊 {eid!r} 的 {end_key}={edge[end_key]!r} 無效"))
                    break
            else:
                if from_id not in node_map or to_id not in node_map:
                    missing = [x for x in (from_id, to_id) if x not in node_map]
                    findings.append(dc.Finding("broken-edge", shown, ln, f"邊 {eid!r} 指向不存在的節點：{', '.join(missing)}"))
                    continue
                valid_edges.append(edge)

    # 幾何檢查僅在所有節點有效位置清楚時執行（逐對檢查有效節點）
    non_groups = [n for n in valid_nodes if n["type"] != "group"]
    groups = [n for n in valid_nodes if n["type"] == "group"]

    eff_boxes = {n["id"]: _effective_box(n, file_title_h=file_title_h, group_title_h=group_title_h) for n in valid_nodes}
    raw_boxes = {n["id"]: _raw_box(n) for n in valid_nodes}

    # 1. node-overlap
    for i, a in enumerate(non_groups):
        for b in non_groups[i + 1 :]:
            ba, bb = eff_boxes[a["id"]], eff_boxes[b["id"]]
            if _boxes_overlap(ba, bb, pad=min_gap):
                ln = line_map.get(a["id"]) or line_map.get(b["id"])
                findings.append(
                    dc.Finding(
                        "node-overlap",
                        shown,
                        ln,
                        f"節點「{_node_label(a)}」與「{_node_label(b)}」的有效外框（含外部檔名高 {file_title_h:g}px）間距小於 {min_gap:g}px",
                    )
                )

    # 2. group-overlap（完全嵌套的子群組不報重疊）
    for i, g1 in enumerate(groups):
        for g2 in groups[i + 1 :]:
            r1, r2 = raw_boxes[g1["id"]], raw_boxes[g2["id"]]
            if _contains(r1, r2) or _contains(r2, r1):
                continue
            if _boxes_overlap(eff_boxes[g1["id"]], eff_boxes[g2["id"]], pad=min_gap):
                ln = line_map.get(g1["id"]) or line_map.get(g2["id"])
                findings.append(
                    dc.Finding(
                        "group-overlap",
                        shown,
                        ln,
                        f"群組「{_node_label(g1)}」與「{_node_label(g2)}」（含上方標題膠囊 {group_title_h:g}px）間距不足 {min_gap:g}px",
                    )
                )

    # 3. group-containment（子節點重心在群組內須完整留白；未歸屬節點不可壓到群組框線）
    for n in non_groups:
        nr = raw_boxes[n["id"]]
        ne = eff_boxes[n["id"]]
        cx, cy = (nr[0] + nr[2]) / 2.0, (nr[1] + nr[3]) / 2.0
        containing = [g for g in groups if raw_boxes[g["id"]][0] <= cx <= raw_boxes[g["id"]][2] and raw_boxes[g["id"]][1] <= cy <= raw_boxes[g["id"]][3]]
        if containing:
            owner = min(containing, key=lambda g: float(g["width"]) * float(g["height"]))
            gr = raw_boxes[owner["id"]]
            inner_ok = (gr[0] + GROUP_SIDE_PAD, gr[1] + GROUP_TOP_PAD, gr[2] - GROUP_SIDE_PAD, gr[3] - GROUP_SIDE_PAD)
            if not _contains(inner_ok, ne):
                findings.append(
                    dc.Finding(
                        "group-containment",
                        shown,
                        line_map.get(n["id"]),
                        f"節點「{_node_label(n)}」有效外框超出所屬群組「{_node_label(owner)}」或上緣留白不足（頂部須留 {GROUP_TOP_PAD:g}px、四周 {GROUP_SIDE_PAD:g}px）",
                    )
                )
        else:
            for g in groups:
                if _boxes_overlap(ne, eff_boxes[g["id"]], pad=0.0):
                    findings.append(
                        dc.Finding(
                            "group-containment",
                            shown,
                            line_map.get(n["id"]),
                            f"群組外節點「{_node_label(n)}」壓到群組「{_node_label(g)}」外框或標題膠囊",
                        )
                    )

    # 4, 5, 6: edge-through-node, label-on-node, label-on-label
    label_boxes: list[tuple[str, str, tuple[float, float, float, float]]] = []
    for edge in valid_edges:
        eid = edge["id"]
        src = node_map[edge["fromNode"]]
        dst = node_map[edge["toNode"]]
        auto_from, auto_to = _auto_sides(src, dst)
        from_side = edge.get("fromSide") or auto_from
        to_side = edge.get("toSide") or auto_to

        p0 = _anchor(src, from_side)
        p3 = _anchor(dst, to_side)
        dist = math.hypot(p3[0] - p0[0], p3[1] - p0[1])
        off = min(0.5 * dist, MAX_BEZIER_HANDLE)
        v1, v2 = _side_vec(from_side), _side_vec(to_side)
        p1 = (p0[0] + v1[0] * off, p0[1] + v1[1] * off)
        p2 = (p3[0] + v2[0] * off, p3[1] + v2[1] * off)
        elabel = edge.get("label") if isinstance(edge.get("label"), str) and edge.get("label", "").strip() else None
        edesc = f"「{elabel}」" if elabel else f"{eid}"

        for n in non_groups:
            if n["id"] in (src["id"], dst["id"]):
                continue
            nb = eff_boxes[n["id"]]
            for step in range(2, BEZIER_SAMPLES - 1):
                pt = _bezier_point(p0, p1, p2, p3, step / float(BEZIER_SAMPLES))
                if nb[0] <= pt[0] <= nb[2] and nb[1] <= pt[1] <= nb[3]:
                    findings.append(
                        dc.Finding(
                            "edge-through-node",
                            shown,
                            line_map.get(eid),
                            f"連線 {edesc} 穿過節點「{_node_label(n)}」的有效外框（請調整走線側邊、繞開走廊或移開該節點）",
                        )
                    )
                    break

        if elabel is not None:
            horizontal_gap = abs(p3[0] - p0[0])
            if {from_side, to_side} == {"left", "right"} and from_side != to_side:
                need = _conservative_label_width(elabel)
                if need > horizontal_gap:
                    findings.append(
                        dc.Finding(
                            "label-wider-than-gap",
                            shown,
                            line_map.get(eid),
                            f"邊線標籤「{elabel}」估計寬 {need:.0f}px，超過兩端節點間走廊 {horizontal_gap:.0f}px，實機會被卡片或群組框切到（請拉寬間距或縮短標籤）",
                        )
                    )
            mid = _bezier_point(p0, p1, p2, p3, 0.5)
            lb = _estimate_label_box(mid[0], mid[1], elabel)
            for n in non_groups:
                if _boxes_overlap(lb, eff_boxes[n["id"]], pad=LABEL_NODE_PAD):
                    findings.append(
                        dc.Finding(
                            "label-on-node",
                            shown,
                            line_map.get(eid),
                            f"邊線標籤「{elabel}」壓到節點「{_node_label(n)}」（帶標籤連線建議水平間距 >= 200px、垂直 >= 130px）",
                        )
                    )
            for g in groups:
                if _boxes_overlap(lb, _group_title_box(g, group_title_h=group_title_h), pad=LABEL_NODE_PAD):
                    findings.append(
                        dc.Finding(
                            "label-on-node",
                            shown,
                            line_map.get(eid),
                            f"邊線標籤「{elabel}」壓到群組「{_node_label(g)}」的外部標題膠囊（請拉寬群組間走廊）",
                        )
                    )
            label_boxes.append((eid, elabel, lb))

    for i, (eid1, lbl1, box1) in enumerate(label_boxes):
        for _eid2, lbl2, box2 in label_boxes[i + 1 :]:
            if _boxes_overlap(box1, box2, pad=LABEL_LABEL_PAD):
                findings.append(
                    dc.Finding(
                        "label-on-label",
                        shown,
                        line_map.get(eid1),
                        f"邊線標籤「{lbl1}」與「{lbl2}」在中點位置重疊（請錯開連線錨點或分開節點距離）",
                    )
                )

    return (findings, len(valid_nodes), len(valid_edges))


def collect_canvas_files(paths: list[Path]) -> list[Path]:
    """展開目錄；SKIP_DIRS 只套用在給定目錄之下，直接指定的路徑照樣檢查。"""
    found: list[Path] = []
    for p in paths:
        dc.require_path(p)
        if p.is_file():
            if p.suffix.lower() == CANVAS_SUFFIX:
                found.append(p)
            continue
        for cur, dirs, files in os.walk(p):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            found.extend(Path(cur) / f for f in sorted(files) if Path(f).suffix.lower() == CANVAS_SUFFIX)
    return found


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查 Obsidian Canvas（.canvas）結構與幾何版面是否壓疊。")
    parser.add_argument("paths", nargs="+", type=Path, help="要檢查的 .canvas 檔案或目錄")
    parser.add_argument("--vault-root", type=Path, default=None, help="檢驗 file 節點路徑的知識庫根目錄（預設自動往上找 .obsidian/.git）")
    parser.add_argument("--no-file-check", action="store_true", help="略過 missing-file 檢查（只測純幾何版面）")
    parser.add_argument(
        "--file-title-height",
        type=float,
        default=DEFAULT_FILE_TITLE_HEIGHT,
        help=f"file 節點上方浮動檔名預留高度 px（預設 {DEFAULT_FILE_TITLE_HEIGHT:g}）",
    )
    parser.add_argument(
        "--group-title-height",
        type=float,
        default=DEFAULT_GROUP_TITLE_HEIGHT,
        help=f"group 節點上方標題膠囊預留高度 px（預設 {DEFAULT_GROUP_TITLE_HEIGHT:g}）",
    )
    parser.add_argument(
        "--min-gap",
        type=float,
        default=DEFAULT_MIN_GAP,
        help=f"節點有效外框最小間距 px（預設 {DEFAULT_MIN_GAP:g}）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="印出 JSON：{ok, count, findings: [{rule, file, line, message}], files_checked, nodes_checked, edges_checked}",
    )
    parser.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    args = parser.parse_args(argv)

    if args.vault_root is not None and not args.vault_root.is_dir():
        raise dc.UsageError(f"找不到 --vault-root 目錄：{args.vault_root}")
    if args.file_title_height < 0 or args.group_title_height < 0 or args.min_gap < 0:
        raise dc.UsageError("--file-title-height、--group-title-height 與 --min-gap 不可為負數")

    files = collect_canvas_files(args.paths)
    findings: list[dc.Finding] = []
    total_nodes = total_edges = 0
    for f in files:
        f_issues, n_cnt, e_cnt = check_canvas_file(
            f,
            vault_root=args.vault_root,
            check_files=not args.no_file_check,
            file_title_h=args.file_title_height,
            group_title_h=args.group_title_height,
            min_gap=args.min_gap,
        )
        findings.extend(f_issues)
        total_nodes += n_cnt
        total_edges += e_cnt

    return dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=args.limit,
        summary=f"檢查 {len(files)} 檔（{total_nodes} 節點、{total_edges} 連線），發現 {len(findings)} 個問題",
        extra={"files_checked": len(files), "nodes_checked": total_nodes, "edges_checked": total_edges},
    )


if __name__ == "__main__":
    sys.exit(dc.run(main))
