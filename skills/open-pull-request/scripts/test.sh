#!/usr/bin/env bash
# open-pull-request 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
# 不連網：gh 換成記錄參數並回固定 JSON 的假程式，放在 PATH 最前面。
set -uo pipefail
cd "$(dirname "$0")" || exit 1
SCRIPTS="$PWD"
unset CLAUDE_PROJECT_DIR CURSOR_PROJECT_DIR GEMINI_PROJECT_DIR CURSOR_VERSION GEMINI_CLI \
  PR_ALLOW_DIRECT_PUSH ALLOW_NO_VERIFY PROTECTED_BRANCHES_RE

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  PASS  %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL  %s\n     ↳ %s\n' "$1" "$2"; }
pr()   { uv run --quiet --no-project "$SCRIPTS/pr.py" "$@"; }
hook() { uv run --quiet --no-project "$SCRIPTS/hook.py" --guard "$@"; }

TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT

printf '\n--help\n'
pr --help >/dev/null && ok "pr.py --help" || bad "pr.py --help" "非 0"
hook --help >/dev/null && ok "hook.py --help" || bad "hook.py --help" "非 0"

# 預設主幹是 trunk、帶 PR 範本的 repo
BARE="$TMP/github.com/acme/demo.git"
REPO="$TMP/repo"
mkdir -p "$(dirname "$BARE")"
git init -q --bare "$BARE"
git -C "$BARE" symbolic-ref HEAD refs/heads/trunk
git clone -q "$BARE" "$REPO" 2>/dev/null
git -C "$REPO" config user.email "test@example.com"
git -C "$REPO" config user.name "Test"
git -C "$REPO" switch -q -c trunk
mkdir -p "$REPO/.github"
printf '## 摘要\n\n## 測試計畫\n' > "$REPO/.github/pull_request_template.md"
git -C "$REPO" add .github/pull_request_template.md
git -C "$REPO" commit -qm "chore: add PR template"
git -C "$REPO" push -q -u origin trunk
git -C "$REPO" remote set-head origin trunk
git -C "$REPO" switch -q -c feat/add-hook
printf 'hi\n' > "$REPO/hi.txt"
git -C "$REPO" add hi.txt
git -C "$REPO" commit -qm "feat: add hi"
HEAD_SHA=$(git -C "$REPO" rev-parse HEAD)

# 假 gh：每次呼叫把參數以 | 串起來記進 calls.log，再依情境回應
FAKEBIN="$TMP/fakebin"; LOG="$TMP/calls.log"; mkdir -p "$FAKEBIN"
cat > "$FAKEBIN/gh" <<'SH'
#!/usr/bin/env bash
(IFS='|'; printf 'gh|%s\n' "$*") >> "$CALLS_LOG"
case "$1 $2" in
  "repo view")
    if [ "${FAKE_REPO_VIEW:-}" = fail ]; then
      echo "none of the git remotes configured for this repository point to a known GitHub host." >&2; exit 1
    fi
    echo '{"url":"https://github.com/acme/demo"}' ;;
  "pr create") echo "https://github.com/acme/demo/pull/42" ;;
  "pr merge") echo "auto-merge enabled" ;;
  "pr view") echo '{"number":42,"url":"https://github.com/acme/demo/pull/42","state":"OPEN","autoMergeRequest":{"enabledAt":"2026-01-01"},"mergeStateStatus":"BLOCKED","mergeCommit":null,"headRefOid":"deadbeef"}' ;;
  "pr checks")
    if [ "${GH_CHECKS:-}" = none ]; then echo "no checks reported on the 'feat/add-hook' branch" >&2; exit 1; fi
    echo '[{"name":"lint","state":"FAILURE","bucket":"fail","link":"x"},{"name":"test","state":"IN_PROGRESS","bucket":"pending","link":"y"}]' ;;
  *) exit 1 ;;
