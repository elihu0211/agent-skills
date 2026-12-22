# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Obsidian Canvas（.canvas）離線版面幾何與結構檢查器（純標準函式庫）。

結構依 JSON Canvas 1.0 規格，幾何依 Obsidian 實際的畫法（數值與來源在 assets/canvas-geometry.toml）：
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
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

CANVAS_SUFFIX = ".canvas"
SKIP_DIRS = frozenset(
    {".git", ".obsidian", ".venv", "venv", "node_modules", "_output", "__pycache__", ".pytest_cache", ".ruff_cache"}
)
VALID_NODE_TYPES = ("text", "file", "link", "group")
VALID_SIDES = ("top", "right", "bottom", "left")
VALID_ENDS = ("none", "arrow")

Point = tuple[float, float]
Box = tuple[float, float, float, float]

_CONFIG = tomllib.loads((Path(__file__).resolve().parents[1] / "assets" / "canvas-geometry.toml").read_text(encoding="utf-8"))
OBSIDIAN, POLICY = _CONFIG["obsidian"], _CONFIG["policy"]
CURVE_SAMPLES = 50


@dataclass(frozen=True)
class Geometry:
    """某個縮放比例下，標題與標籤各占多少畫布。"""

    zoom: float
    min_gap: float
    file_title: float
    group_title: float

    @classmethod
    def at(
        cls,
        zoom: float = POLICY["zoom"],
        *,
        min_gap: float = POLICY["min_gap"],
        file_title: float | None = None,
        group_title: float | None = None,
    ) -> Geometry:
        scale = 1 / math.sqrt(zoom)
        return cls(
            zoom,
            min_gap,
            math.ceil(OBSIDIAN["file_title"] * scale) if file_title is None else file_title,
            math.ceil(OBSIDIAN["group_title"] * scale) if group_title is None else group_title,
        )

    def title_height(self, node: dict[str, Any]) -> float:
        return {"file": self.file_title, "link": self.file_title, "group": self.group_title}.get(node["type"], 0.0)

    def outer_box(self, node: dict[str, Any]) -> Box:
        """節點外框加上框外上方的標題。"""
        x0, y0, x1, y1 = _box(node)
        return (x0, y0 - self.title_height(node), x1, y1)

    def title_box(self, node: dict[str, Any]) -> Box:
        x0, y0, x1, _ = _box(node)
        return (x0, y0 - self.title_height(node), x1, y0)

    def label_size(self, label: str) -> Point:
        """連線標籤的寬與高；超過最大寬度就換行。"""
        scale = 1 / math.sqrt(self.zoom)
        padding = 2 * OBSIDIAN["label_padding"]
        room = OBSIDIAN["label_max_width"] * scale - padding
        widths = [sum(_glyph_width(ch) for ch in line) for line in label.splitlines()]
        rows = sum(max(1, math.ceil(width / room)) for width in widths)
        return ((min(max(widths), room) + padding) * scale, (rows * OBSIDIAN["label_line"] + padding) * scale)


def _glyph_width(ch: str) -> float:
    if ord(ch) > 127:
        return OBSIDIAN["label_cjk"]
    return OBSIDIAN["label_upper"] if ch.isupper() else OBSIDIAN["label_other"]


class _Report:
    """收集一份畫布的問題；行號取自訊息所指的節點或連線 id。"""

    def __init__(self, shown: str, raw: str) -> None:
        self.shown = shown
        self.findings: list[dc.Finding] = []
        self.lines: dict[str, int] = {}
        for number, line in enumerate(raw.splitlines(), 1):
            for match in re.finditer(r'"id"\s*:\s*"([^"]+)"', line):
                self.lines.setdefault(match.group(1), number)

    def add(self, rule: str, message: str, *ids: Any) -> None:
        line = next((self.lines[i] for i in ids if isinstance(i, str) and i in self.lines), None)
        self.findings.append(dc.Finding(rule, self.shown, line, message))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _find_vault_root(canvas_path: Path) -> Path:
    resolved = canvas_path.resolve()
    for parent in resolved.parents:
        if (parent / ".obsidian").is_dir() or (parent / ".git").exists():
            return parent
    return resolved.parent


