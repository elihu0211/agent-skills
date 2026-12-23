"""Markdown 的產生區塊：只改兩個標記之間，標記外的文字照舊。"""

from __future__ import annotations

from schedulestyle.spec import Schedule, SpecError

BEGIN = "<!-- schedule:begin -->"
END = "<!-- schedule:end -->"


def _cell(text: str) -> str:
    return (text or "—").replace("|", "\\|").replace("\n", "<br>")


def _name(text: str) -> str:
    """Mermaid gantt 的項目名稱不能含 `:`、`;`、`#`。"""
    return " ".join(text.translate(str.maketrans({":": "：", ";": "；", "#": "＃"})).split())


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]


def block(s: Schedule) -> str:
    out = [BEGIN, "", f"狀態基準日 {s.as_of}。{s.note}", "", "## 里程碑", ""]
    out += _table(
        ["里程碑", "目標日", "完成後看得到什麼", "狀態"],
        [[f"{m.id} {m.title}", str(m.date), m.outcome, s.status(i)] for i, m in enumerate(s.milestones)],
    )
    out += ["", "## 甘特圖", "", "```mermaid", "gantt", "    dateFormat YYYY-MM-DD", "    axisFormat %m/%d"]
    n = 0
    for stream in s.streams():
        out.append(f"    section {_name(stream)}")
        for t in (t for t in s.tasks if t.stream == stream):
            n += 1
            # Mermaid 的結束日不含當天
            out.append(f"    {_name(t.title)} :t{n}, {t.start}, {(t.end - t.start).days + 1}d")
        for m in (m for m in s.milestones if m.stream == stream):
            n += 1
            out.append(f"    {_name(f'{m.id} {m.title}')} :milestone, t{n}, {m.date}, 0d")
    if s.holidays:
        out.append("    section 假期")
        for h in s.holidays:
            n += 1
            out.append(f"    {_name(h.title)} :crit, t{n}, {h.start}, {(h.end - h.start).days + 1}d")
    out += ["```", ""]
    if s.decisions:
        out += ["## 待定案事項", ""]
        out += _table(
            ["事項", "期限", "由誰", "建議", "沒定案的影響", "結果"],
            [[d.title, str(d.due), d.owner, d.suggestion, d.impact, d.result] for d in s.decisions],
        )
        out.append("")
    out.append(END)
    return "\n".join(out)


def merge(existing: str | None, s: Schedule) -> str:
    generated = block(s)
    if existing is None:
        return f"# {s.title}\n\n{generated}\n"
    begin, end = existing.find(BEGIN), existing.find(END)
    if begin < 0 or end < begin or existing.count(BEGIN) != 1 or existing.count(END) != 1:
        raise SpecError(f"Markdown 要有一組 {BEGIN} 與 {END}；在要放時程的位置加上這兩行")
    return existing[:begin] + generated + existing[end + len(END) :]
