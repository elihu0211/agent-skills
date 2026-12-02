"""檢查門檻：預設值在同目錄的 `thresholds.yml`，專案與文件庫可在 `doc-lint.thresholds` 覆寫，近者優先。

覆寫只能改預設檔列出的鍵、型別要相同（整數與小數互通，對照表逐鍵合併）；寫錯就丟 ConfigError（結束碼 2），
不猜也不默默沿用預設——猜錯會讓檢查以不是作者以為的門檻放行。
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

from lint.files import ConfigError, load_yaml
from lint.library import metadata_file
from lint.project import CONFIG_KEY, project_file, project_root

DEFAULTS = Path(__file__).with_name("thresholds.yml")
KEY = "thresholds"


@functools.cache
def defaults() -> dict[str, dict[str, Any]]:
    return load_yaml(DEFAULTS)


def _overrides(path: Path) -> dict:
    """一份設定檔 `doc-lint.thresholds` 的內容；沒寫就是 {}。"""
    if not path.is_file():
        return {}
    block = load_yaml(path).get(CONFIG_KEY) or {}
    value = block.get(KEY) if isinstance(block, dict) else None
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{path} 的 {CONFIG_KEY}.{KEY} 要是對照表（檢查名稱: 門檻）")
    return value


def _merge(base: Any, override: Any, where: str) -> Any:
    if isinstance(base, dict):
        if not isinstance(override, dict):
            raise ConfigError(f"{where} 要是對照表，得到 {override!r}")
        if unknown := set(override) - set(base):
            raise ConfigError(f"{where} 沒有這些門檻：{', '.join(sorted(unknown))}（可用：{', '.join(sorted(base))}）")
        return {k: _merge(v, override[k], f"{where}.{k}") if k in override else v for k, v in base.items()}
    numeric = (int, float)
    same = isinstance(override, numeric) and not isinstance(override, bool) if isinstance(base, numeric) else type(override) is type(base)
    if not same:
        raise ConfigError(f"{where} 要是 {type(base).__name__}，得到 {override!r}")
    return override


@functools.cache
def of(root: Path, check: str) -> dict[str, Any]:
    """`root`（文件庫或專案根）的 `check` 門檻：預設 → 專案 `_quarto.yml` → 文件庫 `_metadata.yml`。"""
    if check not in defaults():
        raise KeyError(f"thresholds.yml 沒有 {check} 的門檻")
    merged = defaults()[check]
    project = project_root(root)
    layers = [project_file(project), metadata_file(root) if root.resolve() != project else None]
    for path in filter(None, layers):
        overrides = _overrides(path)
        if unknown := set(overrides) - set(defaults()):
            raise ConfigError(f"{path} 的 {CONFIG_KEY}.{KEY} 沒有這些檢查：{', '.join(sorted(unknown))}")
        if check in overrides:
            merged = _merge(merged, overrides[check], f"{path.name} 的 {CONFIG_KEY}.{KEY}.{check}")
    return merged
