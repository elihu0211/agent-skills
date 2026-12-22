"""範本的數字互相勾稽：標題、摘要與側欄寫的數字，都能由同一份範本的圖表資料算出來。

範本是使用者照抄的起點；示例數字對不起來，等於示範了「數字不必算」。這裡從規格重算，改了圖表沒改文字就會失敗。
"""

from __future__ import annotations

from statistics import fmean
from typing import Any

import pytest
from conftest import load_template_spec

from deckstyle.spec import slides_of

Page = dict[str, Any]


def _pages(name: str) -> list[Page]:
    return list(slides_of(load_template_spec(name)))


def _find(pages: list[Page], block: str, **want: Any) -> tuple[Page, dict[str, Any]]:
    """第一個用到 `block`、且欄位符合 `want` 的頁與區塊內容。"""
    return next(
        (page, kw)
        for page in pages
        for name, kw in page["blocks"]
        if name == block and all(kw.get(k) == v for k, v in want.items())
    )


def _text(page: Page) -> str:
    """一頁裡讀者看得到的文字與講稿，去掉空白好比對「24 次」這類片語。"""
    return str(page).replace(" ", "").replace("\\u3000", "")


def _says(page: Page, *facts: str) -> None:
    text = _text(page)
    missing = [f for f in facts if f.replace(" ", "") not in text]
    assert not missing, f"「{page['title']}」少了由資料算出的 {missing}"


# ---- 預設範本 ----


@pytest.fixture(scope="module")
def deck() -> list[Page]:
    return _pages("default")


def test_default_anomalies_add_up(deck: list[Page]) -> None:
    page, bar = _find(deck, "chart", type="bar")
    values = dict(zip(bar["categories"], bar["series"][0]["values"], strict=True))
    blocked = values["撞單"] + values["跳站"]
    assert 0.45 < values["工時誤報"] / sum(values.values()) < 0.5  # 標題說「近半」
    _says(page, f"{sum(values.values())}件", f"撞單與跳站{blocked}件")
    _, lines = _find(deck, "scatter")
    assert sum(it["y"] for it in lines["items"]) == blocked


def test_default_request_follows_from_the_pilot(deck: list[Page]) -> None:
    """請求的金額與回收期＝機台數 × 單價、試點每攔一次省下的金額 × 兩線每月次數；不是攔截省下的不算。"""
    _, cost = _find(deck, "chart", type="waterfall")
    before, *saved, after = cost["series"][0]["values"]
    assert before + sum(saved) == after
    by_stop = -sum(v for name, v in zip(cost["categories"][1:-1], saved, strict=True) if name.endswith("攔截"))
    page, lines = _find(deck, "scatter")
    pilot = next(it for it in lines["items"] if it["label"].startswith("A 線"))
    first = [it for it in lines["items"] if it["kind"] == "green"]
    machines, stops = sum(it["x"] for it in first), sum(it["y"] for it in first)
    per_stop = by_stop / pilot["y"]
    budget = machines * 5  # 每台 5 萬元
    _says(page, f"改造{machines}台", f"每月可攔{stops}次")
    ask, _ = _find(deck, "timeline_diagram")
    _says(
        ask, f"{budget}萬元", f"省{by_stop}萬元÷{pilot['y']}次≈每次{per_stop:.2f}萬元", f"約{per_stop * stops:.0f}萬元"
    )
    assert 1.5 < budget / (per_stop * stops) < 2  # 「約兩個月回收」
    split = lines["split"]
    assert {it["label"] for it in lines["items"] if it["x"] < split[0] and it["y"] > split[1]} == {
        pilot["label"],
        *(it["label"] for it in first),
    }


def test_default_miss_rate_matches_the_counts(deck: list[Page]) -> None:
    page, chart = _find(deck, "chart", type="column")
    rates = chart["series"][0]["values"]
    _says(page, f"漏刷{rates[0] * 15:.0f}次", f"漏刷{rates[-1] * 15:.0f}次")  # 每週應掃 1,500 次
    limit = chart["refs"][0]["at"]
    under = [c for c, v in zip(chart["categories"], rates, strict=True) if v < limit]
    assert under == chart["highlight"]


# ---- 架構圖與流程圖範本 ----


