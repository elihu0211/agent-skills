#!/usr/bin/env bash
# maintain-agent-context 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -uo pipefail
cd "$(dirname "$0")" || exit 1
SCRIPTS="$PWD"
unset CLAUDE_PROJECT_DIR CURSOR_PROJECT_DIR GEMINI_PROJECT_DIR CURSOR_VERSION GEMINI_CLI ALLOW_CLAUDE_MD

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  PASS  %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL  %s\n     ↳ %s\n' "$1" "$2"; }
guard() { uv run --quiet --no-project "$SCRIPTS/guard.py" "$@"; }
hook()  { uv run --quiet --no-project "$SCRIPTS/hook.py" --guard "$@"; }
# expect <0|1> <說明> <guard.py 參數…>
expect() {
  local want="$1" name="$2" rc; shift 2
  guard "$@" >/dev/null 2>&1; rc=$?
  [ "$rc" -eq "$want" ] && ok "$name" || bad "$name" "結束碼 $rc，預期 $want：guard.py $*"
}
# write_json <宿主工具名> <路徑> [內容]：PreToolUse 的 stdin
write_json() {
  python3 -c 'import json,sys; ti={"file_path":sys.argv[3]}; ti.update({"content":sys.argv[4]} if len(sys.argv)>4 else {}); print(json.dumps({"cwd":sys.argv[1],"tool_name":sys.argv[2],"tool_input":ti}))' "$P" "$@"
}

TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT

printf '\n--help\n'
guard --help >/dev/null && ok "guard.py --help" || bad "guard.py --help" "非 0"
hook --help >/dev/null && ok "hook.py --help" || bad "hook.py --help" "非 0"

P="$TMP/proj"; mkdir -p "$P"
git -C "$P" init -q
printf '# Project\n' > "$P/AGENTS.md"
printf '{"version": 2, "skills": {"demo-skill": {"source": "acme/agent-skills"}}}\n' > "$P/skills-lock.json"

printf '\nguard.py（有 AGENTS.md 的專案）\n'
expect 1 "CLAUDE.md 擋下"                    --root "$P" CLAUDE.md
expect 1 ".claude/CLAUDE.md 擋下"            --root "$P" .claude/CLAUDE.md
expect 1 ".cursorrules 擋下"                 --root "$P" .cursorrules
expect 1 "CLAUDE.local.md 擋下"              --root "$P" CLAUDE.local.md
expect 1 "skills-lock.json 鎖定的技能副本擋下" --root "$P" .agents/skills/demo-skill/SKILL.md
expect 0 "AGENTS.md 放行"                    --root "$P" AGENTS.md
expect 0 "沒列在鎖定檔的本地技能放行"         --root "$P" .agents/skills/local-only/SKILL.md
expect 0 "專案外的個人設定放行"               --root "$P" "$TMP/home/.claude/CLAUDE.md"
OUT=$(guard --json --root "$P" CLAUDE.md .agents/skills/demo-skill/SKILL.md)
python3 - "$OUT" <<'PY' && ok "--json 列出代碼與來源" || bad "--json 輸出" "$OUT"
import json, sys
d = json.loads(sys.argv[1])
codes = [i["code"] for i in d["issues"]]
assert d["ok"] is False and codes == ["shadow-claude-md", "locked-skill-copy"], d
assert "acme/agent-skills" in d["issues"][1]["message"], d
PY

printf '{"version": 1}\n' > "$TMP/lock-no-skills.json"
cp "$P/skills-lock.json" "$TMP/lock.bak"; cp "$TMP/lock-no-skills.json" "$P/skills-lock.json"
expect 0 "鎖定檔頂層鍵（version）不當成技能名" --root "$P" .agents/skills/version/SKILL.md
cp "$TMP/lock.bak" "$P/skills-lock.json"

printf '@AGENTS.md\n\n# Claude 專屬補充\n' > "$P/CLAUDE.md"
expect 0 "編輯既有的轉接檔（第一行匯入 AGENTS.md）放行" --root "$P" CLAUDE.md
printf '@README.md\n' > "$P/CLAUDE.md"
expect 1 "第一行匯入別的檔案仍擋下"            --root "$P" CLAUDE.md
mkdir -p "$P/other" && printf '# Other\n' > "$P/other/AGENTS.md"
printf '@other/AGENTS.md\n' > "$P/CLAUDE.md"
expect 1 "第一行匯入不同一份 AGENTS.md 仍擋下"  --root "$P" CLAUDE.md
rm -rf "$P/CLAUDE.md" "$P/other"

