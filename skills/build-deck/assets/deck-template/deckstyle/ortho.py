"""正交圖解共用的幾何：點、線段、方框，以及化簡折線、判斷重疊與共線。

流程圖的繞線（`flowlayout`）、架構圖的連線與散佈圖的名稱擺放都用這裡的判斷。單位英吋；不匯入其他模組。
"""

from __future__ import annotations

from collections.abc import Sequence

Point = tuple[float, float]
Segment = tuple[Point, Point]
Rect = tuple[float, float, float, float]  # x, y, 寬, 高

_EPS = 1e-6
_TOL = 0.01  # 邊界相貼不算重疊（英吋）


def simplify(points: Sequence[Point]) -> list[Point]:
    """去掉重複點與同一直線上的中間點（含折返：折返後再檢查相交，會被擋下）。"""
    out: list[Point] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < _EPS and abs(out[-1][1] - p[1]) < _EPS:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (abs(ax - bx) < _EPS and abs(bx - p[0]) < _EPS) or (abs(ay - by) < _EPS and abs(by - p[1]) < _EPS):
                out[-1] = p
                continue
        out.append(p)
    return out


def overlaps(a: Rect, b: Rect) -> bool:
    """兩個方框有沒有重疊；邊界相貼不算。"""
    return (
        a[0] < b[0] + b[2] - _TOL
        and b[0] < a[0] + a[2] - _TOL
        and a[1] < b[1] + b[3] - _TOL
        and b[1] < a[1] + a[3] - _TOL
    )


def segment_rect(p: Point, q: Point) -> Rect:
    """線段當成以線為中心、厚 `_TOL` 的細長方形：沿著方框邊線走不算穿過，四個方向一致。"""
    half = _TOL / 2
    return min(p[0], q[0]) - half, min(p[1], q[1]) - half, abs(q[0] - p[0]) + _TOL, abs(q[1] - p[1]) + _TOL


def shares(s: Segment, other: Segment, near: float = _TOL) -> bool:
    """兩段平行、相距不到 `near`，而且重疊超過 `near`：看起來像同一條線。"""
    flat = abs(s[0][1] - s[1][1]) < _EPS
    if flat != (abs(other[0][1] - other[1][1]) < _EPS):
        return False
    run = 0 if flat else 1  # 沿著線走的那一軸
    lo = max(min(p[run] for p in s), min(p[run] for p in other))
    hi = min(max(p[run] for p in s), max(p[run] for p in other))
    return abs(s[0][1 - run] - other[0][1 - run]) < near and hi - lo > near