def _box(node: dict[str, Any]) -> Box:
    x, y = float(node["x"]), float(node["y"])
    return (x, y, x + float(node["width"]), y + float(node["height"]))


def _center(box: Box) -> Point:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _overlap(a: Box, b: Box, pad: float = 0.0) -> bool:
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def _contains(outer: Box, inner: Box) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def _name(node: dict[str, Any]) -> str:
    ntype = node["type"]
    if ntype == "file":
        return Path(node["file"]).stem or node["id"]
    if ntype == "group":
        return str(node.get("label") or node["id"])
    if ntype == "link":
        return node["url"]
    first = node["text"].strip().splitlines()[:1]
    snippet = first[0].lstrip("# ").strip() if first else node["id"]
    return snippet[:20] + ("…" if len(snippet) > 20 else "")


def _auto_side(node: dict[str, Any], other: dict[str, Any]) -> str:
    """連線沒寫 side 時 Obsidian 選的那一側：看對方中心落在哪個方位，方位的分界由自己的長寬比決定。"""
    (x, y), (ox, oy) = _center(_box(node)), _center(_box(other))
    angle = math.atan2(oy - y, ox - x)
    corner = math.atan2(float(node["height"]), float(node["width"]))
    if -corner < angle <= corner:
        return "right"
    if corner < angle <= math.pi - corner:
        return "bottom"
    if angle > math.pi - corner or angle <= corner - math.pi:
        return "left"
    return "top"


SIDE_VECTORS = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _anchor(node: dict[str, Any], side: str) -> Point:
    """卡片那一側的中點。"""
    box, (dx, dy) = _box(node), SIDE_VECTORS[side]
    cx, cy = _center(box)
    return (cx + dx * (box[2] - box[0]) / 2, cy + dy * (box[3] - box[1]) / 2)


