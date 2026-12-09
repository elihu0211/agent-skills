#!/usr/bin/env bash
# 分支清理引擎的離線回歸測試。用合成 repo 重現「曾經真的壞掉」的每一種情形。
# 不需要 gh／網路：PR 查詢經由 PR_QUERY 注入 stub，平台 CLI 換成假程式。
#   bash test.sh
set -uo pipefail
# pwd -P：技能常經 symlink 安裝（例如 ~/.claude/skills → ~/.agents/skills），audit.py 寫進
# plan.sh 的是 resolve 後的實體路徑；這裡用邏輯路徑比對就會假性 FAIL。
LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
AUDIT="$LIB_DIR/audit.py"
HOOK="$LIB_DIR/hook.py"
unset CLAUDE_PROJECT_DIR CURSOR_PROJECT_DIR GEMINI_PROJECT_DIR CURSOR_VERSION GEMINI_CLI \
  DEFAULT_BRANCH PROTECTED_BRANCHES_RE PR_QUERY STALE_MARKER_SECS LEASE_TTL_SECS
# pwd -P：macOS 的 /var/folders 是 /private/var/folders 的 symlink，git worktree
# list 回報解析後的實體路徑，測試若拿未解析的路徑比對會假性 FAIL。
TMP=$(cd "${KEEP_TMP:-$(mktemp -d)}" && pwd -P); [ -z "${KEEP_TMP:-}" ] && trap 'rm -rf "$TMP"' EXIT
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  PASS  %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL  %s\n     ↳ %s\n' "$1" "$2"; }
head_of() { git -C "$REPO" rev-parse "refs/heads/$1"; }
audit() { uv run --quiet --no-project "$AUDIT" "$@"; }
hook()  { uv run --quiet --no-project "$HOOK" "$@"; }
# 佔用判定：印出理由，沒有佔用時印 FREE
busy()  { ACTIVE_WINDOW_SECS="${ACTIVE_WINDOW_SECS:-0}" audit --busy "$1" || echo FREE; }

ORIGIN="$TMP/origin.git"; REPO="$TMP/repo"; FIX="$TMP/prfix"; mkdir -p "$FIX"
git init -q --bare "$ORIGIN"
git init -q -b main "$REPO"
git -C "$REPO" config user.email t@example.com
git -C "$REPO" config user.name  tester
git -C "$REPO" remote add origin "$ORIGIN"

mkdir -p "$REPO/old"
python3 -c 'print("\n".join("line %d" % i for i in range(600)))' > "$REPO/old/data.yaml"
printf 'def keep():\n    return 1\n' > "$REPO/keep.py"
mkdir -p "$REPO/legacy"
python3 -c 'print("\n".join("legacy %d" % i for i in range(600)))' > "$REPO/legacy/doc.yaml"
git -C "$REPO" add -A && git -C "$REPO" commit -qm base
BASE=$(git -C "$REPO" rev-parse HEAD)
git -C "$REPO" push -q -u origin main

# --- 情形 1：分支含 rename，且 main 在分支開出去之後又前進過 -----------------
# 這正是舊技能誤判成「582 行純新增、內容沒進 main」的形狀。
git -C "$REPO" switch -qc feat/rename
mkdir -p "$REPO/new"
git -C "$REPO" mv old/data.yaml new/data.yaml
printf 'def keep():\n    return 2\n' > "$REPO/keep.py"
git -C "$REPO" commit -qam "rename + change"
git -C "$REPO" push -q -u origin feat/rename

git -C "$REPO" switch -q main
printf 'unrelated\n' > "$REPO/other.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "main 前進，讓兩側基準不同"
M=$(git -C "$REPO" rev-parse HEAD)
# 複製 squash 後再產生 merge commit 的形狀：squash commit 疊在 main tip 上，再產生
# 一個雙親 merge commit（parent1 = 合併前的 main）。
git -C "$REPO" merge -q --squash feat/rename
git -C "$REPO" commit -qm "squash: rename + change"
TREE=$(git -C "$REPO" rev-parse 'HEAD^{tree}')
MERGE=$(git -C "$REPO" commit-tree "$TREE" -p "$M" -p feat/rename -m "Merge branch 'feat/rename' into 'main'")
git -C "$REPO" reset -q --hard "$MERGE"
git -C "$REPO" push -q origin main
printf '[{"number":101,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"rename case"}]\n' "$MERGE" "$(head_of feat/rename)" > "$FIX/feat-rename.json"

# --- 情形 2：分支內容根本沒進 main ------------------------------------------
git -C "$REPO" switch -q -c feat/unlanded main
printf 'never merged\n' > "$REPO/ghost.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "沒進 main 的工作"
git -C "$REPO" push -q -u origin feat/unlanded
# PR 謊稱已合併，且給一個真的在 main 裡的 merge commit：祖先檢查會過，
# 只有逐檔內容比對擋得下來。
printf '[{"number":102,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"unlanded"}]\n' "$MERGE" "$(head_of feat/unlanded)" > "$FIX/feat-unlanded.json"

# --- 情形 3：rename 只有一半進 main（新檔加了，舊檔沒刪）---------------------
# --no-renames 真正保護的是這個：預設 rename 偵測下，--name-only 只吐新路徑，
# 舊路徑根本不在檢查範圍，「刪除沒落地」就永遠看不見。
git -C "$REPO" switch -q -c feat/partial-rename main
mkdir -p "$REPO/modern"
git -C "$REPO" mv legacy/doc.yaml modern/doc.yaml
git -C "$REPO" commit -qm "把 legacy/doc.yaml 搬到 modern/"
git -C "$REPO" push -q -u origin feat/partial-rename

git -C "$REPO" switch -q main
M3=$(git -C "$REPO" rev-parse HEAD)
mkdir -p "$REPO/modern"
git -C "$REPO" show feat/partial-rename:modern/doc.yaml > "$REPO/modern/doc.yaml"
git -C "$REPO" add -A
git -C "$REPO" commit -qm "只加了新檔，舊檔沒刪（rename 只落地一半）"
TREE3=$(git -C "$REPO" rev-parse 'HEAD^{tree}')
MERGE3=$(git -C "$REPO" commit-tree "$TREE3" -p "$M3" -p feat/partial-rename \
         -m "Merge branch 'feat/partial-rename' into 'main'")
git -C "$REPO" reset -q --hard "$MERGE3"
git -C "$REPO" push -q origin main
printf '[{"number":103,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"partial rename"}]\n' "$MERGE3" "$(head_of feat/partial-rename)" \
  > "$FIX/feat-partial-rename.json"

# --- 情形 4：分支在 PR 合併後又 git merge main 同步過 -----------------------
# 分支的 diff-from-merge-base 因此含大量「別人早就合併進 main」的工作，A ⊄ B。
# 但那些檔案與現在的 main 逐位元組相同，刪分支不可能弄丟它們——沒有「與現在
# main 比對」這道收斂就會誤判成 NEEDS_HUMAN。
git -C "$REPO" switch -q -c feat/synced "$BASE"
printf 'synced work\n' > "$REPO/synced.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "feat/synced 自己的工作"
git -C "$REPO" push -q -u origin feat/synced

git -C "$REPO" switch -q main
M4=$(git -C "$REPO" rev-parse HEAD)
git -C "$REPO" merge -q --squash feat/synced
git -C "$REPO" commit -qm "squash: feat/synced"
TREE4=$(git -C "$REPO" rev-parse 'HEAD^{tree}')
MERGE4=$(git -C "$REPO" commit-tree "$TREE4" -p "$M4" -p feat/synced \
         -m "Merge branch 'feat/synced' into 'main'")
