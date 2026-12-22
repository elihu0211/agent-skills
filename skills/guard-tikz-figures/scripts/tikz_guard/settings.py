"""容差：預設值只在 ../../assets/tolerances.yml，專案以來源檔上層最近的 .tikz-guard.yml 覆寫個別的鍵。"""

from __future__ import annotations

import functools
import re
from pathlib import Path
from types import SimpleNamespace

from .toolchain import EnvError

DEFAULTS = Path(__file__).resolve().parents[2] / "assets" / "tolerances.yml"
PROJECT_FILE = ".tikz-guard.yml"
OPTIONAL_LENGTHS = {"max-width"}  # 預設是 null（不檢查）的長度；其餘的鍵由預設值的寫法決定是長度還是數字
POINTS = {"pt": 72 / 72.27, "bp": 1, "mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72}


class Length(float):
    """長度（pt、bp、mm、cm、in）；值是 PDF 點，str() 保留使用者寫的樣子。"""

    def __new__(cls, text: str):
        m = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*([a-z]*)\s*", str(text))
        if not m or (m.group(2) or "pt") not in POINTS:
            raise ValueError(f"看不懂長度 {text!r}（例：16cm、2pt）")
        unit = m.group(2) or "pt"
        obj = super().__new__(cls, float(m.group(1)) * POINTS[unit])
        obj.text = f"{m.group(1)}{unit}"
        return obj

    def __str__(self) -> str:
        return self.text


def _read(path: Path) -> dict:
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise EnvError(f"讀不到容差設定 {path}：{e}") from e
    if not isinstance(data, dict):
        raise EnvError(f"{path} 要是「鍵: 值」的對照")
    return data


def _value(path: Path, key: str, value, default):
    """長度鍵收帶單位的字串，其餘收不小於 0 的數字。"""
    is_length = key in OPTIONAL_LENGTHS or isinstance(default, str)
    try:
        if is_length:
            return None if value is None and key in OPTIONAL_LENGTHS else Length(value)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError(f"要是不小於 0 的數字，寫的是 {value!r}")
    except ValueError as e:
        raise EnvError(f"{path} 的 {key}：{e}") from e
    return value


@functools.cache
def _load(project: Path | None) -> dict:
    defaults = _read(DEFAULTS)
    merged = {k: _value(DEFAULTS, k, v, v) for k, v in defaults.items()}
    if project:
        own = _read(project)
        unknown = sorted(set(map(str, own)) - set(defaults))
        if unknown:
            raise EnvError(f"{project} 有不認得的鍵：{'、'.join(unknown)}（可用的鍵見 {DEFAULTS}）")
        merged |= {k: _value(project, k, v, defaults[k]) for k, v in own.items()}
    return merged


def project_file(source: Path) -> Path | None:
    """離來源檔最近的 .tikz-guard.yml；找到 git 工作樹的根為止。"""
    for d in source.resolve().parents:
        if (d / PROJECT_FILE).is_file():
            return d / PROJECT_FILE
        if (d / ".git").exists():
            return None
    return None


def tolerances(source: Path | None = None, **overrides) -> SimpleNamespace:
    """一個來源檔適用的容差；overrides 是命令列給的值（None 表示沒給）。鍵名的 - 換成 _ 就是屬性名。"""
    values = {k.replace("-", "_"): v for k, v in _load(project_file(source) if source else None).items()}
    return SimpleNamespace(**values | {k: v for k, v in overrides.items() if v is not None})
