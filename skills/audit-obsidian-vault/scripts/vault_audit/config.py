"""設定檔的鍵、型別與預設值；各鍵的用途寫在 references/config.md。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import _doc_checker as dc

CONFIG_CANDIDATES = (".obsidian-audit.json", ".agents/audit.json")
LAYOUTS = ("template", "graph")
# 各版面固定不當筆記檢查的目錄；設定檔的 ignored_dirs 再往上加
LAYOUT_IGNORED_DIRS = {"template": frozenset(), "graph": frozenset({"_templates", "_assets"})}
DEFAULT_MAX_DEPTH = 3
# 固定檔名與目錄名：設定檔可改，命令列同名旗標再蓋過設定檔
NAME_KEYS = ("index", "theme_home", "overview_dir", "chapter_home")

# 鍵 → (型別, 預設)。預設為空或關閉的規則，設了才檢查
OPTIONS: dict[str, tuple[str | tuple[str, ...], Any]] = {
    "layout": (LAYOUTS, "template"),
    "index": ("str", "Index.md"),
    "theme_home": ("str", "庫首頁.md"),
    "overview_dir": ("str", "00 總論"),
    "chapter_home": ("str", "0 章首.md"),
    "ignored_dirs": ("list[str]", []),
    "doc_files": ("list[str]", []),
    # 欄位
    "types": ("list[str]", []),
    "allowed_keys": ("list[str]", []),
    "required_keys": ("list[str]", []),
    "required_keys_by_glob": ("dict[str,list[str]]", {}),
    "integer_keys": ("list[str]", []),
    "enum_keys": ("dict[str,list[str]]", {}),
    # 正文骨架
    "h1_matches_filename": ("bool", False),
    "required_sections": ("list[str]", []),
    "required_sections_types": ("list[str]", []),
    "tail_sections": ("list[str]", []),
    # template 版面
    "min_tag_uses": ("int", 0),
    "require_topic_tag": ("bool", False),
    "home_keys": ("list[str]", []),
    # graph 版面
    "forbidden_filenames": ("list[str]", []),
    "max_depth": ("int|null", None),  # None 用 DEFAULT_MAX_DEPTH，0 不限
    "base_view_types": ("list[str]", []),
    "statuses": ("list[str]", []),
    "layers": ("list[str]", []),
    "platforms_values": ("list[str]", []),
    "require_platforms_folders": ("list[str]", []),
    "forbid_platforms_folders": ("list[str]", []),
    "require_platforms_layers": ("list[str]", []),
    "forbid_platforms_layers": ("list[str]", []),
    "lead_links_topic": ("bool", False),
    "forbid_topic_tag": ("bool", False),
    "order_key": ("str", "order"),
    "chapter_step": ("int|null", None),
    "chapter_name_pattern": ("str", ""),
    "chapter_index": ("bool", False),
}
CONFIG_SCHEMA = {key: kind for key, (kind, _) in OPTIONS.items()}
DEFAULTS = {key: default for key, (_, default) in OPTIONS.items()}


def find_config(vault_dir: Path) -> Path | None:
    return next((vault_dir / rel for rel in CONFIG_CANDIDATES if (vault_dir / rel).is_file()), None)


def load_rules(vault_dir: Path, config: str | None = None, overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """預設值 ← 設定檔（`config` 指定的，或 vault 內第一個存在的）← 命令列（值為 None 的不算）。"""
    if config:
        data = dc.load_json_config(Path(config), CONFIG_SCHEMA, required=True)
    else:
        path = find_config(vault_dir)
        data = dc.load_json_config(path, CONFIG_SCHEMA) if path else {}
    rule = {**DEFAULTS, **data, **{k: v for k, v in (overrides or {}).items() if v is not None}}
    for key in NAME_KEYS:
        if not rule[key].strip():
            raise dc.UsageError(f"{key} 不可為空")
    try:
        re.compile(rule["chapter_name_pattern"].replace("{topic}", "x"))
    except re.error as e:
        raise dc.UsageError(f"chapter_name_pattern 不是有效的正規式：{e}") from None
    step = rule["chapter_step"]
    if step is not None and step < 0:
        raise dc.UsageError(f"chapter_step 須為正整數（null 或 0 表示不查），實際：{step}")
    if rule["chapter_name_pattern"] and not step:
        raise dc.UsageError("chapter_name_pattern 需要正整數的 chapter_step，否則章入口檔名不會被檢查")
    return rule
