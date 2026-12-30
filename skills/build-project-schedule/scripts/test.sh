#!/usr/bin/env bash
# build-project-schedule 測試：靜態檢查、引擎的 pytest、命令列煙霧測試。
set -euo pipefail
cd "$(dirname "$0")/.."
TEMPLATE=assets/schedule-template
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) tmp="$(cygpath -m "$tmp")" ;; esac
# Windows 的 python3 可能是只會開 Microsoft Store 的空殼
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }

(cd "$TEMPLATE" && uvx ruff check . && uvx ruff format --check .)
(cd "$TEMPLATE" && uv run --isolated --with pytest --with openpyxl pytest -q)

mkdir -p "$tmp/.git"
uv run --isolated --project "$TEMPLATE" schedulestyle new "$tmp/plan"
uv run --isolated --project "$TEMPLATE" schedulestyle build "$tmp/plan/schedule.yml"
uv run --isolated --project "$TEMPLATE" schedulestyle build "$tmp/plan/schedule.yml" --check
uv run --isolated --project "$TEMPLATE" schedulestyle schema > /dev/null
echo "ok   schedulestyle"

# hook：改壞規格要擋、直接改產物在收尾要擋、不是時程規格就不動
skill=$PWD
uvx ruff check --line-length 120 scripts/hook.py
uvx ruff format --check --line-length 120 scripts/hook.py
hp="$tmp/plan"
hook() { # $1：hook 參數；stdin：hook JSON；回傳結束碼存在 rc
  rc=0
  # shellcheck disable=SC2086
  CLAUDE_PROJECT_DIR="$hp" uv run "$skill/scripts/hook.py" $1 > "$tmp/hook.out" 2> "$tmp/hook.err" || rc=$?
}
payload() { printf '{"hook_event_name":"PostToolUse","tool_name":"Edit","tool_input":{"file_path":"%s"}}' "$1"; }
expect() { # $1：預期結束碼；$2：情境
  [ "$rc" -eq "$1" ] || { echo "FAIL: $2（結束碼 $rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
}

hook --stop <<< "{}"
grep -q "無法執行 git status" "$tmp/hook.out" || { echo "FAIL: 不在 git 裡時收尾應說明略過" >&2; exit 1; }
git -C "$hp" init -q

hook "" <<< "$(payload "$hp/schedule.yml")"
expect 0 "規格正確應通過"
grep -q additionalContext "$tmp/hook.out" || { echo "FAIL: 通過應回 additionalContext" >&2; exit 1; }
hook --stop <<< "{}"
expect 0 "產物一致時收尾應通過"

printf 'a: 1\n' > "$hp/other.yml"
hook "" <<< "$(payload "$hp/other.yml")"
expect 0 "不是時程規格應略過"
[ ! -s "$tmp/hook.out" ] || { echo "FAIL: 不是時程規格時不該有輸出" >&2; exit 1; }

printf '\n手改\n' >> "$hp/schedule.md"
sed -i.bak 's/<!-- schedule:begin -->/<!-- schedule:begin -->\n手改/' "$hp/schedule.md" && rm "$hp/schedule.md.bak"
hook --stop <<< "{}"
expect 2 "直接改產生區塊時收尾應擋下"

cp "$hp/schedule.yml" "$tmp/good.yml"
printf 'typo: 1\n' >> "$hp/schedule.yml"
hook "" <<< "$(payload "$hp/schedule.yml")"
expect 2 "未知欄位應擋下"
hook "--adapter plain --files $hp/schedule.yml" <<< ""
expect 1 "plain 模式沒過應回 1"
echo "ok   scripts/hook.py"
