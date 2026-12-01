# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查 Markdown／Quarto 文件內的 Mermaid 區塊是否符合深／淺色自動切換規範。

直接委派給同步的 `_mermaid_lint.py`（與 `build-quarto-docs` 共用單一實作）。

用法：
    python3 scripts/lint_mermaid.py docs/
    uv run scripts/lint_mermaid.py docs/architecture.md --json
    uv run scripts/lint_mermaid.py docs/ --check-mmdc --require-frontmatter
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _mermaid_lint as ml


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def collect_files(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for p in paths:
        if p.is_file():
            if p.suffix.lower() in ml.DOC_SUFFIXES:
                found.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if any(part in ml.SKIP_DIRS for part in child.parts):
                    continue
                if child.is_file() and child.suffix.lower() in ml.DOC_SUFFIXES:
                    found.append(child)
        else:
            print(f"錯誤：找不到路徑 {p}", file=sys.stderr)
            sys.exit(2)
    return found


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(
        description="檢查 Markdown／Quarto 文件中的 Mermaid 圖表是否符合深／淺色主題自動切換規範。"
    )
    parser.add_argument("paths", nargs="+", type=Path, help="要檢查的檔案或目錄")
    parser.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 格式輸出結果")
    parser.add_argument("--check-mmdc", action="store_true", help="額外呼叫 mmdc 檢查 Mermaid 語法")
    parser.add_argument("--mmdc-timeout", type=float, default=30.0, help="每個圖表呼叫 mmdc 的逾時秒數（預設 30）")
    parser.add_argument("--require-frontmatter", action="store_true", help="同時檢查是否缺少 look: neo YAML frontmatter")
    args = parser.parse_args(argv)

    if args.check_mmdc and not shutil.which("mmdc"):
        print("錯誤：找不到 mmdc 指令，請先安裝 @mermaid-js/mermaid-cli 或移除 --check-mmdc", file=sys.stderr)
        return 2

    files = collect_files(args.paths)
    all_issues: list[ml.Issue] = []
    block_count = 0

    for f in files:
        blocks = ml.extract_blocks(f)
        block_count += len(blocks)
        for start_line, block in blocks:
            all_issues.extend(
                ml.lint_block(str(f), start_line, block, require_frontmatter=args.require_frontmatter)
            )
            if args.check_mmdc:
                all_issues.extend(ml.check_mmdc(str(f), start_line, block, timeout=args.mmdc_timeout))

    if args.as_json:
        payload = {
            "files_checked": len(files),
            "blocks_checked": block_count,
            "issue_count": len(all_issues),
            "issues": [asdict(i) for i in all_issues],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for i in all_issues:
            print(f"{i.file}:{i.line}: [{i.rule}] {i.message}")
        status = "OK" if not all_issues else "FAIL"
        print(f"{status}: 檢查 {len(files)} 檔、{block_count} 個 Mermaid 區塊，發現 {len(all_issues)} 個問題")

    return 1 if all_issues else 0


if __name__ == "__main__":
    sys.exit(main())
