#!/usr/bin/env bash
# build-knowledge-book 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"
for script in scaffold_book.py lint_notes.py hook.py; do uv run --quiet "$script" --help > /dev/null; done
uv run --quiet --no-project python3 test_book.py
echo "build-knowledge-book tests OK"