esac
SH
chmod +x "$FAKEBIN/gh"
export CALLS_LOG="$LOG"
fake() { : > "$LOG"; PATH="$FAKEBIN:$PATH" "$@"; }

printf '\ninspect\n'
INS=$(fake pr inspect --repo "$REPO" --json)
python3 - "$INS" <<'PY' && ok "inspect --json 偵測 trunk 與範本" || bad "inspect --json" "$INS"
import json, sys
d = json.loads(sys.argv[1])
assert d["default_branch"] == "trunk", d
assert d["branch"] == "feat/add-hook" and len(d["commits_ahead"]) == 1, d
assert d["templates"] == [".github/pull_request_template.md"], d
PY
TXT=$(fake pr inspect --repo "$REPO")
grep -q '^default_branch: trunk$' <<<"$TXT" && ok "預設輸出是「鍵: 值」文字" || bad "inspect 文字輸出" "$TXT"
# 檔名大小寫不拘；不分大小寫的檔案系統（macOS）上也只能列一次、用實際檔名
mv "$REPO/.github/pull_request_template.md" "$REPO/.github/Pull_Request_Template.md"
INS=$(fake pr inspect --repo "$REPO" --json)
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["templates"]==[".github/Pull_Request_Template.md"], d["templates"]' "$INS" \
  && ok "PR 範本以實際檔名列一次" || bad "PR 範本清單" "$INS"
mv "$REPO/.github/Pull_Request_Template.md" "$REPO/.github/pull_request_template.md"

OUT=$(FAKE_REPO_VIEW=fail fake pr inspect --repo "$REPO" 2>&1); RC=$?
[ "$RC" -eq 1 ] && grep -q '只支援 GitHub' <<<"$OUT" \
  && ok "gh 認不出 GitHub repo 時 inspect 就停下" || bad "非 GitHub 遠端" "結束碼 $RC：$OUT"
NOGH="$TMP/nogh"; mkdir -p "$NOGH"; ln -s "$(command -v git)" "$NOGH/git"
PY="$(uv python find '>=3.11')"
for SUB in inspect "status --id 42"; do
  # shellcheck disable=SC2086
  OUT=$(PATH="$NOGH" "$PY" "$SCRIPTS/pr.py" $SUB --repo "$REPO" 2>&1); RC=$?
  [ "$RC" -eq 1 ] && grep -q '找不到 gh' <<<"$OUT" && ! grep -q Traceback <<<"$OUT" \
    && ok "沒裝 gh：${SUB%% *} 說明原因" || bad "沒裝 gh（$SUB）" "結束碼 $RC：$OUT"
done

printf '\ncreate\n'
mkdir -p "$TMP/elsewhere"
printf 'body\n' > "$TMP/elsewhere/body.md"
(cd "$TMP/elsewhere" && fake pr create --repo "$REPO" --title "feat: hi" --body-file body.md >/dev/null)
grep -q "^gh|pr|create|.*|--body-file|$TMP/elsewhere/body.md$" "$LOG" \
  && ok "相對 --body-file 以下指令的目錄解讀，傳給 gh 的是絕對路徑" || bad "相對 --body-file" "$(cat "$LOG")"
fake pr create --repo "$REPO" --title "feat: hi" --body "內文" --draft >/dev/null
grep -qx "gh|pr|create|--base|trunk|--head|feat/add-hook|--title|feat: hi|--body|內文|--draft" "$LOG" \
  && ok "--draft 與 --body 原樣交給 gh" || bad "gh pr create 草稿參數" "$(cat "$LOG")"

printf '\nauto-merge\n'
fake pr auto-merge --repo "$REPO" --id 42 >/dev/null
grep -qx "gh|pr|merge|42|--auto|--squash|--match-head-commit|$HEAD_SHA|--delete-branch" "$LOG" \
  && ok "auto-merge 綁定 HEAD 並帶 --squash --delete-branch" || bad "gh pr merge 參數" "$(cat "$LOG")"

