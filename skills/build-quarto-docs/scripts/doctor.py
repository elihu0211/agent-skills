# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "fonttools>=4.47"]
# ///
"""環境檢查：這台機器能不能照專案的品牌編出文件——Quarto、XeLaTeX、品牌字型，以及 PDF 層檢查要的 pdftotext。

用法：uv run doctor.py [專案目錄或其下任一路徑] [--json]
結束碼：0 必要的都齊｜1 缺必要的工具或品牌字型｜2 找不到 Quarto 專案（_quarto.yml）或品牌檔讀不懂。

各作業系統要找的位置與安裝指令寫在 ../assets/platforms.yml，這裡只有找法：PATH → 資料檔列的標準安裝位置。
字型以字型檔 name 表的家族名稱比對（大小寫不分），不看檔名；XeLaTeX 依家族名稱找字型，兩者一致。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

PLATFORMS = Path(__file__).resolve().parent.parent / "assets" / "platforms.yml"
#: Quarto 在專案根找品牌檔的位置（依序），與 brand-latex 濾鏡相同
BRAND_FILES = ("_brand.yml", "_brand.yaml", "_brand/_brand.yml", "_brand/_brand.yaml")
FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
#: name 表的家族名稱：1 家族、16 排版家族、21 WWS 家族；4 是完整名稱（fontspec 的 BoldFont=* Bold 依它找粗體）
FAMILY_NAME_IDS = (1, 16, 21)
FULL_NAME_ID = 4
GENERIC_FAMILIES = frozenset({"serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy", "math"})


class Stop(Exception):
    """檢查跑不起來（結束碼 2）。"""


def system() -> str:
    return platform.system().lower()


def table() -> dict:
    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))


def expand(pattern: str) -> str | None:
    """展開 ~ 與 ${VAR}；用到沒設定的環境變數就回 None（這一條不適用這台機器）。"""
    out, rest = "", pattern
    while "${" in rest:
        head, _, tail = rest.partition("${")
        name, _, rest = tail.partition("}")
        value = os.environ.get(name)
        if not value:
            return None
        out += head + value
    return os.path.expanduser(out + rest)


def find_tool(name: str, homes: list[str]) -> str | None:
    if found := shutil.which(name):
        return found
    # Windows 的執行檔帶副檔名（xelatex.exe、quarto.cmd），照 PATHEXT 的順序試；其他系統沒有 PATHEXT
    suffixes = ["", *(ext.lower() for ext in os.environ.get("PATHEXT", "").split(";") if ext)]
    for pattern in homes:
        path = expand(pattern)
        if path is None:
            continue
        for d in sorted(glob.glob(path)):
            for suffix in suffixes:
                cand = Path(d) / f"{name}{suffix}"
                if cand.is_file():
                    return str(cand)
    return None


# ---------- 專案與品牌 ----------


def project_root(start: Path) -> Path:
    start = start.resolve()
    for d in (start, *start.parents):
        if (d / "_quarto.yml").is_file() or (d / "_quarto.yaml").is_file():
            return d
    raise Stop(f"{start} 與上層都沒有 _quarto.yml：給 Quarto 專案裡的路徑")


def brand_file(root: Path) -> Path | None:
    return next((root / rel for rel in BRAND_FILES if (root / rel).is_file()), None)


def _families(value) -> list[str]:
    """typography 的一個角色（字串或 {family: …}）→ 字型家族清單，去掉通用家族。"""
    if isinstance(value, dict):
        value = value.get("family")
    if not isinstance(value, str):
        return []
    names = [part.strip().strip("'\"") for part in value.split(",")]
    return [n for n in names if n and n.lower() not in GENERIC_FAMILIES]


def cjk_families(path: Path) -> set[str]:
    """brand-latex 填進中文欄位的家族：base 與 headings 字型組的第二個（只寫一個時就是它）與 monospace 的第二個；這些要有「<家族> Bold」。"""
    typography = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("typography") or {}
    out = set()
    for role in ("base", "headings"):
        names = _families(typography.get(role))
        if names:
            out.add(names[1] if len(names) > 1 else names[0])
    mono = _families(typography.get("monospace"))
    if len(mono) > 1:  # 等寬字型組的第二個填進 CJKmonofont
        out.add(mono[1])
    return out


def brand_fonts(path: Path) -> dict[str, list[str]]:
    """品牌指名的字型家族 → 用到它的角色。"""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise Stop(f"讀不懂品牌檔 {path}：{e}") from None
    typography = data.get("typography") if isinstance(data, dict) else None
    if not isinstance(typography, dict):
        return {}
    roles: dict[str, list[str]] = {}
    for role in ("base", "headings", "monospace"):
        for name in _families(typography.get(role)):
            roles.setdefault(name, []).append(role)
    for entry in typography.get("fonts") or []:
        for name in _families(entry if isinstance(entry, dict) else None):
            roles.setdefault(name, []).append("fonts")
    return roles


# ---------- 字型 ----------


def font_dirs(patterns: list[str]) -> list[Path]:
    out = []
    for pattern in patterns:
        path = expand(pattern)
        if path is not None:
            out += [Path(p) for p in sorted(glob.glob(path)) if Path(p).is_dir()]
    return out


def font_names(path: Path) -> set[str]:
    """一個字型檔（集合則是其中每一套）在 name 表登記的家族與完整名稱，小寫。"""
    from fontTools.ttLib import TTCollection, TTFont

    collection = path.suffix.lower() in (".ttc", ".otc")
    holder = TTCollection(path, lazy=True) if collection else TTFont(path, lazy=True)
    try:
        out: set[str] = set()
        for font in holder.fonts if collection else [holder]:
            if "name" not in font:
                continue
            table = font["name"]
            text = {r.nameID: r.toUnicode(errors="replace").strip().lower() for r in table.names}
            out |= {text[i] for i in (*FAMILY_NAME_IDS, FULL_NAME_ID) if i in text}
            # XeTeX 也認「家族 字重」：舊式（1＋2）與排版用（16＋17）的組合
            out |= {f"{text[f]} {text[s]}" for f, s in ((1, 2), (16, 17)) if f in text and s in text}
        return out
    finally:
        holder.close()


def installed(names: list[str], dirs: list[Path]) -> dict[str, bool]:
    """每個名稱（家族或完整名稱）有沒有出現在這台機器的字型檔裡（大小寫不分）；全部找到就提早結束。"""
    from fontTools.ttLib import TTLibError

    want = {name.lower() for name in names}
    found: set[str] = set()
    for folder in dirs:
        for root, _, files in os.walk(folder):
            for name in files:
                if not name.lower().endswith(FONT_SUFFIXES):
                    continue
                try:
                    found |= font_names(Path(root) / name) & want
                except (TTLibError, OSError, KeyError, ValueError, AssertionError, EOFError):
                    continue  # 壞檔或讀不懂的格式不影響其他字型
                if found >= want:
                    return dict.fromkeys(names, True)
    return {name: name.lower() in found for name in names}


# ---------- 報告 ----------


@dataclass
class Item:
    kind: str  # tool | font
    name: str
    ok: bool
    required: bool
    detail: str  # 找到的位置、用途或角色
    install: str  # 缺的時候怎麼裝


def check(start: Path) -> tuple[Path, Path | None, list[Item]]:
    root = project_root(start)
    data, here = table(), system()
    items = []
    for name, spec in data["tools"].items():
        path = find_tool(name, spec["homes"].get(here, []))
        items.append(Item("tool", name, path is not None, bool(spec["required"]), path or spec["role"],
                          spec["install"].get(here, "")))
    brand = brand_file(root)
    if brand is not None:
        roles = brand_fonts(brand)
        bolds = {f"{name} Bold": name for name in sorted(cjk_families(brand))}
        present = installed([*roles, *bolds], font_dirs(data["fonts"].get(here, [])))
        hint = data["font_install"].get(here, "")
        items += [Item("font", name, present[name], True, "、".join(roles[name]), hint) for name in roles]
        items += [
            Item("font", bold, present[bold], True, f"{family} 的粗體（brand-latex 以 BoldFont=* Bold 指名）",
                 f"裝 {family} 的 Bold 字重；字型沒有這個字重時在 _quarto.yml 自訂 CJKoptions")
            for bold, family in bolds.items()
            if present[family]  # 家族本身沒裝已另外列出，不重複報
        ]
    return root, brand, items


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")  # Windows 主控台預設不是 UTF-8
            except (OSError, ValueError):
                pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("path", nargs="?", default=".", type=Path, help="專案目錄或其下任一路徑（預設目前目錄）")
    ap.add_argument("--json", action="store_true", help="輸出 JSON")
    args = ap.parse_args(argv)
    try:
        root, brand, items = check(args.path)
    except Stop as e:
        if args.json:
            print(json.dumps({"project": None, "brand": None, "platform": system(), "ok": False, "error": str(e), "items": []}, ensure_ascii=False, indent=2))
        else:
            print(f"✗ {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 — 環境檢查本身出錯是「跑不起來」，不是「缺東西」
        msg = f"doctor 本身出錯（{type(e).__name__}: {e}）"
        if args.json:
            print(json.dumps({"project": None, "brand": None, "platform": system(), "ok": False, "error": msg, "items": []}, ensure_ascii=False, indent=2))
        else:
            print(f"✗ {msg}", file=sys.stderr)
        return 2
    missing = [i for i in items if i.required and not i.ok]
    if args.json:
        print(json.dumps({"project": str(root), "brand": str(brand) if brand else None, "platform": system(),
                          "ok": not missing, "items": [asdict(i) for i in items]}, ensure_ascii=False, indent=2))
        return 1 if missing else 0
    print(f"專案：{root}")
    print(f"品牌：{brand or '沒有品牌檔（_brand.yml）：字型與色票由各文件自己寫，brand-latex 不會動作'}")
    for i in items:
        mark = "✓" if i.ok else ("✗" if i.required else "–")
        label = "字型" if i.kind == "font" else "工具"
        print(f"{mark} {label}：{i.name}（{i.detail}）")
        if not i.ok:
            print(f"    安裝：{i.install}")
    if missing:
        print(f"缺 {len(missing)} 項必要的工具或字型，裝好後重跑。", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
