#!/usr/bin/env bash
# structure-docs 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

python3 check_docs.py --help >/dev/null
python3 hook.py --help >/dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) TMP="$(cygpath -m "$TMP")" ;; esac
# Windows 的 python3 可能是只會開 Microsoft Store 的空殼
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }
# 宿主帶入的專案根會蓋過測試給的 cwd；變數名稱取自宿主清單（Windows 的 Python 輸出帶 CR）
unset $(python3 -c 'import _hook_runtime as hr; print(*hr.host_env())' | tr -d '\r')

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
python3 -X utf8 - "$OUT_OK" <<'PY'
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
python3 -X utf8 - "$OUT_BAD" <<'PY'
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

# 7. 段落式 `## Status`／`## 狀態`：改本文要擋、照規則改狀態放行；--base 抓已提交的改寫；root 在 repo 子目錄也比得到
S="$TMP/s" && P="$S/pkg"
mkdir -p "$P/docs/adr"
git -C "$TMP" init -q "$S"
sgit() { git -C "$S" -c user.email=test@example.com -c user.name=Test "$@"; }
printf -- '- [one](adr/001.md)\n- [two](adr/002.md)\n- [three](adr/003.md)\n' > "$P/docs/README.md"
printf '# ADR 001\n\n## Status\n\nAccepted\n\n## Decision\n\nUse SQLite.\n' > "$P/docs/adr/001.md"
printf '# ADR 002\n\n## 狀態\n\n- 已採用（2026-01-01）\n\n## 決策\n\n用 SQLite。\n' > "$P/docs/adr/002.md"
printf '# ADR 003\n\nStatus: Proposed\n\nDraft.\n' > "$P/docs/adr/003.md"
sgit add . && sgit commit -qm init && sgit branch base

