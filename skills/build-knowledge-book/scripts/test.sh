#!/usr/bin/env bash
# build-knowledge-book 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"
for script in scaffold_book.py lint_notes.py hook.py; do uv run --quiet "$script" --help > /dev/null; done
# Windows 的 uv 環境只有 python.exe；寫 python3 會掉到 PATH 上的 Microsoft Store 空殼
uv run --quiet --no-project python test_book.py
echo "build-knowledge-book tests OK"
