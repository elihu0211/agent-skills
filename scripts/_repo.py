"""repo 工具腳本（`scripts/*.py`）共用的路徑與讀檔函式。

只給本 repo 的維護腳本用，不隨技能安裝；技能執行期用的共用碼在 `lib/`。
腳本以 `uv run scripts/<名稱>.py` 執行時，`scripts/` 就在匯入路徑上。
"""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
LIB = ROOT / "lib"
DISPATCHER = SKILLS / "dispatch-skill-hooks"  # 掛鉤宣告的格式與宿主接線都由它定義
EVALS = ROOT / "evals"
NEGATIVES = EVALS / "_negatives.json"
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"

# 本 repo 的帳號與名稱只在這裡宣告：sync.py 由它產生 marketplace.json，validate.py 擋技能內容寫出來源名稱，
# 並核對 README 與 workflow 範本裡給人複製的指令。改帳號或名稱只改這幾行，再依 validate.py 的提示補指令。
OWNER = "elihu0211"
REPO_NAME = "agent-skills"
REPO_SLUG = f"{OWNER}/{REPO_NAME}"
MARKETPLACE_NAME = f"{OWNER}-skills"

# 腳本支援的最低 Python 版本只在這裡宣告：validate.py 核對每一處 requires-python，
# .github/workflows/validate.yml 讀這一行，用這個版本把測試多跑一輪。
MIN_PYTHON = "3.11"


def utf8_stdio() -> None:
    """把標準輸入輸出切成 UTF-8（Windows 管線預設是地區編碼）。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            with contextlib.suppress(OSError, ValueError):
                stream.reconfigure(encoding="utf-8")


def skill_dirs() -> list[Path]:
    return sorted(p for p in SKILLS.iterdir() if p.is_dir() and not p.name.startswith("."))


def frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    """回傳 (frontmatter, 本文)；格式不對時拋 ValueError。"""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise ValueError("缺少 YAML frontmatter")
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise ValueError("YAML frontmatter 沒有結束的 ---")
    data = yaml.safe_load(head)
    if not isinstance(data, dict):
        raise ValueError("frontmatter 不是對應表")  # noqa: TRY004 呼叫端統一接 ValueError
    return data, body


def eval_files() -> list[Path]:
    """各技能的評估檔；`_` 開頭的是跨技能資料（例如對照情境）。"""
    return sorted(p for p in EVALS.glob("*.json") if not p.name.startswith("_"))


def negatives() -> list[dict[str, Any]]:
    """不該觸發任何技能的對照情境。"""
    data = json.loads(NEGATIVES.read_text(encoding="utf-8"))
    return data["cases"]
