"""平面幾何：矩形與正交線段的相交、共線與化簡，單位一律英吋。

架構圖的繞線（`blocks/_arch_edges.py`）、流程圖的排版（`flowlayout.py`）與標籤避讓都用這一份判斷，
「碰到了沒有」在每張圖才是同一個答案。只算數字，不讀設計參數、不碰 python-pptx。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

Point = tuple[float, float]
Segment = tuple[Point, Point]
Rect = tuple[float, float, float, float]  # x, y, 寬, 高

TOL = 0.01  # 邊界相貼不算重疊
EPS = 1e-6  # 座標相同的浮點容差


def overlaps(a: Rect, b: Rect) -> bool:
    """兩個矩形的內部有沒有重疊；邊界相貼（差在 `TOL` 以內）不算。"""
    return (
        a[0] < b[0] + b[2] - TOL and b[0] < a[0] + a[2] - TOL and a[1] < b[1] + b[3] - TOL and b[1] < a[1] + a[3] - TOL
    )


def segment_rect(s: Segment) -> Rect:
    """線段當成以線為中心、厚 `TOL` 的細長矩形：沿著方框邊線走不算穿過，四個方向一致。"""
    (x1, y1), (x2, y2) = s
    half = TOL / 2
    return min(x1, x2) - half, min(y1, y2) - half, abs(x2 - x1) + TOL, abs(y2 - y1) + TOL


def strikes(segments: Iterable[Segment], box: Rect) -> bool:
    """有沒有任何一段線經過矩形內部。"""
    return any(overlaps(segment_rect(s), box) for s in segments)


def length(s: Segment) -> float:
    """正交線段的長（斜線時是水平加垂直的距離）。"""
    return abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1])


def longest_middle(segments: Sequence[Segment]) -> Point:
    """折線最長一段的中點：阻斷的「✕」畫在這裡，離兩端的方框與轉角最遠。"""
    (x1, y1), (x2, y2) = max(segments, key=length)
    return (x1 + x2) / 2, (y1 + y2) / 2


def simplify(points: Sequence[Point]) -> list[Point]:
    """去掉重複點與同一直線上的中間點（含折返：折返後再檢查相交，會被擋下）。"""
    out: list[Point] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < EPS and abs(out[-1][1] - p[1]) < EPS:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (abs(ax - bx) < EPS and abs(bx - p[0]) < EPS) or (abs(ay - by) < EPS and abs(by - p[1]) < EPS):
                out[-1] = p
                continue
        out.append(p)
    return out


def _flat(s: Segment) -> bool:
    return abs(s[0][1] - s[1][1]) < EPS


def _span(s: Segment, axis: int) -> tuple[float, float]:
    return min(s[0][axis], s[1][axis]), max(s[0][axis], s[1][axis])


def crosses(s: Segment, other: Segment) -> bool:
    """一橫一直的兩段在彼此內部相交（十字交叉）；端點相接、平行重疊不算。"""
    if _flat(s) == _flat(other):
        return False
    level, upright = (s, other) if _flat(s) else (other, s)
    (x_lo, x_hi), (y_lo, y_hi) = _span(level, 0), _span(upright, 1)
    return x_lo + TOL < upright[0][0] < x_hi - TOL and y_lo + TOL < level[0][1] < y_hi - TOL


def shares(s: Segment, other: Segment, near: float = TOL) -> bool:
    """兩段平行、相距不到 `near`，而且重疊超過 `near`：看起來像同一條線。"""
    if _flat(s) != _flat(other):
        return False
    run = 0 if _flat(s) else 1
    (a_lo, a_hi), (b_lo, b_hi) = _span(s, run), _span(other, run)
    return abs(s[0][1 - run] - other[0][1 - run]) < near and min(a_hi, b_hi) - max(a_lo, b_lo) > near
