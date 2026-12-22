#!/usr/bin/env bash
# guard-tikz-figures 測試入口：ruff、兩支腳本的 --help，以及 scripts/tests 的 pytest。
# pytest 在有 TeX（xelatex）時重新編譯 fixture、確認夾帶的 PDF 沒有過期，另驗快取、hook 擋下與 quarto 模式不留暫存檔；
# 沒有 TeX 的機器（CI）改量夾帶的 fixture PDF，規則判斷照樣全部驗到。
set -euo pipefail
cd "$(dirname "$0")/.."
uvx ruff check scripts
uv run -q scripts/check.py --help > /dev/null
uv run -q scripts/hook.py --help > /dev/null
uv run --isolated --with pytest --with 'pymupdf>=1.24' --with 'shapely>=2' --with 'pyyaml>=6' --with pytest-xdist \
  pytest -q -n auto --maxprocesses 4 scripts/tests
