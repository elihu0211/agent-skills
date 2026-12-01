#!/usr/bin/env bash
# audit-obsidian-vault 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"
uv run --with 'pyyaml>=6' python3 test_audit.py
uv run audit.py --help > /dev/null
uv run hook.py --help > /dev/null

# Smoke test hook.py --stop across adapters inside a temporary .obsidian vault
TMP_VAULT="$(mktemp -d)"
trap 'rm -rf "$TMP_VAULT"' EXIT
mkdir -p "$TMP_VAULT/.obsidian"
cat > "$TMP_VAULT/README.md" <<'EOF'
---
tags: [index]
---
# Vault
- [[NoteA]]
EOF
cat > "$TMP_VAULT/NoteA.md" <<'EOF'
---
tags: [note]
---
# NoteA
EOF
git -C "$TMP_VAULT" init -q
git -C "$TMP_VAULT" config user.email "test@example.com"
git -C "$TMP_VAULT" config user.name "Test"
git -C "$TMP_VAULT" add . && git -C "$TMP_VAULT" commit -q -m "init"

for adapter in claude cursor gemini plain; do
  printf '{"cwd":"%s","stop_hook_active":false}' "$TMP_VAULT" \
    | uv run hook.py --stop --adapter "$adapter" > /dev/null
done
echo "audit-obsidian-vault hook smoke OK"

