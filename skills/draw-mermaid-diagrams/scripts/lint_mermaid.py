# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查 Markdown／Quarto 文件內的 Mermaid 區塊是否符合深／淺色自動切換規範。

規則在同步的 `_mermaid_lint.py`（與 build-quarto-docs 共用單一實作），輸出合約在 `_doc_checker.py`。

用法：
    python3 scripts/lint_mermaid.py docs/
    uv run scripts/lint_mermaid.py docs/architecture.md --json
    uv run scripts/lint_mermaid.py docs/ --check-mmdc --require-frontmatter
    uv run scripts/lint_mermaid.py docs/ --check-layout
    uv run scripts/lint_mermaid.py vault/ --check-pele 1.13.0

結束碼：0 無問題；1 有問題；2 用法或環境錯誤（路徑不存在、找不到 mmdc 或 Node、Pele 下載失敗）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import _mermaid_lint as ml
import pele


def collect_files(paths: list[Path]) -> list[Path]:
    """展開目錄；SKIP_DIRS 只套用在給定目錄之下，直接指定的路徑照樣檢查。"""
    found: list[Path] = []
    for p in paths:
        dc.require_path(p)
        if p.is_file():
            if p.suffix.lower() in ml.DOC_SUFFIXES:
                found.append(p)
            continue
        for cur, dirs, files in os.walk(p):
            dirs[:] = sorted(d for d in dirs if d not in ml.SKIP_DIRS)
            found.extend(Path(cur) / f for f in sorted(files) if Path(f).suffix.lower() in ml.DOC_SUFFIXES)
    return found


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(
        description="檢查 Markdown／Quarto 文件中的 Mermaid 圖表是否符合深／淺色主題自動切換規範。"
    )
    parser.add_argument("paths", nargs="+", type=Path, help="要檢查的檔案或目錄")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="印出 JSON：{ok, count, findings: [{rule, file, line, message}], files_checked, blocks_checked}，列出全部、不受 --limit 截斷",
    )
    parser.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    parser.add_argument("--check-mmdc", action="store_true", help="額外呼叫 mmdc 檢查 Mermaid 語法")
    parser.add_argument(
        "--check-layout",
        action="store_true",
        help="量畫出來的尺寸（layout-wide／layout-tall）；有 --check-pele 時 .md 用 Pele 排版，其餘用 mmdc",
    )
    parser.add_argument("--mmdc-timeout", type=float, default=30.0, help="每個圖表呼叫 mmdc 的逾時秒數（預設 30）")
    parser.add_argument(
        "--require-frontmatter",
        action="store_true",
        help="預設外觀為 neo 的圖表類型（flowchart、sequenceDiagram、erDiagram 等）須在 config: 下寫明 look: neo",
    )
    parser.add_argument("--check-pele", metavar="版本|JS", help=pele.HELP)
    args = parser.parse_args(argv)

    files = collect_files(args.paths)
    # 給了 --check-pele 時，.md 是 Obsidian 的筆記：版面以 Pele 為準，不用 Mermaid.js 量
    by_mmdc = {f: args.check_layout and not (args.check_pele and f.suffix.lower() == ".md") for f in files}
    if (args.check_mmdc or any(by_mmdc.values())) and not shutil.which("mmdc"):
        raise dc.UsageError("找不到 mmdc 指令，請先安裝 @mermaid-js/mermaid-cli 或移除 --check-mmdc／--check-layout")
    findings: list[ml.Issue | dc.Finding] = []
    block_count = 0
    obsidian_blocks: list[tuple[str, int, str]] = []
    for f in files:
        try:
            blocks = ml.extract_blocks(f)
        except (OSError, UnicodeDecodeError) as e:
            findings.append(dc.Finding("unreadable", str(f), None, f"無法以 UTF-8 讀取：{e}"))
            continue
        block_count += len(blocks)
        if f.suffix.lower() == ".md":  # Quarto 用 Mermaid 畫 .qmd，不歸 Pele 管
            obsidian_blocks.extend((str(f), start_line, block) for start_line, block in blocks)
        for start_line, block in blocks:
            findings.extend(ml.lint_block(str(f), start_line, block, require_frontmatter=args.require_frontmatter))
        if args.check_mmdc or by_mmdc[f]:
            findings.extend(ml.check_mmdc_file(str(f), blocks, timeout=args.mmdc_timeout, layout=by_mmdc[f]))

    if args.check_pele:
        findings.extend(pele.check(args.check_pele, obsidian_blocks, layout=args.check_layout))

    return dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=args.limit,
        summary=f"檢查 {len(files)} 檔、{block_count} 個 Mermaid 區塊，發現 {len(findings)} 個問題",
        extra={"files_checked": len(files), "blocks_checked": block_count},
    )


if __name__ == "__main__":
    sys.exit(dc.run(main))
