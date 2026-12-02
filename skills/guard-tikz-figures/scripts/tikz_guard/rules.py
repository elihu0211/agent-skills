"""規則與門檻：量測後的幾何規則（lint）與讀原始碼就判斷得了的靜態規則（static_issues）。

每條規則的量法、門檻與修法寫在 ../../references/rules.md；這裡的數字改了，那份文件要一起改。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# 量測後判斷的規則；compile 是圖本身編不過
RULES = ("node-overlap", "edge-through-node", "label-on-node", "label-on-label", "label-on-arrow",
         "text-overflow", "edge-overlap", "figure-width", "compile")
# 讀原始碼就判斷得了、不必編譯的規則（--static-only 只跑這些；完整檢查也跑）
STATIC_RULES = ("abs-coord", "pos-near-arrow", "invalid-allow")
# 放行註記能放行的規則；invalid-allow 檢查的是註記本身，不能被註記放行
ALLOWABLE = (*RULES, "abs-coord", "pos-near-arrow")

# 門檻（PDF 點，約等於 TeX pt）
SHRINK = 2.0         # 判斷「穿過」時節點先內縮，接在邊界上的起訖點不算穿過
OVERLAP_MIN = 6.0    # 兩條線共線重疊超過這個長度才算疊在一起
COLLINEAR = 0.8      # 平行線段相距這麼近就算共線
SAME_PORT = 1.5      # 兩條線的端點這麼近算同一接點（分岔、匯流）
LABEL_TOL = 0.5      # 標籤框先內縮這麼多再判斷壓疊（貼邊不算）
LABEL_AREA = 2.0     # 標籤框和節點重疊面積超過這個才算（角落擦過一點不算）
TEXT_TOL = 0.5       # 字可以壓進框線多少
TIP_COVER = 0.25     # 標籤蓋住箭頭面積超過這個比例才算（標籤貼著自己的線、擦過翼尖不算）
POS_NEAR_ARROW = 0.85  # 標籤的 pos 到這裡以上就落在箭頭上

ABS_COORD = re.compile(r"\bat\s*\(\s*[-+]?\.?\d")
POS = re.compile(r"\bpos\s*=\s*([0-9]*\.?[0-9]+)")


@dataclass
class Issue:
    rule: str
    message: str
    nodes: list = field(default_factory=list)


def static_issues(figure) -> list[Issue]:
    """不需編譯的檢查：放行註記拼錯或沒寫原因、數值絕對座標、pos 落在箭頭上。"""
    from .source import mask_comments

    issues: list[Issue] = []
    for pragma in figure.pragmas:
        if pragma.unknown:
            issues.append(Issue("invalid-allow", f"放行註記有不認得或不能放行的規則：{', '.join(pragma.unknown)}"
                                                 f"（可放行：{', '.join(ALLOWABLE)}）"))
        if not pragma.reason:
            issues.append(Issue("invalid-allow", "放行註記要在同一行寫原因：% tikz-guard: allow <規則>  % <原因>"))
    masked = mask_comments(figure.code)
    if ABS_COORD.search(masked):
        issues.append(Issue("abs-coord", "偵測到數值絕對座標 at (x, y)：改用 positioning 相對定位（below=of／right=of）"))
    for m in POS.finditer(masked):
        if float(m.group(1)) >= POS_NEAR_ARROW:
            issues.append(Issue("pos-near-arrow", f"標籤 pos={m.group(1)} 落在箭頭上：移到線段中段（0.4～0.6）"))
    return issues


def lint(scene, min_gap: float, max_width: float | None) -> list[Issue]:
    """量測後的幾何規則。"""
    from shapely.geometry import LineString, box

    issues: list[Issue] = []

    def add(rule, message, *items):
        names = [i.name() for i in items]
        if not any(x.rule == rule and x.message == message for x in issues):
            issues.append(Issue(rule, message, names))

    nodes, containers = scene.nodes, scene.containers
    # 1. 節點互壓、太近；外框切過不屬於它的節點、兩個外框交疊
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            overlap = a.outline.intersection(b.outline).area
            if overlap > 1.0:
                add("node-overlap", f"節點 {a.name()} 和 {b.name()} 重疊：用相對定位拉開（加大 node distance，或改 below=of 的對象）", a, b)
                continue
            gap = a.outline.distance(b.outline) - (a.lw + b.lw) / 2
            if gap < min_gap:
                add("node-overlap", f"節點 {a.name()} 和 {b.name()} 間距只有 {max(gap, 0):.1f}pt（下限 {min_gap}）：加大 node distance", a, b)
    for c in containers:
        for n in nodes:
            if n not in c.members and c.outline.intersection(n.outline).area > 1.0:
                add("node-overlap", f"{c.name()} 切過節點 {n.name()}：把它放進 fit 清單，或移到外框外", c, n)
    for i, a in enumerate(containers):
        for b in containers[i + 1 :]:
            inter = a.outline.intersection(b.outline).area
            if inter > 1.0 and inter < min(a.outline.area, b.outline.area) - 1.0:
                add("node-overlap", f"{a.name()} 和 {b.name()} 交疊：拉開兩組節點，或讓一個外框完整包住另一個", a, b)

    # 2. 連線穿過兩端以外的節點
    for e in scene.edges:
        if e.guide:
            continue  # 生命線、時間軸之類的導引虛線：被 note、activation 蓋住是慣例
        line = LineString(e.pts)
        for n in nodes:
            if n in e.ends:
                continue
            inner = n.outline.buffer(-SHRINK)
            if not inner.is_empty and line.intersects(inner):
                add("edge-through-node", f"{e.name()} 穿過節點 {n.name()}：用 -| 或 |- 繞開，或經過轉折點 ([xshift=…]…) 走節點外側", n)

    # 3. 標籤壓到節點、其他標籤、箭頭
    for i, lab in enumerate(scene.labels):
        x0, y0, x1, y1 = lab.rect
        rect = box(x0 + LABEL_TOL, y0 + LABEL_TOL, x1 - LABEL_TOL, y1 - LABEL_TOL)
        if rect.is_empty:
            continue
        for n in nodes:
            if rect.intersection(n.outline).area > LABEL_AREA:
                add("label-on-node", f"標籤「{lab.text}」壓到節點 {n.name()}：改 pos 或 above／below／left／right，或拉開節點", n)
        for other in scene.labels[i + 1 :]:
            if rect.intersection(box(*other.rect)).area > 0.5:
                add("label-on-label", f"標籤「{lab.text}」和「{other.text}」重疊：錯開 pos，或放到線的另一側")
        for tip in scene.tips:
            if rect.intersection(tip).area > max(1.0, TIP_COVER * tip.area):
                owner = next((e for e in scene.edges if tip in e.tips), None)
                whose = owner.name() if owner else "連線"
                add("label-on-arrow", f"標籤「{lab.text}」蓋住{whose}的箭頭：pos 往線段中間移，或拉開兩端節點")

    # 4. 字超出節點外形
    for n in nodes:
        limit = n.outline.buffer(-n.lw / 2 + TEXT_TOL)
        for t in n.texts:
            if not limit.contains(t["box"]):
                add("text-overflow", f"「{t['text'].strip()}」超出節點 {n.name()} 的外形：縮短字句、用 \\\\ 換行或加 text width；"
                                     "菱形加大 inner sep 或 aspect", n)
                break

    # 5. 兩條連線有一段疊在一起
    edges = scene.edges
    for i, a in enumerate(edges):
        for b in edges[i + 1 :]:
            if a.seq == b.seq:
                continue
            if any(math.dist(p, q) < SAME_PORT for p in (a.pts[0], a.pts[-1]) for q in (b.pts[0], b.pts[-1])):
                continue  # 同一接點分岔或匯流，共用線段是刻意的
            length = max((_overlap(p, q, r, s) for p, q in _straight(a) for r, s in _straight(b)), default=0)
            if length > OVERLAP_MIN:
                add("edge-overlap", f"{a.name()} 和{b.name()}有 {length:.0f}pt 疊在一起：錯開接點（如 .north east）或轉折位置")

    # 6. 圖寬
    if max_width and scene.size[0] > max_width + 0.5:
        add("figure-width", f"圖寬 {scene.size[0] / 72 * 2.54:.1f}cm 超過上限 {max_width}："
                            "縮小 node distance、文字換行，或改成直向排列")
    return issues


def _straight(e):
    for k, ok in enumerate(e.straight):
        p, q = e.pts[k], e.pts[k + 1]
        if ok and math.dist(p, q) > OVERLAP_MIN:
            yield p, q


def _overlap(p, q, r, s) -> float:
    """兩條線段共線時的重疊長度，不共線回傳 0。"""
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    ex, ey = s[0] - r[0], s[1] - r[1]
    if abs(ux * ey - uy * ex) > math.sin(math.radians(1)) * math.hypot(ex, ey):
        return 0.0
    if any(abs((pt[0] - p[0]) * uy - (pt[1] - p[1]) * ux) > COLLINEAR for pt in (r, s)):
        return 0.0
    t1, t2 = sorted((pt[0] - p[0]) * ux + (pt[1] - p[1]) * uy for pt in (r, s))
    return max(0.0, min(length, t2) - max(0.0, t1))
