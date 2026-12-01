#!/usr/bin/env bash
# structure-docs 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

python3 check_docs.py --help >/dev/null
python3 hook.py --help >/dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

git -C "$TMP" init -q
git -C "$TMP" config user.email "test@example.com"
git -C "$TMP" config user.name "Test"

mkdir -p "$TMP/docs/adr"
cat > "$TMP/docs/README.md" <<'MD'
# Docs

- [Guide](guide.md)
- [ADR 001](adr/001-use-sqlite.md)
MD
cat > "$TMP/docs/guide.md" <<'MD'
# Guide

```markdown
[ignored-in-fence](does-not-exist.md)
```
See [ADR 001](adr/001-use-sqlite.md#section).
MD
cat > "$TMP/docs/adr/001-use-sqlite.md" <<'MD'
# ADR 001: Use SQLite

狀態：已採用

We use SQLite locally.
MD
git -C "$TMP" add . && git -C "$TMP" commit -qm "init docs"

# 1. 合規狀態
OUT_OK=$(python3 check_docs.py --root "$TMP" --json)
python3 - "$OUT_OK" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["ok"] is True and d["doc_count"] == 3, d
PY

# 2. Stop hook：無異動時直接放行；僅把狀態改為「已取代」仍放行
printf '{"cwd":"%s","stop_hook_active":false}' "$TMP" | python3 hook.py --stop --adapter claude >/dev/null
cat > "$TMP/docs/adr/001-use-sqlite.md" <<'MD'
# ADR 001: Use SQLite

狀態：已取代

We use SQLite locally.
MD
printf '{"cwd":"%s","stop_hook_active":false}' "$TMP" | python3 hook.py --stop --adapter claude >/dev/null

# 3. 違規情境：改寫已採用 ADR 本文 + 新增未登記文件 + 斷鏈
cat > "$TMP/docs/adr/001-use-sqlite.md" <<'MD'
# ADR 001: Use SQLite

狀態：已採用

Rewrote history!
MD
cat > "$TMP/docs/orphan.md" <<'MD'
# Orphan
Broken link: [missing](nope.md)
MD

set +e
OUT_BAD=$(python3 check_docs.py --root "$TMP" --json 2>/dev/null); RC_BAD=$?
set -e
[ "$RC_BAD" -eq 1 ]
python3 - "$OUT_BAD" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
codes = {f["code"] for f in d["findings"]}
assert {"accepted-adr-modified", "unindexed-doc", "broken-link"} <= codes, d
PY

# Stop hook 應攔截並輸出各 adapter 錯誤格式
OUT_GEM=$(printf '{"cwd":"%s","stop_hook_active":false}' "$TMP" | python3 hook.py --stop --adapter gemini 2>/dev/null || true)
grep -q '"decision": "block"' <<<"$OUT_GEM"

echo "structure-docs test.sh OK"