git -C "$REPO" reset -q --hard "$MERGE4"
git -C "$REPO" push -q origin main
printf '[{"number":104,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"synced"}]\n' "$MERGE4" "$(head_of feat/synced)" \
  > "$FIX/feat-synced.json"

# 合併後 main 又前進（別人的 PR 陸續進來）
printf 'later work by others\n' > "$REPO/later.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "合併之後別人又進了東西"
git -C "$REPO" push -q origin main

# 該分支的 session 這時才把 main 併回自己的樹（很常見的同步動作）。分支的
# diff-from-merge-base 因此含 later.txt——它不在自己那次 squash 的 diff 裡，
# 但與現在的 main 逐位元組相同。
git -C "$REPO" switch -q feat/synced
git -C "$REPO" merge -q main -m "sync with main"

# --- 情形 5：分支合併後被同步成 main 上較早的一顆 commit ---------------------
# 實地形狀：分支 tip 的訊息是 "Merge branch '<別支>' into 'main'"——它早
# 被快轉/重置到當時的 main，之後 main 又繼續前進。分支的 diff-from-merge-base 因此涵蓋
# 期間別人的工作，而那些檔案 main 後來又改過，「與現在 main 逐位元組相同」整批失效，
# 22 個檔案一起誤報 NEEDS_HUMAN。tip 落在 first-parent 主線上就該直接放行。
git -C "$REPO" switch -qc feat/ff-to-main "$BASE"
printf 'ff work\n' > "$REPO/ff.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "feat/ff-to-main 自己的工作"
git -C "$REPO" push -q -u origin feat/ff-to-main

git -C "$REPO" switch -q main
M5=$(git -C "$REPO" rev-parse HEAD)
git -C "$REPO" merge -q --squash feat/ff-to-main
git -C "$REPO" commit -qm "squash: feat/ff-to-main"
S5=$(git -C "$REPO" rev-parse HEAD)
# squash 後再產生 merge commit：parent1=合併前的 main，parent2=squash commit（**不是**原
# 分支 tip）。原分支的 commit 因此完全不在 main 歷史裡——這正是實地 squash 分支
# 「tip 不是 main 祖先」的來源，用 -p <branch> 造出來的形狀測不到它。
MERGE5=$(git -C "$REPO" commit-tree "$S5^{tree}" -p "$M5" -p "$S5" \
         -m "Merge branch 'feat/ff-to-main' into 'main'")
git -C "$REPO" reset -q --hard "$MERGE5"
printf '[{"number":105,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"ff to main"}]\n' "$MERGE5" "$(head_of feat/ff-to-main)" \
  > "$FIX/feat-ff-to-main.json"
# 合併之後別人又進了東西
printf 'other work\n' > "$REPO/other5.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "合併後別人的工作"
git -C "$REPO" push -q origin main
# 該分支被同步成「當時的」main
git -C "$REPO" branch -qf feat/ff-to-main main
# main 再前進，並改掉上面那個檔案：分支不再與現在的 main 相同，第一道濾網失效
printf 'other work v2\n' > "$REPO/other5.txt"
git -C "$REPO" commit -qam "別人後來又改了 other5.txt"
git -C "$REPO" push -q origin main

# --- 情形 6：分支疊在另一支先合併的分支上（squash，tip 不在 main 歷史內）-----
# feat/upper 基於 feat/lower；lower 先 squash 進 main，upper 再 squash 進 main。upper 的
# diff-from-merge-base 因此含 lower 的工作（A ⊄ B），而 lower 碰的檔案 main 後來又改過，
# 第一道濾網同樣失效。此時 tip 不在 main 歷史內，判準 1 救不了，只有「那次合併當下有
# 沒有帶進去」問得出正確答案。
git -C "$REPO" switch -qc feat/lower "$BASE"
printf 'lower work\n' > "$REPO/lower.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "feat/lower 的工作"
git -C "$REPO" switch -qc feat/upper
printf 'upper work\n' > "$REPO/upper.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "feat/upper 疊在 lower 上的工作"
git -C "$REPO" push -q -u origin feat/lower feat/upper

git -C "$REPO" switch -q main
ML=$(git -C "$REPO" rev-parse HEAD)
git -C "$REPO" merge -q --squash feat/lower
git -C "$REPO" commit -qm "squash: feat/lower"
SL=$(git -C "$REPO" rev-parse HEAD)
MERGEL=$(git -C "$REPO" commit-tree "$SL^{tree}" -p "$ML" -p "$SL" \
         -m "Merge branch 'feat/lower' into 'main'")
git -C "$REPO" reset -q --hard "$MERGEL"
MU=$(git -C "$REPO" rev-parse HEAD)
git -C "$REPO" merge -q --squash feat/upper
git -C "$REPO" commit -qm "squash: feat/upper"
SU=$(git -C "$REPO" rev-parse HEAD)
MERGEU=$(git -C "$REPO" commit-tree "$SU^{tree}" -p "$MU" -p "$SU" \
         -m "Merge branch 'feat/upper' into 'main'")
git -C "$REPO" reset -q --hard "$MERGEU"
git -C "$REPO" push -q origin main
printf '[{"number":106,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"lower"}]\n' "$MERGEL" "$(head_of feat/lower)" \
  > "$FIX/feat-lower.json"
printf '[{"number":107,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"upper"}]\n' "$MERGEU" "$(head_of feat/upper)" \
  > "$FIX/feat-upper.json"

# --- 情形 7：情形 6 的對照——合併當下就沒帶進去，必須仍判 NEEDS_HUMAN -------
# 與情形 6 同形狀，差別只在多一行從頭到尾沒進過 main。放行條件若不檢查「新增行在
# 合併當下是否已存在」，這條就會跟著變綠，把真落差一起吃掉。
git -C "$REPO" switch -qc feat/upper-lost feat/upper
printf 'never landed anywhere\n' > "$REPO/lost.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "feat/upper-lost 沒被帶進去的工作"
git -C "$REPO" push -q -u origin feat/upper-lost
printf '[{"number":108,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"upper-lost"}]\n' "$MERGEU" "$(head_of feat/upper-lost)" \
  > "$FIX/feat-upper-lost.json"

# main 之後又改掉 lower.txt，廢掉 upper／upper-lost 的第一道濾網
git -C "$REPO" switch -q main
printf 'lower work v2\n' > "$REPO/lower.txt"
git -C "$REPO" commit -qam "別人後來又改了 lower.txt"
git -C "$REPO" push -q origin main


# --- 情形 8：分支的增刪行與合併帶進來的相同，但排序依地區設定會不同 -----------
# 舊版用 `LC_ALL=C sort` 排序、再在呼叫端的地區設定下跑 `comm`；en_US.UTF-8 把 "+a" 排在 "+B" 前面，
# comm 因此把明明出現在合併裡的 "+a" 報成缺少。這裡合併多帶一行 "B"，讓兩份排序真的錯開。
git -C "$REPO" switch -qc feat/locale "$BASE"
printf 'a\n' > "$REPO/case.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "feat/locale 的工作"
git -C "$REPO" push -q -u origin feat/locale
git -C "$REPO" switch -q main
printf 'B\na\n' > "$REPO/case.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "squash: feat/locale（合併時多帶一行）"
MERGE8=$(git -C "$REPO" rev-parse HEAD)
git -C "$REPO" push -q origin main
printf '[{"number":109,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"locale"}]\n' "$MERGE8" "$(head_of feat/locale)" > "$FIX/feat-locale.json"

git -C "$REPO" push -q origin --delete feat/rename feat/unlanded feat/partial-rename feat/synced \
  feat/ff-to-main feat/lower feat/upper feat/upper-lost feat/locale
git -C "$REPO" fetch -q --prune origin

