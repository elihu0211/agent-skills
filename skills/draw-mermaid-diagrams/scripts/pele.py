"""用 Obsidian 的繪圖引擎 Pele 解析 Mermaid 區塊（需要 Node 20 以上）。

Obsidian 1.15 起不用 Mermaid.js，改用自家的 Pele（https://github.com/obsidianmd/pele），
所以 `mmdc` 通過不代表 Obsidian 畫得出來。版本由呼叫端指定，要跟使用中的 Obsidian 一致。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import _doc_checker as dc
import _mermaid_lint as ml

CHECKER = Path(__file__).resolve().parent / "pele_check.js"
COLUMN_PX = 700  # Obsidian「可讀行寬」的預設（CSS 變數 `--file-line-width`，1.15.1，2026-12-22 核對）
VERSION = re.compile(r"\d+\.\d+\.\d+")  # 只收版本號：不讓設定檔帶進網址或 git 來源
BUNDLE = Path("node_modules", "pele", "dist", "pele.global.js")
HELP = "用 Obsidian 的繪圖引擎 Pele 解析每個 .md 區塊（需要 Node 20 以上）：給版本號（如 1.13.0，首次以 npm 下載）或打包檔路徑"


def _run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", **kwargs)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise dc.UsageError(f"Pele 檢查無法執行：{e}") from None


def _tool(name: str) -> str:
    if found := shutil.which(name):
        return found
    raise dc.UsageError(f"找不到 {name}；--check-pele 需要 Node 20 以上")


def bundle(spec: str) -> Path:
    """`spec` 是版本號或 Pele 的 IIFE 打包檔；版本號第一次用時下載到使用者快取，之後離線。"""
    if spec.endswith(".js"):
        path = Path(spec)
        if not path.is_file():
            raise dc.UsageError(f"找不到 Pele 打包檔：{spec}")
        return path.resolve()
    if not VERSION.fullmatch(spec):
        raise dc.UsageError(f"--check-pele 要給版本號（如 1.13.0）或 .js 打包檔：{spec}")
    root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "draw-mermaid-diagrams"
    cache = root / f"pele-{spec}"
    if not (cache / BUNDLE).is_file():
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=root))  # 裝完整才換上，中斷不會留下半套快取
        try:
            done = _run(
                [_tool("npm"), "install", "--prefix", str(staging), "--ignore-scripts", "--no-audit", "--no-fund", f"pele@{spec}"],
                timeout=120,
            )
            if done.returncode or not (staging / BUNDLE).is_file():
                raise dc.UsageError(f"下載 pele@{spec} 失敗：{done.stderr.strip()[-300:]}")
            shutil.rmtree(cache, ignore_errors=True)
            staging.replace(cache)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return cache / BUNDLE


def check(
    spec: str, blocks: list[tuple[str, int, str]], *, layout: bool = False, column_px: int = COLUMN_PX
) -> list[ml.Issue]:
    """`blocks` 是 (檔名, 圍欄行號, 內容)；一個 Node 行程解析全部。`layout` 另量 Pele 排出的尺寸。"""
    if not blocks:
        return []
    command = [_tool("node"), str(CHECKER), str(bundle(spec)), *(["--layout"] if layout else [])]
    done = _run(command, input=json.dumps([b[2] for b in blocks]), timeout=120)
    if done.returncode:
        raise dc.UsageError(f"Pele 檢查器執行失敗：{done.stderr.strip()[-300:]}")
    result = json.loads(done.stdout)
    issues = [
        ml.Issue(blocks[f["index"]][0], blocks[f["index"]][1] + f["line"], "pele-syntax", f"Obsidian（Pele）畫不出來：{f['message']}")
        for f in result["failures"]
    ]
    for size in result["sizes"]:
        issues.extend(ml.layout_issues(*blocks[size["index"]], size["viewBox"], column_px=column_px))
    return issues
