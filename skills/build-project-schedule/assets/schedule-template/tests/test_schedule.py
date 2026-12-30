import datetime as dt
import io
import shutil
import time
from pathlib import Path

import openpyxl
import pytest

from schedulestyle import brand, markdown, xlsx
from schedulestyle._brand_common import contrast_ratio
from schedulestyle.cli import TEMPLATE, main
from schedulestyle.spec import SpecError, load


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    (tmp_path / ".git").mkdir()
    path = tmp_path / "schedule.yml"
    shutil.copyfile(TEMPLATE, path)
    return path


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def books(spec: Path):
    data = xlsx.render(load(spec), brand.load(spec))
    return openpyxl.load_workbook(io.BytesIO(data)), openpyxl.load_workbook(io.BytesIO(data), data_only=True)


def test_template_builds_and_is_current(spec, capsys):
    assert main(["build", str(spec), "--check"]) == 1
    assert main(["build", str(spec)]) == 0
    time.sleep(2.1)  # zip 時間戳的解析度是 2 秒
    assert main(["build", str(spec), "--check"]) == 0


def test_sheets_and_cached_values(spec):
    formulas, values = books(spec)
    assert formulas.sheetnames == ["進度總覽", "每週計畫", "甘特圖", "待定案事項"]
    home = values["進度總覽"]
    assert home["A5"].value == "依計畫進行"
    assert home["E8"].value == "8 天"
    assert [home[f"F{r}"].value for r in (8, 9, 10)] == ["進行中", "未開始", "未開始"]
    assert home["A12"].value == "需要主管決定（1 件）"
    assert "TODAY()" in formulas["進度總覽"]["F8"].value


def test_overdue_done_and_late(spec):
    edit(spec, "as-of: 2027-03-04", "as-of: 2027-03-20")
    _, values = books(spec)
    assert values["進度總覽"]["F8"].value == "逾期"
    assert values["進度總覽"]["A5"].value == "落後"
    edit(spec, "owner: 主管}", "owner: 主管, done: true}")
    _, values = books(spec)
    assert values["進度總覽"]["F8"].value == "完成"
    assert values["進度總覽"]["E8"].value == "—"
    assert values["進度總覽"]["C5"].value == "4/16　測試環境可操作"


def test_user_text_is_never_a_formula(spec):
    edit(spec, "deliver: 流程現況圖", "deliver: '=1+1'")
    formulas, _ = books(spec)
    cell = formulas["每週計畫"]["C5"]
    assert (cell.value, cell.data_type) == ("=1+1", "s")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("start: 2027-03-01, end: 2027-03-12", "start: 2027-03-12, end: 2027-03-01", "早於開始日"),
        ("id: M1", "id: M0", "id 重複"),
        ("stream: 開發, date", "stream: 沒有, date", "沒有任何工作使用"),
        ("date: 2027-04-16", "date: 2027-03-01", "依日期排列"),
        ("status: 進行中", "status: 快好了", "weeks.0.status"),
        ("week: 2027-03-04", "week: 2028-03-04", "期間之外"),
        ("decider: 主管", "decidr: 主管", "decidr"),
        ("title: 倉儲系統導入進度", "title: a\ntitle: b", "重複的鍵"),
    ],
)
def test_invalid_specs(spec, old, new, message):
    edit(spec, old, new)
    with pytest.raises(SpecError, match=message):
        load(spec)


def test_markdown_only_touches_the_marked_block(spec, tmp_path):
    doc = tmp_path / "schedule.md"
    doc.write_text(f"# 手寫標題\n\n{markdown.BEGIN}\n舊內容\n{markdown.END}\n\n## 風險\n保留\n", encoding="utf-8")
    assert main(["build", str(spec)]) == 0
    text = doc.read_text(encoding="utf-8")
    assert text.startswith("# 手寫標題") and text.endswith("## 風險\n保留\n")
    assert "舊內容" not in text and "M2 正式上線 :milestone" in text


def test_markdown_without_markers_writes_nothing(spec, tmp_path):
    (tmp_path / "schedule.md").write_text("# 手寫\n", encoding="utf-8")
    assert main(["build", str(spec)]) == 1
    assert not (tmp_path / "schedule.xlsx").exists()


def test_brand_sets_font_and_colors(spec, tmp_path):
    (tmp_path / "_brand.yml").write_text(
        'color:\n  palette: {navy: "#112233"}\n  foreground: navy\ntypography:\n  base: "Arial, Noto Sans CJK TC"\n',
        encoding="utf-8",
    )
    loaded = brand.load(spec)
    assert (loaded.ink, loaded.font) == ("#112233", "Noto Sans CJK TC")


def test_brand_without_semantic_colors_uses_same_palette_as_deck(spec, tmp_path):
    (tmp_path / "_brand.yml").write_text(
        'color:\n  palette: {ink: "#0F172A", slate: "#334155", blue: "#1D4ED8", green: "#16A34A", green-text: "#166534",'
        ' amber: "#D97706"}\n  warning: ink\n',
        encoding="utf-8",
    )
    loaded = brand.load(spec)
    assert (loaded.ink, loaded.muted, loaded.primary, loaded.success) == ("#0F172A", "#334155", "#1D4ED8", "#166534")
    assert loaded.warning == "#0F172A"  # 寫了語義色就照寫的
    assert (loaded.panel, loaded.danger) == (brand.DEFAULTS["tertiary"], brand.DEFAULTS["danger"])  # 色票也沒有


