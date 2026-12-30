# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查 Markdown／Quarto 文件內的 Mermaid 區塊是否符合深／淺色自動切換規範。

規則在同步的 `_mermaid_lint.py`（與 build-quarto-docs 共用單一實作），輸出合約在 `_doc_checker.py`。

用法：
    python3 scripts/lint_mermaid.py docs/
    uv run scripts/lint_mermaid.py docs/architecture.md --json
    uv run scripts/lint_mermaid.py docs/ --check-mmdc --check-layout
    uv run scripts/lint_mermaid.py vault/ --check-pele 1.13.0

結束碼：0 無問題；1 有問題；2 用法或環境錯誤（路徑不存在、找不到 mmdc 或 Node、mmdc 缺瀏覽器、Pele 下載失敗）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import _mermaid_lint as ml
import pele


LAYOUT_HELP = (
    f"量畫出來的尺寸：縮到閱讀欄寬（見 --column-px）後字小於 {ml.MIN_TEXT_PX:g}px 報 layout-wide，"
    f"流程圖高過 {ml.MAX_SHOWN_HEIGHT_PX}px 報 layout-tall；由畫這份文件的引擎量（.md 給了 --check-pele 就用 Pele，其餘用 mmdc）"
)
COLUMN_HELP = (
    f"--check-layout 用的閱讀欄寬（px）；沒給時 Pele 量的用 Obsidian 預設的 {pele.COLUMN_PX}，mmdc 量的用 {ml.COLUMN_PX}"
)


@dataclass(frozen=True)
class Doc:
    """一份文件的圖表；`engine` 是量版面用的引擎（`mmdc`、`pele`），`None` 表示不量。"""

    label: str
    blocks: list[tuple[int, str]]
    engine: str | None


def column_px(value: str) -> int:
    if not value.isascii() or not value.isdigit() or not int(value):
        raise argparse.ArgumentTypeError(f"要給正整數：{value}")
    return int(value)


def add_layout_args(parser: argparse.ArgumentParser, *, note: str = "") -> None:
    parser.add_argument("--check-layout", action="store_true", help=LAYOUT_HELP + note)
    parser.add_argument("--column-px", type=column_px, metavar="N", help=COLUMN_HELP)


def check_docs(
    docs: list[Doc],
    *,
    pele_spec: str | None = None,
    layout: bool = False,
    column_px: int | None = None,
    syntax: bool = False,
    timeout: float = 30.0,
) -> list[ml.Issue]:
    """靜態規則一律檢查；`syntax`（mmdc）與 `pele_spec`（Pele）驗證畫不畫得出來，`layout` 再量畫出來的尺寸。

    `column_px` 是閱讀欄寬，`None` 用各引擎的預設。
    """
    issues: list[ml.Issue] = []
    for doc in docs:
        for start_line, block in doc.blocks:
            issues.extend(ml.lint_block(doc.label, start_line, block))
        measure = layout and doc.engine == "mmdc"
        if (syntax or measure) and not any(i.rule == "mmdc-env" for i in issues):
            issues.extend(
                ml.check_mmdc_file(
                    doc.label, doc.blocks, timeout=timeout, layout=measure, column_px=column_px or ml.COLUMN_PX
                )
            )
    if pele_spec:
        notes = [(doc.label, *block) for doc in docs if doc.engine == "pele" for block in doc.blocks]
        issues.extend(pele.check(pele_spec, notes, layout=layout, column_px=column_px or pele.COLUMN_PX))
    return issues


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
    parser.add_argument("--mmdc-timeout", type=float, default=30.0, help="每個圖表呼叫 mmdc 的逾時秒數（預設 30）")
    add_layout_args(parser)
    parser.add_argument("--check-pele", metavar="版本|JS", help=pele.HELP)
    args = parser.parse_args(argv)

    files = collect_files(args.paths)
    findings: list[ml.Issue | dc.Finding] = []
    docs: list[Doc] = []
    for f in files:
        # Quarto 用 Mermaid 畫 .qmd，不歸 Pele 管
        engine = "pele" if args.check_pele and f.suffix.lower() == ".md" else "mmdc"
        try:
            docs.append(Doc(str(f), ml.extract_blocks(f), engine))
        except (OSError, UnicodeDecodeError) as e:
            findings.append(dc.Finding("unreadable", str(f), None, f"無法以 UTF-8 讀取：{e}"))
    if (args.check_mmdc or (args.check_layout and any(d.engine == "mmdc" for d in docs))) and not shutil.which("mmdc"):
        raise dc.UsageError("找不到 mmdc 指令，請先安裝 @mermaid-js/mermaid-cli 或移除 --check-mmdc／--check-layout")
    issues = check_docs(
        docs,
        pele_spec=args.check_pele,
        layout=args.check_layout,
        column_px=args.column_px,
        syntax=args.check_mmdc,
        timeout=args.mmdc_timeout,
    )
    findings.extend(issues)
    block_count = sum(len(d.blocks) for d in docs)

    rc = dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=args.limit,
        summary=f"檢查 {len(files)} 檔、{block_count} 個 Mermaid 區塊，發現 {len(findings)} 個問題",
        extra={"files_checked": len(files), "blocks_checked": block_count},
    )
    if env := next((i for i in issues if i.rule == "mmdc-env"), None):
        raise dc.UsageError(f"{env.message}\n修好前可移除 --check-mmdc／--check-layout，只跑靜態規則")
    return rc


if __name__ == "__main__":
    sys.exit(dc.run(main))
