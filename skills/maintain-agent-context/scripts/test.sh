#!/usr/bin/env bash
# maintain-agent-context 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

python3 guard.py --help >/dev/null
python3 hook.py --help >/dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

git -C "$TMP" init -q
printf '# Project\n' > "$TMP/AGENTS.md"
cat > "$TMP/skills-lock.json" <<'JSON'
{
  "version": 1,
  "skills": {
    "demo-skill": {
      "source": "acme/agent-skills"
    }
  }
}
JSON

# 1. guard.py CLI 檢查違規與合規檔
set +e
python3 guard.py --json --root "$TMP" CLAUDE.md > "$TMP/claude.json" 2>/dev/null; RC_CLAUDE=$?
python3 guard.py --json --root "$TMP" .cursorrules >/dev/null 2>&1; RC_CUR=$?
python3 guard.py --json --root "$TMP" .agents/skills/demo-skill/SKILL.md > "$TMP/lock.json" 2>/dev/null; RC_LOCK=$?
python3 guard.py --json --root "$TMP" AGENTS.md >/dev/null 2>&1; RC_OK=$?
python3 guard.py --json --root "$TMP" .agents/skills/local-only/SKILL.md >/dev/null 2>&1; RC_LOCAL=$?
set -e

[ "$RC_CLAUDE" -eq 1 ] && [ "$RC_CUR" -eq 1 ] && [ "$RC_LOCK" -eq 1 ] && [ "$RC_OK" -eq 0 ] && [ "$RC_LOCAL" -eq 0 ]
python3 - "$TMP/claude.json" "$TMP/lock.json" <<'PY'
import json, sys
c = json.load(open(sys.argv[1]))
l = json.load(open(sys.argv[2]))
assert c["issues"][0]["code"] == "shadow-claude-md", c
assert l["issues"][0]["code"] == "locked-skill-copy" and "acme/agent-skills" in l["issues"][0]["message"], l
PY

# 2. 專案外個人設定（例如 ~/.claude/CLAUDE.md）放行；allow_claude_md 設定放行
EXT="$TMP-external/CLAUDE.md"
mkdir -p "$(dirname "$EXT")"
python3 guard.py --root "$TMP" "$EXT" >/dev/null

# 3. hook.py 跨 adapter 測試
OUT_CLAUDE=$(printf '{"cwd":"%s","tool_name":"Write","tool_input":{"file_path":"%s/CLAUDE.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter claude)
grep -q '"permissionDecision": "deny"' <<<"$OUT_CLAUDE"

OUT_GEMINI=$(printf '{"cwd":"%s","tool_name":"write_file","tool_input":{"file_path":"%s/.agents/skills/demo-skill/SKILL.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter gemini)
grep -q '"decision": "deny"' <<<"$OUT_GEMINI"

OUT_OK=$(printf '{"cwd":"%s","tool_name":"Write","tool_input":{"file_path":"%s/AGENTS.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter claude)
[ -z "$OUT_OK" ]

rm -rf "$TMP-external"
echo "maintain-agent-context test.sh OK"