@pytest.mark.parametrize("semantic", ["", "  success: green\n  warning: amber\n  danger: rose\n"])
def test_status_colors_without_text_variant_stay_readable(spec, tmp_path, semantic):
    (tmp_path / "_brand.yml").write_text(
        f'color:\n  palette: {{green: "#059669", amber: "#D97706", rose: "#E11D48"}}\n{semantic}', encoding="utf-8"
    )
    loaded = brand.load(spec)
    for color in (loaded.success, loaded.warning, loaded.danger):
        assert contrast_ratio(color, loaded.tint(color)) >= 4


def test_brand_error_names_the_palette_entry(spec, tmp_path):
    (tmp_path / "_brand.yml").write_text("color:\n  palette: {blue: royalblue}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"color\.palette\.blue "):
        brand.load(spec)


def test_reminders(spec):
    edit(spec, "as-of: 2027-03-04", "as-of: 2027-03-20")
    notes = "\n".join(load(spec).reminders())
    assert "仍是「進行中」" in notes and "過了期限" in notes and "尚未標 done" in notes


def test_new_refuses_to_overwrite(tmp_path):
    assert main(["new", str(tmp_path / "plan")]) == 0
    assert main(["new", str(tmp_path / "plan")]) == 1
    assert load(tmp_path / "plan" / "schedule.yml").as_of == dt.date(2027, 3, 4)


def test_gantt_bars_and_milestones(spec):
    s = load(spec)
    gantt = books(spec)[0]["甘特圖"]
    rows = {gantt[f"B{r}"].value: r for r in range(5, gantt.max_row + 1)}
    weeks = {monday_of: 6 + i for i, monday_of in enumerate(s.mondays())}

    def cell(title: str, week: str):
        return gantt.cell(rows[title], weeks[dt.date.fromisoformat(week)])

    assert cell("收貨與盤點功能", "2027-03-15").fill.fill_type == "solid"
    assert cell("收貨與盤點功能", "2027-03-08").fill.fill_type is None
    assert cell("◆ M0 需求定案", "2027-03-08").value == "◆"
    assert gantt[f"C{rows['◆ M0 需求定案']}"].value == "主管"
    assert "假期" not in rows and "清明連假" not in rows


def test_every_table_sheet_repeats_its_header_when_printed(spec):
    book = books(spec)[0]
    assert book["甘特圖"].print_title_rows == "$3:$4"
    assert book["每週計畫"].print_title_rows == "$4:$4"
    assert book["待定案事項"].print_title_rows == "$4:$4"


def test_needs_column_only_appears_when_some_week_needs_someone(spec):
    def header(sheet):
        return [c.value for c in sheet[4]]

    weekly = books(spec)[0]["每週計畫"]
    assert "需要誰配合" in header(weekly)

    text = spec.read_text(encoding="utf-8")
    spec.write_text("".join(x for x in text.splitlines(True) if not x.startswith("    needs:")), encoding="utf-8")
    weekly = books(spec)[0]["每週計畫"]
    assert header(weekly) == ["週（週四）", "本週工作", "本週交付", "里程碑週", "狀態", "本週實況"]
    ranges = {str(f.sqref) for f in weekly.conditional_formatting}
    last = 4 + len(load(spec).mondays())
    assert ranges == {f"A5:F{last}", f"E5:E{last}"}


def test_current_week_highlight_covers_the_whole_row_below_status_colors(spec):
    weekly = books(spec)[0]["每週計畫"]
    last = 4 + len(load(spec).mondays())
    rules = {str(f.sqref): [r.priority for r in f.rules] for f in weekly.conditional_formatting}
    row, status = rules[f"A5:G{last}"], rules[f"F5:F{last}"]
    assert max(status) < min(row)  # 數字小的優先：狀態色蓋過本週底色


@pytest.mark.parametrize(
    ("text", "width", "size", "lines"),
    [
        ("取得專用格式欄位字典與最新空白表單", 74, 18, 1),
        ("取得去識別化真實掃描案件（執照、契約、手寫）", 74, 18, 2),
        ("確認掃描影像可否經 Cloudflare 送往自管的 OCR 主機、保存與銷毀方式", 74, 18, 2),
        ("第一行\n第二行", 74, 18, 2),
    ],
)
def test_wrapped_text_gets_enough_lines(text, width, size, lines):
    assert xlsx._lines(text, width, size) == lines


def test_words_and_punctuation_are_not_split():
    assert xlsx._tokens("經 Cloudflare 送（手寫）。") == ["經", " ", "Cloudflare", " ", "送", "（手", "寫）。"]


def test_cell_taller_than_excel_allows_is_rejected(spec, capsys):
    edit(spec, "deliver: 流程現況圖", "deliver: " + "很長的交付" * 100)
    assert main(["build", str(spec)]) == 1
    assert "Excel 放不下" in capsys.readouterr().err


def test_days_off_are_skipped(spec):
    edit(spec, "start: 2027-04-03, end: 2027-04-06", "start: 2027-03-11, end: 2027-03-19")
    s = load(spec)
    assert s.label(dt.date(2027, 3, 8)) == dt.date(2027, 3, 10)  # 週四放假，改用週三
    assert dt.date(2027, 3, 15) not in s.mondays()  # 整週放假


def test_no_explanatory_filler(spec):
    edit(spec, "decider: 主管", "decider: ''")
    edit(spec, "as-of: 2027-03-04", "as-of: 2027-03-04\nnote: ''")
    book = books(spec)[0]
    texts = [str(c.value) for ws in book for row in ws.iter_rows() for c in row if c.value]
    assert not [x for x in texts if "空白代表" in x or "灰色是假期" in x or "需要決定" in x]
    assert book["待定案事項"]["A2"].value == "2027-03-04 版"
