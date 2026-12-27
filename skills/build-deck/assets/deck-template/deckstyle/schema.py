"""JSON Schema 匯出：把規格與中繼資料的欄位表轉成 JSON Schema（draft 2020-12），給編輯器做補全與即時驗證。

用法：`deck.yml` 檔頭加一行 `# yaml-language-server: $schema=<schema 檔路徑>`（VS Code 的 YAML 延伸套件），即補全區塊名稱、
`kind` 列舉與欄位。權威的驗證仍是 `spec.validate`（建置時跑）；schema 是同一份區塊登記表（`blocks.REGISTRY` 的欄位表與
型別）的投影，新增區塊時不必另外維護。共用的欄位名（`title`、`body`…）的型別在本檔的 `_SHARED`，區塊專屬欄位的型別
在各區塊的 `Block.types`；兩邊都沒列到的欄位不限型別。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .legend import LEGEND_KINDS
from .spec import KINDS, LINT_KEYS, PAGE_TYPES, TOP_OPTIONAL, TOP_REQUIRED, kebab

DRAFT = "https://json-schema.org/draft/2020-12/schema"

STR: dict[str, Any] = {"type": "string"}
NUM: dict[str, Any] = {"type": "number"}
INT: dict[str, Any] = {"type": "integer"}
BOOL: dict[str, Any] = {"type": "boolean"}
STRS: dict[str, Any] = {"type": "array", "items": STR}
NUMS: dict[str, Any] = {"type": "array", "items": NUM}
TEXT: dict[str, Any] = {"oneOf": [STR, STRS]}  # 內文：一個字串（可含換行）或字串清單
SCALAR: dict[str, Any] = {"oneOf": [STR, INT, NUM]}

# 多個區塊共用的欄位名 → 型別；區塊另有寫法的（如 kpi 的 sub）以 Block.types 覆寫
_SHARED: dict[str, dict[str, Any]] = {
    **dict.fromkeys(("title", "sub", "x_title", "y_title", "fmt"), STR),
    **dict.fromkeys(("body", "items"), TEXT),
    **dict.fromkeys(("vmin", "vmax", "at"), NUM),
}


def _object(schema: Mapping[str, Any], types: Mapping[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """依欄位表產生一個物件的 schema（鍵用 kebab-case）；元素列表（lists）遞迴展開，kinds 與 enums 轉成列舉。"""
    req, opt = list(schema.get("req", ())), list(schema.get("opt", ()))
    lists = schema.get("lists", {})
    enums = {**dict.fromkeys(schema.get("kinds", ()), KINDS), **schema.get("enums", {})}
    props: dict[str, Any] = dict(extra or {})
    for field in (*req, *opt):
        if field in lists:
            props[kebab(field)] = {
                "type": "array",
                "items": _object(lists[field], types),
                **({"minItems": 1} if field in req else {}),
            }
        elif field in enums:
            props[kebab(field)] = {"enum": list(enums[field])}
        else:
            props[kebab(field)] = dict(types.get(field, _SHARED.get(field, {})))
    return {"type": "object", "properties": props, "required": [kebab(f) for f in req], "additionalProperties": False}


def _cover() -> dict[str, Any]:
    from . import cover  # 延後匯入：cover 也是繪圖程式（需要 python-pptx）

    types = {**dict.fromkeys(cover.TEXT_FIELDS, STR), "headers": {**STRS, "minItems": 2, "maxItems": 2}}
    layers = _object(cover.FIELDS, types)
    layers["properties"]["layers"]["minItems"] = cover.MIN_LAYERS
    mapping = _object(cover.MAPPING_FIELDS, types)
    mapping["properties"]["rows"]["minItems"] = cover.MIN_ROWS
    return {"oneOf": [layers, mapping]}  # 版型各一份欄位表


def _blocks() -> list[dict[str, Any]]:
    from .blocks import REGISTRY  # 延後匯入：區塊登記表跟繪圖程式在一起（需要 python-pptx）

    out = []
    for name, block in REGISTRY.items():
        obj = _object(block.fields, block.types, {"block": {"const": kebab(name)}})
        obj["required"] = ["block", *obj["required"]]
        out.append(obj)
    return out


def _page(kind: str, spec: dict[str, Any]) -> dict[str, Any]:
    """一種頁面（content、divider、closing）的 schema。內容頁的 `type` 可省略，其餘必填。"""
    props: dict[str, Any] = {"type": {"const": kind}}
    for f in (*spec["req"], *spec["opt"]):
        if f == "blocks":
            props[f] = {"type": "array", "items": {"$ref": "#/$defs/block"}, "minItems": 1}
        elif f != "type":
            props[f] = TEXT if f == "notes" else STR
    return {"type": "object", "properties": props, "required": list(spec["req"]), "additionalProperties": False}


def author_schema() -> dict[str, Any]:
    person = {
        "type": "object",
        "properties": {
            "name": STR,
            "affiliation": {"oneOf": [STR, STRS]},
            "affiliations": {
                "type": "array",
                "items": {"oneOf": [STR, {"type": "object", "properties": {"name": STR}, "required": ["name"]}]},
            },
        },
        "required": ["name"],
        "additionalProperties": False,
    }
    return {"oneOf": [STR, person, {"type": "array", "items": {"oneOf": [STR, person]}, "minItems": 1}]}


def _lint_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {k: STRS for k in LINT_KEYS}, "additionalProperties": False}


def spec_schema() -> dict[str, Any]:
    """`deck.yml` 的 schema。鍵用 kebab-case，區塊寫成 `{block: 名稱, ...欄位}`。"""
    top: dict[str, Any] = {kebab(f): STR for f in (*TOP_REQUIRED, *TOP_OPTIONAL)}
    top.update(
        {
            "author": author_schema(),
            "lint": _lint_schema(),
            "notes": TEXT,
            "cover-figure": _cover(),
            "legend": {
                "type": "object",
                "properties": dict.fromkeys(LEGEND_KINDS, STR),
                "additionalProperties": False,
                "minProperties": 2,
            },
            "slides": {
                "type": "array",
                "minItems": 1,
                "items": {"oneOf": [_page(k, v) for k, v in PAGE_TYPES.items()]},
            },
        }
    )
    return {
        "$schema": DRAFT,
        "title": "deckstyle 簡報規格（deck.yml）",
        "type": "object",
        "properties": top,
        "required": [kebab(f) for f in TOP_REQUIRED],
        "additionalProperties": False,
        "$defs": {"block": {"oneOf": _blocks()}},
    }


def metadata_schema() -> dict[str, Any]:
    """`_quarto.yml`／`_metadata.yml` 裡簡報會讀的鍵（author、date、lang、lint）；其餘 Quarto 的鍵不在此限。"""
    return {
        "$schema": DRAFT,
        "title": "deckstyle 讀取的分層中繼資料（author、date、lang、lint）",
        "type": "object",
        "properties": {"author": author_schema(), "date": SCALAR, "lang": STR, "lint": _lint_schema()},
    }


def schemas() -> dict[str, dict[str, Any]]:
    return {"spec": spec_schema(), "metadata": metadata_schema()}