# .claude/AGENTS.md 亦視為專案 AGENTS.md
D="$TMP/dotclaude"; mkdir -p "$D/.claude"
printf '# Claude dir AGENTS\n' > "$D/.claude/AGENTS.md"
expect 1 ".claude/AGENTS.md 存在時 CLAUDE.md 擋下" --root "$D" CLAUDE.md

# 壞掉的 skills-lock.json：guard.py 回 2，hook.py 改為提醒
cp "$P/skills-lock.json" "$TMP/lock.bak"
printf '{bad json' > "$P/skills-lock.json"
expect 2 "壞掉的 skills-lock.json 回結束碼 2" --root "$P" .agents/skills/demo-skill/SKILL.md
OUT_BADLOCK=$(write_json Write "$P/.agents/skills/demo-skill/SKILL.md" "x" | hook --adapter claude)
grep -q systemMessage <<<"$OUT_BADLOCK" && ok "hook：壞掉的 skills-lock.json 改成提醒" || bad "hook 應提醒壞 lock" "$OUT_BADLOCK"
cp "$TMP/lock.bak" "$P/skills-lock.json"

mkdir -p "$P/.agents"
printf '{"allow_claude_md": true}\n' > "$P/.agents/maintain-agent-context.json"
expect 0 "allow_claude_md 放行 CLAUDE.md"         --root "$P" CLAUDE.md
expect 1 "allow_claude_md 不涵蓋 CLAUDE.local.md" --root "$P" CLAUDE.local.md
rm "$P/.agents/maintain-agent-context.json"
ALLOW_CLAUDE_MD=1 expect 0 "ALLOW_CLAUDE_MD=1 放行 CLAUDE.md" --root "$P" CLAUDE.md

printf '\nguard.py（沒有 AGENTS.md 的專案）\n'
Q="$TMP/bare"; mkdir -p "$Q"
expect 0 "沒有 AGENTS.md 時 CLAUDE.md 放行"  --root "$Q" CLAUDE.md
expect 1 ".cursorrules 一律擋下"            --root "$Q" .cursorrules
expect 1 "CLAUDE.local.md 一律擋下"         --root "$Q" CLAUDE.local.md

printf '\nhook.py\n'
OUT=$(write_json Write "$P/CLAUDE.md" "# 規範" | hook --adapter claude)
grep -q '"permissionDecision": "deny"' <<<"$OUT" && ok "claude：Write 一般 CLAUDE.md 擋下" || bad "claude 應擋下" "$OUT"
OUT=$(write_json Write "$P/CLAUDE.md" $'@AGENTS.md\n' | hook --adapter claude)
[ -z "$OUT" ] && ok "claude：新建只匯入 AGENTS.md 的轉接檔放行" || bad "轉接檔應放行" "$OUT"
OUT=$(write_json Write "$P/.claude/CLAUDE.md" $'@../AGENTS.md\n' | hook --adapter claude)
[ -z "$OUT" ] && ok "claude：.claude/CLAUDE.md 以 @../AGENTS.md 轉接放行" || bad ".claude 轉接檔應放行" "$OUT"
OUT=$(write_json Edit "$P/AGENTS.md" | hook --adapter claude)
[ -z "$OUT" ] && ok "claude：編輯 AGENTS.md 放行" || bad "AGENTS.md 應放行" "$OUT"
OUT=$(write_json write_file "$P/.agents/skills/demo-skill/SKILL.md" "x" | hook --adapter gemini)
grep -q '"decision": "deny"' <<<"$OUT" && ok "gemini：鎖定的技能副本擋下" || bad "gemini 應擋下" "$OUT"
OUT=$(write_json Write "$P/.cursorrules" "x" | hook --adapter cursor)
grep -q '"permission": "deny"' <<<"$OUT" && ok "cursor preToolUse：.cursorrules 擋下" || bad "cursor 應擋下" "$OUT"
OUT=$(write_json Write "$P/AGENTS.md" "x" | hook --adapter cursor)
grep -q '"permission": "allow"' <<<"$OUT" && ok "cursor preToolUse：放行時回 allow" || bad "cursor 放行輸出" "$OUT"
# plain 模式沒有宿主帶入的 cwd，專案根取目前目錄所在的 git repo
(cd "$P" && hook --adapter plain --files CLAUDE.md >/dev/null 2>&1)
[ $? -eq 1 ] && ok "plain --files 擋下時結束碼 1" || bad "plain 結束碼" "非 1"
OUT_JUNK=$(printf 'not json' | hook --adapter claude)
grep -q systemMessage <<<"$OUT_JUNK" && ok "hook：壞 stdin JSON 改成提醒" || bad "hook 應提醒壞 JSON" "$OUT_JUNK"

printf '\n合計：%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
