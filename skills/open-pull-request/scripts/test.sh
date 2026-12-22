#!/usr/bin/env bash
# open-pull-request 測試：合成 repo 與假 gh，不連網。
# 單獨跑一個檔案或情形：bash scripts/test.sh tests/test_hook.py -k switch
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$#" -gt 0 ] || set -- tests
exec uv run --quiet --isolated --no-project --with pytest --with pytest-xdist pytest -q -n auto "$@"
