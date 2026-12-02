"""節點圖模式：層帶裡的節點照格線擺放，連線以直角折線接在節點邊上；規格含 rows 或 edges 時用這個模式。

規格宣告結構（節點在哪一層、哪一列、哪幾欄，誰連到誰、接哪一邊）；版面由引擎算：畫布寬、長標題斷行、折線中段、
回路深度、標籤位置與層內外的留白。擺不乾淨（線穿過方塊、標籤壓到東西、兩條線疊在一起）就逐條列出並停下。
無法避免的交叉在橫線上畫跳線弧，讀者才分得出兩條線沒有相接。

spec 檢查規格、geometry 是方框與走線的幾何、layout 排版、guard 守門、paint 畫 SVG、pipeline 串起來。
"""

from .pipeline import render
from .spec import is_graph, validate

__all__ = ["is_graph", "render", "validate"]