cat > "$TMP/prstub.sh" <<'STUB'
#!/usr/bin/env bash
f="$PR_FIXTURE/${2//\//-}.json"
[ -n "${PR_LOG:-}" ] && printf '%s\n' "$2" >>"$PR_LOG"
[ -f "$f" ] && cat "$f" || printf '[]\n'
STUB
chmod +x "$TMP/prstub.sh"

run_audit() {
  rm -rf "$TMP/out"; mkdir -p "$TMP/out"
  PR_FIXTURE="$FIX" PR_QUERY="$TMP/prstub.sh" ACTIVE_WINDOW_SECS=0 \
    audit "$REPO" "$TMP/out" >"$TMP/audit.log" 2>&1
}
verdict() { awk -F'\t' -v b="$1" '$1==b{print $3}' "$TMP/out/verdict.tsv"; }

printf '\n判定邏輯\n'
# 有 en_US.UTF-8 就在它底下跑：它的排序與 C 不同，情形 8 才測得到地區設定
UTF8=$(locale -a 2>/dev/null | grep -i -m1 -E '^en_US\.utf-?8$' || true)
LC_ALL="${UTF8:-C}" run_audit
V=$(verdict feat/rename)
[ "$V" = SAFE ] && ok "含 rename 的 squash-merged 分支判為 SAFE" \
  || bad "含 rename 的 squash-merged 分支應為 SAFE" "實得 '${V:-空}'（舊技能在此誤判）"
V=$(verdict feat/unlanded)
[ "$V" = NEEDS_HUMAN ] && ok "內容沒進 main 的分支判為 NEEDS_HUMAN" \
  || bad "內容沒進 main 的分支應為 NEEDS_HUMAN" "實得 '${V:-空}'"
V=$(verdict feat/partial-rename)
[ "$V" = NEEDS_HUMAN ] && ok "rename 只落地一半（舊檔未刪）判為 NEEDS_HUMAN" \
  || bad "rename 只落地一半應為 NEEDS_HUMAN" "實得 '${V:-空}'（沒有 --no-renames 就看不見舊路徑）"
V=$(verdict feat/synced)
[ "$V" = SAFE ] && ok "合併後又同步過 main 的分支仍判為 SAFE" \
  || bad "同步過 main 的分支應為 SAFE" "實得 '${V:-空}'（缺少「與現在 main 比對」的收斂就會誤判）"
V=$(verdict feat/ff-to-main)
[ "$V" = SAFE ] && ok "分支 tip 已同步成 main 的一顆 commit → SAFE" \
  || bad "tip 在 main 歷史內應為 SAFE" "實得 '${V:-空}'（diff 範圍涵蓋別人的工作，濾網被後續 commit 廢掉）"
V=$(verdict feat/upper)
[ "$V" = SAFE ] && ok "疊在先合併分支上的 squash 分支 → SAFE" \
  || bad "疊層 squash 分支應為 SAFE" "實得 '${V:-空}'（下層工作已在合併當下進 main）"
V=$(verdict feat/upper-lost)
[ "$V" = NEEDS_HUMAN ] && ok "疊層形狀下、合併當下就沒帶進去的工作仍判 NEEDS_HUMAN" \
  || bad "真落差應為 NEEDS_HUMAN" "實得 '${V:-空}'（放行條件放太寬會吃掉真落差）"
V=$(verdict feat/locale)
[ "$V" = SAFE ] && ok "增刪行比對與地區設定無關（${UTF8:-C}）→ SAFE" \
  || bad "地區設定不該改變判定" "實得 '${V:-空}'（comm 依 LC_COLLATE 比對 LC_ALL=C 排序的輸入）"
grep -q 'del_branch feat/rename' "$TMP/out/plan.sh" \
  && ok "plan 只對 SAFE 分支產生刪除指令" || bad "plan 應含 feat/rename" "$(grep -c . "$TMP/out/plan.sh") 行"
grep -q 'del_branch feat/unlanded' "$TMP/out/plan.sh" \
  && bad "plan 不該含 feat/unlanded" "出現了刪除指令" || ok "NEEDS_HUMAN 分支不進 plan"

printf '\n執行期守衛（稽核後環境才改變）\n'
run_audit
git -C "$REPO" switch -q feat/rename
printf 'work after audit\n' > "$REPO/late.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "稽核之後才長出來的工作"
git -C "$REPO" switch -q main
OUT=$(bash "$TMP/out/plan.sh" 2>&1)
grep -q 'SKIP feat/rename：tip 已從' <<<"$OUT" \
  && ok "分支 tip 在稽核後移動 → SKIP" || bad "tip 移動應 SKIP" "$(head -3 <<<"$OUT")"
git -C "$REPO" show-ref -q --verify refs/heads/feat/rename \
  && ok "被 SKIP 的分支確實沒被刪掉" || bad "分支被誤刪" "refs/heads/feat/rename 不見了"

printf '\n執行期守衛：worktree 在稽核後才變髒或前進\n'
git -C "$REPO" branch -qf feat/rename "$(git -C "$REPO" rev-parse feat/rename~1)"
WT="$TMP/wt-rename"
git -C "$REPO" worktree add -q "$WT" feat/rename
run_audit
grep -q "remove_wt $WT " "$TMP/out/plan.sh" || bad "前置：乾淨 worktree 應進 plan" "plan 未含 $WT"
printf 'uncommitted\n' > "$WT/dirty.txt"
OUT=$(bash "$TMP/out/plan.sh" 2>&1)
grep -q "SKIP worktree ${WT}：有 1 個未提交變更" <<<"$OUT" \
  && ok "worktree 在稽核後變髒 → SKIP" || bad "變髒應 SKIP" "$(head -3 <<<"$OUT")"
[ -f "$WT/dirty.txt" ] && ok "未提交檔案沒被毀掉" || bad "未提交檔案不見了" "$WT/dirty.txt"
rm -f "$WT/dirty.txt"
run_audit
git -C "$WT" commit -q --allow-empty -m "稽核之後在 worktree 裡多了一顆 commit"
OUT=$(bash "$TMP/out/plan.sh" 2>&1)
grep -q "SKIP worktree ${WT}：HEAD 已從" <<<"$OUT" && [ -d "$WT" ] \
  && ok "worktree 的 HEAD 在稽核後前進 → SKIP，不移除" || bad "HEAD 前進應 SKIP" "$(head -3 <<<"$OUT")"
git -C "$WT" reset -q --hard HEAD~1

printf '\n佔用判定不得複製成兩份\n'
grep -q 'wt_busy()' "$TMP/out/plan.sh" \
  && bad "plan.sh 自己又定義了 wt_busy" "判定複製成兩份，修一邊不會傳染到另一邊" \
  || ok "plan.sh 不自帶佔用判定"
grep -qF -- "$AUDIT" "$TMP/out/plan.sh" && grep -q -- '--busy' "$TMP/out/plan.sh" \
  && ok "plan.sh 經 audit.py --busy 判定佔用" || bad "plan.sh 應呼叫 audit.py --busy" "$(grep -c . "$TMP/out/plan.sh") 行"

printf '\nwt 標記 🤖 會擋下移除\n'
if command -v wt >/dev/null 2>&1; then
  wt config state marker set 🤖 --branch feat/rename -C "$REPO" >/dev/null 2>&1 \
    || wt config state marker set 🤖 -C "$WT" >/dev/null 2>&1
  R=$(busy "$WT")
  case "$R" in *🤖*) ok "🤖 標記擋下移除（訊息：${R:0:40}…）";;
                 *) bad "🤖 標記應擋下移除" "實得 '${R:-無}'";; esac
  sleep 2
  R=$(STALE_MARKER_SECS=1 busy "$WT")
  case "$R" in FREE) ok "超過殘留門檻的 🤖 不再擋（自動視為死 session）";;
               *) bad "過期 🤖 應放行" "實得 '${R:-無}'";; esac
  wt config state marker clear --branch feat/rename -C "$REPO" >/dev/null 2>&1
