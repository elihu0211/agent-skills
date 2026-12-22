#!/usr/bin/env bash
# clean-merged-branches 測試：合成 repo 上的判定、佔用、plan.sh 與 hook，不連網、不需要 gh。
# 單獨跑一個檔案或情形：bash scripts/test.sh tests/test_landed.py -k rename
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$#" -gt 0 ] || set -- tests
exec uv run --quiet --isolated --no-project --with pytest --with pytest-xdist pytest -q -n auto "$@"