def test_architecture_interface_counts() -> None:
    page, chart = _find(_pages("architecture"), "chart")
    mesh, hub = (s["values"] for s in chart["series"])
    assert hub == [4, 5, 6] and mesh == [n * (n - 1) // 2 for n in hub]
    _says(page, f"{mesh[-1]}條", f"{hub[-1]}條")


def test_architecture_gives_each_role_one_colour() -> None:
    """同名的節點、步驟與底帶整份同一個語義色；`gray` 與 `white` 是中性，只在那一頁不強調。"""
    kinds: dict[str, set[str]] = {}
    for page in _pages("architecture"):
        for _, kw in page["blocks"]:
            for it in (*kw.get("nodes", ()), *kw.get("steps", ()), *kw.get("bands", ())):
                if (kind := it.get("kind", "gray")) not in ("gray", "white"):
                    kinds.setdefault(it["title"], set()).add(kind)
    assert {"整合層", "統一庫存", "訂單系統"} <= kinds.keys()
    assert not {title: ks for title, ks in kinds.items() if len(ks) > 1}


def test_flowchart_days_and_forms_add_up() -> None:
    pages = _pages("flowchart")
    page, chart = _find(pages, "chart")
    paper, online = (s["values"] for s in chart["series"])
    saved = [a - b for a, b in zip(paper, online, strict=True)]
    _says(page, f"合計{sum(paper)}天", f"合計{sum(online)}天", f"省下的{sum(saved)}天", f"有{saved[1] + saved[2]}天")
    levels = next(p for p in pages if "逐級" in p["title"])
    count = {
        nd["title"]: int(nd["sub"].split()[0]) for nd in levels["blocks"][0][1]["nodes"] if "張" in nd.get("sub", "")
    }
    closed = count["自動核准"] + count["主管核准"] + count["會計主任裁決"]
    assert closed == 250 and count["主管複核"] == closed - count["自動核准"]
    _says(pages[0], f"{count['自動核准'] / closed:.0%}")


# ---- 圖鑑 ----


@pytest.fixture(scope="module")
def gallery() -> list[Page]:
    return _pages("gallery")


def test_gallery_shares_and_histogram(gallery: list[Page]) -> None:
    _, pie = _find(gallery, "chart", type="pie")
    assert sum(pie["series"][0]["values"]) == 100
    page, hist = _find(gallery, "histogram")
    total = sum(hist["counts"])
    _says(page, f"{total:,}個店日")
    for mark, share in zip(hist["marks"], (0.5, 0.9), strict=True):  # 標線落在累計占比跨過該分位的那一格
        k = next(i for i in range(len(hist["counts"])) if sum(hist["counts"][: i + 1]) >= share * total)
        assert hist["edges"][k] <= mark["at"] <= hist["edges"][k + 1]


def test_gallery_diagnostics_share_the_same_points(gallery: list[Page]) -> None:
    page, parity = _find(gallery, "diagnostic_plot", type="parity")
    _, residual = _find(gallery, "diagnostic_plot", type="residual")
    errors = [round(y - x, 1) for x, y in parity["points"]]
    assert residual["points"] == [[x, e] for (x, _), e in zip(parity["points"], errors, strict=True)]
    mae = fmean(abs(e) for e in errors)
    _says(
        page,
        f"平均誤差{mae:.1f}個",
        f"少估{fmean(errors):.1f}個",
        f"的{mae / fmean(y for _, y in parity['points']):.0%}",
    )


def test_gallery_averages_match_the_series(gallery: list[Page]) -> None:
    page, weekly = _find(gallery, "chart", type="line")
    pilot, control = (fmean(s["values"]) for s in weekly["series"])
    _says(page, f"平均{pilot:.1f}%", f"平均{control:.1f}%")
    _says(gallery[0], f"{pilot:.1f}%")
    page, box = _find(gallery, "boxplot")
    after = box["groups"][-1]["values"]
    assert max(after) < box["refs"][0]["at"]
    _says(page, f"只有{max(after)}%")


def test_gallery_rollout_estimate(gallery: list[Page]) -> None:
    """推廣金額＝試辦門市每店每月省下的平均 × 該商圈家數。"""
    page, stores = _find(gallery, "scatter")
    mean = {
        area: fmean(it["y"] for it in stores["items"] if it["label"].startswith(area)) / 10
        for area in ("住宅", "校園", "辦公")
    }
    _says(page, *(f"{area}平均省{v:.1f}萬元" for area, v in mean.items()))
    ask, _ = _find(gallery, "steps")
    _says(ask, f"{60 * mean['住宅'] + 24 * mean['校園']:.0f}萬元")


def test_gallery_intervals_agree_with_their_colour(gallery: list[Page]) -> None:
    """整段在 0 左側才標綠；跨過 0 的那一列寫「再觀察」，不當成有效。"""
    _, chart = _find(gallery, "interval_chart")
    for it in chart["items"]:
        assert it["lo"] < it["est"] < it["hi"]
        assert (it["hi"] < chart["baseline"]) == (it["kind"] == "green"), it["label"]
    _, bullet = _find(gallery, "bullet_chart")
    assert all((it["actual"] >= it["target"]) == (it["kind"] == "green") for it in bullet["items"])


def test_gallery_summary_repeats_the_evidence(gallery: list[Page]) -> None:
    """摘要表的每一列都能在後面的區間圖與散佈圖找到同一個數字。"""
    _, table = _find(gallery, "table")
    _, chart = _find(gallery, "interval_chart")
    effect = {it["label"][:2]: f"{it['est']:.1f}".replace("-", "−") for it in chart["items"]}
    page, _ = _find(gallery, "scatter")
    for area, _, change, saving in table["rows"][1:]:
        assert change == effect[area]
        _says(page, f"{area}平均省{saving}萬元")


def test_gallery_ordering_time_is_the_measured_one(gallery: list[Page]) -> None:
    """推廣頁說店長花幾分鐘，就是成效頁量到的那個數字。"""
    page, bench = _find(gallery, "bench_chart")
    panel = next(g for g in bench["groups"] if "分鐘" in g["title"])
    before, after = panel["values"]
    _says(page, f"少花{before - after}分鐘", f"由{before}分縮到{after}分")
    lanes, _ = _find(gallery, "swimlane")
    _says(lanes, f"約{after}分鐘")


def test_gallery_costs_add_up(gallery: list[Page]) -> None:
    page, table = next((p, kw) for p in gallery for b, kw in p["blocks"] if b == "table" and "自建" in p["title"])
    totals = [[int(v[0] if isinstance(v, list) else v) for v in row[1:]] for row in table["rows"][1:]]
    assert all(first + later == total for first, later, total in totals)
    _says(page, f"少{totals[1][2] - totals[0][2]}萬元")
