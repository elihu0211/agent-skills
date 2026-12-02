"""YAML 讀取：安全載入，布林、整數與浮點照 YAML 1.2 核心結構（core schema）解析。

PyYAML 預設是 YAML 1.1：`no`、`on`、`off`、`y` 會變成布林，`9:30` 讀成六十進位的 570，`010` 讀成八進位的 8，
中文簡報裡的編號與時刻因此被吃掉。這裡換掉這三種純量的隱含解析規則與建構方式，照 YAML 1.2.2 規格 10.3.2 節的
核心結構（https://yaml.org/spec/1.2.2/#1032-tag-resolution，2026-12-02 核對）；其餘（null、日期、合併鍵）照
`yaml.SafeLoader`。純函式、無全域狀態。
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import yaml

_BOOL = "tag:yaml.org,2002:bool"
_INT = "tag:yaml.org,2002:int"
_FLOAT = "tag:yaml.org,2002:float"


class _Loader(yaml.SafeLoader):
    """YAML 1.2 核心結構的布林、整數與浮點；其餘同 SafeLoader。"""


_Loader.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in resolvers if tag not in (_BOOL, _INT, _FLOAT)]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
# 整數要排在浮點前面：核心結構的浮點規則也收純數字，同一個字首先登記的先比對
_Loader.add_implicit_resolver(_BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
_Loader.add_implicit_resolver(_INT, re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"), list("-+0123456789"))
_Loader.add_implicit_resolver(
    _FLOAT,
    re.compile(
        r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
    ),
    list("-+.0123456789"),
)


def _int(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int:
    text = loader.construct_scalar(node)
    if text.startswith(("0o", "0x")):
        return int(text[2:], 8 if text[1] == "o" else 16)
    return int(text)  # 前導 0 仍是十進位：YAML 1.2 沒有 0 開頭的八進位


def _float(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> float:
    text = loader.construct_scalar(node).lower()
    if text.lstrip("+-") == ".inf":
        return -math.inf if text.startswith("-") else math.inf
    return math.nan if text == ".nan" else float(text)


_Loader.add_constructor(_INT, _int)
_Loader.add_constructor(_FLOAT, _float)


class YamlError(ValueError):
    """YAML 語法錯誤；訊息帶檔名與行號。"""


def loads(text: str, name: str = "<字串>") -> Any:
    try:
        return yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f"{name}:{mark.line + 1}" if mark else name
        raise YamlError(f"{where}：YAML 語法錯誤：{getattr(e, 'problem', e)}") from None


def load(path: Path) -> Any:
    return loads(path.read_text(encoding="utf-8"), path.name)
