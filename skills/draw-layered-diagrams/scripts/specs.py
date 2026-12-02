"""分層圖規格檔：以 YAML 1.2 讀，並認出哪些 YAML 是規格（頂層有 bands 鍵）。draw.py 找目錄下的規格、hook.py 判斷被改的檔，
都用這裡的同一個判斷。"""

from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path

SUFFIXES = (".yml", ".yaml")
# 解析不了的檔案看有沒有頂格的 bands:，寫壞的規格才不會被當成別的檔案略過
_BANDS = re.compile(rb"^bands\s*:", re.MULTILINE)


@cache
def _loader():
    """YAML 1.2 的 bool：只有 true／false，`no`、`on`、`off` 這類節點 id 或鍵才不會在 PyYAML（1.1）下變成 bool。"""
    import yaml

    class Yaml12Loader(yaml.SafeLoader):
        pass

    for ch, mappings in list(Yaml12Loader.yaml_implicit_resolvers.items()):
        Yaml12Loader.yaml_implicit_resolvers[ch] = [(tag, r) for tag, r in mappings if tag != "tag:yaml.org,2002:bool"]
    Yaml12Loader.add_implicit_resolver(
        "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
    return Yaml12Loader


def load(text: str):
    import yaml

    return yaml.load(text, Loader=_loader())


def is_spec(path: Path) -> bool:
    if path.suffix.lower() not in SUFFIXES or not path.is_file():
        return False
    import yaml

    try:
        raw = path.read_bytes()
    except OSError:
        return False
    try:
        data = load(raw.decode("utf-8"))
    except (ValueError, yaml.YAMLError):
        return _BANDS.search(raw) is not None
    return isinstance(data, dict) and "bands" in data


def find_specs(root: Path) -> list[Path]:
    """目錄下的規格。隱藏目錄（版控、虛擬環境、裝在裡面的技能範例）與 node_modules 不看，也不跟著符號連結走。"""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "node_modules")
        found += [path for path in (Path(folder) / name for name in sorted(files)) if is_spec(path)]
    return found
