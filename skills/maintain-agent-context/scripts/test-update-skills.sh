#!/usr/bin/env bash
# update_skills.py 的測試（由 test.sh 呼叫）：臨時的 bare origin、主工作目錄與另一個 clone，更新指令用假的。
set -uo pipefail
SCRIPT="$(cd "$(dirname "$0")" && pwd)/update_skills.py"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  PASS  %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL  %s\n     ↳ %s\n' "$1" "$2"; }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name" "$*"; fi; }

ROOT="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$ROOT"' EXIT
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
export GIT_CONFIG_GLOBAL="$ROOT/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[init]\n\tdefaultBranch = trunk\n' > "$GIT_CONFIG_GLOBAL"   # 不假設預設分支叫 main

SKILL=pkg/.agents/skills/demo
# 假的 gh：沒設 FAKE_GH 就當作沒登入；設了就讀該目錄的 rules（規則類型）與 pr（開著的 PR 網址），pr create 記進 created
mkdir -p "$ROOT/bin"
cat > "$ROOT/bin/gh" <<'SH'
#!/usr/bin/env bash
[ -n "${FAKE_GH:-}" ] || exit 1
case "$1 $2" in
  "api "*) [ -f "$FAKE_GH/rules" ] && cat "$FAKE_GH/rules" || exit 1 ;;
  "pr list") [ -f "$FAKE_GH/pr" ] && cat "$FAKE_GH/pr"; exit 0 ;;
  "pr create") printf '%s\n' "$*" > "$FAKE_GH/created"; echo https://example.test/pull/1 | tee "$FAKE_GH/pr" ;;
  *) exit 1 ;;
