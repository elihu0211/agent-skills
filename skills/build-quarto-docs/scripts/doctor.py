# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "fonttools>=4.47"]
# ///
"""環境檢查：這台機器能不能照專案的品牌編出文件——Quarto、XeLaTeX、品牌字型，以及 PDF 層檢查要的 pdftotext。

用法：uv run doctor.py [專案目錄或其下任一路徑] [--json]
結束碼：0 必要的都齊｜1 缺必要的工具或品牌字型｜2 找不到 Quarto 專案（_quarto.yml）或品牌檔讀不懂。

各作業系統要找的工具位置與安裝指令寫在 ../assets/platforms.yml；找法（PATH → 資料檔列的標準安裝位置）與系統字型目錄
是各技能共用的 `_machine`。字型以字型檔 name 表的名稱比對（大小寫不分），不看檔名：家族名稱，加上 XeLaTeX 也認的
完整名稱與「家族 字重」，兩者一致。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

sys.dont_write_bytecode = True  # 不在技能目錄或專案裡留下 __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _machine
from lint import tools
from lint.brand import CJK_FIELDS, brand_file, font_stack, latex_fonts
from lint.files import Blocked, ConfigError
from lint.project import project_root

# ---------- 品牌 ----------


def brand_fonts(path: Path) -> tuple[dict[str, list[str]], set[str]]:
    """品牌要這台機器有的字型：（家族 → 用到它的欄位, 要有「<家族> Bold」的中文家族）。

    欄位照 brand-latex 濾鏡的填法（lint/brand.py）；typography.fonts 宣告的家族也算。
    """
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise Blocked(f"讀不懂品牌檔 {path}：{e}") from None
    typography = data.get("typography") if isinstance(data, dict) else None
    if not isinstance(typography, dict):
        return {}, set()
    fields = latex_fonts(typography)
    roles: dict[str, list[str]] = {}
    for field, family in fields.items():
        roles.setdefault(family, []).append(field)
    for entry in typography.get("fonts") or []:
        for name in font_stack(entry if isinstance(entry, dict) else None):
            roles.setdefault(name, []).append("fonts")
    return roles, {fields[f] for f in CJK_FIELDS if f in fields}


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
    data, here = tools.platforms(), _machine.system()
    items = []
    for name, spec in data["tools"].items():
        path = _machine.find_tool([name], spec["homes"].get(here, []))
        items.append(Item("tool", name, path is not None, bool(spec["required"]), path or spec["role"],
                          spec["install"].get(here, "")))
    brand = brand_file(root)
    if brand is not None:
        roles, cjk = brand_fonts(brand)
        bolds = {f"{name} Bold": name for name in sorted(cjk)}
        present = _machine.installed([*roles, *bolds], _machine.font_dirs(), full=True)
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
    except (Blocked, ConfigError) as e:
        if args.json:
            print(json.dumps({"project": None, "brand": None, "platform": _machine.system(), "ok": False, "error": str(e), "items": []}, ensure_ascii=False, indent=2))
        else:
            print(f"✗ {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 — 環境檢查本身出錯是「跑不起來」，不是「缺東西」
        msg = f"doctor 本身出錯（{type(e).__name__}: {e}）"
        if args.json:
            print(json.dumps({"project": None, "brand": None, "platform": _machine.system(), "ok": False, "error": msg, "items": []}, ensure_ascii=False, indent=2))
        else:
            print(f"✗ {msg}", file=sys.stderr)
        return 2
    missing = [i for i in items if i.required and not i.ok]
    if args.json:
        print(json.dumps({"project": str(root), "brand": str(brand) if brand else None, "platform": _machine.system(),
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