printf '\nstatus\n'
ST=$(fake pr status --repo "$REPO" --id 42 --json)
python3 - "$ST" <<'PY' && ok "status 帶 checks 摘要與失敗的 job" || bad "status" "$ST"
import json, sys
d = json.loads(sys.argv[1])
assert d["auto_merge_active"] is True and d["id"] == "42", d
assert d["pipeline_status"] == "fail" and d["failed_jobs"] == ["lint"], d
PY
grep -q '^gh|pr|checks|42|--json|' "$LOG" && ok "status 向平台查 checks" || bad "status 未查 checks" "$(cat "$LOG")"
ST=$(GH_CHECKS=none fake pr status --repo "$REPO" --id 42 --json)
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["pipeline_status"]=="none" and d["failed_jobs"]==[], d' "$ST" \
  && ok "沒有任何 check 時 pipeline_status 為 none、不報錯" || bad "無 check" "$ST"
TXT=$(fake pr status --repo "$REPO" --id 42)
grep -q '^url: https://github.com/acme/demo/pull/42$' <<<"$TXT" && grep -q '^failed_jobs:$' <<<"$TXT" \
  && ok "status 文字輸出" || bad "status 文字輸出" "$TXT"

printf '\nhook 守衛\n'
# plain 模式：擋下結束碼 1、放行 0。guard <deny|allow> <說明> <指令> [執行目錄]
guard() {
  local want="$1" name="$2" cmd="$3" dir="${4:-$REPO}" rc
  (cd "$dir" && hook --adapter plain --command "$cmd" >/dev/null 2>&1); rc=$?
  if { [ "$want" = deny ] && [ "$rc" -eq 1 ]; } || { [ "$want" = allow ] && [ "$rc" -eq 0 ]; }; then
    ok "$name"
  else
    bad "$name" "預期 $want，結束碼 $rc：$cmd"
  fi
}
guard deny  "git add . 擋下"                       "git add ."
guard deny  "git add -A 擋下"                      "git add -A"
guard deny  "git add -u 擋下"                      "git add -u"
guard deny  "git add :/ 擋下"                      "git add :/"
guard deny  "bash -c 包住的 git add . 擋下"         'bash -c "git add ."'
guard deny  "command git add . 擋下"               "command git add ."
guard allow "依檔名 add 放行"                      "git add hi.txt docs/a.md"
guard deny  "git stage . 擋下"                     "git stage ."
guard deny  "git add ./* 擋下"                     "git add ./*"
guard deny  "git add ./ 擋下"                      "git add ./"
guard deny  "git add ** 擋下"                      "git add '**'"
guard deny  "git add --al（--all 縮寫）擋下"        "git add --al"
guard allow "./ 開頭的單一檔案與副檔名樣式放行"      "git add ./hi.txt './.github/x.md' 'docs/*.md'"
guard deny  "commit -am 擋下"                      "git commit -am x"
guard deny  "commit -a -m 擋下"                    "git commit -a -m x"
guard deny  "commit --all 擋下"                    "git commit --all -m x"
guard allow "commit --amend／--allow-empty 放行"    "git commit --amend --no-edit && git commit --allow-empty -m x"
guard allow "commit -uno 不是 -n"                   "git commit -uno -m x"
guard allow "commit -S<keyid> 不是 -a"              "git commit -Sdeadbeef -m x"
guard deny  "commit --no-verify 擋下"              "git commit --no-verify -m x"
guard deny  "commit -nm 擋下"                      "git commit -nm x"
guard allow "commit -m 的訊息是 -n 時放行"          'git commit -m "-n flag"'
guard allow "push -n（--dry-run）不是 --no-verify"  "git push -n origin feat/add-hook"
guard deny  "commit --no-verif（縮寫）擋下"         "git commit --no-verif -m x"
guard deny  "push --no-veri（縮寫）擋下"            "git push --no-veri origin feat/add-hook"
guard deny  "push --mirr（--mirror 縮寫）擋下"      "git push --mirr origin"
HD=$'git commit -m "$(cat <<\'EOF\'\ndon\'t\nEOF\n)"'
guard deny  "heredoc 有撇號：之後推 main 仍擋"       "$HD && git push origin main"
guard deny  "heredoc 有撇號：之後 add -A 仍擋"       "$HD; git add -A"
guard deny  "heredoc 有撇號：之後 --no-verify 仍擋"  "$HD && git push --no-verify origin feat/add-hook"
guard deny  "pr create 用未加引號 heredoc 擋下"     $'gh pr create --title x --body "$(cat <<EOF\nhi\nEOF\n)"'
guard deny  "pr create 同段含未加引號 heredoc 擋下" $'cat <<EOF > body.md\nhi\nEOF\ngh pr create --body-file body.md'
guard allow "pr create 用 --body-file 放行"         "gh pr create --title x --body-file body.md"
guard allow "pr create 用加引號 heredoc 放行"       $'gh pr create --title x --body "$(cat <<\'EOF\'\nhi\nEOF\n)"'
guard allow "引號字串內的 gh pr create <<EOF 放行"  'echo "gh pr create <<EOF"'
guard allow "heredoc 內文裡的 gh pr create 放行"    $'cat <<\'EOF\'\ngh pr create <<EOF\nEOF'
guard allow "commit 訊息裡的 gh pr create 放行"     'git commit -m "gh pr create <<EOF"'
guard deny  "推 HEAD:refs/heads/trunk 擋下"         "git push origin HEAD:refs/heads/trunk"
guard deny  "推 HEAD:refs/heads/main 擋下"          "git push origin HEAD:refs/heads/main"
guard deny  "推 +main 擋下"                         "git push origin +main"
guard deny  "push --all 擋下"                       "git push --all origin"
guard allow "功能分支推自己放行"                     "git push -u origin feat/add-hook"

