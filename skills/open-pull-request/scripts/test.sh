#!/usr/bin/env bash
# open-pull-request 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
# 不連網：gh、glab 換成記錄參數並回固定 JSON 的假程式，放在 PATH 最前面。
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

# 預設主幹是 trunk、帶 PR 範本的 repo；origin 路徑含 github.com，平台偵測才認得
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

printf '\ninspect\n'
INS=$(pr inspect --repo "$REPO" --json)
python3 - "$INS" <<'PY' && ok "inspect --json 偵測 trunk、github 與範本" || bad "inspect --json" "$INS"
import json, sys
d = json.loads(sys.argv[1])
assert d["forge"] == "github" and d["default_branch"] == "trunk", d
assert d["branch"] == "feat/add-hook" and len(d["commits_ahead"]) == 1, d
assert ".github/pull_request_template.md" in d["templates"], d
PY
TXT=$(pr inspect --repo "$REPO")
grep -q '^default_branch: trunk$' <<<"$TXT" && ok "預設輸出是「鍵: 值」文字" || bad "inspect 文字輸出" "$TXT"

# 假 gh／glab：每次呼叫把參數以 | 串起來記進 calls.log，再依情境回應
FAKEBIN="$TMP/fakebin"; LOG="$TMP/calls.log"; mkdir -p "$FAKEBIN"
cat > "$FAKEBIN/gh" <<'SH'
#!/usr/bin/env bash
(IFS='|'; printf 'gh|%s\n' "$*") >> "$CALLS_LOG"
case "$1 $2" in
  "pr create") echo "https://github.com/acme/demo/pull/42" ;;
  "pr merge") echo "auto-merge enabled" ;;
  "pr view") echo '{"number":42,"url":"https://github.com/acme/demo/pull/42","state":"OPEN","autoMergeRequest":{"enabledAt":"2026-01-01"},"mergeStateStatus":"BLOCKED","mergeCommit":null,"headRefOid":"deadbeef"}' ;;
  "pr checks")
    if [ "${GH_CHECKS:-}" = none ]; then echo "no checks reported on the 'feat/add-hook' branch" >&2; exit 1; fi
    echo '[{"name":"lint","state":"FAILURE","bucket":"fail","link":"x"},{"name":"test","state":"IN_PROGRESS","bucket":"pending","link":"y"}]' ;;
  *) exit 1 ;;
esac
SH
cat > "$FAKEBIN/glab" <<'SH'
#!/usr/bin/env bash
(IFS='|'; printf 'glab|%s\n' "$*") >> "$CALLS_LOG"
if [ "$1 $2" = "mr create" ]; then
  [ -n "${GLAB_SLEEP:-}" ] && exec sleep "$GLAB_SLEEP"
  echo "https://gitlab.example.com/g/p/-/merge_requests/99"; exit 0
fi
[ "$1" = api ] || exit 1
case "$*" in
  *"-X POST projects/:id/merge_requests "*) echo '{"iid":100,"web_url":"https://gitlab.example.com/g/p/-/merge_requests/100"}' ;;
  *"POST projects/:id/pipelines/"*"/cancel"*) echo '{}' ;;
  *"PUT projects/:id/merge_requests/99/merge"*) echo '{"iid":99,"state":"opened"}' ;;
  *"merge_requests/99/pipelines"*) echo '[{"id":10,"status":"running"},{"id":11,"status":"running"},{"id":12,"status":"pending"},{"id":9,"status":"success"}]' ;;
  *"pipelines/11/jobs?scope[]=failed"*) echo '[{"name":"unit"}]' ;;
  *"merge_requests/99"*) echo '{"iid":99,"web_url":"https://gitlab.example.com/g/p/-/merge_requests/99","state":"opened","merge_when_pipeline_succeeds":true,"detailed_merge_status":"ci_still_running","sha":"abc123","squash_commit_sha":null,"head_pipeline":{"id":11,"status":"failed"}}' ;;
  *) echo '[]' ;;
esac
SH
chmod +x "$FAKEBIN/gh" "$FAKEBIN/glab"
export CALLS_LOG="$LOG"
fake() { : > "$LOG"; PATH="$FAKEBIN:$PATH" "$@"; }

printf '\ncreate\n'
mkdir -p "$TMP/elsewhere"
printf 'body\n' > "$TMP/elsewhere/body.md"
(cd "$TMP/elsewhere" && fake pr create --repo "$REPO" --title "feat: hi" --body-file body.md >/dev/null)
grep -q "^gh|pr|create|.*|--body-file|$TMP/elsewhere/body.md$" "$LOG" \
  && ok "相對 --body-file 以下指令的目錄解讀，傳給 gh 的是絕對路徑" || bad "相對 --body-file" "$(cat "$LOG")"
OUT=$(fake pr create --repo "$REPO" --title x --host ghe.example.com 2>&1)
[ $? -eq 1 ] && grep -q -- '--host 只用於 GitLab' <<<"$OUT" \
  && ok "GitHub 不接受 --host（gh 依 origin 推得主機）" || bad "GitHub --host 應報錯" "$OUT"

fake pr create --repo "$REPO" --forge gitlab --host gitlab.example.com --title "feat: hi" \
  --body-file "$TMP/elsewhere/body.md" >/dev/null
grep -q '^glab|mr|create|.*|--squash-before-merge|--remove-source-branch|' "$LOG" \
  && ok "GitLab 建立時帶 squash 與刪除來源分支" || bad "GitLab mr create 參數" "$(cat "$LOG")"