else
  printf '  SKIP  未安裝 wt，略過標記測試\n'
fi

printf '\nremove_wt 走 wt remove（post-remove hook 才會觸發）\n'
# 直接 git worktree remove 會繞過 wt 的 post-remove hook。stub 只記錄 remove 的參數並移除工作樹；
# 其他子指令（佔用判定查標記）一律失敗，不能碰到工作樹。
run_audit
# 這兩個測試會讓 plan 真的把 feat/rename 刪掉，後面的測試還要用它：還原成「upstream gone 的同一顆 tip」。
RENAME_TIP=$(git -C "$REPO" rev-parse feat/rename)
restore_rename() {
  git -C "$REPO" branch -q feat/rename "$RENAME_TIP"
  git -C "$REPO" config branch.feat/rename.remote origin
  git -C "$REPO" config branch.feat/rename.merge refs/heads/feat/rename
}
BIN="$TMP/bin"; WTLOG="$TMP/wt-calls.log"; mkdir -p "$BIN"; : >"$WTLOG"
cat >"$BIN/wt" <<STUB
#!/usr/bin/env bash
[ "\$1" = remove ] || exit 1
printf '%s\n' "\$*" >>"$WTLOG"
git -C "$REPO" worktree remove "\${@: -1}"
STUB
chmod +x "$BIN/wt"
BASH_BIN=$(command -v bash)
PATH="$BIN:$PATH" "$BASH_BIN" "$TMP/out/plan.sh" >"$TMP/plan-run.log" 2>&1
if grep -q -- '--foreground' "$WTLOG" && grep -q -- '--no-delete-branch' "$WTLOG" && grep -q -- "$WT\$" "$WTLOG"; then
  ok "有 wt 時經 wt remove（--foreground、--no-delete-branch）移除"
else
  bad "有 wt 時應經 wt remove" "wt 收到：$(cat "$WTLOG") ／ plan 輸出：$(head -3 "$TMP/plan-run.log")"
fi
[ ! -d "$WT" ] && ok "worktree 確實移除" || bad "worktree 沒被移除" "$WT 還在"
git -C "$REPO" show-ref -q --verify refs/heads/feat/rename \
  && bad "分支應由 del_branch 刪" "refs/heads/feat/rename 還在" || ok "分支仍只由 del_branch（tip 守衛）刪除"

printf '\n沒有 wt 時退回 git worktree remove\n'
restore_rename
WT2="$TMP/wt-fallback"
git -C "$REPO" worktree add -q "$WT2" feat/rename
run_audit
: >"$WTLOG"
PATH="/usr/bin:/bin:/usr/sbin:/sbin" "$BASH_BIN" "$TMP/out/plan.sh" >"$TMP/plan-run.log" 2>&1
[ ! -d "$WT2" ] && [ ! -s "$WTLOG" ] && ok "沒有 wt 時用 git 原生移除，且沒呼叫 wt" \
  || bad "沒有 wt 時應退回 git worktree remove" "樹還在=$([ -d "$WT2" ] && echo 是 || echo 否) wt 呼叫=$(cat "$WTLOG") ／ $(head -3 "$TMP/plan-run.log")"
restore_rename

printf '\n目錄被直接砍掉的殘留註冊\n'
GHOST="$TMP/wt-ghost"
git -C "$REPO" worktree add -q "$GHOST" -b tmp/ghost main
rm -rf "$GHOST"            # 模擬別的 session 直接 rm -rf，沒走 worktree remove
run_audit
grep -q 'worktree prune --expire' "$TMP/out/plan.sh" \
  && ok "殘留註冊產生 git worktree prune" \
  || bad "應產生 worktree prune" "plan 未含 prune（殘留註冊會永遠清不掉）"
git -C "$REPO" worktree prune 2>/dev/null; git -C "$REPO" branch -qD tmp/ghost 2>/dev/null

printf '\n保護分支\n'
grep -qE '^(main|master)$' "$TMP/out/candidates.txt" \
  && bad "保護分支不該進候選" "$(cat "$TMP/out/candidates.txt")" || ok "main 不在候選清單"

printf '\n從未推上遠端的分支（直接推上主幹的工作流）\n'
# 分支 rebase 後以 `git push origin HEAD:main` 落地，分支本身從沒推上：沒有 upstream，永遠不會「gone」。
git -C "$REPO" switch -q -c local/landed main
printf 'landed\n' > "$REPO/landed.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "直接推上主幹的工作"
git -C "$REPO" push -q origin HEAD:main
git -C "$REPO" switch -q main && git -C "$REPO" merge -q --ff-only local/landed
printf 'after landed\n' > "$REPO/after-landed.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "主幹之後又前進"
git -C "$REPO" push -q origin main
# 對照：還沒合併的本機工作，與推過但沒加 -u（遠端仍有同名分支）的分支
git -C "$REPO" switch -q -c local/wip main
printf 'wip\n' > "$REPO/wip.txt"
git -C "$REPO" add -A && git -C "$REPO" commit -qm "還沒合併的本機工作"
git -C "$REPO" switch -q -c local/pushed-no-u main
git -C "$REPO" push -q origin local/pushed-no-u
git -C "$REPO" switch -q main
# 剛開、還沒有提交的 worktree：分支判 SAFE（刪了不損失內容），樹由 reflog 擋下
WT_FRESH="$TMP/wt-fresh"
git -C "$REPO" worktree add -q "$WT_FRESH" -b local/fresh main
rm -rf "$TMP/out"; mkdir -p "$TMP/out"; : >"$TMP/prq.log"
PR_FIXTURE="$FIX" PR_QUERY="$TMP/prstub.sh" PR_LOG="$TMP/prq.log" ACTIVE_WINDOW_SECS=1800 \
  audit "$REPO" "$TMP/out" >"$TMP/audit.log" 2>&1
V=$(awk -F'\t' '$1=="local/landed"{print $3"|"$5}' "$TMP/out/verdict.tsv")
case "$V" in "SAFE|從未推上遠端"*) ok "從未推上、tip 已在主線的分支 → SAFE";;
            *) bad "直接推上主幹的分支應為 SAFE" "實得 '${V:-空}'（沒有 upstream 就永遠不是候選）";; esac
grep -q 'del_branch local/landed .*# 從未推上遠端' "$TMP/out/plan.sh" \
  && ok "plan 對它產生刪除指令" || bad "plan 應含 local/landed" "$(grep -c . "$TMP/out/plan.sh") 行"
grep -qx 'local/landed' "$TMP/prq.log" \
  && bad "從未推上的分支不該查 PR" "$(cat "$TMP/prq.log" | tr '\n' ' ')" || ok "從未推上的分支不查 PR"
grep -qx 'local/wip' "$TMP/out/candidates.txt" \
  && bad "還沒合併的本機分支不該進候選" "$(cat "$TMP/out/candidates.txt" | tr '\n' ' ')" \
  || ok "從未推上、有獨有提交的分支不進候選"
grep -qx 'local/pushed-no-u' "$TMP/out/candidates.txt" \
  && bad "遠端仍有同名分支的不該進候選" "$(cat "$TMP/out/candidates.txt" | tr '\n' ' ')" \
  || ok "沒加 -u、遠端仍有同名分支的不進候選"
V=$(verdict local/fresh)
if [ "$V" = SAFE ] && grep -q "# 稽核時已被擋：${WT_FRESH}（reflog" "$TMP/out/plan.sh"; then
  ok "剛開的 worktree：分支判 SAFE，樹由 reflog 擋下"
