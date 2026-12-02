# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""產生 repo 裡由別處推得的檔案，讓每件事只有一個來源。

1. `lib/<名稱>.py` → 各技能裡同名的 `_<名稱>.py` 副本。單技能安裝（`npx skills add … --skill <名稱>`）
   只帶走 `skills/<名稱>/`，技能執行期只能匯入自己目錄內的副本。哪些技能用哪個模組由副本是否存在決定，
   不另外登記；新技能要用時先把 `lib/<名稱>.py` 複製成 `_<名稱>.py`，之後由本腳本維持一致。
   模組讀的同名資料檔（如 `lib/<名稱>.toml`）跟著模組走：每份 `_<名稱>.py` 旁都有一份 `_<名稱>.toml`，缺了由本腳本補上。
2. `.claude-plugin/marketplace.json` ← 各技能 `SKILL.md` 的 `name` 與 `description`。

用法：
  uv run scripts/sync.py          # 寫入
  uv run scripts/sync.py --check  # 只檢查；有不一致就列出並以結束碼 1 結束
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from _repo import LIB, MARKETPLACE, ROOT, SKILLS, frontmatter, skill_dirs, utf8_stdio

MARKETPLACE_NAME = "elihu0211-skills"
MARKETPLACE_OWNER = "elihu0211"
MARKETPLACE_DESCRIPTION = "跨專案共用、與廠商無關的 Agent Skills"


def lib_copies() -> dict[Path, list[Path]]:
    """{lib 檔案: 技能裡的副本}：模組的副本是技能裡已有的 `_<名稱>.py`，同名資料檔的副本放在每份模組副本旁。

    略過 `.venv` 這類本機產物。
    """
    out: dict[Path, list[Path]] = {}
    for module in sorted(LIB.glob("*.py")):
        copies = sorted(
            p
            for p in SKILLS.rglob(f"_{module.name}")
            if not any(part.startswith(".") for part in p.relative_to(SKILLS).parts)
        )
        out[module] = copies
        for data in sorted(p for p in LIB.glob(f"{module.stem}.*") if p.is_file() and p != module):
            out[data] = [c.with_name(f"_{data.name}") for c in copies]
    return out


def marketplace() -> str:
    plugins = []
    for skill in skill_dirs():
        meta, _ = frontmatter(skill / "SKILL.md")
        plugins.append(
            {
                "name": meta["name"],
                "description": " ".join(str(meta["description"]).split()),
                "source": "./",
                "skills": [f"./skills/{skill.name}"],
            }
        )
    data = {
        "name": MARKETPLACE_NAME,
        "owner": {"name": MARKETPLACE_OWNER},
        "metadata": {"description": MARKETPLACE_DESCRIPTION},
        "plugins": plugins,
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def drift() -> list[tuple[Path, str]]:
    """回傳 (過期或缺少的檔案, 來源說明)。"""
    stale: list[tuple[Path, str]] = []
    for src, copies in lib_copies().items():
        want = src.read_bytes()
        stale.extend((dst, str(src.relative_to(ROOT))) for dst in copies if not dst.is_file() or dst.read_bytes() != want)
    if not MARKETPLACE.is_file() or MARKETPLACE.read_text(encoding="utf-8") != marketplace():
        stale.append((MARKETPLACE, "skills/*/SKILL.md"))
    return stale


def write_all() -> int:
    changed = 0
    for src, copies in lib_copies().items():
        want = src.read_bytes()
        for dst in copies:
            if not dst.is_file() or dst.read_bytes() != want:
                dst.write_bytes(want)
                changed += 1
    text = marketplace()
    if not MARKETPLACE.is_file() or MARKETPLACE.read_text(encoding="utf-8") != text:
        MARKETPLACE.write_text(text, encoding="utf-8")
        changed += 1
    return changed


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description="同步 lib/ 共用模組副本並產生 marketplace.json")
    ap.add_argument("--check", action="store_true", help="只檢查是否一致，不寫檔")
    args = ap.parse_args(argv)

    if args.check:
        stale = drift()
        for dst, src in stale:
            print(f"過期或缺少：{dst.relative_to(ROOT)}（來源 {src}；執行 uv run scripts/sync.py）", file=sys.stderr)
        if stale:
            return 1
        print("OK：共用模組副本與 marketplace.json 都是最新")
        return 0

    print(f"已同步（更新 {write_all()} 份檔案）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