git -C "$REPO" switch -q trunk
guard deny  "在預設分支 commit 擋下"                "git commit -m ok"
guard deny  "在預設分支裸推擋下"                    "git push"
guard deny  "在預設分支推 HEAD 擋下"                "git push -u origin HEAD"
guard deny  "在預設分支推 @（HEAD 同義）擋下"        "git push origin @"
guard deny  "推 HEAD:heads/trunk 擋下"              "git push origin HEAD:heads/trunk"
guard deny  "推 :（matching）擋下"                   "git push origin :"
guard allow "在預設分支推功能分支放行"               "git push origin feat/add-hook"
guard allow "git push --tags 放行"                  "git push --tags"
guard allow "推標籤 refspec 放行"                    "git push origin refs/tags/v1"
guard deny  "git -C 指到預設分支的 repo 也擋"        "git -C $REPO commit -m ok" "$TMP"
guard deny  "預設受保護的 release/* 分支也擋"       "git push origin HEAD:release/1.0"
PROTECTED_BRANCHES_RE='^prod/' guard deny "PROTECTED_BRANCHES_RE 加的分支也受保護" "git push origin HEAD:prod/1.0"

# 在預設分支上：只有確定 commit 一定落在新分支（`&&` 串接）才放行
guard allow "switch -c 後以 && commit 放行"          "git switch -c feat/x && git commit -m y"
guard allow "checkout -b 後以 && add、commit 放行"   "git checkout -b feat/x && git add hi.txt && git commit -m y"
guard allow "&& 後換行、訊息用 heredoc 放行"          $'git switch -c feat/x origin/trunk &&\ngit commit -m "$(cat <<\'EOF\'\nfeat: y\nEOF\n)"'
guard allow "同一個 -C 的 switch 與 commit 放行"      "git -C $REPO switch -c feat/x && git -C $REPO commit -m y" "$TMP"
guard deny  "switch -c 後以 ; commit 擋下"           "git switch -c feat/x; git commit -m y"
guard deny  "switch -c 後換行 commit 擋下"           $'git switch -c feat/x\ngit commit -m y'
guard deny  "switch -c || commit 擋下"               "git switch -c feat/x || git commit -m y"
guard deny  "true || switch -c && commit 擋下"       "true || git switch -c feat/x && git commit -m y"
guard deny  "switch -c || true && commit 擋下"       "git switch -c feat/x || true && git commit -m y"
guard deny  "管線裡的 switch 擋下"                   "git switch -c feat/x | cat && git commit -m y"
guard deny  "子 shell 吞掉失敗擋下"                  "(git switch -c feat/x || true) && git commit -m y"
guard deny  "! 反轉結果擋下"                         "! git switch -c feat/x && git commit -m y"
guard deny  "switch 到既有分支（沒有 -c）擋下"        "git switch feat/add-hook && git commit -m y"
guard deny  "建立受保護名稱的分支擋下"               "git switch -C release/1.0 && git commit -m y"
guard deny  "分支名是變數擋下"                       'git switch -C "$B" && git commit -m y'
guard deny  "switch --help 擋下"                     "git switch -c feat/x --help && git commit -m y"
guard deny  "中間又切回主幹擋下"                     "git switch -c feat/x && git switch trunk && git commit -m y"
guard deny  "中間 cd 到別處擋下"                     "git switch -c feat/x && cd /tmp && git commit -m y"
guard deny  "中間跑其他程式擋下"                     "git switch -c feat/x && ./release.sh && git commit -m y"
guard deny  "commit 訊息裡的替換切回主幹擋下"         'git switch -c feat/x && git commit -m "$(git switch trunk)"'
guard deny  "switch 與 commit 的 repo 不同擋下"      "git -C other switch -c feat/x && git commit -m y"
guard deny  "commit 帶 GIT_DIR 擋下"                 "git switch -c feat/x && GIT_DIR=/x/.git git commit -m y"
guard deny  "第二個 commit 不在串接裡擋下"           "git switch -c feat/x && git commit -m a; git commit -m b"
guard deny  "串接放行不影響 --no-verify"             "git switch -c feat/x && git commit -nm y"
guard deny  "串接放行不影響推主幹"                   "git switch -c feat/x && git commit -m y && git push origin trunk"
guard deny  "未加引號 heredoc 內文的 push 擋下"       $'cat <<EOF\n$(git push origin trunk)\nEOF'
guard deny  '$[…] 位移之後推主幹擋下'                $'echo $[1<<2]\ngit push origin trunk'