else
  bad "剛開的 worktree 應判 SAFE 且被 reflog 擋下" "判定 '${V:-空}' ／ $(grep -F "$WT_FRESH" "$TMP/out/plan.sh")"
fi
git -C "$REPO" worktree remove "$WT_FRESH"
git -C "$REPO" push -q origin --delete local/pushed-no-u
git -C "$REPO" branch -qD local/landed local/wip local/pushed-no-u local/fresh

# 直接呼叫 audit.query_prs／pick_pr，平台 CLI 換成 fakebin 裡的假程式
query() {
  PATH="$TMP/fakebin:$PATH" uv run --quiet --no-project python - "$LIB_DIR" "$REPO" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import audit
r = audit.query_prs(Path(sys.argv[2]), "any/branch")
print(json.dumps({"stdout": r.stdout, "pick": audit.pick_pr(r)}, ensure_ascii=False))
PY
}

printf '\ngh 查詢結果正規化\n'
mkdir -p "$TMP/fakebin"
cat > "$TMP/fakebin/gh" <<'FAKE'
#!/usr/bin/env bash
# 只回 pr list 的固定樣本；squash-merge 的 PR mergeCommit 是單親 squash commit。
cat <<'J'
[{"number":77,"state":"MERGED","mergeCommit":{"oid":"abc123def456"},"headRefOid":"f00dfeed","title":"squash 過的 PR"},
 {"number":78,"state":"CLOSED","mergeCommit":null,"title":"關掉沒合併"}]
J
FAKE
chmod +x "$TMP/fakebin/gh"
NORM=$(query)
python3 - "$NORM" <<'PY' && ok "gh 的 PR JSON 正規化成引擎要的形狀" || bad "gh 正規化錯誤" "$NORM"
import json,sys
d=json.loads(json.loads(sys.argv[1])["stdout"])
assert d[0]["number"]==77 and d[0]["state"]=="merged" and d[0]["merge_commit_sha"]=="abc123def456", d
assert d[0]["head_sha"]=="f00dfeed" and d[1]["head_sha"] is None, d
assert d[1]["state"]=="closed" and d[1]["merge_commit_sha"] is None, d
PY

cat > "$TMP/fakebin/gh" <<'FAKE'
#!/usr/bin/env bash
printf '404 Not Found'
FAKE
GERR=$(query)
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["stdout"]=="404 Not Found" and d["pick"][1]=="PARSE_FAIL", d' "$GERR" \
  && ok "gh 的非 JSON 輸出原樣放行並判成 PARSE_FAIL" || bad "非 JSON 輸出被改動" "$GERR"

printf '\ngh 查詢端到端\n'
cat > "$TMP/fakebin/gh" <<FAKE
#!/usr/bin/env bash
cat <<J
[{"number":204,"state":"MERGED","mergeCommit":{"oid":"$MERGE4"},"headRefOid":"$(head_of feat/rename)","title":"synced via gh"}]
J
FAKE
chmod +x "$TMP/fakebin/gh"
rm -rf "$TMP/out"; mkdir -p "$TMP/out"
PATH="$TMP/fakebin:$PATH" ACTIVE_WINDOW_SECS=0 audit "$REPO" "$TMP/out" >"$TMP/gh.log" 2>&1
# 斷言 gh 的 mergeCommit.oid 真的流進引擎並被拿去算判定（未覆寫 PR_QUERY）。
GOT=$(awk -F'\t' '$1=="feat/rename"{print $4"|"$3}' "$TMP/out/verdict.tsv")
[ "$GOT" = "$MERGE4|SAFE" ] && ok "gh 的 mergeCommit.oid 流進引擎並算出判定" \
  || bad "gh adapter 端到端結果不符" "預期 '$MERGE4|SAFE'，實得 '${GOT:-空}'"
cat > "$TMP/fakebin/gh" <<'FAKE'
#!/usr/bin/env bash
[ "$1 $2" = "repo view" ] && { echo '{"url":"x"}'; exit 0; }
echo "gh: To get started with GitHub CLI, please run:  gh auth login" >&2; exit 4
FAKE
rm -rf "$TMP/out"; mkdir -p "$TMP/out"
PATH="$TMP/fakebin:$PATH" ACTIVE_WINDOW_SECS=0 audit "$REPO" "$TMP/out" >"$TMP/gh.log" 2>&1
NOTE=$(awk -F'\t' '$1=="feat/rename"{print $3"|"$5}' "$TMP/out/verdict.tsv")
case "$NOTE" in "NEEDS_HUMAN|查 PR 失敗：gh: To get started"*) ok "gh 失敗時判 NEEDS_HUMAN 並說出原因，不當成「查無 PR」";;
                *) bad "gh 失敗應報出原因" "實得 '${NOTE:-空}'";; esac

printf '\n非 GitHub 的遠端、沒有 gh\n'
cat > "$TMP/fakebin/gh" <<FAKE
#!/usr/bin/env bash
echo "\$*" >> "$TMP/gh-calls.log"
echo "none of the git remotes configured for this repository point to a known GitHub host." >&2; exit 1
FAKE
rm -rf "$TMP/out"; mkdir -p "$TMP/out"; : > "$TMP/gh-calls.log"
OUT=$(PATH="$TMP/fakebin:$PATH" ACTIVE_WINDOW_SECS=0 audit "$REPO" "$TMP/out" 2>&1); RC=$?
[ "$RC" -eq 1 ] && grep -q '只支援 GitHub' <<<"$OUT" && [ ! -e "$TMP/out/plan.sh" ] && ! grep -q '^pr list' "$TMP/gh-calls.log" \
  && ok "gh 認不出 GitHub repo 時在查任何分支前停下" || bad "非 GitHub 遠端應提早停下" "結束碼 $RC：$(tail -3 <<<"$OUT")"

NOGH="$TMP/nogh"; mkdir -p "$NOGH"; ln -s "$(command -v git)" "$NOGH/git"
PY="$(uv python find '>=3.11')"
OUT=$(PATH="$NOGH" ACTIVE_WINDOW_SECS=0 "$PY" "$AUDIT" "$REPO" "$TMP/out" 2>&1); RC=$?
[ "$RC" -eq 1 ] && grep -q '找不到 gh' <<<"$OUT" && ! grep -q Traceback <<<"$OUT" \
  && ok "沒裝 gh 時說明原因、不噴 traceback" || bad "沒裝 gh" "結束碼 $RC：$(tail -3 <<<"$OUT")"

# 不必查 PR 就能判定的分支（tip 在主線上），沒有 gh 也照常稽核
N="$TMP/nogh-repo"; git init -q --bare "$N.git"; git init -q -b main "$N"
git -C "$N" config user.email t@example.com; git -C "$N" config user.name tester
git -C "$N" commit -q --allow-empty -m base
git -C "$N" remote add origin "$N.git"
git -C "$N" push -q -u origin main
git -C "$N" branch feat/ff; git -C "$N" push -q -u origin feat/ff; git -C "$N.git" branch -qD feat/ff
rm -rf "$TMP/out"; mkdir -p "$TMP/out"
OUT=$(PATH="$NOGH" ACTIVE_WINDOW_SECS=0 "$PY" "$AUDIT" "$N" "$TMP/out" 2>&1); RC=$?
GOT=$(awk -F'\t' '$1=="feat/ff"{print $3}' "$TMP/out/verdict.tsv" 2>/dev/null)
[ "$RC" -eq 0 ] && [ "$GOT" = SAFE ] \
  && ok "主線上的分支不需要 gh" || bad "主線上的分支不需要 gh" "結束碼 $RC，判定 '${GOT:-空}'：$(tail -3 <<<"$OUT")"

