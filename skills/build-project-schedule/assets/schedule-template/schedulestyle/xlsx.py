"""固定版型的四張工作表。版型不開放設定：每份時程長得一樣。

只有「還有幾天」與「是否逾期」用 TODAY() 公式，開檔當天自己更新；公式一併寫入基準日的結果，
不會重算的預覽程式也看得到值。其餘都是由規格寫死的內容。
"""

from __future__ import annotations

import datetime as dt
import io
import math
import unicodedata

import xlsxwriter

from schedulestyle.brand import Brand
from schedulestyle.spec import Milestone, Schedule, monday

STATUS_COLORS = {"完成": "success", "進行中": "primary", "落後": "danger", "逾期": "danger", "待定": "warning"}


def _lines(text: str, width: float, size: float) -> int:
    """估算折行數：欄寬以 11pt 半形字為單位，全形字占兩格。"""
    per_line = max(width * 11 / size - 1, 1)
    total = 0
    for part in text.split("\n"):
        cells = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in part)
        total += max(math.ceil(cells / per_line), 1)
    return total


class _Book:
    def __init__(self, buffer: io.BytesIO, brand: Brand, as_of: dt.date) -> None:
        self.brand = brand
        self.wb = xlsxwriter.Workbook(buffer, {"in_memory": True})
        # 固定建立時間，同一份規格建出同樣的內容，`--check` 才比得出過期
        self.wb.set_properties({"created": dt.datetime.combine(as_of, dt.time())})
        self._formats: dict[tuple, object] = {}

    def fmt(self, size: float = 16, **extra):
        props = {"font_name": self.brand.font, "font_size": size, "font_color": self.brand.ink, "valign": "vcenter"}
        props.update(extra)
        key = tuple(sorted(props.items()))
        if key not in self._formats:
            self._formats[key] = self.wb.add_format(props)
        return self._formats[key]

    def sheet(self, name: str, widths: list[float]):
        ws = self.wb.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_zoom(175)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.set_margins(left=0.3, right=0.3, top=0.4, bottom=0.4)
        for i, width in enumerate(widths):
            ws.set_column(i, i, width)
        return ws

    def heading(self, ws, title: str, note: str, last_col: int) -> None:
        ws.set_row(0, 46)
        ws.set_row(1, 30)
        ws.merge_range(0, 0, 0, last_col, title, self.fmt(28, bold=True))
        ws.merge_range(1, 0, 1, last_col, note, self.fmt(14, font_color=self.brand.muted))

    def header(self, ws, row: int, labels: list[str]) -> None:
        ws.set_row(row, 36)
        style = self.fmt(16, bold=True, bg_color=self.brand.panel, bottom=2, bottom_color=self.brand.rule)
        for col, label in enumerate(labels):
            ws.write_string(row, col, label, style)

    def cell(self, **extra):
        return self.fmt(bottom=1, bottom_color=self.brand.rule, **extra)

    def row(self, ws, row: int, values: list[str], widths: list[float], size: float = 16, bold=()) -> None:
        """寫一列文字（一律當字串，`=` 開頭也不會變公式），列高照最長的一格。"""
        lines = max(_lines(v, w, size) for v, w in zip(values, widths, strict=True))
        ws.set_row(row, lines * size * 1.45 + 10)
        for col, value in enumerate(values):
            ws.write_string(row, col, value, self.cell(size=size, text_wrap=True, bold=col in bold))

    def color_status(self, ws, cells: str) -> None:
        for word, role in STATUS_COLORS.items():
            color = getattr(self.brand, role)
            ws.conditional_format(
                cells,
                {
                    "type": "cell",
                    "criteria": "==",
                    "value": f'"{word}"',
                    "format": self.wb.add_format(
                        {"font_color": color, "bg_color": self.brand.tint(color), "bold": True}
                    ),
                },
            )


def _countdown(cell: str, date: dt.date, today: dt.date) -> tuple[str, str]:
    formula = f'=IF({cell}<TODAY(),"超過 "&(TODAY()-{cell})&" 天",IF({cell}=TODAY(),"今天",({cell}-TODAY())&" 天"))'
    days = (date - today).days
    value = f"超過 {-days} 天" if days < 0 else "今天" if days == 0 else f"{days} 天"
    return formula, value


def _date(book: _Book, ws, row: int, col: int, day: dt.date, **extra) -> None:
    ws.write_datetime(row, col, dt.datetime.combine(day, dt.time()), book.cell(num_format="m/d", align="left", **extra))


