# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""將 repo 根 `lib/` 的權威共用模組同步複製到各技能目錄下的 `scripts/_*.py`。

單技能安裝（`npx skills add ... --skill <name>`）只會帶走 `skills/<name>/`，
因此每個技能在執行期只匯入自己目錄內的 `_*.py`；本腳本搭配 `validate.py` 確保零漂移。

用法：
  uv run scripts/sync_shared.py          # 同步寫入
  uv run scripts/sync_shared.py --check  # 只檢查是否完全一致，不一致以結束碼 1 結束
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"

SYNC_MAP: dict[str, list[Path]] = {
    "hook_runtime.py": [
        ROOT / "skills" / "audit-obsidian-vault" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "build-quarto-docs" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "build-tech-deck" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "clean-merged-branches" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "draw-layered-diagrams" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "draw-mermaid-diagrams" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "guard-tikz-figures" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "maintain-agent-context" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "name-files" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "open-pull-request" / "scripts" / "_hook_runtime.py",
        ROOT / "skills" / "structure-docs" / "scripts" / "_hook_runtime.py",
    ],
    "mermaid_lint.py": [
        ROOT / "skills" / "build-quarto-docs" / "scripts" / "lint" / "_mermaid_lint.py",
        ROOT / "skills" / "draw-mermaid-diagrams" / "scripts" / "_mermaid_lint.py",
    ],
    "brand_common.py": [
        ROOT / "skills" / "build-quarto-docs" / "scripts" / "_brand_common.py",
        ROOT / "skills" / "build-tech-deck" / "assets" / "deck-template" / "deckstyle" / "_brand_common.py",
        ROOT / "skills" / "draw-layered-diagrams" / "scripts" / "_brand_common.py",
    ],
}


def find_drift() -> list[tuple[Path, Path]]:
    """回傳 (lib 檔案, 不一致或不存在的目標檔案) 清單。"""
    drift: list[tuple[Path, Path]] = []
    for src_name, targets in SYNC_MAP.items():
        src = LIB / src_name
        src_bytes = src.read_bytes()
        for dst in targets:
            if not dst.is_file() or dst.read_bytes() != src_bytes:
                drift.append((src, dst))
    return drift


def sync_all() -> int:
    changed = 0
    for src_name, targets in SYNC_MAP.items():
        src = LIB / src_name
        src_bytes = src.read_bytes()
        for dst in targets:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.is_file() or dst.read_bytes() != src_bytes:
                dst.write_bytes(src_bytes)
                changed += 1
    return changed


def _utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    ap = argparse.ArgumentParser(description="同步 lib/ 共用模組到各技能目錄")
    ap.add_argument("--check", action="store_true", help="只驗證是否與 lib/ 位元組一致，不寫檔")
    args = ap.parse_args(argv)

    if args.check:
        drift = find_drift()
        if drift:
            for src, dst in drift:
                print(
                    f"不同步：{dst.relative_to(ROOT)} != {src.relative_to(ROOT)}（執行 uv run scripts/sync_shared.py）",
                    file=sys.stderr,
                )
            return 1
        print("OK：所有共用模組與 lib/ 一致")
        return 0

    changed = sync_all()
    print(f"已同步完成（更新 {changed} 份檔案）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