printf '\n合併後本機又多了工作（不得判 SAFE）\n'
L="$TMP/loss"; LO="$TMP/loss-origin.git"; LFIX="$TMP/loss-fix"; mkdir -p "$LFIX"
git init -q --bare "$LO"
git -C "$LO" symbolic-ref HEAD refs/heads/main
git init -q -b main "$L"
git -C "$L" config user.email t@example.com
git -C "$L" config user.name tester
git -C "$L" remote add origin "$LO"
mkdir -p "$L/docs"; printf 'base\n' >"$L/docs/a.txt"; printf 'l1\nl2\n' >"$L/code.txt"
git -C "$L" add -A && git -C "$L" commit -qm base && git -C "$L" push -q -u origin main

start() {  # start <分支>：從 main 開分支，帶一個會被合併的文字檔
  git -C "$L" switch -q -c "$1" main
  printf 'pr %s\n' "$1" >"$L/${1//\//-}.txt"
  commit_l "$1"
}
commit_l() { git -C "$L" add -A && git -C "$L" commit -qm "$1"; }
fixture() {  # fixture <分支> <編號> <merge commit> <head>
  printf '[{"number":%s,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"t"}]\n' "$2" "$3" "$4" \
    >"$LFIX/${1//\//-}.json"
}
landed() {  # landed <分支> <編號>：推上、squash 進 main、刪遠端分支，最後停在該分支
  local head; head=$(git -C "$L" rev-parse "refs/heads/$1")
  git -C "$L" push -q -u origin "refs/heads/$1:refs/heads/$1"
  git -C "$L" switch -q main
  git -C "$L" merge -q --squash "refs/heads/$1" >/dev/null && git -C "$L" commit -qm "squash: $1"
  git -C "$L" push -q origin main
  fixture "$1" "$2" "$(git -C "$L" rev-parse HEAD)" "$head"
  git -C "$L" push -q origin --delete "refs/heads/$1"
  git -C "$L" switch -q "$1"
}

start feat/binary; landed feat/binary 301
printf '\211PNG\000\001\002' >"$L/shot.png"; commit_l "只在本機：binary"
git -C "$L" switch -q -c feat/revert main
printf 'l1\nl2\nADD-A\nADD-B\n' >"$L/code.txt"; commit_l "加兩行"; landed feat/revert 302
printf 'l1\nl2\nADD-A\n' >"$L/code.txt"; commit_l "只在本機：拿掉 ADD-B"
start feat/mode; landed feat/mode 303
chmod +x "$L/docs/a.txt"; git -C "$L" update-index --chmod=+x docs/a.txt; git -C "$L" commit -qm "只在本機：改權限"
start feat/empty; landed feat/empty 304
: >"$L/marker.empty"; commit_l "只在本機：空檔"
start docs; landed docs 305   # 分支名與目錄同名
printf 'unpushed\n' >>"$L/code.txt"; commit_l "只在本機"
start v2; landed v2 306       # 分支名與 tag 同名
git -C "$L" tag v2 refs/heads/v2
printf 'unpushed\n' >>"$L/code.txt"; commit_l "只在本機"
start feat/nohead; landed feat/nohead 307
sed 's/"head_sha":"[0-9a-f]*",//' "$LFIX/feat-nohead.json" >"$LFIX/tmp" && mv "$LFIX/tmp" "$LFIX/feat-nohead.json"
git -C "$L" switch -q -c feat/binary-merged main
printf '\000\001logo' >"$L/logo.bin"; commit_l "PR 裡的 binary"; landed feat/binary-merged 310
git -C "$L" switch -q -c feat/binary-lost main   # PR 號稱合併，binary 其實沒進主幹
printf '\000\001lost' >"$L/lost.bin"; commit_l "沒進主幹的 binary"
git -C "$L" push -q -u origin feat/binary-lost
fixture feat/binary-lost 311 "$(git -C "$L" rev-parse main)" "$(git -C "$L" rev-parse HEAD)"
git -C "$L" push -q origin --delete feat/binary-lost

# PR head 上有本機沒有的 commit（別人推的、平台上按更新分支）：只能靠平台保留的 refs/pull/<n>/head
server_side() {  # server_side <分支> <編號> <是否保留 pull ref>
  git -C "$L" switch -q main
  git -C "$L" pull -q --ff-only origin main
  start "$1"
  git -C "$L" push -q -u origin "$1"
  local o="$TMP/other-$2" head
  git clone -q "$LO" "$o"
  git -C "$o" config user.email t@example.com; git -C "$o" config user.name tester
  git -C "$o" switch -q "$1"
  printf 'server\n' >"$o/server-$2.txt"; git -C "$o" add -A; git -C "$o" commit -qm "只在平台上"
  head=$(git -C "$o" rev-parse HEAD)
  [ "$3" = keep ] && git -C "$o" push -q origin "HEAD:refs/pull/$2/head"
  git -C "$o" switch -q main
  git -C "$o" merge -q --squash "$head" >/dev/null && git -C "$o" commit -qm "squash: $1"
  git -C "$o" push -q origin main
  fixture "$1" "$2" "$(git -C "$o" rev-parse HEAD)" "$head"
  git -C "$L" push -q origin --delete "$1"
}
server_side feat/server 308 keep
server_side feat/server-gone 309 drop
git -C "$L" switch -q main
git -C "$L" pull -q --ff-only origin main

run_loss() {
  rm -rf "$TMP/out-loss"; mkdir -p "$TMP/out-loss"
  PR_FIXTURE="$LFIX" PR_QUERY="$TMP/prstub.sh" ACTIVE_WINDOW_SECS=0 \
    audit "$L" "$TMP/out-loss" >"$TMP/loss.log" 2>&1
}
expect() {  # expect <分支> <判定> <情形>
  local got note
  got=$(awk -F'\t' -v b="$1" '$1==b{print $3}' "$TMP/out-loss/verdict.tsv")
  note=$(awk -F'\t' -v b="$1" '$1==b{print $5}' "$TMP/out-loss/verdict.tsv")
  [ "$got" = "$2" ] && ok "$3 → $2" || bad "$3 應為 $2" "實得 '${got:-空}'（${note}）"
}
run_loss
expect feat/binary NEEDS_HUMAN "合併後本機多了 binary"
expect feat/revert NEEDS_HUMAN "合併後本機拿掉部分已合併內容"
expect feat/mode NEEDS_HUMAN "合併後本機只改權限"
expect feat/empty NEEDS_HUMAN "合併後本機新增空檔"
expect docs NEEDS_HUMAN "分支名與目錄同名"
expect v2 NEEDS_HUMAN "分支名與 tag 同名"
expect feat/nohead NEEDS_HUMAN "PR 沒回報 head commit"
expect feat/binary-merged SAFE "PR 裡的 binary 已進主幹"
expect feat/binary-lost NEEDS_HUMAN "binary 沒進主幹"
expect feat/server SAFE "PR head 比本機多 commit，抓得到 pull ref"
expect feat/server-gone NEEDS_HUMAN "PR head 本機沒有也抓不到"

# 名為 origin/main 的 tag 會蓋過遠端追蹤分支
git -C "$L" switch -q -c feat/shadow main
printf 'shadow\n' >"$L/shadow.txt"; commit_l "沒合併的工作"
git -C "$L" push -q -u origin feat/shadow
git -C "$L" push -q origin --delete feat/shadow
git -C "$L" switch -q main
git -C "$L" tag origin/main refs/heads/feat/shadow
DEFAULT_BRANCH=main run_loss   # 指定主幹時不經 origin/HEAD，名稱才會撞到 tag
expect feat/shadow NEEDS_HUMAN "本機有名為 origin/main 的 tag"
git -C "$L" tag -d origin/main >/dev/null

