"""兩種繪圖模式共用的基礎：估字寬、SVG 畫布、標題與結論。尺寸與字級來自 design.py，
顏色與字型由畫布帶著的品牌（brand.py 從專案的 _brand.yml 換算）決定。"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

from brand import FAMILIES, Theme
from design import DESIGN

CANVAS, FRAME, PANEL, GLYPH = DESIGN.canvas, DESIGN.frame, DESIGN.panel, DESIGN.glyph


@dataclass
class Issue:
    rule: str  # schema｜brand｜overflow｜layout｜png
    where: str
    message: str


# 版面由引擎算、規格不能寫的鍵：寫了就點名擋下。照寫的值畫會蓋掉引擎的結果，默默忽略又會讓作者以為有作用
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
            total += size * (GLYPH.upper_bold if bold else GLYPH.upper)
        elif ch in " il.,:;|!'":
            total += size * GLYPH.narrow
        else:
            total += size * (GLYPH.other_bold if bold else GLYPH.other)
    return total


def canvas_widths(start: int) -> range:
    """畫布寬從模式的預設寬起逐級放寬，最多到 width_max。"""
    return range(start, CANVAS.width_max + 1, CANVAS.width_step)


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

    def text(self, x, y, s, size, fill, weight, where=None, room=None, extra=""):
        if room is not None:
            self.check(where or s, s, size, weight >= 600, room)
        self.parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="middle"{extra}>{escape(s)}</text>'
        )

    def rect(self, x, y, w, h, r, fill, stroke, sw, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )


def draw_title(c: Canvas, w: int, m: dict) -> None:
    """標題與副標用品牌的標題字型，其餘的字跟著整張圖的內文字型。"""
    t = c.theme
    heading = f" font-family={quoteattr(t.heading)}" if t.heading != t.body else ""
    for key, style, color in (("title", DESIGN.title, t.ink), ("subtitle", DESIGN.subtitle, t.subtle)):
        if m[key]:
            extra = f' letter-spacing="{style.spacing}"{heading}'
            c.text(w / 2, style.baseline, m[key], style.size, color, style.weight, key, w - 2 * CANVAS.margin, extra)


def draw_footer(c: Canvas, w: int, bottom: float, footer: str) -> int:
    """畫結論列並回傳畫布高。"""
    style = DESIGN.footer
    if not footer:
        return int(bottom + style.tail_empty)
    text = footer if footer.startswith("★") else f"★ {footer}"
    c.text(w / 2, bottom + style.baseline, text, style.size, c.theme.ink, style.weight, "footer",
           w - 2 * CANVAS.margin, f' letter-spacing="{style.spacing}"')
    return int(bottom + style.tail)


def draw_band_frame(c: Canvas, x0: float, x1: float, y: float, height: float, color: str, dashed: bool) -> None:
    """淡色層帶加左側較深的層名面板。"""
    tone = c.theme.tone(color)
    fill, label_fill, border = tone.fill, tone.panel, tone.border
    r, stroke, edge = FRAME.radius, FRAME.stroke, x0 + PANEL.width
    dash = FRAME.dash if dashed else None
    c.rect(x0, y, x1 - x0, height, r, fill, border, stroke, dash)
    c.parts.append(
        f'<path d="M{x0 + r},{y} H{edge} V{y + height} H{x0 + r} '
        f'a{r},{r} 0 0 1 -{r},-{r} V{y + r} a{r},{r} 0 0 1 {r},-{r} Z" fill="{label_fill}"/>'
    )
    line_dash = f' stroke-dasharray="{dash}"' if dash else ""
    c.parts.append(
        f'<line x1="{edge}" y1="{y + FRAME.rule_inset}" x2="{edge}" y2="{y + height - FRAME.rule_inset}" '
        f'stroke="{border}" stroke-width="{stroke}"{line_dash}/>'
    )
    c.rect(x0, y, x1 - x0, height, r, "none", border, stroke, dash)


def wrap_svg(c: Canvas, w: int, h: int, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f"font-family={quoteattr(c.theme.body)}><title>{escape(title)}</title>"
        f'<rect width="{w}" height="{h}" fill="{c.theme.white}"/>' + "".join(c.parts) + "</svg>"
    )
