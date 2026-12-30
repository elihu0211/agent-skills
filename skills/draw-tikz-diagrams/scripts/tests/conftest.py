"""測試共用：把 scripts/ 放上匯入路徑，提供 fixture 目錄、「這台機器有沒有 TeX／Quarto」與跑 check.py 的捷徑。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
SKILL = SCRIPTS.parent
FIXTURES = SKILL / "assets" / "fixtures"
sys.path.insert(0, str(SCRIPTS))

import check
from tikz_guard.toolchain import find_tool

HAVE_TEX = find_tool("xelatex") is not None
HAVE_QUARTO = HAVE_TEX and find_tool("quarto") is not None
needs_tex = pytest.mark.skipif(not HAVE_TEX, reason="這台機器沒有 xelatex：改量夾帶的 fixture PDF")
needs_quarto = pytest.mark.skipif(not HAVE_QUARTO, reason="這台機器沒有 quarto 或 xelatex")


def run_json(capsys, *argv) -> tuple[int, dict]:
    """以 --json --limit 0 跑 check.py，回傳結束碼與報告。"""
    rc = check.main([*map(str, argv), "--json", "--limit", "0"])
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def run_text(capsys, *argv) -> tuple[int, str, str]:
    rc = check.main([*map(str, argv)])
    out = capsys.readouterr()
    return rc, out.out, out.err