rules() {  # 印出 check_docs 報的 "規則 檔案" 行
  python3 check_docs.py --root "$P" --json "$@" |
    python3 -X utf8 -c 'import json,sys; [print(f["rule"], f["file"]) for f in json.load(sys.stdin)["findings"]]' | tr -d '\r' || true
}
[ -z "$(rules)" ]
sed -i.bak 's/Use SQLite./Use MySQL./' "$P/docs/adr/001.md" && sed -i.bak 's/用 SQLite。/用 MySQL。/' "$P/docs/adr/002.md"
rm -f "$P"/docs/adr/*.bak
[ "$(rules)" = $'accepted-adr-modified docs/adr/001.md\naccepted-adr-modified docs/adr/002.md' ]
sgit checkout -q -- .

printf '# ADR 001\n\n## Status\n\nSuperseded by ADR 002\n\n## Decision\n\nUse SQLite.\n' > "$P/docs/adr/001.md"
printf '# ADR 002\n\n## 狀態\n\n已取代\n\n已由 ADR 003 取代。\n\n## 決策\n\n用 SQLite。\n' > "$P/docs/adr/002.md"
[ -z "$(rules)" ]
sgit checkout -q -- .
sed -i.bak 's/^Accepted$/Proposed/' "$P/docs/adr/001.md" && rm -f "$P"/docs/adr/*.bak
[ "$(rules)" = 'accepted-adr-status-invalid docs/adr/001.md' ]
sgit checkout -q -- .

sgit checkout -qb work
sed -i.bak 's/Use SQLite./Use MySQL./' "$P/docs/adr/001.md" && rm -f "$P"/docs/adr/*.bak
sgit commit -qam rewrite
[ -z "$(rules)" ]  # 已提交的改寫，只比 HEAD 看不到
[ "$(rules --base base)" = 'accepted-adr-modified docs/adr/001.md' ]
# 比對點是 merge-base：base 分支自己往前走（改寫並採用 003）不算這條分支改的
sgit checkout -q base
printf '# ADR 003\n\nStatus: Accepted\n\nFinal.\n' > "$P/docs/adr/003.md"
sgit commit -qam accept && sgit checkout -q work
[ "$(rules --base base)" = 'accepted-adr-modified docs/adr/001.md' ]
set +e
python3 check_docs.py --root "$P" --base no-such-ref >/dev/null 2>"$TMP/err5"; RC5=$?
set -e
[ "$RC5" -eq 2 ]
grep -q "no-such-ref" "$TMP/err5"

# 8. 參照式連結：用到的定義才算連結；斷鏈報在定義行；沒用到的定義、註腳與程式碼區塊不算
R="$TMP/r"
mkdir -p "$R/docs"
cat > "$R/docs/README.md" <<'MD'
# Docs

- [Full form][G]
- [collapsed][]
- [`shortcut.md`]
- [broken][b]
- 註腳[^1]

[g]: guide.md "標題"
[collapsed]: <my file.md>
[`shortcut.md`]: shortcut.md#part
[b]: nope.md
[unused]: unused.md
[^1]: 說明

Log:
[INFO]: started

```markdown
[fenced]: nowhere.md
[fenced]
```
MD
for f in guide "my file" shortcut unused; do echo "# $f" > "$R/docs/$f.md"; done
set +e
OUT_REF=$(python3 check_docs.py --root "$R" --json); RC_REF=$?
set -e
[ "$RC_REF" -eq 1 ]
python3 -X utf8 - "$OUT_REF" <<'PY'
import json, sys
got = {(f["rule"], f["file"], f["line"]) for f in json.loads(sys.argv[1])["findings"]}
assert got == {("broken-link", "docs/README.md", 12), ("unindexed-doc", "docs/unused.md", None)}, got
PY

# 9. --files（pre-commit）：只有檔案清單裡有文件目錄或索引才檢查
H="$TMP/h"
mkdir -p "$H/docs"
git init -q "$H"
printf -- '- [missing](nope.md)\n' > "$H/docs/README.md"
printf 'x\n' > "$H/main.py"
files() { (cd "$H" && python3 "$OLDPWD/hook.py" --files "$@" >/dev/null 2>&1); }
files main.py
files
set +e
files main.py docs/README.md; RC6=$?
files docs/deleted.md; RC7=$?
set -e
[ "$RC6" -eq 1 ] && [ "$RC7" -eq 1 ]

# 10. MADR 的 frontmatter：標成已取代時 date 一起更新要放行，本文與其他欄位改了照擋；`/` 開頭的連結從專案根算起
M="$TMP/m"
mkdir -p "$M/docs/decisions" "$M/.agents"
git -C "$TMP" init -q "$M"
madr() {  # $1 狀態  $2 日期  $3 決策者  $4 本文
  printf -- '---\nstatus: "%s"\ndate: %s\ndecision-makers: %s\n---\n\n# 用 SQLite\n\n%s\n' "$1" "$2" "$3" "$4" \
    > "$M/docs/decisions/0001-use-sqlite.md"
}
mrules() {
  python3 check_docs.py --root "$M" --json |
    python3 -X utf8 -c 'import json,sys; [print(f["rule"], f["file"]) for f in json.load(sys.stdin)["findings"]]' | tr -d '\r' || true
}
madr accepted 2026-01-05 "資料組" "單機使用，不需要伺服器。"
echo '# demo' > "$M/README.md"
printf '# Docs\n\n- [0001](/docs/decisions/0001-use-sqlite.md)\n- [專案說明](/README.md)\n' > "$M/docs/README.md"
git -C "$M" add . && git -C "$M" -c user.email=test@example.com -c user.name=Test commit -qm init
[ -z "$(mrules)" ]
madr "superseded by ADR-0002" 2026-06-01 "資料組" "單機使用，不需要伺服器。"
[ -z "$(mrules)" ]
madr accepted 2026-06-01 "平台組" "單機使用，不需要伺服器。"
[ "$(mrules)" = 'accepted-adr-modified docs/decisions/0001-use-sqlite.md' ]
printf -- '- [沒有](/docs/nope.md)\n' >> "$M/docs/README.md"
madr accepted 2026-01-05 "資料組" "單機使用，不需要伺服器。"
[ "$(mrules)" = 'broken-link docs/README.md' ]
git -C "$M" checkout -q -- .

# 11. 專案自訂的狀態寫法：adr_statuses 追加後才鎖得住；代碼打錯是用法錯誤
madr "已核准" 2026-01-05 "資料組" "單機使用，不需要伺服器。"
git -C "$M" -c user.email=test@example.com -c user.name=Test commit -qam approved
madr "已核准" 2026-01-05 "資料組" "改寫過的理由。"
[ -z "$(mrules)" ]
echo '{"adr_statuses": {"accepted": ["已核准"]}}' > "$M/.agents/structure-docs.json"
[ "$(mrules)" = 'accepted-adr-modified docs/decisions/0001-use-sqlite.md' ]
echo '{"adr_statuses": {"approved": ["已核准"]}}' > "$M/.agents/structure-docs.json"
set +e
python3 check_docs.py --root "$M" >/dev/null 2>"$TMP/err6"; RC8=$?
set -e
[ "$RC8" -eq 2 ] && grep -q "不認得 approved" "$TMP/err6"

# 12. 狀態行提到別的狀態：已取代、已棄用寫在哪裡都算，其餘以最先出現的為準
LOCKED='accepted-adr-modified docs/decisions/0001-use-sqlite.md'
rm "$M/.agents/structure-docs.json"
while IFS='|' read -r status expected; do
  madr "$status" 2026-01-05 "資料組" "單機使用，不需要伺服器。"
  git -C "$M" -c user.email=test@example.com -c user.name=Test commit -qam "status"
  madr "$status" 2026-01-05 "資料組" "改寫過的理由。"
  [ "$(mrules)" = "$expected" ] || { echo "狀態「$status」判錯：$(mrules)" >&2; exit 1; }
done <<EOF
Rejected (not accepted)|
Proposed, to be accepted by the board|
Accepted gap|
Accepted, rejected option B|$LOCKED
Accepted; the backup gap stays an accepted gap|$LOCKED
Superseded（原 Accepted）|
原 Accepted，已取代|
EOF

# 13. 單段超過 255 字的連結目的地是斷鏈，不是例外（Python 3.13 以前的 Path.exists() 會拋出）
LONG="$TMP/long"
mkdir -p "$LONG/docs"
printf '# Docs\n\n[x](%s/a.md)\n' "$(printf 'a%.0s' {1..300})" > "$LONG/docs/README.md"
set +e
python3 check_docs.py --root "$LONG" --json > "$TMP/long.json"; RC9=$?
set -e
[ "$RC9" -eq 1 ] && grep -q '"broken-link"' "$TMP/long.json"

echo "structure-docs test.sh OK"