def _dashboard(book: _Book, s: Schedule) -> None:
    widths = [12, 60, 90, 20, 30, 24]
    ws = book.sheet("進度總覽", widths)
    book.heading(ws, s.title, f"{s.as_of} 版。{s.note}", 5)
    total = len(s.milestones)
    done = sum(m.done for m in s.milestones)
    statuses = [s.status(i) for i in range(total)]
    first, last = 8, 7 + total  # Excel 的 1 起算列號
    panel = {"bg_color": book.brand.panel}
    ws.set_row(3, 34)
    ws.set_row(4, 62)
    ws.merge_range("A4:B4", f"整體進度（完成 {done}／{total}）", book.fmt(18, font_color=book.brand.muted, **panel))
    ws.write_string("C4", "下一個里程碑", book.fmt(18, font_color=book.brand.muted, **panel))
    ws.merge_range("D4:F4", "預計完成", book.fmt(18, font_color=book.brand.muted, **panel))

    if done == total:
        overall, formula = "全部完成", None
    else:
        overall = "落後" if {"逾期", "落後"} & set(statuses) else "依計畫進行"
        formula = f'=IF(COUNTIF(F{first}:F{last},"逾期")+COUNTIF(F{first}:F{last},"落後")>0,"落後","依計畫進行")'
    big = book.fmt(32, bold=True, font_color=book.brand.success, **panel)
    ws.merge_range("A5:B5", "", big)
    if formula:
        ws.write_formula("A5", formula, big, overall)
    else:
        ws.write_string("A5", overall, big)
    ws.conditional_format(
        "A5",
        {
            "type": "cell",
            "criteria": "==",
            "value": '"落後"',
            "format": book.wb.add_format({"font_color": book.brand.danger}),
        },
    )
    upcoming = next((m for m in s.milestones if not m.done), None)
    text = f"{upcoming.date.month}/{upcoming.date.day}　{upcoming.title}" if upcoming else "全部完成"
    ws.write_string("C5", text, book.fmt(32, bold=True, **panel))
    target = s.milestones[-1].date
    ws.merge_range("D5:F5", f"{target.year}/{target.month}/{target.day}", book.fmt(32, bold=True, **panel))

    book.header(ws, 6, ["", "里程碑", "完成後看得到什麼", "目標日", "還有幾天", "狀態"])
    for i, m in enumerate(s.milestones):
        row = 7 + i
        book.row(ws, row, [m.id, m.title, m.outcome], widths[:3], size=20, bold=(0, 1))
        _date(book, ws, row, 3, m.date, font_size=20, bold=True)
        _countdown_and_status(book, ws, row, s, i, m)
    book.color_status(ws, f"F{first}:F{last}")

    pending = s.pending()
    row = 8 + total
    title = f"需要{s.decider}決定（{len(pending)} 件）" if pending else f"目前沒有需要{s.decider}決定的事項"
    ws.set_row(row, 40)
    ws.merge_range(row, 0, row, 5, title, book.fmt(20, bold=True, bottom=2, bottom_color=book.brand.rule))
    for d in pending:
        row += 1
        ws.set_row(row, max(_lines(d.title, sum(widths[:3]), 20), 1) * 29 + 10)
        ws.merge_range(row, 0, row, 2, "", book.cell(size=20, text_wrap=True))
        ws.write_string(row, 0, d.title, book.cell(size=20, text_wrap=True))
        _date(book, ws, row, 3, d.due, font_size=20)
        formula, value = _countdown(f"D{row + 1}", d.due, s.as_of)
        ws.write_formula(row, 4, formula, book.cell(size=20), value)
        ws.write_string(row, 5, "待定", book.cell(size=20))
    if pending:
        book.color_status(ws, f"F{row - len(pending) + 2}:F{row + 1}")


def _countdown_and_status(book: _Book, ws, row: int, s: Schedule, i: int, m: Milestone) -> None:
    style = book.cell(size=20)
    if m.done:
        ws.write_string(row, 4, "—", style)
        ws.write_string(row, 5, "完成", style)
        return
    cell = f"D{row + 1}"
    formula, value = _countdown(cell, m.date, s.as_of)
    ws.write_formula(row, 4, formula, style, value)
    ws.write_formula(row, 5, f'=IF({cell}<TODAY(),"逾期","{s.base_status(i)}")', style, s.status(i))


def _weekly(book: _Book, s: Schedule) -> None:
    label = "一二三四五"[s.label(s.mondays()[0]).weekday()]
    # 整份沒有人要配合時不留空欄
    has_needs = any(w.needs for w in s.weeks)
    columns = [(f"週（週{label}）", 16), ("本週工作", 82), ("本週交付", 54)]
    columns += [("需要誰配合", 58)] if has_needs else []
    columns += [("里程碑週", 14), ("狀態", 16), ("本週實況", 40)]
    widths = [width for _, width in columns]
    last = len(columns) - 1
    marks_col, status_col = chr(ord("A") + last - 2), chr(ord("A") + last - 1)
    ws = book.sheet("每週計畫", widths)
    book.heading(ws, f"{s.title}：每週計畫", f"{s.as_of} 版。{s.note}", last)
    book.header(ws, 3, [name for name, _ in columns])
    for i, week_monday in enumerate(s.mondays()):
        row = 4 + i
        w = s.week_of(week_monday)
        marks = "、".join(m.id for m in s.milestones if monday(m.date) == week_monday)
        needs = [w.needs or "—"] if has_needs else []
        values = ["", "\n".join(w.work) or "—", w.deliver or "—", *needs, marks, w.status, w.note]
        book.row(ws, row, values, widths)
        _date(book, ws, row, 0, s.label(week_monday))
    end = 4 + len(s.mondays())
    ws.conditional_format(
        f"A5:{marks_col}{end}",
        {
            "type": "formula",
            "criteria": "=AND(TODAY()-WEEKDAY(TODAY(),3)=$A5-WEEKDAY($A5,3))",
            "format": book.wb.add_format({"bg_color": book.brand.tint(book.brand.primary)}),
        },
    )
    book.color_status(ws, f"{status_col}5:{status_col}{end}")
    ws.freeze_panes(4, 1)
    ws.repeat_rows(3)


