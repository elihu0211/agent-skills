#!/usr/bin/env bash
# audit-obsidian-vault 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"
# 宿主帶入的專案根會蓋過測試給的 cwd；變數名稱取自宿主清單（Windows 的 Python 輸出帶 CR）
unset $(uv run --quiet --no-project python -c 'import _hook_runtime as hr; print(*hr.host_env())' | tr -d '\r')
# Windows 的 uv 環境只有 python.exe；寫 python3 會掉到 PATH 上的 Microsoft Store 空殼
uv run --with 'pyyaml>=6' python test_audit.py
uv run audit.py --help > /dev/null
uv run hook.py --help > /dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Git Bash 的 /tmp/… 寫進 stdin 的 JSON 後原生 Python 讀不到，Windows 改用 C:/… 形式
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) TMP="$(cygpath -m "$TMP")" ;; esac

# 1. 命令列合約：目錄不存在、設定檔格式錯誤都是結束碼 2
set +e
uv run --quiet audit.py "$TMP/none" > /dev/null 2> "$TMP/err1"; RC1=$?
mkdir -p "$TMP/cfg" && echo '{"layout": "Graph"}' > "$TMP/cfg/.obsidian-audit.json"
uv run --quiet audit.py "$TMP/cfg" > /dev/null 2> "$TMP/err2"; RC2=$?
set -e
[ "$RC1" -eq 2 ] && grep -q "找不到知識庫目錄" "$TMP/err1"
[ "$RC2" -eq 2 ] && grep -q "'layout' 須為 'template' 或 'graph'" "$TMP/err2"

# 2. hook.py --stop 真的跑稽核：合格的知識庫在各宿主都放行，加入斷鏈後各宿主都擋下
V="$TMP/vault"
mkdir -p "$V/.obsidian"
cat > "$V/Index.md" <<'EOF'
---
type: moc
updated: 2026-12-02
tags: [moc]
---
# Vault
- [[NoteA]]
EOF
cat > "$V/NoteA.md" <<'EOF'
---
updated: 2026-12-02
---
# NoteA
EOF
git -C "$V" init -q
git -C "$V" config user.email "test@example.com"
git -C "$V" config user.name "Test"
git -C "$V" add . && git -C "$V" commit -q -m "init"

stop() {  # $1 adapter；輸出 stdout，stderr 存檔，回傳 hook 的結束碼
  printf '{"cwd":"%s","stop_hook_active":false}' "$V" | uv run --quiet hook.py --stop --strict --adapter "$1" 2> "$TMP/stop.err"
}

# 沒有設定檔就不知道是哪種版面：改了筆記只提醒，不拿預設版面硬查；沒改筆記連提醒都不給
[ -z "$(stop claude)" ] || { echo "FAIL: unchanged vault without config should stay silent" >&2; exit 1; }
echo "改了內容" >> "$V/NoteA.md"
stop claude | grep -q "斷鏈與 frontmatter 都沒查.*沒有稽核設定檔" || { echo "FAIL: vault without config should get a reminder" >&2; exit 1; }
RC_NOCFG=0; stop plain > /dev/null || RC_NOCFG=$?
[ "$RC_NOCFG" -eq 2 ] || { echo "FAIL: vault without config should exit 2 in plain ($RC_NOCFG)" >&2; exit 1; }
echo '{}' > "$V/.obsidian-audit.json" && git -C "$V" add .obsidian-audit.json

for adapter in claude cursor gemini plain; do
  out=$(stop "$adapter") || { echo "FAIL: clean vault should pass with $adapter" >&2; cat "$TMP/stop.err" >&2; exit 1; }
  if grep -q '"decision": "deny"\|followup_message' <<<"$out"; then echo "FAIL: $adapter blocked a clean vault" >&2; exit 1; fi
done

echo "[[不存在的筆記]]" >> "$V/NoteA.md"
set +e
stop claude > /dev/null; RC_CLAUDE=$?; cp "$TMP/stop.err" "$TMP/claude.err"
stop plain > /dev/null; RC_PLAIN=$?
OUT_GEMINI=$(stop gemini); RC_GEMINI=$?
OUT_CURSOR=$(stop cursor); RC_CURSOR=$?
set -e
[ "$RC_CLAUDE" -eq 2 ] && grep -q "不存在的筆記" "$TMP/claude.err" || { echo "FAIL: claude should block ($RC_CLAUDE)" >&2; exit 1; }
[ "$RC_PLAIN" -eq 1 ] || { echo "FAIL: plain should exit 1 ($RC_PLAIN)" >&2; exit 1; }
[ "$RC_GEMINI" -eq 0 ] && grep -q '"decision": "deny"' <<<"$OUT_GEMINI"
[ "$RC_CURSOR" -eq 0 ] && grep -q followup_message <<<"$OUT_CURSOR"
# Antigravity：hook 從 .agents/ 執行、輸入沒有 cwd，專案根取自 workspacePaths
mkdir -p "$V/.agents"
OUT_AGY=$(cd "$V/.agents" && printf '{"conversationId":"c","workspacePaths":["%s"],"terminationReason":"NO_TOOL_CALL"}' "$V" \
  | uv run --quiet "$OLDPWD/hook.py" --stop --strict --adapter antigravity 2>/dev/null)
grep -q '"decision": "continue"' <<<"$OUT_AGY" || { echo "FAIL: antigravity should ask to continue: $OUT_AGY" >&2; exit 1; }

# 沒改到 .md／.base／設定檔時不跑稽核（已提交的斷鏈不會在這時擋下）
git -C "$V" commit -q -am "broken"
echo "x" > "$V/notes.txt"
[ -z "$(stop claude)" ]

# --files（pre-commit）：只有檔案清單裡有知識庫內的 .md／.base／設定檔才稽核
files() { (cd "$V" && uv run --quiet "$OLDPWD/hook.py" --strict --files "$@" >/dev/null 2>&1); }
files notes.txt || { echo "FAIL: --files 沒有相關檔案時應放行" >&2; exit 1; }
files || { echo "FAIL: --files 空清單應放行" >&2; exit 1; }
files "$TMP/outside.md" || { echo "FAIL: --files 知識庫外的檔案應放行" >&2; exit 1; }
set +e
files notes.txt NoteA.md; RC_FILES=$?
set -e
[ "$RC_FILES" -eq 1 ] || { echo "FAIL: --files 含筆記時應擋下斷鏈（$RC_FILES）" >&2; exit 1; }

echo "audit-obsidian-vault tests OK"
