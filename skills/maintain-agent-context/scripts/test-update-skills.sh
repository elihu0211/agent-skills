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

printf '\n合計：%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