printf '\n未追蹤檔不得跟著 worktree 刪掉（status.showUntrackedFiles=no）\n'
git -C "$L" config status.showUntrackedFiles no
WTU="$TMP/wt-untracked"
git -C "$L" worktree add -q "$WTU" -b local/untracked main
run_loss
grep -q "remove_wt $WTU " "$TMP/out-loss/plan.sh" || bad "前置：乾淨 worktree 應進 plan" "plan 未含 $WTU"
printf 'only copy\n' >"$WTU/notes.txt"
R=$(busy "$WTU")
case "$R" in *未提交變更*) ok "未追蹤檔算佔用";; *) bad "未追蹤檔應算佔用" "實得 '${R:-無}'";; esac
# 佔用判定之後才長出來的檔案：讓判定一律回「沒有佔用」，只剩 git 自己的拒絕
sed 's/^AUDIT=(.*)$/AUDIT=(false)/' "$TMP/out-loss/plan.sh" >"$TMP/out-loss/plan-nobusy.sh"
PATH="/usr/bin:/bin:/usr/sbin:/sbin" "$BASH_BIN" "$TMP/out-loss/plan-nobusy.sh" >"$TMP/plan-loss.log" 2>&1
[ -f "$WTU/notes.txt" ] && ok "git worktree remove 因未追蹤檔拒絕" \
  || bad "未追蹤檔被刪掉" "$(head -3 "$TMP/plan-loss.log")"
if command -v wt >/dev/null 2>&1; then
  [ -d "$WTU" ] || git -C "$L" worktree add -q "$WTU" -B local/untracked main
  printf 'only copy\n' >"$WTU/notes.txt"
  "$BASH_BIN" "$TMP/out-loss/plan-nobusy.sh" >"$TMP/plan-loss.log" 2>&1
  [ -f "$WTU/notes.txt" ] && ok "wt remove 因未追蹤檔拒絕" || bad "wt remove 刪掉了未追蹤檔" "$(head -3 "$TMP/plan-loss.log")"
else
  printf '  SKIP  未安裝 wt，略過 wt remove 的未追蹤檔測試\n'
fi

printf '\ngit status 失敗時當成佔用\n'
mkdir -p "$WTU"; rm -f "$WTU/notes.txt"
( cd "$WTU" && printf 'garbage' >"$(git rev-parse --git-path index)" )
R=$(busy "$WTU")
case "$R" in *"git status 失敗"*) ok "讀不到狀態的 worktree 不移除";; *) bad "git status 失敗應算佔用" "實得 '${R:-無}'";; esac

printf '\n判定用的 git 指令失敗時不放行\n'
start feat/broken; landed feat/broken 312; git -C "$L" switch -q main
BLOB=$(git -C "$L" rev-parse "refs/heads/feat/broken:feat-broken.txt")
rm -f "$L/.git/objects/${BLOB:0:2}/${BLOB:2}"   # 弄壞物件：diff 讀不到內容而失敗，不能當成沒有差異
run_loss
expect feat/broken NEEDS_HUMAN "git diff 失敗"

printf '\n--json 與 --limit 與 --help 旗標\n'
audit --help >/dev/null && ok "audit.py --help 成功" || bad "audit.py --help 失敗" "非 0"
hook --help >/dev/null && ok "hook.py --help 成功" || bad "hook.py --help 失敗" "非 0"
rm -rf "$TMP/out-json"; mkdir -p "$TMP/out-json"
JSON_REP=$(PR_FIXTURE="$FIX" PR_QUERY="$TMP/prstub.sh" ACTIVE_WINDOW_SECS=0 \
  audit --json --limit 2 "$REPO" "$TMP/out-json")
python3 - "$JSON_REP" <<'PY' && ok "audit.py --json --limit 2 回傳合法 JSON 且有限流" || bad "--json / --limit 失敗" "$JSON_REP"
import json, sys
d = json.loads(sys.argv[1])
assert d["default_branch"] == "origin/main", d
assert d["total_candidates"] <= 2, d
assert isinstance(d["verdicts"], list) and len(d["verdicts"]) <= 2, d
assert all({"lease", "busy"} <= set(w) for w in d["worktrees"]), d
PY

printf '\n保護分支 release/v1.2 與含空白的 worktree 路徑\n'
git -C "$REPO" switch -q -c release/v1.2 main
git -C "$REPO" push -q -u origin release/v1.2
git -C "$REPO" push -q origin --delete release/v1.2
git -C "$REPO" fetch -q --prune origin
git -C "$REPO" switch -q main
WT_SPACE="$TMP/wt with space"
git -C "$REPO" worktree add -q "$WT_SPACE" feat/rename
run_audit
grep -qE '^release/v1\.2$' "$TMP/out/candidates.txt" \
  && bad "release/v1.2 不該進候選" "$(cat "$TMP/out/candidates.txt")" \
  || ok "release/v1.2 受保護不進候選"
grep -q "with space" "$TMP/out/worktrees.tsv" \
  && ok "含空白的 worktree 路徑完整保留" \
  || bad "含空白的 worktree 路徑被截斷" "$(cat "$TMP/out/worktrees.tsv")"
git -C "$REPO" worktree remove -f "$WT_SPACE" 2>/dev/null || rm -rf "$WT_SPACE"
git -C "$REPO" worktree prune 2>/dev/null
git -C "$REPO" branch -qD release/v1.2 2>/dev/null || true

printf '\n非 main 預設主幹 (trunk)\n'
TRUNK_BARE="$TMP/trunk-origin.git"; TRUNK_REPO="$TMP/trunk-repo"
git init -q --bare "$TRUNK_BARE"
git -C "$TRUNK_BARE" symbolic-ref HEAD refs/heads/trunk
git clone -q "$TRUNK_BARE" "$TRUNK_REPO" 2>/dev/null
git -C "$TRUNK_REPO" config user.email "t@e.com"
git -C "$TRUNK_REPO" config user.name "t"
git -C "$TRUNK_REPO" switch -q -c trunk
printf 'base\n' > "$TRUNK_REPO/f.txt"
git -C "$TRUNK_REPO" add -A && git -C "$TRUNK_REPO" commit -qm "trunk init"
git -C "$TRUNK_REPO" push -q -u origin trunk
git -C "$TRUNK_REPO" switch -q -c feat/on-trunk
printf 't1\n' > "$TRUNK_REPO/t1.txt"
git -C "$TRUNK_REPO" add -A && git -C "$TRUNK_REPO" commit -qm "on trunk"
git -C "$TRUNK_REPO" push -q -u origin feat/on-trunk
git -C "$TRUNK_REPO" switch -q trunk
git -C "$TRUNK_REPO" merge -q --no-ff feat/on-trunk -m "merge feat/on-trunk"
M_TRUNK=$(git -C "$TRUNK_REPO" rev-parse HEAD)
git -C "$TRUNK_REPO" push -q origin trunk
git -C "$TRUNK_REPO" push -q origin --delete feat/on-trunk
git -C "$TRUNK_REPO" fetch -q --prune origin
printf '[{"number":9,"state":"merged","merge_commit_sha":"%s","head_sha":"%s","title":"on trunk"}]\n' "$M_TRUNK" "$(git -C "$TRUNK_REPO" rev-parse refs/heads/feat/on-trunk)" > "$FIX/feat-on-trunk.json"
mkdir -p "$TMP/out-trunk"
OUT_TRUNK=$(PR_FIXTURE="$FIX" PR_QUERY="$TMP/prstub.sh" ACTIVE_WINDOW_SECS=0 \
  audit "$TRUNK_REPO" "$TMP/out-trunk" 2>&1)