esac
SH
chmod +x "$ROOT/bin/gh"
export PATH="$ROOT/bin:$PATH"
# forge <名稱> [規則類型…]：本段測試用的假 GitHub 狀態
forge() { export FAKE_GH="$ROOT/gh-$1"; mkdir -p "$FAKE_GH"; shift; [ $# -eq 0 ] || echo "$*" > "$FAKE_GH/rules"; }
contains() { bash -c '[[ "$1" == *"$2"* ]]' _ "$1" "$2"; }
# 假的 skills update：在目前目錄（技能專案）把技能換成「上游最新版」
cat > "$ROOT/updater.sh" <<'SH'
printf 'v2\n' > .agents/skills/demo/SKILL.md
printf 'new\n' > '.agents/skills/demo/新 檔.md'
rm -f .agents/skills/demo/old.md
SH

# fresh <名稱>：建一組 origin／primary／other，都從 v1 起步；設定 W、P、O
fresh() {
  W="$ROOT/$1"; P="$W/primary"; O="$W/other"
  git init -q --bare "$W/origin.git"
  git clone -q "$W/origin.git" "$P" 2>/dev/null
  mkdir -p "$P/$SKILL"
  printf 'v1\n' > "$P/$SKILL/SKILL.md"; printf 'old\n' > "$P/$SKILL/old.md"; printf 'doc\n' > "$P/README.md"
  git -C "$P" add -A; git -C "$P" commit -qm v1; git -C "$P" push -q origin trunk
  git clone -q "$W/origin.git" "$O"
}
run() { ( cd "$P/pkg" && uv run --quiet --no-project "$SCRIPT" "$@" </dev/null ); }
# answer <回答> <參數…>：在虛擬終端機裡跑，出現提示才回答（run 沒有終端機，不會提示）
cat > "$ROOT/answer.py" <<'PY'
import os, pty, sys
reply, *cmd = sys.argv[1:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(cmd[0], cmd)
seen, sent = b"", False
while True:
    try:
        chunk = os.read(fd, 1024)
    except OSError:
        break
    if not chunk:
        break
    seen += chunk
    if not sent and "Enter 略過] ".encode() in seen:
        os.write(fd, (reply + "\n").encode())
        sent = True
sys.stdout.buffer.write(seen)
code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
sys.exit(code if sent else 99)
PY
answer() { local reply="$1"; shift; ( cd "$P/pkg" && uv run --quiet --no-project "$ROOT/answer.py" "$reply" uv run --quiet --no-project "$SCRIPT" "$@" ); }
start() { run start -- bash "$ROOT/updater.sh"; }
tree() { git -C "$P" worktree list --porcelain | sed -n 's/^worktree //p' | grep skills-update; }
count() { git -C "$P" worktree list | wc -l | tr -d ' '; }
synced() { [ -z "$(git -C "$P" status --porcelain)" ] && [ "$(git -C "$P" rev-parse HEAD)" = "$(git -C "$P" rev-parse origin/trunk)" ]; }
# land <訊息>：另一個 clone 用自己的 commit 併入同樣內容（等同 squash 併入）
land() { git -C "$O" pull -q; ( cd "$O/pkg" && bash "$ROOT/updater.sh" ); git -C "$O" add -A; git -C "$O" commit -qm "$1"; git -C "$O" push -q origin trunk; }

printf '\nupdate_skills.py\n'
check "--help" uv run --quiet --no-project "$SCRIPT" --help

fresh isolate
check "start 成功" start
check "主工作目錄沒有被改" test -z "$(git -C "$P" status --porcelain)"
check "更新提交在同層的 worktree" test "$(cat "$(tree)/$SKILL/SKILL.md")" = v2
run finish >/dev/null 2>&1; rc=$?
check "尚未併入時 finish 以 1 結束並保留 worktree" test "$rc" -eq 1 -a "$(count)" = 2
start >/dev/null 2>&1; rc=$?
check "有未併入的更新時 start 不疊第二份" test "$rc" -eq 1 -a "$(count)" = 2
msg="$(start 2>&1)"
check "未併入時說明審 diff、併入、finish 與捨棄的具體指令" bash -c '
  m="$1"; t="$2"
  [[ "$m" == *"git -C $t diff "* && "$m" == *"git -C $t push origin HEAD:trunk"* && "$m" == *"finish"* \
     && "$m" == *"git worktree remove --force $t"* && "$m" == *"git branch -D chore/skills-update-"* ]]' _ "$msg" "$(tree)"
git -C "$(tree)" push -q origin HEAD:trunk
check "直推併入後 finish 成功" run finish
check "worktree 與分支已移除" test "$(count)" = 1 -a -z "$(git -C "$P" branch --list 'chore/*')"
check "主工作目錄已快轉且乾淨" synced
check "已是最新時 start 不留下任何東西" start
check "（沒有殘留）" test "$(count)" = 1 -a -z "$(git -C "$P" branch --list 'chore/*')"

fresh prompt
start >/dev/null 2>&1
answer "" finish >/dev/null 2>&1; rc=$?
check "終端機裡直接 Enter：不推送、保留 worktree" test "$rc" -eq 1 -a "$(count)" = 2 -a "$(git -C "$O" ls-remote origin trunk | cut -f1)" = "$(git -C "$P" rev-parse HEAD)"
printf 'other\n' > "$O/other.md"; git -C "$O" add -A; git -C "$O" commit -qm other; git -C "$O" push -q origin trunk
check "回答 y：遠端已前進也先 rebase 再推送並收尾" answer y finish
check "（worktree 已移除、主工作目錄跟上且含更新）" test "$(count)" = 1 -a "$(cat "$P/$SKILL/SKILL.md")" = v2 -a -f "$P/other.md"
check "（主工作目錄乾淨）" synced

fresh onepass
check "終端機裡 start 回答 y：一步完成更新、併入與收尾" answer y start -- bash "$ROOT/updater.sh"
check "（沒有殘留、主工作目錄乾淨）" test "$(count)" = 1 -a "$(cat "$P/$SKILL/SKILL.md")" = v2
check "（已同步）" synced

fresh squash
start >/dev/null 2>&1; land "squashed"
printf 'v3\n' > "$O/$SKILL/SKILL.md"; git -C "$O" commit -qam v3; git -C "$O" push -q origin trunk
check "squash 併入、之後又被改過，仍認得已併入" run finish
check "（worktree 已移除、主工作目錄跟上）" test "$(count)" = 1 -a "$(cat "$P/$SKILL/SKILL.md")" = v3

fresh manual
( cd "$P/pkg" && bash "$ROOT/updater.sh" ); land "same update elsewhere"; git -C "$P" fetch -q
if git -C "$P" merge -q --ff-only origin/trunk >/dev/null 2>&1; then bad "前提" "git 沒有擋下快轉"; else ok "前提：手動更新後，內容相同 git 也拒絕快轉"; fi
printf 'draft\n' >> "$P/README.md"
check "finish 解開手動更新造成的衝突" run finish
check "技能與遠端一致" test -z "$(git -C "$P" status --porcelain -- pkg)"
check "和這次快轉無關的本機改動保留" test "$(git -C "$P" status --porcelain)" = " M README.md"

fresh differ
printf 'hand edit\n' > "$P/$SKILL/SKILL.md"; printf 'new\n' > "$P/$SKILL/新 檔.md"; land "update"
run finish >/dev/null 2>&1; rc=$?
check "和遠端不同的改動：finish 以 1 結束" test "$rc" -eq 1
check "（任何檔都沒被動）" test "$(cat "$P/$SKILL/SKILL.md")" = "hand edit" -a -f "$P/$SKILL/新 檔.md"

fresh failing
run start -- false >/dev/null 2>&1; rc=$?
check "更新指令失敗以 2 結束且不留 worktree／分支" test "$rc" -eq 2 -a "$(count)" = 1 -a -z "$(git -C "$P" branch --list 'chore/*')"

fresh prhint
forge prhint deletion non_fast_forward pull_request required_status_checks
msg="$(start 2>&1; start 2>&1)"
check "遠端規則只接受 PR：沒有終端機時說明 PR 指令、不給直推" bash -c '
  [[ "$1" == *"只接受 PR"* && "$1" == *"gh pr create --base trunk --head chore/skills-update-"* && "$1" != *"push origin HEAD:trunk"* ]]' _ "$msg"
check "（PR 指令先 cd 進更新 worktree：gh 以目前目錄認 repo）" contains "$msg" "cd $(tree) && git push -u origin chore/skills-update-"
fresh pullrequest
forge pr deletion non_fast_forward pull_request required_status_checks
out="$(answer y start -- bash "$ROOT/updater.sh" 2>&1)"; rc=$?
check "終端機裡 start 回答 y：問的是開 PR、結束碼 0、保留 worktree" test "$rc" -eq 0 -a "$(count)" = 2
check "（提示是開 PR 而不是直推）" bash -c '[[ "$1" == *"開 PR 併入 origin/trunk？"* && "$1" != *"直推 origin/trunk？"* ]]' _ "$out"
check "（印出 PR 網址與合併後跑 finish）" bash -c '[[ "$1" == *"https://example.test/pull/1"* && "$1" == *"合併後再跑 finish"* ]]' _ "$out"
check "（沒有直推預設分支）" test "$(git -C "$W/origin.git" rev-parse trunk)" = "$(git -C "$P" rev-parse HEAD)"
check "（更新分支已推上）" test -n "$(git -C "$W/origin.git" branch --list 'chore/skills-update-*')"
check "（PR 以預設分支為 base、更新分支為 head）" bash -c '[[ "$(cat "$1/created")" == "pr create --base trunk --head chore/skills-update-"* ]]' _ "$FAKE_GH"
answer y finish >/dev/null 2>&1; rc=$?
check "PR 還開著：finish 不再詢問、不重開" test "$rc" -eq 99 -a "$(count)" = 2
out="$(run finish 2>&1)"; rc=$?
check "（列出 PR 網址、以 1 結束、保留 worktree）" bash -c '[[ "$3" -eq 1 && "$2" == 2 && "$1" == *"https://example.test/pull/1"* ]]' _ "$out" "$(count)" "$rc"
rm "$FAKE_GH/pr"; land "squashed PR"
check "PR 合併後 finish 成功" run finish
check "（worktree 與本機分支已移除、主工作目錄已快轉）" test "$(count)" = 1 -a -z "$(git -C "$P" branch --list 'chore/*')"
check "（主工作目錄乾淨）" synced

fresh norules
forge norules deletion non_fast_forward
out="$(answer y start -- bash "$ROOT/updater.sh" 2>&1)"; rc=$?
check "規則不要求 PR：照舊直推併入" test "$rc" -eq 0 -a "$(count)" = 1 -a "$(cat "$P/$SKILL/SKILL.md")" = v2
check "（提示是直推、沒有開 PR）" bash -c '[[ "$1" == *"直推 origin/trunk？"* && ! -e "$2/created" ]]' _ "$out" "$FAKE_GH"
check "（已同步）" synced

fresh rejected
unset FAKE_GH
printf '#!/bin/sh\nwhile read old new ref; do [ "$ref" = refs/heads/trunk ] && { echo "GH013: rejected" >&2; exit 1; }; done\n' > "$W/origin.git/hooks/pre-receive"
chmod +x "$W/origin.git/hooks/pre-receive"
out="$(answer y start -- bash "$ROOT/updater.sh" 2>&1)"; rc=$?
check "查不到規則、直推被遠端拒絕：保留 worktree，直推與開 PR 兩種指令都給" bash -c '
  [[ "$3" -eq 0 && "$2" == 2 && "$1" == *"push origin HEAD:trunk"* && "$1" == *"gh pr create --base trunk --head chore/skills-update-"* ]]' _ "$out" "$(count)" "$rc"

# ── --trust：受信任來源＋pre-push 守門才自動併入 ─────────────────────────
unset FAKE_GH
# locked <名稱>：fresh 之後加上鎖定檔（demo 來自 acme/skills）與會被 GATE_FAIL 擋下的 pre-push
locked() {
  fresh "$1"
  lockfile acme/skills 1 > "$P/pkg/skills-lock.json"
  git -C "$P" add -A; git -C "$P" commit -qm lock; git -C "$P" push -q origin trunk
  printf '#!/bin/sh\n[ -z "$GATE_FAIL" ]\n' > "$P/.git/hooks/pre-push"; chmod +x "$P/.git/hooks/pre-push"
}
lockfile() { printf '{"skills":{"demo":{"source":"%s","sourceType":"github","computedHash":"%s"}}}\n' "$1" "$2"; }
# updater <名稱> <額外指令>：改技能與鎖定檔雜湊，再做額外的事
updater() {
  { cat "$ROOT/updater.sh"; printf '%s\n' "sed 's/\"1\"/\"2\"/' skills-lock.json > lock.tmp && mv lock.tmp skills-lock.json" "$2"; } > "$ROOT/$1.sh"
}
updater bump true
auto() { run start --trust acme/skills -- bash "$ROOT/${1:-bump}.sh"; }
pushed() { [ "$(git -C "$W/origin.git" show trunk:$SKILL/SKILL.md)" = v2 ]; }
# held <名稱> <說明中必有的字> <updater>：不自動併入、保留 worktree、講明原因
held() {
  out="$(auto "$3" 2>&1)"; rc=$?
  check "$1：不自動併入" bash -c '[[ "$1" -eq 0 && "$2" == 2 && "$3" == *"不自動併入"* && "$3" == *"$4"* ]]' _ "$rc" "$(count)" "$out" "$2"
  if pushed; then bad "（$1：沒有推送）" "trunk 被改了"; else ok "（$1：沒有推送）"; fi
}

locked trusted
check "受信任來源：沒有終端機也併入、結束碼 0" auto
check "（已推上、worktree 與分支已移除）" test "$(count)" = 1 -a -z "$(git -C "$P" branch --list 'chore/*')"
check "（遠端拿到新版）" pushed
check "（主工作目錄已快轉且乾淨）" synced

locked untrusted
lockfile other/skills 1 > "$P/pkg/skills-lock.json"; git -C "$P" commit -qam other; git -C "$P" push -q origin trunk
held "來源不在信任清單" "demo" bump

locked nogate
rm "$P/.git/hooks/pre-push"
held "沒有 pre-push 守門" "守門" bump

locked outside
updater outside 'echo x >> ../README.md'
held "改到技能以外的檔案" "README.md" outside

locked added
updater added 'mkdir -p .agents/skills/extra && echo e > .agents/skills/extra/SKILL.md && sed "s#\"demo\"#\"extra\":{\"source\":\"acme/skills\",\"sourceType\":\"github\"},\"demo\"#" skills-lock.json > l && mv l skills-lock.json'
held "多出一個技能" "extra" added

locked moved
updater moved 'sed "s#acme/skills#evil/skills#" skills-lock.json > l && mv l skills-lock.json'
held "來源被換掉" "demo" moved

locked gatefail
GATE_FAIL=1 auto >/dev/null 2>&1; rc=$?
check "守門沒過：結束碼 1、保留 worktree" test "$rc" -eq 1 -a "$(count)" = 2
if pushed; then bad "（守門沒過：沒有推送）" "trunk 被改了"; else ok "（守門沒過：沒有推送）"; fi
printf 'wip\n' > "$(tree)/wip.txt"
run finish --trust acme/skills >/dev/null 2>&1
if pushed; then bad "worktree 有未提交的東西時不自動併入" "trunk 被改了"; else ok "worktree 有未提交的東西時不自動併入"; fi
rm "$(tree)/wip.txt"
check "守門恢復後 finish --trust 自動併入上一份" run finish --trust acme/skills
check "（已收尾）" test "$(count)" = 1 -a "$(cat "$P/$SKILL/SKILL.md")" = v2

locked trustedpr
forge trustedpr deletion non_fast_forward pull_request
out="$(auto 2>&1)"; rc=$?
check "只接受 PR：自動開 PR、不直推、結束碼 1" bash -c '[[ "$1" -eq 1 && "$2" == *"https://example.test/pull/1"* && -e "$3/created" ]]' _ "$rc" "$out" "$FAKE_GH"
if pushed; then bad "（沒有直推預設分支）" "trunk 被改了"; else ok "（沒有直推預設分支）"; fi
unset FAKE_GH

# 上一份更新守門沒過，上游發了修好的版本
locked stale
printf '#!/bin/sh\n! grep -qx v2 %s/SKILL.md\n' "$SKILL" > "$P/.git/hooks/pre-push"
auto >/dev/null 2>&1; rc=$?
check "守門擋下舊版：結束碼 1、保留 worktree" test "$rc" -eq 1 -a "$(count)" = 2
printf 'wip\n' > "$(tree)/wip.txt"
updater fixed 'printf "v3\\n" > .agents/skills/demo/SKILL.md; sed "s/\"2\"/\"3\"/" skills-lock.json > l && mv l skills-lock.json'
auto fixed >/dev/null 2>&1
check "舊 worktree 有未提交的東西：不接著更新" test "$(cat "$(tree)/$SKILL/SKILL.md")" = v2 -a -f "$(tree)/wip.txt"
rm "$(tree)/wip.txt"
out="$(run start --trust acme/skills -- bash -c 'echo half > .agents/skills/demo/SKILL.md; exit 7' 2>&1)"; rc=$?
check "接著更新失敗：以 2 結束、舊更新原樣保留" test "$rc" -eq 2 -a "$(cat "$(tree)/$SKILL/SKILL.md")" = v2 -a -z "$(git -C "$(tree)" status --porcelain)"
check "上游修好後 start 接著更新並併入" auto fixed
check "（遠端是修好的版本、worktree 已移除）" test "$(git -C "$W/origin.git" show trunk:$SKILL/SKILL.md)" = v3 -a "$(count)" = 1
check "（主工作目錄已快轉且乾淨）" synced

printf '\n合計：%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
