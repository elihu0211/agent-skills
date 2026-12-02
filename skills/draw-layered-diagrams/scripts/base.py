"""兩種繪圖模式共用的基礎：估字寬、SVG 畫布、標題與結論。系列圖的一致風格由這裡界定；
顏色與字型不在程式裡，由畫布帶著的品牌（brand.py 從專案的 _brand.yml 換算）決定。"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

from brand import FAMILIES, Theme

MARGIN, LABEL_W, LABEL_GAP = 30, 300, 20
HEAD_Y = 165
# 畫布寬：兩種模式各從自己的預設寬起、每次加 WIDTH_STEP，取放得下所有文字的最小寬，最多到 WIDTH_MAX
WIDTH_STEP, WIDTH_MAX = 100, 3000
# 虛線樣式：層帶框與層名面板分隔線、方塊與群組框、連線、層間說明框的貫穿線
BAND_DASH, BOX_DASH, EDGE_DASH, BRIDGE_DASH = "10 7", "8 6", "9 6", "6 5"
# 方塊內各行（標題、重點、補充）的字級與字重
LINE_STYLE = ((22, 800), (18, 700), (16, 500))


@dataclass
class Issue:
    rule: str  # schema｜brand｜overflow｜layout｜png
    where: str
    message: str


# 版面由引擎算、規格不能寫的鍵。舊規格寫了就明白擋下：照寫的值畫會蓋掉引擎的結果，默默忽略又會讓作者以為還有作用
COMPUTED = {
    "width": "畫布寬",
    "pad": "層內留白",
    "row_gap": "列距",
    "gap": "層間距",
    "title_lines": "標題斷行",
    "channel": "折線中段的位置",
    "depth": "ㄩ字回路的深度",
    "label_at": "標籤位置",
    "shift": "標籤位置",
}


def unknown_key(key: str, known) -> str:
    if key in COMPUTED:
        return f"{COMPUTED[key]}由引擎算，刪掉 {key}"
    return f"不認得的鍵；可用：{', '.join(sorted(known))}"


def family_issue(where: str, required: bool = False) -> Issue:
    """色族名稱不認得：色族是規格的固定用語，實際顏色由品牌換算（見 brand.py）。"""
    prefix = "必填，" if required else ""
    return Issue("schema", where, f"{prefix}色族只有：{', '.join(FAMILIES)}")


def is_text(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def width(text: str, size: float, bold: bool = False) -> float:
    """估字串顯示寬：東亞寬/全形字元（East Asian Width W/F）一字寬，英數依大小寫與粗細折算（偏保守，寧可多報溢出）。
    只看字元類別、不看字型名稱：品牌換字型時版面與溢字守門照舊，比例要涵蓋常見的無襯線字型。"""
    total = 0.0
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            total += size
        elif ch.isupper():
            total += size * (0.70 if bold else 0.66)
        elif ch in " il.,:;|!'":
            total += size * 0.30
        else:
            total += size * (0.60 if bold else 0.56)
    return total


def canvas_widths(start: int) -> range:
    return range(start, WIDTH_MAX + 1, WIDTH_STEP)


class Canvas:
    """累積 SVG 片段，順手記下估寬超出可用空間的字串；theme 是這張圖的品牌色與字型。"""

    def __init__(self, theme: Theme) -> None:
        self.theme = theme
        self.parts: list[str] = []
        self.issues: list[Issue] = []

    def check(self, where: str, s: str, size: float, bold: bool, room: float) -> None:
        need = width(s, size, bold)
        if need > room:
            self.issues.append(Issue("overflow", where, f"「{s}」估 {need:.0f}px，可用 {room:.0f}px：縮短字句"))

    def text(self, x, y, s, size, fill, weight=400, where=None, room=None, extra=""):
        if room is not None:
            self.check(where or s, s, size, weight >= 600, room)
        self.parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="middle"{extra}>{escape(s)}</text>'
        )

    def rect(self, x, y, w, h, r, fill, stroke, sw=2.0, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )


def draw_title(c: Canvas, w: int, m: dict) -> None:
    """標題與副標用品牌的標題字型，其餘的字跟著整張圖的內文字型。"""
    t = c.theme
    heading = f" font-family={quoteattr(t.heading)}" if t.heading != t.body else ""
    c.text(w / 2, 78, m["title"], 50, t.ink, 800, "title", w - 60, f' letter-spacing="3"{heading}')
    if m["subtitle"]:
        c.text(w / 2, 128, m["subtitle"], 23, t.subtle, 600, "subtitle", w - 60, f' letter-spacing="1"{heading}')


def draw_footer(c: Canvas, w: int, bottom: float, footer: str) -> int:
    """畫結論列並回傳畫布高。"""
    if not footer:
        return int(bottom + 40)
    text = footer if footer.startswith("★") else f"★ {footer}"
    c.text(w / 2, bottom + 62, text, 27, c.theme.ink, 800, "footer", w - 60, ' letter-spacing="1"')
    return int(bottom + 100)


def draw_band_frame(c: Canvas, x0: float, x1: float, y: float, height: float, color: str, dashed: bool) -> None:
    """淡色層帶加左側較深的層名面板。"""
    tone = c.theme.tone(color)
    fill, label_fill, border = tone.fill, tone.panel, tone.border
    dash = BAND_DASH if dashed else None
    c.rect(x0, y, x1 - x0, height, 18, fill, border, 2, dash)
    c.parts.append(
        f'<path d="M{x0 + 18},{y} H{x0 + LABEL_W} V{y + height} H{x0 + 18} '
        f'a18,18 0 0 1 -18,-18 V{y + 18} a18,18 0 0 1 18,-18 Z" fill="{label_fill}"/>'
    )
    line_dash = f' stroke-dasharray="{BAND_DASH}"' if dash else ""
    c.parts.append(
        f'<line x1="{x0 + LABEL_W}" y1="{y + 2}" x2="{x0 + LABEL_W}" y2="{y + height - 2}" '
        f'stroke="{border}" stroke-width="2"{line_dash}/>'
    )
    c.rect(x0, y, x1 - x0, height, 18, "none", border, 2, dash)


def wrap_svg(c: Canvas, w: int, h: int, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f"font-family={quoteattr(c.theme.body)}><title>{escape(title)}</title>"
        f'<rect width="{w}" height="{h}" fill="{c.theme.white}"/>' + "".join(c.parts) + "</svg>"
    )
