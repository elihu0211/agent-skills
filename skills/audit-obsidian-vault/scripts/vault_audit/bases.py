"""Bases 語法：內嵌的 ```base 區塊與獨立的 .base 檔。

語法依 https://obsidian.md/help/bases/syntax 與 /bases/views；「整張表空白」的條件是在桌面版 1.15.1 逐項
實測的結果（2026-12-22）：app 不顯示錯誤訊息，只畫出沒有資料的工具列。
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

import _doc_checker as dc

from .finding import AuditFinding, error
from .properties import load_yaml
from .vault import Vault

# map 要另裝官方的 Maps 外掛；其他外掛的類型由設定檔的 base_view_types 加入
BASE_VIEW_TYPES = frozenset({"table", "cards", "list", "map", "kanban"})
DIRECTIONS = ("ASC", "DESC")
FILTER_KEYS = ("and", "or", "not")


def validate_base(text: str, extra_view_types: Iterable[str] = ()) -> list[tuple[int | None, str]]:
    """Bases YAML 的問題：[(區塊內 0-based 行號或 None, 說明)]。"""
    data, reason, line = load_yaml(text)
    if reason:
        return [(line, f"base YAML 語法錯誤：{reason}")]
    if not isinstance(data, dict):
        return [(None, "base 最上層須為對應表")]
    views = data.get("views")
    if not isinstance(views, list) or not views:
        return [(None, "缺少 views:")]
    return [(None, message) for message in _base_problems(data, views, BASE_VIEW_TYPES | set(extra_view_types))]


def _base_problems(data: dict[str, Any], views: list[Any], view_types: frozenset[str]) -> Iterator[str]:
    if not any(isinstance(v, dict) and str(v.get("type")) in view_types for v in views):
        yield f"views 沒有內建類型（{'/'.join(sorted(view_types))}）"
    yield from _filter_problems(data.get("filters"), "filters")
    formulas = data.get("formulas")
    for name, formula in formulas.items() if isinstance(formulas, dict) else ():
        if not isinstance(formula, str):
            yield f"formulas.{name} 須為文字（實際：{formula!r}）"
    for i, view in enumerate(views, 1):
        if isinstance(view, dict):
            yield from _view_problems(view, f"views 第 {i} 個")
        else:
            yield f"views 第 {i} 個須為對應表（實際：{view!r}）"


def _view_problems(view: dict[str, Any], where: str) -> Iterator[str]:
    for key in ("type", "name"):
        if not isinstance(view.get(key), str) or not view[key]:
            yield f"{where}缺 {key}，或 {key} 不是文字（實際：{view.get(key)!r}）"
    yield from _filter_problems(view.get("filters"), f"{where}的 filters")
    if "groupBy" in view:
        group = view["groupBy"]
        if not isinstance(group, dict) or not group.get("property") or "direction" not in group:
            yield f"{where}的 groupBy 須同時有 property 與 direction（實際：{group!r}）"
        elif group["direction"] not in DIRECTIONS:
            yield f"groupBy.direction 須為 ASC 或 DESC（實際：{group['direction']}）"
    if "order" in view and not (isinstance(view["order"], list) and all(isinstance(x, str) for x in view["order"])):
        yield f"{where}的 order 須為屬性名清單（實際：{view['order']!r}）"
    summaries = view.get("summaries")
    if isinstance(summaries, dict) and not all(isinstance(x, str) for x in summaries.values()):
        yield f"{where}的 summaries 每一項須為文字（實際：{summaries!r}）"
    sort = view.get("sort")
    if sort is not None and not isinstance(sort, list):
        yield f"sort 須為清單（實際：{sort}）"
    for item in sort if isinstance(sort, list) else ():
        if isinstance(item, dict) and "direction" in item and item["direction"] not in DIRECTIONS:
            yield f"sort direction 須為 ASC 或 DESC（實際：{item['direction']}）"


def _filter_problems(value: Any, where: str) -> Iterator[str]:
    """篩選條件是一句運算式，或恰有 and／or／not 其中一個鍵、值為清單的對應表（可巢狀）。"""
    if value is None or isinstance(value, str):
        return
    if not isinstance(value, dict) or len(value) != 1 or next(iter(value)) not in FILTER_KEYS:
        yield f"{where} 須為運算式，或只有 and、or、not 其中一個鍵（實際：{value!r}）"
        return
    key, items = next(iter(value.items()))
    if not isinstance(items, list):
        yield f"{where}.{key} 須為清單（實際：{items!r}）"
        return
    for item in items:
        yield from _filter_problems(item, f"{where}.{key}")


def base_findings(vault: Vault, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    extra = rule["base_view_types"]
    for note in vault.notes:
        lines = note.text.splitlines()
        for f in dc.fences(lines):
            if f.info.lower() != "base":
                continue
            fence_line = f.start + 1
            if not f.closed:
                yield error("base-error", note.rel, "base 區塊未閉合", fence_line)
                continue
            for offset, message in validate_base("\n".join(f.body(lines)), extra):
                yield error("base-error", note.rel, message, fence_line if offset is None else fence_line + 1 + offset)
    for rel, text in vault.bases:
        for offset, message in validate_base(text, extra):
            yield error("base-error", rel, message, None if offset is None else offset + 1)
