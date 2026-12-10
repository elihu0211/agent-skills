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

printf '\n逐技能軟連結（規則 4）\n'
# codes <guard.py 參數…>：印出 --json 的違規代碼（以空白分隔）
codes() { guard --json "$@" 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["code"] for i in json.load(sys.stdin)["issues"]))'; }
# expect_codes <預期代碼> <說明> <guard.py 參數…>
expect_codes() {
  local want="$1" name="$2" got; shift 2
  got=$(codes "$@")
  [ "$got" = "$want" ] && ok "$name" || bad "$name" "代碼「$got」，預期「$want」：guard.py $*"
}
L="$TMP/links"; mkdir -p "$L/.agents/skills/alpha" "$L/.agents/skills/notes"
git -C "$L" init -q
# 不受執行者全域 ignore（如 ~/.config/git/ignore 的 .claude/）影響
: > "$TMP/no-global-ignore"; git -C "$L" config core.excludesFile "$TMP/no-global-ignore"
printf -- '---\nname: alpha\n---\n' > "$L/.agents/skills/alpha/SKILL.md"
printf '沒有 SKILL.md 的目錄不算技能\n' > "$L/.agents/skills/notes/README.md"

expect_codes "" "沒有 .agents/skills/ 時不檢查" --root "$Q"
expect_codes "missing-skill-link" "缺 .claude/skills/<name> 擋下（不給檔案也檢查）" --root "$L"
expect_codes "missing-skill-link" "列檔案時也一併檢查連結" --root "$L" AGENTS.md
mkdir -p "$L/.claude/skills"
ln -s ../../.agents/skills/alpha "$L/.claude/skills/alpha"
expect_codes "" "正確的逐技能相對連結放行" --root "$L"
ln -s ../../.agents/skills/gone "$L/.claude/skills/gone"
expect_codes "dangling-skill-link" "懸空連結擋下" --root "$L"
rm "$L/.claude/skills/gone"
rm "$L/.claude/skills/alpha"; ln -s "$L/.agents/skills/alpha" "$L/.claude/skills/alpha"
expect_codes "wrong-skill-link" "絕對路徑連結擋下" --root "$L"
rm "$L/.claude/skills/alpha"; cp -R "$L/.agents/skills/alpha" "$L/.claude/skills/alpha"
expect_codes "wrong-skill-link" ".claude/skills/<name> 是實體副本擋下" --root "$L"
rm -rf "$L/.claude/skills"; ln -s ../.agents/skills "$L/.claude/skills"
expect_codes "whole-skills-dir-link" "整體連結 .claude/skills 擋下" --root "$L"
rm "$L/.claude/skills"; mkdir -p "$L/.claude/skills"; ln -s ../../.agents/skills/alpha "$L/.claude/skills/alpha"
printf '.claude/\n' > "$L/.git/info/exclude"
expect_codes "ignored-skill-link" "被 git 忽略、沒進版控的連結擋下" --root "$L"
git -C "$L" add -f .claude/skills/alpha
expect_codes "" "git add -f 追蹤後放行" --root "$L"
: > "$L/.git/info/exclude"
ln -s ../../.agents/skills/gone "$L/.claude/skills/gone"
printf '{"claude_skill_links": false}\n' > "$L/.agents/maintain-agent-context.json"
expect_codes "" "claude_skill_links: false 關閉檢查" --root "$L"
rm "$L/.agents/maintain-agent-context.json" "$L/.claude/skills/gone"

