"""範本的涵蓋率守門：內建的全部範本（預設、圖鑑、流程圖、架構圖）合起來示範每個區塊的每個選填欄位與列舉值。

新增區塊欄位或列舉值卻沒有範例，使用者就只能讀引擎原始碼才知道有這個功能；這裡把「欄位表」當作清單，
範例少了哪一項就列出哪一項。`kind`（語義色）另有 `test_visual_standards` 守，不在這裡逐色要求。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from conftest import ALL_TEMPLATES, load_template_spec

from deckstyle.blocks import REGISTRY
from deckstyle.spec import slides_of

#: 明確不示範的項目與理由；理由要站得住腳，不是「還沒寫」
EXEMPT: dict[str, str] = {}


def declared(spec: Mapping[str, Any], prefix: str = "") -> set[str]:
    """欄位表宣告的每個欄位路徑與列舉值（`lists` 內的欄位以 `名稱[].欄位` 表示，列舉值以 `路徑=值` 表示）。"""
    out: set[str] = set()
    for name in (*spec.get("req", ()), *spec.get("opt", ())):
        out.add(prefix + name)
    for name, values in spec.get("enums", {}).items():
        if not name.endswith("kind"):  # 語義色（kind、neg_kind）逐色要求只會把範例湊成色票展示
            out |= {f"{prefix}{name}={v}" for v in values}
    for name, sub in spec.get("lists", {}).items():
        out |= declared(sub, f"{prefix}{name}[].")
    return out


def used(kw: Mapping[str, Any], spec: Mapping[str, Any], prefix: str = "") -> set[str]:
    """規格裡實際寫了的欄位路徑與列舉值，與 `declared` 同一套寫法。"""
    out: set[str] = set()
    enums = spec.get("enums", {})
    lists = spec.get("lists", {})
    for key, value in kw.items():
        out.add(prefix + key)
        if key in enums and isinstance(value, str):
            out.add(f"{prefix}{key}={value}")
        if key in lists:
            for item in value if isinstance(value, list) else []:
                if isinstance(item, Mapping):
                    out |= used(item, lists[key], f"{prefix}{key}[].")
    return out


def _coverage() -> dict[str, set[str]]:
    seen: dict[str, set[str]] = {name: set() for name in REGISTRY}
    for name in ALL_TEMPLATES:
        spec = load_template_spec(name)
        for page in slides_of(spec):
            for block, kw in page["blocks"]:
                seen[block] |= used(kw, REGISTRY[block].fields)
    return seen


def test_templates_show_every_block_field_and_enum_value() -> None:
    seen = _coverage()
    missing = {
        name: sorted(
            declared(block.fields) - seen[name] - {k.split(".", 1)[1] for k in EXEMPT if k.startswith(name + ".")}
        )
        for name, block in REGISTRY.items()
    }
    missing = {name: items for name, items in missing.items() if items}
    assert not missing, "範本沒示範（預設範本或圖鑑範本補一頁，或在 EXEMPT 寫明不示範的理由）：\n" + "\n".join(
        f"  {name}: {', '.join(items)}" for name, items in missing.items()
    )


def test_gallery_alone_uses_every_block() -> None:
    """圖鑑是「有哪些區塊」的清單：少一種，使用者就以為引擎畫不出來。欄位細節可以分散在四份範本。"""
    shown = {block for page in slides_of(load_template_spec("gallery")) for block, _ in page["blocks"]}
    assert not REGISTRY.keys() - shown


def test_exemptions_are_real_and_explained() -> None:
    for key, why in EXEMPT.items():
        block, _, path = key.partition(".")
        assert block in REGISTRY and path in declared(REGISTRY[block].fields), f"EXEMPT 的 {key} 不是區塊欄位"
        assert why.strip()
