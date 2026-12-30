"""frontmatter 照 Obsidian 讀：YAML 1.2、鍵不重複；屬性型別照 app 判定。

型別清單與判定對照桌面版 1.15.1 的實際行為（2026-12-22 核對）；官方說明在 https://obsidian.md/help/properties。
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import yaml

FRONTMATTER = re.compile(r"\A---\n(.*?)^---[ \t]*$", re.MULTILINE | re.DOTALL)
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt ]\d")
DATE_OR_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?$")


class PropertyLoader(yaml.SafeLoader):
    """YAML 1.2 core schema：`yes`、`on`、日期、`1:30` 都是字串（PyYAML 預設是 1.1），鍵重複是錯誤。"""

    yaml_implicit_resolvers: ClassVar[dict] = {}

    def construct_mapping(self, node, deep=False):
        keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
        if repeated := [k for i, k in enumerate(keys) if k in keys[:i]]:
            raise yaml.constructor.ConstructorError(None, None, f"鍵重複：{repeated[0]}", node.start_mark)
        return super().construct_mapping(node, deep)


def _construct_int(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int:
    text = loader.construct_scalar(node)  # 1.2 的 012 是十進位 12
    base = {"0x": 16, "0o": 8}.get(text[:2])
    return int(text[2:], base) if base else int(text)


# https://yaml.org/spec/1.2.2/#103-core-schema；int 要排在 float 前
for _tag, _pattern, _first in (
    ("null", r"^(?:~|null|Null|NULL|)$", ["~", "n", "N", ""]),
    ("bool", r"^(?:true|True|TRUE|false|False|FALSE)$", list("tTfF")),
    ("int", r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$", list("-+0123456789")),
    (
        "float",
        r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$",
        list("-+.0123456789"),
    ),
):
    PropertyLoader.add_implicit_resolver(f"tag:yaml.org,2002:{_tag}", re.compile(_pattern), _first)
PropertyLoader.add_constructor("tag:yaml.org,2002:int", _construct_int)


def load_yaml(text: str) -> tuple[Any, str | None, int | None]:
    """(內容, 讀不出來的原因, 0-based 行號)。"""
    try:
        return yaml.load(text, Loader=PropertyLoader), None, None
    except (yaml.YAMLError, ValueError) as exc:
        mark = getattr(exc, "problem_mark", None)
        return None, str(getattr(exc, "problem", None) or exc), mark.line if mark else None


def load_frontmatter(content: str) -> tuple[dict[str, Any], tuple[str, int | None] | None]:
    """(屬性, (讀不出來的原因, 行號))；沒有 frontmatter 時是空屬性、沒有原因。"""
    match = FRONTMATTER.match(content.replace("\r\n", "\n"))
    if not match:
        return {}, None
    data, reason, line = load_yaml(match.group(1))
    if reason:
        return {}, (reason, None if line is None else line + 2)
    if data is not None and not isinstance(data, dict):
        return {}, ("須是「鍵: 值」", 2)
    return {str(k): v for k, v in (data or {}).items()}, None


def scalar_text(value: Any) -> str:
    """純量的文字；清單、巢狀值與空值是空字串，日期時間只取日期。"""
    if value is None or isinstance(value, (list, dict)):
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip()
    return text[:10] if TIMESTAMP.match(text) else text


def is_date(value: Any) -> bool:
    if value == "":
        return True
    if not isinstance(value, str) or not DATE_OR_DATETIME.match(value):
        return False
    try:
        dt.datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_text_list(value: Any) -> bool:
    return isinstance(value, list) and all(x is None or isinstance(x, str) for x in value)


def _is_list_property(value: Any) -> bool:
    return isinstance(value, str) or is_text_list(value)


# 型別名稱就是 `.obsidian/types.json` 的值；下面三個屬性由 app 固定指定，蓋過檔案內容
BUILTIN_PROPERTY_TYPES = {"aliases": "aliases", "cssclasses": "multitext", "tags": "tags"}
PROPERTY_TYPES: dict[str, tuple[str, Callable[[Any], bool]]] = {
    "text": ("文字", lambda v: isinstance(v, str)),
    "multitext": ("文字清單", _is_list_property),
    "aliases": ("文字清單", _is_list_property),
    "tags": ("文字清單", _is_list_property),
    "number": ("數字", lambda v: type(v) in (int, float)),
    "checkbox": ("核取方塊（true／false）", lambda v: isinstance(v, bool)),
    "date": ("日期（YYYY-MM-DD）", is_date),
    "datetime": ("日期與時間", is_date),
}


def assigned_types(root: Path) -> tuple[dict[str, str], str | None]:
    """屬性名（小寫）→ 指定型別；`.obsidian/types.json` 讀不出來時另回傳原因。"""
    path = root / ".obsidian" / "types.json"
    declared: dict[str, str] = {}
    reason = None
    if path.is_file():
        try:
            types = json.loads(path.read_text(encoding="utf-8")).get("types", {})
            declared = {k.lower(): v for k, v in types.items() if isinstance(v, str)}
        except (OSError, ValueError, AttributeError) as exc:
            reason = str(exc)
    return {**declared, **BUILTIN_PROPERTY_TYPES}, reason


def property_problem(key: str, value: Any, assigned: dict[str, str]) -> str | None:
    """這個值在 Obsidian 會被標警告或不能編輯的原因；沒有問題時是 None。"""
    if value is None:
        return None
    kind = assigned.get(key.lower())
    wants_list = kind not in PROPERTY_TYPES or PROPERTY_TYPES[kind][1] is _is_list_property
    if kind in PROPERTY_TYPES and not PROPERTY_TYPES[kind][1](value):
        message = f"{key} 須為{PROPERTY_TYPES[kind][0]}（實際：{value!r}）"
    elif isinstance(value, (str, int, float)) or is_text_list(value):
        return None
    else:
        message = f"{key} 用了 Obsidian 屬性不支援的值（實際：{value!r}）"
    if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(x, (dict, list)) for x in value)):
        return message + "；含「: 」或以 [ 開頭的文字要整串加引號"
    if isinstance(value, list) and wants_list:
        return message + "；清單裡的數字與 true／false 要加引號"
    return message