printf '\nhook.py --stop\n'
stop_hook() { python3 -c 'import json,sys; print(json.dumps({"cwd":sys.argv[1],"hook_event_name":"Stop","stop_hook_active":sys.argv[2]=="1"}))' "$L" "${2:-0}" | hook_stop --adapter "$1"; }
hook_stop() { uv run --quiet --no-project "$SCRIPTS/hook.py" --stop "$@"; }
OUT=$(stop_hook claude 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -z "$OUT" ] && ok "claude Stop：連結齊全時放行" || bad "Stop 應放行" "rc=$rc $OUT"
mkdir -p "$L/.agents/skills/beta" && printf -- '---\nname: beta\n---\n' > "$L/.agents/skills/beta/SKILL.md"
OUT=$(stop_hook claude 2>&1); rc=$?
[ "$rc" -eq 2 ] && grep -q '\.claude/skills/beta' <<<"$OUT" && ok "claude Stop：新技能缺連結時要求補上（exit 2）" || bad "Stop 應擋下" "rc=$rc $OUT"
OUT=$(stop_hook claude 1 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && grep -q systemMessage <<<"$OUT" && ok "claude Stop：已續跑過一次改成提醒" || bad "重入應提醒" "rc=$rc $OUT"
OUT=$(stop_hook cursor 2>/dev/null)
grep -q followup_message <<<"$OUT" && ok "cursor stop：以 followup_message 要求補上" || bad "cursor stop" "$OUT"
OUT=$(stop_hook gemini 2>/dev/null)
grep -q '"decision": "deny"' <<<"$OUT" && ok "gemini AfterAgent：deny 要求補上" || bad "gemini stop" "$OUT"
P_SAVE="$P"; P="$L"
OUT=$(write_json Write "$L/.agents/skills/gamma/SKILL.md" $'---\nname: gamma\n---\n' | hook --adapter claude)
[ -z "$OUT" ] && ok "PreToolUse：寫新技能的 SKILL.md 不因缺連結被擋" || bad "寫新技能應放行" "$OUT"
P="$P_SAVE"
ln -s ../../.agents/skills/beta "$L/.claude/skills/beta"
OUT=$(stop_hook claude 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -z "$OUT" ] && ok "claude Stop：補上連結後放行" || bad "補連結後應放行" "rc=$rc $OUT"
# 全域接線時每個專案都會跑到：沒有 .agents/skills/ 的專案要安靜放行
OUT=$(printf '{"cwd":"%s","hook_event_name":"Stop"}' "$Q" | hook_stop --adapter claude 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -z "$OUT" ] && ok "claude Stop：沒有 .agents/skills/ 的專案放行" || bad "無技能專案應放行" "rc=$rc $OUT"

printf '\nreferences/integration.md 的 CI 指令\n'
# 取〈獨立 CLI 與 CI〉的第一個 bash 區塊，在裝了本技能的專案根照跑
python3 - "$SCRIPTS/../references/integration.md" > "$TMP/doc-ci.sh" <<'PY'
import re, sys
section = open(sys.argv[1], encoding="utf-8").read().split("\n## 獨立 CLI 與 CI", 1)[1]
print(re.search(r"```bash\n(.*?)```", section, re.S).group(1))
PY
C="$TMP/ci"; SK="$C/.agents/skills/maintain-agent-context"
mkdir -p "$SK/scripts" "$C/.claude/skills" "$C/my pkg"
cp "$SCRIPTS"/*.py "$SK/scripts/"; cp "$SCRIPTS/../SKILL.md" "$SK/"
ln -s ../../.agents/skills/maintain-agent-context "$C/.claude/skills/maintain-agent-context"
git -C "$C" init -q; git -C "$C" config core.excludesFile "$TMP/no-global-ignore"
printf '# Project\n' > "$C/AGENTS.md"
git -C "$C" add .
# expect_ci <pass|fail> <說明>
expect_ci() {
  local out rc got=fail
  out=$(cd "$C" && bash -eo pipefail "$TMP/doc-ci.sh" 2>&1); rc=$?
  [ "$rc" -eq 0 ] && got=pass
  [ "$got" = "$1" ] && ok "$2" || bad "$2" "結束碼 $rc：$out"
}
expect_ci pass "只有 AGENTS.md 的合規專案通過"
printf '# 規範\n' > "$C/CLAUDE.md"; git -C "$C" add CLAUDE.md
expect_ci fail "版控裡有蓋過 AGENTS.md 的 CLAUDE.md 時失敗"
printf '@AGENTS.md\n' > "$C/CLAUDE.md"
printf '@../AGENTS.md\n' > "$C/my pkg/CLAUDE.md"; git -C "$C" add CLAUDE.md "my pkg/CLAUDE.md"
expect_ci pass "轉接檔（含路徑有空白者）通過"
rm "$C/.claude/skills/maintain-agent-context"
git -C "$C" rm -rqf CLAUDE.md "my pkg/CLAUDE.md"
expect_ci fail "沒有任何指示檔可列時仍檢查逐技能連結"

printf '\n沒收拾的技能更新（Stop 提醒）\n'
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
git init -q --bare "$TMP/res.git"
git clone -q "$TMP/res.git" "$TMP/res" 2>/dev/null
R="$TMP/res"; git -C "$R" checkout -q -b main 2>/dev/null
mkdir -p "$R/.agents/skills/demo" "$R/.claude/skills"
ln -s ../../.agents/skills/demo "$R/.claude/skills/demo"
printf '{"skills":{"demo":{"source":"o/s"}}}\n' > "$R/skills-lock.json"
printf -- '---\nname: demo\n---\n' > "$R/.agents/skills/demo/SKILL.md"
git -C "$R" add -Af; git -C "$R" commit -qm v1; git -C "$R" push -q origin main
residue() { printf '{"cwd":"%s","hook_event_name":"Stop"}' "$1" | hook_stop --adapter claude 2>&1; }
quiet() { local out rc; out=$(residue "$2"); rc=$?; [ "$rc" -eq 0 ] && [ -z "$out" ] && ok "$1" || bad "$1" "rc=$rc $out"; }
quiet "乾淨的主工作目錄不提醒" "$R"
printf 'note\n' > "$R/other.txt"
quiet "技能以外的未提交檔不提醒" "$R"
printf 'v2\n' >> "$R/.agents/skills/demo/SKILL.md"
OUT=$(residue "$R"); rc=$?
[ "$rc" -eq 0 ] && grep -q systemMessage <<<"$OUT" && grep -q 'update_skills.py' <<<"$OUT" \
  && ok "預設分支上未提交的安裝副本：提醒但不阻擋" || bad "應提醒" "rc=$rc $OUT"
printf '{"skill_update_residue": false}\n' > "$R/.agents/maintain-agent-context.json"
quiet "設定檔可關閉" "$R"
rm "$R/.agents/maintain-agent-context.json"
git -C "$R" checkout -q -b feature
quiet "功能分支上不提醒" "$R"
git -C "$R" checkout -q main
git -C "$R" worktree add -q "$TMP/res-wt" -b upd
printf 'v3\n' >> "$TMP/res-wt/.agents/skills/demo/SKILL.md"
quiet "連結 worktree 裡不提醒" "$TMP/res-wt"
git -C "$R" remote remove origin
quiet "沒有遠端不提醒" "$R"

bash "$SCRIPTS/test-update-skills.sh" && ok "update_skills.py 測試" || bad "update_skills.py 測試" "見上"

printf '\n合計：%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
