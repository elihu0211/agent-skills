# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Obsidian 知識庫結構與健康度稽核（唯讀）。

版面由設定檔的 `layout` 或 `--layout` 決定：`template`（預設，主題首頁＋章節資料夾）或 `graph`（平桶圖譜＋
Properties＋Bases）。掃描一次後套用兩種版面共用與各自的規則；規則與設定鍵見 references/。
結束碼：0 通過；1 有錯誤（加 --strict 時含警告）；2 用法或環境錯誤（目錄不存在、設定檔格式錯誤）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
from vault_audit.config import (
    CONFIG_CANDIDATES,
    DEFAULTS,
    LAYOUTS,
    NAME_KEYS,
    load_rules,
)
from vault_audit.graph import graph_findings
from vault_audit.notes import common_findings
from vault_audit.report import Report, render_text
from vault_audit.template import template_findings
from vault_audit.vault import scan

NAME_HELP = {"index": "總入口檔名", "theme_home": "主題首頁檔名", "overview_dir": "總論資料夾名", "chapter_home": "章首檔名"}


def diagnose(vault_dir: Path, rules: Mapping[str, Any] | None = None) -> Report:
    """掃描 vault，回傳結構化結果；不輸出、不改檔。"""
    rule = {**DEFAULTS, **(rules or {})}
    root = vault_dir.resolve()
    vault = scan(root, rule)
    findings = list(common_findings(vault, rule))
    layout_findings = graph_findings if rule["layout"] == "graph" else template_findings
    extra, counts = layout_findings(vault, rule)
    return Report(rule["layout"], str(root), len(vault.notes), findings + extra, counts)


def run_audit(
    vault_dir: Path,
    *,
    config: str | None = None,
    overrides: Mapping[str, Any] | None = None,
    limit: int = 20,
    as_json: bool = False,
    strict: bool = False,
) -> int:
    rule = load_rules(vault_dir, config, overrides)
    report = diagnose(vault_dir, rule)
    failed = report.failed(strict)
    if as_json:
        meta = {"layout": report.layout, "vault": report.vault, "notes": report.notes, **report.counts, "strict": strict}
        dc.print_json(report.findings, ok=not failed, extra=meta)
    else:
        render_text(report, rule, limit)
        print("結果：" + ("需要修復" if failed else "通過"))
    return 1 if failed else 0


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vault", nargs="?", default=".", help="知識庫根目錄（預設當前目錄）")
    parser.add_argument("--layout", choices=LAYOUTS, help="版面（預設讀設定檔，沒有就是 template）")
    for key in NAME_KEYS:
        parser.add_argument(f"--{key.replace('_', '-')}", help=f"{NAME_HELP[key]}（預設讀設定檔，沒有就是 {DEFAULTS[key]}）")
    parser.add_argument("--json", action="store_true", help=dc.JSON_HELP + "；每筆另有 level（error／warning）")
    parser.add_argument("--limit", type=int, default=20, help="文字輸出每類最多列幾筆（預設 20；0 為全部）")
    parser.add_argument("--strict", action="store_true", help="警告（孤兒、圖譜連通、frontmatter、aliases 撞名等）也算失敗")
    parser.add_argument("--config", help=f"設定檔路徑（預設 vault 內的 {' 或 '.join(CONFIG_CANDIDATES)}，依序取第一個存在的）")
    args = parser.parse_args()
    root = Path(args.vault)
    if not root.is_dir():
        raise dc.UsageError(f"找不到知識庫目錄：{root}")
    overrides = {key: getattr(args, key) for key in ("layout", *NAME_KEYS)}
    return run_audit(root, config=args.config, overrides=overrides, limit=args.limit, as_json=args.json, strict=args.strict)


if __name__ == "__main__":
    sys.exit(dc.run(main))
