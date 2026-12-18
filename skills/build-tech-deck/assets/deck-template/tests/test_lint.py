"""lint：範本必須通過；折行、孤字、單行過長與代碼名稱都要被抓到。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide

from deckstyle import lint

Build = Callable[[dict[str, Any]], Path]


def _cards(body: str, title: str = "標題", n: int = 3) -> dict[str, Any]:
    items = [{"kind": "gray", "title": "卡", "body": [body]}] * n
    return one_slide([("cards", {"items": items})], title)


def _kinds(path: Path) -> set[str]:
    return {i["type"] for i in lint.lint_wrap(path)}


def test_template_is_clean(template_pptx: Path, template_spec: dict[str, Any]) -> None:
    assert lint.lint_wrap(template_pptx) == []
    deny = template_spec["lint"]["deny"]
    assert lint.lint_names(template_pptx, deny) == []


def test_gallery_is_clean(gallery_pptx: Path, gallery_spec: dict[str, Any]) -> None:
    assert lint.lint_wrap(gallery_pptx) == []
    assert lint.lint_names(gallery_pptx, gallery_spec["lint"]["deny"]) == []


def test_short_text_passes(build_spec: Build) -> None:
    assert lint.lint_wrap(build_spec(_cards("短短一行"))) == []


def test_long_card_line_wraps(build_spec: Build) -> None:
    assert "折行" in _kinds(build_spec(_cards("這是一行寫得太長太長太長太長太長太長的卡片內文")))


def test_orphan_is_detected(build_spec: Build) -> None:
    # 3 欄註記寬約 266pt、內文 14pt：20 字加條列符號約 294pt，折成兩行後末行只剩 2 字
    assert "孤字" in _kinds(build_spec(_cards("一二三四五六七八九十一二三四五六七八九十")))


def test_long_title_is_flagged(build_spec: Build) -> None:
    assert (
        _kinds(build_spec(_cards("短", title="這個標題寫得實在太長太長太長太長太長太長太長太長太長太長太長太長了")))
        != set()
    )


def test_single_line_frame_overflow_is_flagged(tmp_path: Path) -> None:
    """不折行的單行框（word_wrap 關閉）超過框寬就算違規，不受安全係數影響。"""
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    box = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(Inches(1), Inches(1), Inches(2), Inches(0.5))
    box.text_frame.word_wrap = False
    run = box.text_frame.paragraphs[0].add_run()
    run.text = "這一行文字遠遠超過兩英吋寬的框"
    run.font.size = Pt(20)
    path = tmp_path / "raw.pptx"
    prs.save(str(path))
    assert _kinds(path) == {"單行過長"}


def test_safety_factor_is_adjustable(build_spec: Build) -> None:
    path = build_spec(_cards("這一行有十四個字沒錯吧吧吧吧"))
    assert lint.lint_wrap(path, safety=0.5) != []
    assert lint.lint_wrap(path, safety=1.0) == []


def test_table_cells_are_checked(build_spec: Build) -> None:
    rows = [["欄一", "欄二"], ["這個儲存格寫得非常非常非常非常非常非常非常非常非常非常非常非常非常非常長", "短"]]
    spec = one_slide([("table", {"rows": rows, "col_w": [1, 1]})])
    assert any(i["where"].startswith("表格") for i in lint.lint_wrap(build_spec(spec)))


# ---- 白話命名 ----


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("呼叫 get_user_name 取得資料", "識別字"),
        ("設定寫在 config.toml", "檔案名"),
        ("打 /v2/items 端點", "路徑或端點"),
    ],
)
def test_scan_names_builtin_rules(text: str, label: str) -> None:
    assert any(label in found for found, _ in lint.scan_names(text))


@pytest.mark.parametrize("text", ["異常單照舊", "廠內系統送來", "還沒加測", "資料表供實作備查", "再跑 Pellet"])
def test_scan_names_flags_colloquial_and_memo_wording(text: str) -> None:
    assert [label for label, _ in lint.scan_names(text)] == ["口語與備忘語"]


def test_scan_names_leaves_formal_lookalikes_alone() -> None:
    assert lint.scan_names("比對到同一設備；接著劑塗佈；送主管機關備查；尚未加測") == []


def test_colloquial_wording_is_allowed_in_notes(build_spec: Build) -> None:
    path = build_spec(one_slide([("note", {"lines": ["異常單維持原版"]})], notes="異常單照舊，還沒結案"))
    assert lint.lint_names(path) == []


def test_scan_names_clean_text() -> None:
    assert lint.scan_names("法規檢索與租戶入口，ISO/IEC 17788 與 PostgreSQL") == []


def test_deny_matches_whole_words_only() -> None:
    assert lint.scan_names("使用 shop-api 服務", deny=["shop-api"]) == [("倉庫或服務代號", "shop-api")]
    assert lint.scan_names("shop-apiary", deny=["shop-api"]) == []


def test_allow_suppresses_false_positive() -> None:
    assert lint.scan_names("a_b", allow=["a_b"]) == []


def test_lint_names_scans_slides_tables_and_notes(build_spec: Build) -> None:
    spec = one_slide(
        [("table", {"rows": [["欄", "值"], ["x", "load_data"]], "col_w": [1, 1]})],
        title="含 build_deck 的標題",
        notes="講稿提到 deck_spec.py",
    )
    path = build_spec(spec)
    where = {i["where"] for i in lint.lint_names(path)}
    assert where == {"投影片", "表格", "講稿備註"}
    assert {i["where"] for i in lint.lint_names(path, notes=False)} == {"投影片", "表格"}


def test_lint_names_dedupes_same_hit_per_slide(build_spec: Build) -> None:
    path = build_spec(one_slide([("note", {"lines": ["a_b 與 a_b 與 a_b"]})]))
    assert len([i for i in lint.lint_names(path) if i["text"] == "a_b"]) == 1


def test_formatters_name_the_slide() -> None:
    wrap = {"slide": 3, "where": "卡", "type": "折行", "text": "x", "width_pt": 300, "limit_pt": 200}
    assert "第 3 頁" in lint.format_wrap(wrap)
    assert "第 5 頁" in lint.format_names({"slide": 5, "where": "投影片", "type": "檔案名", "text": "a.py"})


def test_explicit_line_break_measures_each_line(build_spec: Build) -> None:
    """標題以明確換行排成兩行時，各行分開估寬；換行前後兩行加總當一行會誤報孤字。"""
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["title"] = "烘烤分選產線的 PLC 控制\n與本體專家系統整合"
    assert lint.lint_wrap(build_spec(spec)) == []
    spec["title"] = "烘烤分選產線的 PLC 控制與本體專家系統整合"  # 同樣的字不換行：一行放不下，要回報
    assert {i["type"] for i in lint.lint_wrap(build_spec(spec))} & {
        "孤字",
        "折行",
    }  # 封面標題字級改了，回報類型隨之不同


def test_newline_characters_inside_a_run_are_line_breaks(build_spec: Build) -> None:
    """表格儲存格與文字框常把 `\\n` 寫進 run 文字：各行分開估寬，加總當一行會把兩行都放得下的儲存格誤報成折行。"""
    line = "字" * 30  # 一行放得下（約 400pt），兩行加總就超過儲存格寬度
    two = {"rows": [["欄", "說明"], ["列", f"{line}\n{line}"]], "col_w": [2.0, 9.0]}
    assert lint.lint_wrap(build_spec(one_slide([("table", two)]))) == []
    one = {"rows": [["欄", "說明"], ["列", line + line]], "col_w": [2.0, 9.0]}
    assert lint.lint_wrap(build_spec(one_slide([("table", one)]))) != []


def test_a_line_that_is_still_too_long_after_the_break_is_flagged(build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["title"] = "第一行很短\n" + "這一行寫得實在太長太長太長太長太長太長太長太長太長太長太長太長太長太長太長了"
    assert lint.lint_wrap(build_spec(spec)) != []


def test_text_inside_a_group_is_checked(tmp_path: Path) -> None:
    """群組裡的文字框也要檢查：任何 .pptx 都可能把文字框包進群組。"""
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    group = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_group_shape()
    inner = group.shapes.add_group_shape()  # 群組裡還有群組
    box = inner.shapes.add_textbox(Inches(1), Inches(1), Inches(1), Inches(0.5))
    box.text_frame.text = "呼叫 load_data 取得規則" + "很長的一段文字" * 10
    path = tmp_path / "group.pptx"
    prs.save(str(path))
    assert [i["text"] for i in lint.lint_names(path)] == ["load_data"]
    assert _kinds(path) == {"單行過長"}  # 新文字框不自動換行（wrap="none"）


def test_placeholder_width_uses_the_inherited_inset(template_pptx: Path) -> None:
    """標題 placeholder 在頁面上沒寫內距，可用寬要用版面與母片繼承的內距（範本是 0），不是 OOXML 預設的 0.1 吋。"""
    from pptx import Presentation

    slide = Presentation(str(template_pptx)).slides[1]
    title = slide.shapes.title
    assert title is not None and title.text_frame._bodyPr.get("lIns") is None
    width = lint._frame_width_pt(title, title.text_frame, lint._inherited(slide, title))
    assert width == pytest.approx(title.width / 12700)


# ---- 文字互壓 ----


def _overlap_deck(tmp_path: Path, boxes: list[tuple[float, float, float, float, str]], **kw: Any) -> Path:
    """一頁空白投影片，每個 (x, y, w, h, 字) 一個 14 pt 的文字框。"""
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for x, y, w, h, text in boxes:
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tb.text_frame.text = text
        for run in tb.text_frame.paragraphs[0].runs:
            run.font.size = Pt(14)
    out = tmp_path / "o.pptx"
    prs.save(str(out))
    return out


def test_overlap_flags_two_texts_drawn_on_top_of_each_other(tmp_path: Path) -> None:
    out = _overlap_deck(tmp_path, [(1, 1, 4, 0.5, "第一張卡片的說明文字"), (1, 1.2, 4, 0.5, "第二張卡片壓上來")])
    issues = lint.lint_overlap(out)
    assert len(issues) == 1
    assert issues[0]["slide"] == 1 and issues[0]["type"] == "文字互壓"
    assert "第一張卡片" in issues[0]["where"] and "第二張卡片" in issues[0]["where"]
    assert "文字互壓" in lint.issue_lines([], [], issues)[0]


def test_overlap_measures_the_text_not_the_shape_frame(tmp_path: Path) -> None:
    """框重疊、字沒碰到不算：框比字大很常見（留白、置中），掛在卡片角上的徽章也是這樣。"""
    out = _overlap_deck(tmp_path, [(1, 1, 4, 3, "字在框的上緣"), (1, 3.5, 4, 0.5, "離很遠，框疊在上面但字沒碰到")])
    assert lint.lint_overlap(out) == []


def test_overlap_ignores_empty_shapes_and_clean_pages(tmp_path: Path) -> None:
    assert lint.lint_overlap(_overlap_deck(tmp_path, [(1, 1, 4, 3, ""), (1, 1.2, 4, 0.5, "只有一段字")])) == []
    assert lint.lint_overlap(_overlap_deck(tmp_path, [(1, 1, 4, 0.5, "上"), (1, 2, 4, 0.5, "下")])) == []


def test_overlap_is_part_of_the_result_and_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from deckstyle import cli, pipeline

    out = _overlap_deck(tmp_path, [(1, 1, 4, 0.5, "第一張卡片的說明文字"), (1, 1.2, 4, 0.5, "第二張卡片壓上來")])
    assert cli.main(["lint", str(out)]) == 1
    assert "文字互壓" in capsys.readouterr().out
    assert cli.main(["lint", str(out), "--json"]) == 1
    assert '"overlap": [' in capsys.readouterr().out
    result = pipeline.Result(out, 1, overlap=lint.lint_overlap(out))
    assert not result.ok and result.as_dict()["overlap"]
    assert result.as_dict()["issues"] == result.issues()  # hook 直接印這份，新檢查不必另外接線
    assert any("文字互壓" in line for line in result.as_dict()["issues"])
    assert any("文字互壓" in line for line in result.summary())
