"""`swimlane`：跨角色時序；奇偶交錯的泳道、跨泳道折線箭頭、序號徽章與下方的論證註記。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import (
    badge,
    badge_fill,
    card,
    edge_label_color,
    edge_style,
    line,
    note,
    note_height,
    rect,
    seg,
    split,
    text_box,
)
from ..measure import line_height, text_em
from ..outline import md_table, md_titled
from ..schema import INT, STR
from ..spec import SpecError, as_lines
from ..theme import Theme
from ._base import DOT_D, EDGE_INSET, TXT, Block, Context, pad_top_below_badge

_THESIS_GAP = 0.32  # 論證註記之間（英吋）


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    lanes: Sequence[dict[str, str]],
    steps: Sequence[dict[str, Any]],
    thesis: Sequence[dict[str, Any]] | None = None,
) -> float:
    """跨泳道時序與控制流架構圖：奇偶交錯泳道 + 跨泳道折線箭頭 + 圓形序號徽章 + 下方論證註記（無框，同右側論證欄）。"""
    nl = len(lanes)
    for k, st in enumerate(steps):
        if not 0 <= st["lane"] < nl:
            raise SpecError(
                f"步驟 {k + 1}「{st['title']}」的 lane={st['lane']} 超出泳道範圍 0–{nl - 1}（共 {nl} 條泳道）"
            )
    if steps and steps[0].get("edge_label"):
        raise SpecError(f"步驟 1「{steps[0]['title']}」不寫 edge-label：標籤寫在進來的箭頭上，第一步沒有箭頭進來")
    thesis_cols = split(t.layout.left, t.layout.width, len(thesis), _THESIS_GAP) if thesis else []
    thesis_h = max(
        (
            note_height(t, w, tc["title"], tc.get("body"), t.type.panel_title, t.type.panel_body, badge=tc.get("badge"))
            for (_, w), tc in zip(thesis_cols, thesis or (), strict=True)
        ),
        default=0.0,
    )
    thesis_gap = 0.26 if thesis else 0.0
    lane_area_h = height - thesis_h - thesis_gap
    lh = lane_area_h / nl
    lab_w = t.diagram.lane_label_w

    # 1. 繪製泳道背景列與左側角色標題
    for i, ln_info in enumerate(lanes):
        ly = y + i * lh
        rect(
            t,
            slide,
            t.layout.left,
            ly,
            t.layout.width,
            lh,
            fill=t.row_alt if i % 2 == 0 else t.white,
            line_color=t.rule,
            weight=t.line_hair,
        )
        line(t, slide, t.layout.left + lab_w, ly, 0, color=t.rule, vertical=True, h=lh)  # 左側分隔線

        name = ln_info["name"]
        sub = ln_info.get("sub", "")
        text_box(
            t,
            slide,
            t.layout.left + 0.12,
            ly + 0.06,
            lab_w - 0.20,
            lh - 0.12,
            [f"**{name}**", sub] if sub else [f"**{name}**"],
            size=t.size("swimlane", "lane"),
            color=t.gray,
            anchor=MSO_ANCHOR.MIDDLE,
            space=2,
        )

    # 2. 計算每個步驟方塊的幾何座標
    ns = len(steps)
    gx = t.layout.left + lab_w + 0.12
    gw = t.layout.width - lab_w - 0.20
    pitch = gw / ns
    bw = min(t.diagram.step_max_w, pitch - 0.16)
    bh = min(t.diagram.step_max_h, lh - 0.14)

    coords = []
    for k, st in enumerate(steps):
        lane_idx = st["lane"]
        sx = gx + k * pitch + (pitch - bw) / 2
        sy = y + lane_idx * lh + (lh - bh) / 2
        coords.append((sx, sy, lane_idx))

    # 3. 先畫跨泳道折線（水平段無箭頭、垂直段帶箭頭），再畫方塊蓋住端點
    for k in range(ns - 1):
        ax, ay, alane = coords[k]
        bx, by, blane = coords[k + 1]
        ay_mid = ay + bh / 2
        bx_mid = bx + bw / 2
        edge_color, is_dash = edge_style(t, steps[k + 1].get("edge"))
        if alane == blane:
            seg(t, slide, ax + bw + 0.02, ay_mid, bx - EDGE_INSET, ay_mid, color=edge_color, dash=is_dash)
        else:
            seg(t, slide, ax + bw, ay_mid, bx_mid, ay_mid, color=edge_color, dash=is_dash, arrow=False)
            y_end = by - EDGE_INSET if blane > alane else by + bh + EDGE_INSET
            seg(t, slide, bx_mid, ay_mid, bx_mid, y_end, color=edge_color, dash=is_dash)
        label = steps[k + 1].get("edge_label")
        if label:
            same_lane = alane == blane
            _draw_edge_label(
                t,
                slide,
                str(label),
                steps[k + 1]["title"],
                (ax + bw, ay_mid),
                bx if same_lane else bx_mid,
                same_lane,
                edge_label_color(t, steps[k + 1].get("edge")),
            )

    # 4. 繪製步驟方塊與圓形序號徽章
    for k, st in enumerate(steps):
        sx, sy, _ = coords[k]
        kind = st.get("kind", "dark")
        pad_top = pad_top_below_badge(  # 序號圓點的圓心在方塊左上角，一半伸進方塊
            t,
            f"步驟「{st['title']}」",
            bw,
            bh,
            DOT_D / 2,
            0.08,
            0.04,
            title=st["title"],
            body=st.get("sub"),
            tfs=t.size("swimlane", "title"),
            bfs=t.size("swimlane", "body"),
        )
        card(
            t,
            slide,
            sx,
            sy,
            bw,
            bh,
            kind,
            st["title"],
            st.get("sub"),
            tfs=t.size("swimlane", "title"),
            bfs=t.size("swimlane", "body"),
            bullet=False,
            valign=MSO_ANCHOR.MIDDLE,
            pad_x=0.08,
            pad_y=0.04,
            pad_top=pad_top,
        )
        is_solid = kind == "solid_dark"
        fill = badge_fill(t, kind)
        badge(
            t,
            slide,
            sx,
            sy,
            str(k + 1),
            fill=fill,
            ink=t.ink if is_solid else t.white,
            line_color=t.ink if is_solid else fill,
            d=DOT_D,
            fs=t.type.label,
        )

    # 5. 下方論證註記列
    ty = y + lane_area_h + thesis_gap
    for (tx, tcw), tc in zip(thesis_cols, thesis or (), strict=True):
        note(
            t,
            slide,
            tx,
            ty,
            tcw,
            tc.get("kind", "gray"),
            tc["title"],
            tc.get("body"),
            tfs=t.type.panel_title,
            bfs=t.type.panel_body,
            badge=tc.get("badge"),
        )

    return height


def _draw_edge_label(
    t: Theme,
    slide: Any,
    label: str,
    title: str,
    start: tuple[float, float],
    end_x: float,
    same_lane: bool,
    color: Any,
) -> None:
    """箭頭上的字，放在水平段的上緣：相鄰兩步的方框之間沒有別的東西，這段走廊一定是空的。
    同一泳道的箭頭只有方框間的縫，放不下就停在建置時，請改寫在跨泳道的箭頭上。"""
    x0, ymid = start
    # 跨泳道的箭頭先水平走到目標方框的中線才轉彎：標籤放在這段水平線上方，離方框與轉角各留一點空白；
    # 同一泳道的箭頭只有兩個方框之間的縫
    left = x0 if same_lane else x0 + t.diagram.label_pad
    avail = end_x - left - (0.0 if same_lane else t.diagram.label_pad)
    need = text_em(label) * t.type.label * (1 + t.lint.bold_extra) / 72 / t.lint.safety  # 與零折行檢查同一個估寬
    if need > avail:
        where = "同一泳道的箭頭只有方框之間的縫" if same_lane else "水平段的走廊"
        raise SpecError(
            f"步驟「{title}」的 edge-label「{label}」放不下：需要約 {need:.2f} 吋，{where}只有 {avail:.2f} 吋。"
            "縮短標籤，或把標籤寫在跨泳道的箭頭上"
        )
    h = line_height(t.type.label, t.type.line_em, 1.0)
    text_box(
        t,
        slide,
        left,
        ymid - h - t.diagram.label_lift,
        avail,
        h,
        label,
        size=t.type.label,
        color=color,
        bold=True,
        line_spacing=1.0,
    )


def _outline(kw: Mapping[str, Any]) -> str:
    lanes = [ln["name"] for ln in kw["lanes"]]
    rows = [["步驟", "泳道", "動作", "說明"]] + [
        [str(i + 1), lanes[s["lane"]], s["title"], "；".join(as_lines(s.get("sub")))] for i, s in enumerate(kw["steps"])
    ]
    out = [md_table(rows)]
    if kw.get("thesis"):
        out.append(md_titled(kw["thesis"]))
    return "\n\n".join(out)


BLOCK = Block(
    name="swimlane",
    fields={
        "req": ("lanes", "steps"),
        "opt": ("thesis",),
        "lists": {
            "lanes": {"req": ("name",), "opt": ("sub",)},
            "steps": {
                "req": ("lane", "title"),
                "opt": ("sub", "kind", "edge", "edge_label"),
                "kinds": ("kind",),
                "enums": {"edge": ("blocked", "green")},
            },
            "thesis": TXT,
        },
    },
    types={"name": STR, "lane": INT, "edge_label": STR},
    draw=draw,
    outline=_outline,
    exhibit=True,
    links=True,
)