def _gantt(book: _Book, s: Schedule) -> None:
    mondays = s.mondays()
    ws = book.sheet("甘特圖", [23, 61, 22, 12, 12, *[9.8] * len(mondays)])
    last = 4 + len(mondays)
    book.heading(ws, f"{s.title}：甘特圖", f"{s.as_of} 版。色條是工作期間，◆ 是里程碑，灰色是假期。", last)
    head = {"size": 13, "bold": True, "bg_color": book.brand.panel, "align": "center"}
    previous = None
    for i, week_monday in enumerate(mondays):
        day = s.label(week_monday)
        month = f"{day.month}月" if day.month != previous else ""
        previous = day.month
        ws.write_string(2, 5 + i, month, book.fmt(**head))
        ws.write_datetime(3, 5 + i, dt.datetime.combine(day, dt.time()), book.fmt(num_format="d", **head))
    book.header(ws, 3, ["工作線", "工作項目", "負責", "開始", "完成"])

    def bar(row: int, start: dt.date, end: dt.date, color: str, mark: str = "") -> None:
        for i, week_monday in enumerate(mondays):
            if monday(start) <= week_monday <= monday(end):
                ws.write_string(row, 5 + i, mark, book.cell(size=14, bg_color=color, align="center", bold=True))
            elif any(monday(h.start) <= week_monday <= monday(h.end) for h in s.holidays):
                ws.write_blank(row, 5 + i, None, book.cell(bg_color=book.brand.rule))
            else:
                ws.write_blank(row, 5 + i, None, book.cell())

    row = 4
    for stream, color in zip(s.streams(), book.brand.streams(len(s.streams())), strict=True):
        items = [(t.title, t.owner, t.start, t.end, color, "") for t in s.tasks if t.stream == stream]
        items += [
            (f"◆ {m.id} {m.title}", m.owner, m.date, m.date, book.brand.tint(book.brand.ink), "◆")
            for m in s.milestones
            if m.stream == stream
        ]
        for title, owner, start, end, fill, mark in items:
            book.row(ws, row, [stream, title, owner], [23, 61, 22], bold=(0,))
            _date(book, ws, row, 3, start)
            _date(book, ws, row, 4, end)
            bar(row, start, end, fill, mark)
            row += 1
    for h in s.holidays:
        book.row(ws, row, ["假期", h.title, ""], [23, 61, 22], bold=(0,))
        _date(book, ws, row, 3, h.start)
        _date(book, ws, row, 4, h.end)
        bar(row, h.start, h.end, book.brand.rule)
        row += 1
    ws.conditional_format(
        3,
        5,
        3,
        last,
        {
            "type": "formula",
            "criteria": "=AND(TODAY()-WEEKDAY(TODAY(),3)=F$4-WEEKDAY(F$4,3))",
            "format": book.wb.add_format({"bg_color": book.brand.primary, "font_color": "#FFFFFF"}),
        },
    )
    ws.freeze_panes(4, 3)
    ws.repeat_rows(2, 3)


def _decisions(book: _Book, s: Schedule) -> None:
    widths = [16, 74, 16, 16, 70, 46, 40]
    ws = book.sheet("待定案事項", widths)
    book.heading(ws, "待定案事項", f"{s.as_of} 版。「結果」空白代表還沒定案。", 6)
    book.header(ws, 3, ["類別", "事項", "期限", "由誰", "建議", "沒定案的影響", "結果"])
    for i, d in enumerate(s.decisions):
        row = 4 + i
        values = [d.kind, d.title, "", d.owner, d.suggestion or "—", d.impact or "—", d.result]
        book.row(ws, row, values, widths, size=18)
        _date(book, ws, row, 2, d.due, font_size=18)
    ws.freeze_panes(4, 2)
    ws.repeat_rows(3)


def render(s: Schedule, brand: Brand) -> bytes:
    buffer = io.BytesIO()
    book = _Book(buffer, brand, s.as_of)
    for sheet in (_dashboard, _weekly, _gantt, _decisions):
        sheet(book, s)
    book.wb.close()
    return buffer.getvalue()
