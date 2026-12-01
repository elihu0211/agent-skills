#!/usr/bin/env bash
# name-files 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

python3 lint_names.py --help >/dev/null
python3 hook.py --help >/dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 合法檔案：kebab-case、工具規定名稱、語言原始碼、Quarto partial、.agents 設定忽略規則
mkdir -p "$TMP/docs" "$TMP/src" "$TMP/.agents"
touch "$TMP/README.md" "$TMP/AGENTS.md" "$TMP/Dockerfile" "$TMP/_quarto.yml"
touch "$TMP/docs/01-getting-started.md" "$TMP/docs/_partial-note.qmd"
touch "$TMP/src/my_module.py" "$TMP/src/MyComponent.tsx"
cat > "$TMP/.agents/name-files.json" <<'JSON'
{
  "allow_names": ["CustomLegacy.md"],
  "ignore_globs": ["fixtures/**"]
}
JSON
touch "$TMP/CustomLegacy.md"
mkdir -p "$TMP/fixtures"
touch "$TMP/fixtures/Bad Name Final.txt"

OUT_OK=$(python3 lint_names.py --json --root "$TMP" "$TMP")
python3 - "$OUT_OK" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["ok"] is True and d["count"] == 0, d
PY

# 違規檔案：空白、非 ASCII、大寫非工具名、版本字樣
mkdir -p "$TMP/reports"
touch "$TMP/reports/My Report.md"
touch "$TMP/reports/中文報告.md"
touch "$TMP/reports/design-final.md"
touch "$TMP/reports/arch-v2.md"

set +e
OUT_BAD=$(python3 lint_names.py --json --root "$TMP" "$TMP/reports" 2>/dev/null); RC_BAD=$?
set -e
[ "$RC_BAD" -eq 1 ]
python3 - "$OUT_BAD" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
codes = {f["code"] for f in d["findings"]}
assert {"whitespace", "non-ascii", "version-word"} <= codes, d
PY

# hook.py --guard：新建違規檔案應攔截；修改已存在的歷史遺留檔案放行
touch "$TMP/reports/Existing Bad.md"
OUT_NEW=$(printf '{"cwd":"%s","tool_name":"Write","tool_input":{"file_path":"%s/reports/New Bad.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter claude)
grep -q '"permissionDecision": "deny"' <<<"$OUT_NEW"

OUT_EXIST=$(printf '{"cwd":"%s","tool_name":"Edit","tool_input":{"file_path":"%s/reports/Existing Bad.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter claude)
[ -z "$OUT_EXIST" ]

OUT_GEMINI=$(printf '{"cwd":"%s","tool_name":"write_file","tool_input":{"file_path":"%s/reports/spec-final.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter gemini)
grep -q '"decision": "deny"' <<<"$OUT_GEMINI"

echo "name-files test.sh OK"