OUT=$(fake pr create --repo "$REPO" --forge gitlab --title x --strategy rebase 2>&1)
[ $? -eq 1 ] && grep -q 'rebase' <<<"$OUT" \
  && ok "GitLab --strategy rebase 報錯，不默默改成 merge" || bad "GitLab rebase 應報錯" "$OUT"

OUT=$(GLAB_SLEEP=5 fake pr create --repo "$REPO" --forge gitlab --host gitlab.example.com \
  --title "feat: hi" --body "內文" --draft --timeout 1 --json)
grep -q '^glab|api|--hostname|gitlab.example.com|projects/:id/merge_requests?source_branch=feat%2Fadd-hook&state=opened$' "$LOG" \
  && grep -q '|title=Draft: feat: hi|-f|description=內文$' "$LOG" \
  && grep -q '"fallback": "api"' <<<"$OUT" \
  && ok "glab 逾時：先查既有 MR，再走 API 並保留 --draft 與 --body" \
  || bad "GitLab 逾時退路" "$OUT ／ $(cat "$LOG")"

printf '\nauto-merge\n'
fake pr auto-merge --repo "$REPO" --id 42 >/dev/null
grep -qx "gh|pr|merge|42|--auto|--squash|--match-head-commit|$HEAD_SHA|--delete-branch" "$LOG" \
  && ok "GitHub auto-merge 綁定 HEAD 並帶 --squash --delete-branch" || bad "gh pr merge 參數" "$(cat "$LOG")"
fake pr auto-merge --repo "$REPO" --forge gitlab --host gitlab.example.com --id 99 --strategy merge >/dev/null
grep -qx "glab|api|--hostname|gitlab.example.com|-X|PUT|projects/:id/merge_requests/99/merge|-f|auto_merge=true|-f|squash=false|-f|should_remove_source_branch=true|-f|sha=$HEAD_SHA" "$LOG" \
  && ok "GitLab auto-merge 走 API：auto_merge、sha、squash=false" || bad "GitLab auto-merge 參數" "$(cat "$LOG")"

printf '\nstatus\n'
ST=$(fake pr status --repo "$REPO" --id 42 --json)
python3 - "$ST" <<'PY' && ok "GitHub status 帶 checks 摘要與失敗的 job" || bad "GitHub status" "$ST"
import json, sys
d = json.loads(sys.argv[1])
assert d["auto_merge_active"] is True and d["id"] == "42", d
assert d["pipeline_status"] == "fail" and d["failed_jobs"] == ["lint"], d
PY
grep -q '^gh|pr|checks|42|--json|' "$LOG" && ok "status 向平台查 checks" || bad "status 未查 checks" "$(cat "$LOG")"
ST=$(GH_CHECKS=none fake pr status --repo "$REPO" --id 42 --json)
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["pipeline_status"]=="none" and d["failed_jobs"]==[], d' "$ST" \
  && ok "沒有任何 check 時 pipeline_status 為 none、不報錯" || bad "GitHub 無 check" "$ST"
ST=$(fake pr status --repo "$REPO" --forge gitlab --host gitlab.example.com --id 99 --json)
python3 - "$ST" <<'PY' && ok "GitLab status 帶 head pipeline 與失敗的 job" || bad "GitLab status" "$ST"
import json, sys
d = json.loads(sys.argv[1])
assert d["forge"] == "gitlab" and d["auto_merge_active"] is True and d["head_pipeline_id"] == 11, d
assert d["pipeline_status"] == "failed" and d["failed_jobs"] == ["unit"], d
PY
TXT=$(fake pr status --repo "$REPO" --id 42)
grep -q '^url: https://github.com/acme/demo/pull/42$' <<<"$TXT" && grep -q '^failed_jobs:$' <<<"$TXT" \
  && ok "status 文字輸出" || bad "status 文字輸出" "$TXT"

printf '\ncancel-stale\n'
CS=$(fake pr cancel-stale --repo "$REPO" --forge gitlab --host gitlab.example.com --id 99 --json)
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["kept"]==[11,12] and d["cancelled"]==[10], d' "$CS" \
  && grep -q '^glab|api|--hostname|gitlab.example.com|-X|POST|projects/:id/pipelines/10/cancel$' "$LOG" \
  && ! grep -q 'pipelines/9/cancel' "$LOG" \
  && ok "只取消執行中的過期 pipeline，保留 head 與最新一條" || bad "cancel-stale" "$CS ／ $(cat "$LOG")"
OUT=$(fake pr cancel-stale --repo "$REPO" 2>&1)
[ $? -eq 1 ] && ok "cancel-stale 在 GitHub 上報錯" || bad "cancel-stale GitHub 應報錯" "$OUT"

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
guard deny  "commit --no-verify 擋下"              "git commit --no-verify -m x"
guard deny  "commit -nm 擋下"                      "git commit -nm x"
guard allow "commit -m 的訊息是 -n 時放行"          'git commit -m "-n flag"'
guard allow "push -n（--dry-run）不是 --no-verify"  "git push -n origin feat/add-hook"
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
guard allow "在預設分支推功能分支放行"               "git push origin feat/add-hook"
guard allow "git push --tags 放行"                  "git push --tags"
guard allow "推標籤 refspec 放行"                    "git push origin refs/tags/v1"
guard deny  "git -C 指到預設分支的 repo 也擋"        "git -C $REPO commit -m ok" "$TMP"
guard deny  "預設受保護的 release/* 分支也擋"       "git push origin HEAD:release/1.0"
PROTECTED_BRANCHES_RE='^prod/' guard deny "PROTECTED_BRANCHES_RE 加的分支也受保護" "git push origin HEAD:prod/1.0"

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