grep -q 'default: origin/trunk' <<<"$OUT_TRUNK" \
  && grep -q 'SAFE' "$TMP/out-trunk/verdict.tsv" \
  && ok "自動偵測 trunk 為預設主幹並判為 SAFE" \
  || bad "trunk 主幹偵測失敗" "$OUT_TRUNK"

printf '\nagent 租約（依 session_id，經 sh -c "uv run …" 執行，與宿主相同）\n'
WT_LEASE="$TMP/wt-lease"; LEASES="$REPO/.git/agent-leases"
git -C "$REPO" worktree add -q "$WT_LEASE" feat/rename
lease_hook() {  # lease_hook <模式> <stdin JSON>：宿主以 sh -c 起 uv，父行程在 hook 結束後就消失
  printf '%s' "$2" | sh -c "uv run --quiet --no-project '$HOOK' $1 --adapter claude" >/dev/null
}
SESSION_JSON=$(printf '{"session_id":"sess-a","cwd":"%s"}' "$WT_LEASE")
lease_hook --session-start "$SESSION_JSON"
R=$(busy "$WT_LEASE")
case "$R" in *租約*sess-a*) ok "session 開始後租約擋下移除（${R}）";;
                       *) bad "租約應擋下移除" "實得 '${R:-無}'（舊版記的是 hook 的父行程 PID，hook 一結束就失效）";; esac
lease_hook --session-end "$SESSION_JSON"
R=$(busy "$WT_LEASE")
[ "$R" = FREE ] && ok "session 結束後租約釋放" || bad "session 結束應釋放租約" "實得 '${R:-無}'"

lease_hook --session-start "$SESSION_JSON"
touch -t 200001010000 "$LEASES"/*.json
R=$(LEASE_TTL_SECS=3600 busy "$WT_LEASE")
[ "$R" = FREE ] && ok "超過 LEASE_TTL_SECS 沒有心跳的租約不再擋" || bad "過期租約不該擋" "實得 '${R:-無}'"
lease_hook --guard "$(printf '{"session_id":"sess-a","cwd":"%s","tool_name":"Bash","tool_input":{"command":"git status"}}' "$WT_LEASE")"
R=$(LEASE_TTL_SECS=3600 busy "$WT_LEASE")
case "$R" in *租約*) ok "shell 指令前的守衛更新租約心跳";;
               *) bad "守衛應更新心跳" "實得 '${R:-無}'";; esac
lease_hook --session-end "$SESSION_JSON"
lease_hook --session-start "$(printf '{"cwd":"%s"}' "$WT_LEASE")"
N=$(find "$LEASES" -name '*.json' 2>/dev/null | wc -l | tr -d ' ')
[ "$N" = 0 ] && ok "宿主沒給 session_id 時不寫租約" || bad "沒有 session_id 不該寫租約" "有 $N 個租約檔"
# Grok Build（原 Cursor）：shell 指令前的事件只有共同欄位 conversation_id，sessionStart 另帶值相同的 session_id；三種事件要對到同一份租約
cursor_hook() {  # cursor_hook <模式> <stdin JSON>
  printf '%s' "$2" | sh -c "uv run --quiet --no-project '$HOOK' $1 --adapter cursor" >/dev/null
}
cursor_hook --session-start "$(printf '{"conversation_id":"conv-c","session_id":"conv-c","cwd":"%s"}' "$WT_LEASE")"
touch -t 200001010000 "$LEASES"/*.json
cursor_hook --guard "$(printf '{"conversation_id":"conv-c","command":"git status","cwd":"%s","sandbox":false}' "$WT_LEASE")"
R=$(LEASE_TTL_SECS=3600 busy "$WT_LEASE")
N=$(find "$LEASES" -name '*.json' 2>/dev/null | wc -l | tr -d ' ')
case "$R:$N" in *租約*:1) ok "Grok Build 的 shell 指令事件以 conversation_id 更新同一份租約的心跳";;
                     *) bad "Grok Build 守衛應更新同一份租約" "實得 '${R:-無}'，$N 個租約檔";; esac
cursor_hook --session-end "$(printf '{"conversation_id":"conv-c","session_id":"conv-c","reason":"completed","cwd":"%s"}' "$WT_LEASE")"
R=$(busy "$WT_LEASE")
[ "$R" = FREE ] && ok "Grok Build session 結束後租約釋放" || bad "Grok Build session 結束應釋放租約" "實得 '${R:-無}'"
git -C "$REPO" worktree remove -f "$WT_LEASE" 2>/dev/null || rm -rf "$WT_LEASE"
git -C "$REPO" worktree prune 2>/dev/null

printf '\nPreToolUse 強刪守衛\n'
OUT_CLAUDE=$(printf '{"tool_name":"Bash","tool_input":{"command":"git branch -D feat/x"}}' | hook --guard --adapter claude)
OUT_GEMINI=$(printf '{"tool_name":"RunShellCommand","tool_input":{"command":"git push origin --delete feat/x"}}' | hook --guard --adapter gemini)
grep -q '"permissionDecision": "deny"' <<<"$OUT_CLAUDE" && grep -q '"decision": "deny"' <<<"$OUT_GEMINI" \
  && ok "claude／gemini 轉接輸出 deny" || bad "轉接輸出異常" "CLAUDE=$OUT_CLAUDE GEMINI=$OUT_GEMINI"
# plain 模式：擋下結束碼 1、放行 0
guard() {
  local want="$1" cmd="$2" rc
  hook --guard --adapter plain --command "$cmd" >/dev/null 2>&1; rc=$?
  if { [ "$want" = deny ] && [ "$rc" -eq 1 ]; } || { [ "$want" = allow ] && [ "$rc" -eq 0 ]; }; then
    ok "${want}：${cmd//$'\n'/ ⏎ }"
  else
    bad "應 ${want}：${cmd//$'\n'/ ⏎ }" "結束碼 $rc"
  fi
}
guard deny  "git branch -D feat/x"
guard deny  "git branch --delete --force feat/x"
guard deny  "git branch -df feat/x"
guard deny  "git -C repo branch -D feat/x"
guard deny  "git worktree remove --force ../wt"
guard deny  "wt -C repo remove --force feat/x"
guard deny  "wt remove -D feat/x"
guard deny  "git push origin --delete feat/x"
guard deny  "git push origin :feat/x"
guard deny  "git push --prune origin 'refs/heads/*:refs/heads/*'"
guard deny  'bash -c "git branch -D feat/x"'
guard deny  "command git branch -D feat/x"
guard deny  "git update-ref -d refs/heads/feat/x"
guard deny  $'git status\ngit branch -D feat/x'
guard deny  "git branch --delet --forc feat/x"
guard deny  "git branch -d --forc feat/x"
guard deny  "git worktree remove --forc ../wt"
guard deny  "git push --delet origin feat/x"
guard deny  "git push --prun origin"
guard deny  "git push --mirr origin"
guard deny  $'cat <<EOF\n$(git branch -D feat/x)\nEOF'
guard allow "git push --force-with-lease origin feat/x"
guard allow "git branch --delet feat/x"
guard allow "git branch --format=%(refname) --list"
guard allow "git branch -d feat/x"
guard allow "git branch -m old new"
guard allow "wt remove feat/x"
guard allow "git push origin feat/x"
guard allow "git update-ref -d refs/remotes/origin/feat/x"
guard allow "bash /tmp/out/plan.sh"
guard allow 'git commit -m "不要用 git branch -D"'
guard deny  $'git commit -m "$(cat <<\'EOF\'\ndon\'t\nEOF\n)" && git branch -D feat/x'

printf '\n合計：%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
