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
- [ADR 002](adr/002-gap.md)
- [Runbook](runbook.md)
- [含空白](<my file.md>)
- [編碼](data%20set.md)
MD
cat > "$TMP/docs/guide.md" <<'MD'
# Guide

```markdown
[ignored-in-fence](does-not-exist.md)
```
See [ADR 001](adr/001-use-sqlite.md#section "標題") and [encoded](my%20file.md).
MD
cat > "$TMP/docs/adr/001-use-sqlite.md" <<'MD'
# ADR 001: Use SQLite

狀態：已採用

We use SQLite locally.
MD
cat > "$TMP/docs/adr/002-gap.md" <<'MD'
# ADR 002: No backups yet

- **Status**: Accepted Gap

Backups are out of scope for now.
MD
cat > "$TMP/docs/runbook.md" <<'MD'
# Runbook

- **Status**: accepted

1. Restart the service.
MD
echo "# My file" > "$TMP/docs/my file.md"
echo "# Data set" > "$TMP/docs/data set.md"
git -C "$TMP" add . && git -C "$TMP" commit -qm "init docs"

# 1. 合規狀態（含 <含空白的路徑> 與 %20 編碼連結）
OUT_OK=$(python3 check_docs.py --root "$TMP" --json)
python3 - "$OUT_OK" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["ok"] is True and d["count"] == 0 and d["doc_count"] == 7, d
PY

# 2. Stop hook：無異動時直接放行
printf '{"cwd":"%s"}' "$TMP" | python3 hook.py --stop --adapter claude >/dev/null

# 3. 已採用 ADR 可改成 Deprecated／Superseded 並加一行指向取代者；Accepted Gap 與一般文件的 Status 行不鎖本文
cat > "$TMP/docs/adr/001-use-sqlite.md" <<'MD'
# ADR 001: Use SQLite

狀態：已取代

Superseded by [ADR 003](003-use-postgres.md).

We use SQLite locally.
MD
echo "# ADR 003" > "$TMP/docs/adr/003-use-postgres.md"
printf -- '- [ADR 003](adr/003-use-postgres.md)\n' >> "$TMP/docs/README.md"
sed -i.bak 's/Backups are out of scope for now./Backups start next quarter./' "$TMP/docs/adr/002-gap.md"
sed -i.bak 's/Restart the service./Restart the service twice./' "$TMP/docs/runbook.md"
rm -f "$TMP"/docs/*.bak "$TMP"/docs/adr/*.bak
python3 check_docs.py --root "$TMP" >/dev/null
printf '{"cwd":"%s"}' "$TMP" | python3 hook.py --stop --adapter claude >/dev/null
sed -i.bak 's/狀態：已取代/Status: Deprecated/' "$TMP/docs/adr/001-use-sqlite.md" && rm -f "$TMP"/docs/adr/*.bak
python3 check_docs.py --root "$TMP" >/dev/null

# 4. 違規情境：改寫已採用 ADR 本文、未登記文件（索引只提到 data.md 也不算登記 a.md）、斷鏈
cat > "$TMP/docs/adr/001-use-sqlite.md" <<'MD'
# ADR 001: Use SQLite

狀態：已採用

Rewrote history!
MD
printf -- '- data.md 之後再補\n' >> "$TMP/docs/README.md"
cat > "$TMP/docs/a.md" <<'MD'
# A
Broken link: [missing](nope.md)
MD

set +e
OUT_BAD=$(python3 check_docs.py --root "$TMP" --json 2>/dev/null); RC_BAD=$?
TEXT_BAD=$(python3 check_docs.py --root "$TMP" --limit 1 2>/dev/null)
set -e
[ "$RC_BAD" -eq 1 ]
python3 - "$OUT_BAD" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
got = {(f["rule"], f["file"], f["line"]) for f in d["findings"]}
assert got == {
    ("accepted-adr-modified", "docs/adr/001-use-sqlite.md", None),
    ("unindexed-doc", "docs/a.md", None),
    ("broken-link", "docs/a.md", 2),
}, got
assert all(set(f) == {"rule", "file", "line", "message"} for f in d["findings"])
PY
# 文字輸出到 stdout，--limit 只截斷文字
grep -q "另有 2 筆" <<<"$TEXT_BAD"
grep -q "^FAIL：" <<<"$TEXT_BAD"

# Stop hook 應攔截並輸出各 adapter 錯誤格式
OUT_GEM=$(printf '{"cwd":"%s"}' "$TMP" | python3 hook.py --stop --adapter gemini 2>/dev/null || true)
grep -q '"decision": "deny"' <<<"$OUT_GEM"

# 5. 用法錯誤：文件目錄不存在、設定檔格式錯誤 → 結束碼 2；hook 改成環境提醒
set +e
python3 check_docs.py --root "$TMP" --docs-dir doc >/dev/null 2>"$TMP/err1"; RC1=$?
mkdir -p "$TMP/.agents" && echo '{"docs_dir": ' > "$TMP/.agents/structure-docs.json"
python3 check_docs.py --root "$TMP" >/dev/null 2>"$TMP/err2"; RC2=$?
OUT_ENV=$(printf '{"cwd":"%s"}' "$TMP" | python3 hook.py --check --adapter claude); RC3=$?
echo '{"docs-dir": "docs"}' > "$TMP/.agents/structure-docs.json"
python3 check_docs.py --root "$TMP" >/dev/null 2>"$TMP/err4"; RC4=$?
set -e
[ "$RC1" -eq 2 ] && grep -q "找不到文件目錄" "$TMP/err1"
[ "$RC2" -eq 2 ] && grep -q "JSON 格式錯誤" "$TMP/err2"
[ "$RC3" -eq 0 ] && grep -q systemMessage <<<"$OUT_ENV"
[ "$RC4" -eq 2 ] && grep -q "不認得的鍵 'docs-dir'" "$TMP/err4"

# 6. 刪除文件觸發 Stop hook、巢狀 ADR 子目錄、混合狀態線、外部索引斷鏈
git -C "$TMP" checkout -- docs/adr/001-use-sqlite.md docs/README.md
rm -f "$TMP/docs/a.md" "$TMP/docs/adr/003-use-postgres.md" "$TMP/.agents/structure-docs.json"
mkdir -p "$TMP/docs/adr/2026"
cat > "$TMP/docs/adr/2026/004-nested.md" <<'MD'
# ADR 004
狀態：已採用
Original nested body.
MD
printf -- '- [ADR 004](adr/2026/004-nested.md)\n' >> "$TMP/docs/README.md"
git -C "$TMP" add docs/adr/2026/004-nested.md docs/README.md && git -C "$TMP" commit -qm "add nested adr"

# 刪除 docs/guide.md 不改其他檔，Stop hook 應抓到 docs/README.md 的斷鏈
rm "$TMP/docs/guide.md"
OUT_DEL=$(printf '{"cwd":"%s"}' "$TMP" | python3 hook.py --stop --adapter claude 2>&1 || true)
grep -q "broken-link" <<<"$OUT_DEL"
git -C "$TMP" checkout -- docs/guide.md

# 巢狀 ADR 改寫本文應攔截；混合有效與無效狀態應攔截
printf '\nTampered.\n' >> "$TMP/docs/adr/2026/004-nested.md"
set +e
OUT_NESTED=$(python3 check_docs.py --root "$TMP" --json 2>/dev/null); RC_NESTED=$?
set -e
[ "$RC_NESTED" -eq 1 ] && grep -q '"accepted-adr-modified"' <<<"$OUT_NESTED"
git -C "$TMP" checkout -- docs/adr/2026/004-nested.md

printf '\n狀態：規劃中\n' >> "$TMP/docs/adr/2026/004-nested.md"
set +e
OUT_MIX=$(python3 check_docs.py --root "$TMP" --json 2>/dev/null); RC_MIX=$?
set -e
[ "$RC_MIX" -eq 1 ] && grep -q '"accepted-adr-status-invalid"' <<<"$OUT_MIX"
git -C "$TMP" checkout -- docs/adr/2026/004-nested.md

# docs_dir 之外的索引檔斷鏈也要檢查
cat > "$TMP/INDEX.md" <<'MD'
- [Guide](docs/guide.md)
- [Missing](docs/nope.md)
MD
set +e
OUT_EXTIDX=$(python3 check_docs.py --root "$TMP" --index INDEX.md --json 2>/dev/null); RC_EXT=$?
set -e
[ "$RC_EXT" -eq 1 ] && grep -q '"file": "INDEX.md"' <<<"$OUT_EXTIDX" && grep -q '"broken-link"' <<<"$OUT_EXTIDX"

echo "structure-docs test.sh OK"
