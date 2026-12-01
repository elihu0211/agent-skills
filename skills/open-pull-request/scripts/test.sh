#!/usr/bin/env bash
# open-pull-request 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

python3 pr.py --help >/dev/null
python3 hook.py --help >/dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 建立含非 main 預設主幹 (trunk) 與範本的 repo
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

# 功能分支
git -C "$REPO" switch -q -c feat/add-hook
printf 'hi\n' > "$REPO/hi.txt"
git -C "$REPO" add hi.txt
git -C "$REPO" commit -qm "feat: add hi"

# 1. inspect --json（自動偵測 trunk、github、template）
INS=$(python3 pr.py --repo "$REPO" --forge github inspect --json)
python3 - "$INS" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["default_branch"] == "trunk", d
assert d["branch"] == "feat/add-hook", d
assert ".github/pull_request_template.md" in d["templates"], d
assert len(d["commits_ahead"]) == 1, d
PY

# 2. stubbed gh / glab create + auto-merge + status
FAKEBIN="$TMP/fakebin"
mkdir -p "$FAKEBIN"
cat > "$FAKEBIN/gh" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in
  "pr create") echo "https://github.com/acme/demo/pull/42" ;;
  "pr merge") echo "merged queued" ;;
  "pr view") echo '{"number":42,"url":"https://github.com/acme/demo/pull/42","state":"OPEN","autoMergeRequest":{"enabledAt":"2026-01-01"},"mergeStateStatus":"BLOCKED","mergeCommit":null,"headRefOid":"deadbeef"}' ;;
  *) exit 1 ;;
esac
SH
cat > "$FAKEBIN/glab" <<'SH'
#!/usr/bin/env bash
if [ "$1" = "api" ]; then
  case "$*" in
    *"/merge_requests/99"*"PUT"*) echo '{"iid":99,"auto_merge":true}' ;;
    *"/merge_requests/99"*) echo '{"iid":99,"web_url":"https://gitlab.example.com/g/p/-/merge_requests/99","state":"opened","merge_when_pipeline_succeeds":true,"detailed_merge_status":"ci_still_running","sha":"abc123","squash_commit_sha":null,"head_pipeline":{"id":7,"status":"running"}}' ;;
    *) echo '[]' ;;
  esac
elif [ "$1 $2" = "mr create" ]; then
  echo "https://gitlab.example.com/g/p/-/merge_requests/99"
fi
SH
chmod +x "$FAKEBIN/gh" "$FAKEBIN/glab"

printf 'body\n' > "$TMP/body.md"
PATH="$FAKEBIN:$PATH" python3 pr.py --repo "$REPO" --forge github create --title "feat: hi" --body-file "$TMP/body.md" >/dev/null
ST_GH=$(PATH="$FAKEBIN:$PATH" python3 pr.py --repo "$REPO" --forge github status --id 42)
python3 - "$ST_GH" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["auto_merge_active"] is True and d["id"] == "42", d
PY

ST_GL=$(PATH="$FAKEBIN:$PATH" python3 pr.py --repo "$REPO" --forge gitlab --host gitlab.example.com status --id 99)
python3 - "$ST_GL" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["forge"] == "gitlab" and d["auto_merge_active"] is True and d["head_pipeline_id"] == 7, d
PY

# 3. hook.py --guard 測試（plain / claude / cursor / gemini）
set +e
python3 hook.py --guard --adapter plain --command "git add ." >/dev/null 2>&1; RC_ADD=$?
python3 hook.py --guard --adapter plain --command "git commit --no-verify -m x" >/dev/null 2>&1; RC_NV=$?
python3 hook.py --guard --adapter plain --command "git add hi.txt" >/dev/null 2>&1; RC_OK=$?
set -e
[ "$RC_ADD" -eq 1 ] && [ "$RC_NV" -eq 1 ] && [ "$RC_OK" -eq 0 ]

OUT_CLAUDE=$(printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"git -C %s push origin trunk"}}' "$REPO" "$REPO" | python3 hook.py --guard --adapter claude)
grep -q '"permissionDecision": "deny"' <<<"$OUT_CLAUDE"

OUT_GEMINI=$(python3 - "$REPO" <<'PY' | python3 hook.py --guard --adapter gemini
import json, sys
print(json.dumps({
    "cwd": sys.argv[1],
    "tool_name": "run_shell_command",
    "tool_input": {"command": 'gh pr create --title x --body "$(cat <<EOF\nhi\nEOF\n)"'},
}))
PY
)
grep -q '"decision": "deny"' <<<"$OUT_GEMINI"

OUT_OK_HEREDOC=$(printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"gh pr create --title x --body-file body.md"}}' "$REPO" | python3 hook.py --guard --adapter plain)

# direct_push 設定放行保護分支提交
mkdir -p "$REPO/.agents"
printf '{"direct_push": true}\n' > "$REPO/.agents/open-pull-request.json"
git -C "$REPO" switch -q trunk
OUT_DIRECT=$(printf '{"cwd":"%s","tool_name":"Bash","tool_input":{"command":"git -C %s commit -m ok"}}' "$REPO" "$REPO" | python3 hook.py --guard --adapter plain)

echo "open-pull-request test.sh OK"
