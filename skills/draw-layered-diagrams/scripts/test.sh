#!/usr/bin/env bash
# draw-layered-diagrams 測試入口：ruff、兩支腳本的 --help，以及 scripts/tests 的 pytest。
# pytest 不需要瀏覽器（PNG 流程用假的瀏覽器走）；這台機器有 Chrome、Chromium 或 Edge 時另驗 PNG 尺寸。
set -euo pipefail
cd "$(dirname "$0")/.."
uvx ruff check scripts
uv run -q scripts/draw.py --help > /dev/null
uv run -q scripts/hook.py --help > /dev/null
uv run --isolated --with pytest --with pytest-xdist --with 'pyyaml>=6' --with 'fonttools>=4.50' pytest -q -n auto scripts/tests
