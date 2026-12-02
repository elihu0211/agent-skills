"""節點圖的固定風格：字級、行高、間距、線寬與箭頭大小。版面怎麼排由 layout 決定，這裡只有不隨內容變的數字。"""

from __future__ import annotations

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
# 線寬、箭頭長、箭頭半寬
WEIGHTS = {"normal": (2.4, 13, 7), "thick": (6.0, 20, 11)}
# 群組框內距由最長的箭頭推得：從外面接到成員的箭頭要整支落在框線內，和框線之間還看得到一小段線身
GROUP_PAD = max(head for _, head, _ in WEIGHTS.values()) + 8
PILL_SIZE, PILL_LINE_H, PILL_PAD = 18, 24, 26
CORNER, HOP = 10, 9
DEPTH = 46
