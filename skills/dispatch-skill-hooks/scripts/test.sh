#!/usr/bin/env bash
# dispatch-skill-hooks 測試：分派、結果合併與接線遷移（假技能實跑，不需網路以外的工具）。
set -euo pipefail
skill="$(cd "$(dirname "$0")/.." && pwd)"
catalog="$skill/../../host-hooks.json"
if [ -f "$catalog" ] && ! cmp -s "$skill/scripts/host-hooks.json" "$catalog"; then
  echo "scripts/host-hooks.json 與倉庫根目錄 host-hooks.json 不一致。改根目錄那份後複製過來。" >&2
  exit 1
fi
cd "$skill"
uv run --isolated --with pytest pytest -q -p no:cacheprovider tests
echo "dispatch-skill-hooks tests passed"