def _curve(start: Point, start_side: str, end: Point, end_side: str) -> list[Point]:
    """連線的三次貝茲曲線，等分取樣；中間那一點是標籤的中心。"""

    def out(point: Point, side: str, distance: float) -> Point:
        dx, dy = SIDE_VECTORS[side]
        return (point[0] + dx * distance, point[1] + dy * distance)

    p0, p3 = out(start, start_side, OBSIDIAN["edge_offset"]), out(end, end_side, OBSIDIAN["edge_offset"])
    shortest, longest = OBSIDIAN["edge_handle"]
    handle = min(max(math.dist(p0, p3) / 2, shortest), longest)
    p1, p2 = out(p0, start_side, handle), out(p3, end_side, handle)
    points = []
    for step in range(CURVE_SAMPLES + 1):
        t = step / CURVE_SAMPLES
        weights = ((1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3)
        points.append(
            (sum(w * p[0] for w, p in zip(weights, (p0, p1, p2, p3))), sum(w * p[1] for w, p in zip(weights, (p0, p1, p2, p3))))
        )
    return points


def _valid_nodes(raw_nodes: list[Any], seen: set[str], report: _Report, root: Path | None) -> dict[str, dict[str, Any]]:
    """結構正確的節點（id → 節點）；`root` 是 None 時不查 file 節點的目標。"""
    nodes: dict[str, dict[str, Any]] = {}
    for index, node in enumerate(raw_nodes):
        if not isinstance(node, dict):
            report.add("schema-error", f"nodes[{index}] 必須為物件")
            continue
        nid, ntype = node.get("id"), node.get("type")
        if not isinstance(nid, str) or not nid.strip():
            report.add("schema-error", f"nodes[{index}] 缺少非空字串 id", nid)
            continue
        if nid in seen:
            report.add("schema-error", f"節點 id {nid!r} 重複", nid)
            continue
        seen.add(nid)
        if ntype not in VALID_NODE_TYPES:
            problem = f"節點 {nid!r} 的 type {ntype!r} 不在允許類型內"
        elif not all(_is_number(node.get(k)) for k in ("x", "y", "width", "height")):
            problem = f"節點 {nid!r} 的 x/y/width/height 必須為有限數值"
        elif float(node["width"]) <= 0 or float(node["height"]) <= 0:
            problem = f"節點 {nid!r} 的 width/height 必須大於 0"
        elif ntype == "text" and not isinstance(node.get("text"), str):
            problem = f"text 節點 {nid!r} 缺少字串欄位 text"
        elif ntype == "link" and not (isinstance(node.get("url"), str) and node["url"].strip()):
            problem = f"link 節點 {nid!r} 缺少非空字串 url"
        elif ntype == "file" and not (isinstance(node.get("file"), str) and node["file"].strip()):
            problem = f"file 節點 {nid!r} 缺少非空字串 file"
        else:
            if ntype == "file" and root is not None and not (root / node["file"]).exists():
                report.add("missing-file", f"file 節點找不到目標檔案：{node['file']}", nid)
            nodes[nid] = node
            continue
        report.add("schema-error", problem, nid)
    return nodes


def _valid_edges(raw_edges: list[Any], nodes: dict[str, dict[str, Any]], seen: set[str], report: _Report) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    for index, edge in enumerate(raw_edges):
        if not isinstance(edge, dict):
            report.add("schema-error", f"edges[{index}] 必須為物件")
            continue
        eid, ends = edge.get("id"), (edge.get("fromNode"), edge.get("toNode"))
        if not isinstance(eid, str) or not eid.strip():
            report.add("schema-error", f"edges[{index}] 缺少非空字串 id", eid)
            continue
        if eid in seen:
            report.add("schema-error", f"邊 id {eid!r} 與既有節點或邊重複", eid)
            continue
        seen.add(eid)
        allowed = {"fromSide": VALID_SIDES, "toSide": VALID_SIDES, "fromEnd": VALID_ENDS, "toEnd": VALID_ENDS}
        invalid = next((key for key, values in allowed.items() if key in edge and edge[key] not in values), None)
        if not all(isinstance(end, str) for end in ends):
            report.add("schema-error", f"邊 {eid!r} 缺少字串 fromNode/toNode", eid)
        elif invalid:
            report.add("schema-error", f"邊 {eid!r} 的 {invalid}={edge[invalid]!r} 無效", eid)
        elif missing := [end for end in ends if end not in nodes]:
            report.add("broken-edge", f"邊 {eid!r} 指向不存在的節點：{', '.join(missing)}", eid)
        else:
            edges.append(edge)
    return edges


def _check_boxes(cards: list[dict[str, Any]], groups: list[dict[str, Any]], geo: Geometry, report: _Report) -> None:
    """卡片與群組的外框（含框外標題）有沒有壓到。"""
    for i, a in enumerate(cards):
        for b in cards[i + 1 :]:
            if _overlap(geo.outer_box(a), geo.outer_box(b), geo.min_gap):
                report.add(
                    "node-overlap",
                    f"節點「{_name(a)}」與「{_name(b)}」的外框（file、link 卡片含上方 {geo.file_title:g}px 標題）間距小於 {geo.min_gap:g}px",
                    a["id"],
                    b["id"],
                )
    for i, a in enumerate(groups):
        for b in groups[i + 1 :]:
            nested = _contains(_box(a), _box(b)) or _contains(_box(b), _box(a))
            if not nested and _overlap(geo.outer_box(a), geo.outer_box(b), geo.min_gap):
                report.add(
                    "group-overlap",
                    f"群組「{_name(a)}」與「{_name(b)}」（含上方標題膠囊 {geo.group_title:g}px）間距不足 {geo.min_gap:g}px",
                    a["id"],
                    b["id"],
                )
    top, side = POLICY["group_top_pad"], POLICY["group_side_pad"]
    for card in cards:
        cx, cy = _center(_box(card))
        owners = [g for g in groups if _contains(_box(g), (cx, cy, cx, cy))]
        if owners:
            owner = min(owners, key=lambda g: float(g["width"]) * float(g["height"]))
            x0, y0, x1, y1 = _box(owner)
            if not _contains((x0 + side, y0 + top, x1 - side, y1 - side), geo.outer_box(card)):
                report.add(
                    "group-containment",
                    f"節點「{_name(card)}」的外框超出所屬群組「{_name(owner)}」或留白不足（頂部須留 {top:g}px、其他三邊 {side:g}px）",
                    card["id"],
                )
            continue
        for group in groups:
            if _overlap(geo.outer_box(card), geo.outer_box(group)):
                report.add("group-containment", f"群組外節點「{_name(card)}」壓到群組「{_name(group)}」外框或標題膠囊", card["id"])


def _check_lines(
    nodes: dict[str, dict[str, Any]], edges: list[dict[str, Any]], geo: Geometry, report: _Report
) -> None:
    """連線有沒有穿過別的卡片，標籤有沒有壓到卡片、標題膠囊或其他標籤。"""
    cards = [n for n in nodes.values() if n["type"] != "group"]
    groups = [n for n in nodes.values() if n["type"] == "group"]
    pad = POLICY["label_pad"]
    labels: list[tuple[str, str, Box]] = []
    for edge in edges:
        eid, src, dst = edge["id"], nodes[edge["fromNode"]], nodes[edge["toNode"]]
        ends = (src["id"], dst["id"])
        from_side = edge.get("fromSide") or _auto_side(src, dst)
        to_side = edge.get("toSide") or _auto_side(dst, src)
        start, end = _anchor(src, from_side), _anchor(dst, to_side)
        curve = _curve(start, from_side, end, to_side)
        label = edge["label"] if isinstance(edge.get("label"), str) and edge["label"].strip() else None

        for card in cards:
            x0, y0, x1, y1 = geo.outer_box(card)
            if card["id"] not in ends and any(x0 <= x <= x1 and y0 <= y <= y1 for x, y in curve):
                report.add(
                    "edge-through-node",
                    f"連線 {f'「{label}」' if label else eid} 穿過節點「{_name(card)}」的外框（請調整走線側邊、繞開走廊或移開該節點）",
                    eid,
                )
        if label is None:
            continue

        width, height = geo.label_size(label)
        size = f"邊線標籤「{label}」（縮放 {geo.zoom:.0%} 時約占 {width:.0f}×{height:.0f}px）"
        corridor = abs(end[0] - start[0])
        squeezed = {from_side, to_side} == {"left", "right"} and width + 2 * pad > corridor
        if squeezed:
            report.add(
                "label-wider-than-gap",
                f"{size}連同留白要 {width + 2 * pad:.0f}px，兩端之間只有 {corridor:.0f}px，會壓到卡片或群組框（請拉寬間距或縮短標籤）",
                eid,
            )
        x, y = curve[CURVE_SAMPLES // 2]
        box = (x - width / 2, y - height / 2, x + width / 2, y + height / 2)
        for card in cards:
            if not (squeezed and card["id"] in ends) and _overlap(box, geo.outer_box(card), pad):
                report.add("label-on-node", f"{size}壓到節點「{_name(card)}」，四周要留 {pad:g}px", eid)
        for group in groups:
            if _overlap(box, geo.title_box(group), pad):
                report.add("label-on-node", f"{size}壓到群組「{_name(group)}」的標題膠囊，四周要留 {pad:g}px（請拉寬群組間走廊）", eid)
        labels.append((eid, label, box))

    for i, (eid, label, box) in enumerate(labels):
        for _, other, other_box in labels[i + 1 :]:
            if _overlap(box, other_box, pad):
                report.add("label-on-label", f"邊線標籤「{label}」與「{other}」重疊（請錯開連線錨點或分開節點距離）", eid)


def check_canvas_file(
    path: Path,
    *,
    display_path: str | None = None,
    vault_root: Path | None = None,
    check_files: bool = True,
    geometry: Geometry | None = None,
) -> tuple[list[dc.Finding], int, int]:
    """檢查單一 `.canvas` 檔，回傳 `(findings, node_count, edge_count)`。"""
    shown = display_path or str(path)
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError) as exc:
        return ([dc.Finding("invalid-json", shown, None, f"無法以 UTF-8 讀取：{exc}")], 0, 0)
    except json.JSONDecodeError as exc:
        return ([dc.Finding("invalid-json", shown, exc.lineno, f"JSON 語法錯誤（第 {exc.colno} 欄）：{exc.msg}")], 0, 0)
    if not isinstance(data, dict):
        return ([dc.Finding("schema-error", shown, 1, "頂層必須為 JSON 物件")], 0, 0)

    report = _Report(shown, raw)
    lists: dict[str, list[Any]] = {}
    for key in ("nodes", "edges"):
        lists[key] = data.get(key, [])
        if not isinstance(lists[key], list):
            report.add("schema-error", f"{key} 必須為陣列")
            lists[key] = []

    seen: set[str] = set()
    root = (vault_root.resolve() if vault_root else _find_vault_root(path)) if check_files else None
    nodes = _valid_nodes(lists["nodes"], seen, report, root)
    edges = _valid_edges(lists["edges"], nodes, seen, report)
    geo = geometry or Geometry.at()
    _check_boxes([n for n in nodes.values() if n["type"] != "group"], [n for n in nodes.values() if n["type"] == "group"], geo, report)
    _check_lines(nodes, edges, geo, report)
    return (report.findings, len(nodes), len(edges))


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


def add_geometry_args(parser: argparse.ArgumentParser) -> None:
    """命令列與 hook 共用的幾何覆寫。"""
    default = Geometry.at()
    parser.add_argument(
        "--zoom", type=float, default=default.zoom, help=f"以哪個縮放比例判斷標題與標籤的大小（預設 {default.zoom:g}，也就是縮到全覽時）"
    )
    parser.add_argument(
        "--file-title-height", type=float, help=f"file、link 卡片上方標題的預留高度 px（不給就由 --zoom 換算，預設 {default.file_title:g}）"
    )
    parser.add_argument(
        "--group-title-height", type=float, help=f"group 上方標題膠囊的預留高度 px（不給就由 --zoom 換算，預設 {default.group_title:g}）"
    )
    parser.add_argument("--min-gap", type=float, default=default.min_gap, help=f"外框之間的最小間距 px（預設 {default.min_gap:g}）")


def geometry_from(args: argparse.Namespace) -> Geometry:
    if min(args.file_title_height or 0, args.group_title_height or 0, args.min_gap) < 0:
        raise dc.UsageError("--file-title-height、--group-title-height 與 --min-gap 不可為負數")
    if not 0 < args.zoom <= 1:
        raise dc.UsageError("--zoom 要大於 0、不超過 1")
    return Geometry.at(args.zoom, min_gap=args.min_gap, file_title=args.file_title_height, group_title=args.group_title_height)


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查 Obsidian Canvas（.canvas）結構與幾何版面是否壓疊。")
    parser.add_argument("paths", nargs="+", type=Path, help="要檢查的 .canvas 檔案或目錄")
    parser.add_argument("--vault-root", type=Path, default=None, help="檢驗 file 節點路徑的知識庫根目錄（預設自動往上找 .obsidian/.git）")
    parser.add_argument("--no-file-check", action="store_true", help="略過 missing-file 檢查（只測純幾何版面）")
    add_geometry_args(parser)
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
    geometry = geometry_from(args)

    files = collect_canvas_files(args.paths)
    findings: list[dc.Finding] = []
    total_nodes = total_edges = 0
    for f in files:
        f_issues, n_cnt, e_cnt = check_canvas_file(
            f,
            vault_root=args.vault_root,
            check_files=not args.no_file_check,
            geometry=geometry,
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
