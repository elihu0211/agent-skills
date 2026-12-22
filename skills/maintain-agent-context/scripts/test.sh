#!/usr/bin/env bash
# maintain-agent-context 測試：合成 repo、假 gh 與假的更新指令，不連網。
# 單獨跑一個檔案或情形：bash scripts/test.sh tests/test_update_skills.py -k trust
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$#" -gt 0 ] || set -- tests
exec uv run --quiet --isolated --no-project --with pytest --with pytest-xdist pytest -q -n auto "$@"