OUT_CLAUDE=$(printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"git push origin trunk"}}' "$REPO" \
  | hook --adapter claude)
grep -q '"permissionDecision": "deny"' <<<"$OUT_CLAUDE" && ok "claude 轉接：JSON deny" || bad "claude 轉接" "$OUT_CLAUDE"
OUT_GEMINI=$(printf '{"cwd":"%s","tool_name":"run_shell_command","tool_input":{"command":"git add ."}}' "$REPO" \
  | hook --adapter gemini)
grep -q '"decision": "deny"' <<<"$OUT_GEMINI" && ok "gemini 轉接：decision deny" || bad "gemini 轉接" "$OUT_GEMINI"

mkdir -p "$REPO/.agents"
printf '{"direct_push": true}\n' > "$REPO/.agents/open-pull-request.json"
guard allow "direct_push 設定放行預設分支提交" "git commit -m ok"
guard allow "direct_push 設定放行預設分支推送" "git push origin trunk"
rm "$REPO/.agents/open-pull-request.json"
PR_ALLOW_DIRECT_PUSH=1 guard allow "PR_ALLOW_DIRECT_PUSH=1 放行" "git push origin trunk"
ALLOW_NO_VERIFY=1 guard allow "ALLOW_NO_VERIFY=1 放行 --no-verify" "git commit --no-verify -m x" "$TMP"

printf '\n合計：%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
