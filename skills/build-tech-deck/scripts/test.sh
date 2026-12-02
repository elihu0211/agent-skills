#!/usr/bin/env bash
# build-tech-deck 測試：範本引擎的 pytest（建置、零折行、白話命名、字數上限表、schema、命令列），
# 加上 scripts/lint.py 入口的正反向煙霧測試。
set -euo pipefail
cd "$(dirname "$0")/.."
skill=$(pwd)
TEMPLATE=assets/deck-template
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# 靜態檢查：lint、格式與型別，引擎程式碼不退化；技能的入口腳本（hook、lint）也跑 ruff
(cd "$TEMPLATE" && uvx ruff check . && uvx ruff format --check . && uv run --isolated --with pyright pyright deckstyle)
uvx ruff check --isolated scripts  # 只用 ruff 預設規則，不受本機設定影響

(cd "$TEMPLATE" && uv run --isolated --with pytest --with jsonschema pytest -q)

# 假專案：.git 標出專案根，帶範本附的品牌與作者設定
mkdir -p "$tmp/.git" "$tmp/deck"
cp "$TEMPLATE/_brand.yml" "$TEMPLATE/_quarto.yml" "$tmp/"
cp -R "$TEMPLATE/deckstyle/template/." "$tmp/deck/"
uv run --isolated --project "$TEMPLATE" deckstyle build "$tmp/deck" -o "$tmp/ok.pptx"
uv run scripts/lint.py "$tmp/ok.pptx"
uv run scripts/lint.py --help > /dev/null

# 反向：投影片出現程式識別字，lint 入口要以結束碼 1 失敗
uv run --no-project python - "$tmp/deck/deck.yml" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1])
p.write_text(p.read_text(encoding="utf-8").replace("規則只在雲端一份", "呼叫 load_data 取得規則"), encoding="utf-8")
PY
uv run --isolated --project "$TEMPLATE" deckstyle build "$tmp/deck" -o "$tmp/bad.pptx" --no-lint
if uv run scripts/lint.py "$tmp/bad.pptx" > /dev/null 2>&1; then
  echo "scripts/lint.py 沒有抓到程式識別字" >&2
  exit 1
fi
echo "ok   scripts/lint.py"

# hook：PostToolUse 通過回 additionalContext、版面違規以 2 結束、不是簡報規格就不動；
# Stop 依 git 找工作樹裡改過的規格，沒過以 2 結束，修好後通過
hp="$tmp/hookproj"
mkdir -p "$hp/deck"
git -C "$hp" init -q
cp "$TEMPLATE/_brand.yml" "$TEMPLATE/_quarto.yml" "$hp/"
cp -R "$TEMPLATE/deckstyle/template/." "$hp/deck/"
payload() { printf '{"tool_input": {"file_path": "%s"}}' "$1"; }
hook() {  # $1：hook 參數；stdin：hook JSON；回傳結束碼存在 rc
  set +e
  CLAUDE_PROJECT_DIR="$hp" uv run "$skill/scripts/hook.py" $1 > "$tmp/hook.out" 2> "$tmp/hook.err"
  rc=$?
  set -e
}
hook "" <<<"$(payload "$hp/deck/deck.yml")"
[ "$rc" -eq 0 ] && grep -q additionalContext "$tmp/hook.out" || { echo "FAIL: hook 應通過並回 additionalContext（$rc）" >&2; exit 1; }
hook "" <<<"$(payload "$hp/_brand.yml")"
[ "$rc" -eq 0 ] && [ ! -s "$tmp/hook.out" ] || { echo "FAIL: 不是簡報規格時 hook 不該有輸出" >&2; exit 1; }
cp "$hp/deck/deck.yml" "$tmp/good-deck.yml"
uv run --no-project python - "$hp/deck/deck.yml" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")
i = s.index("  title:", s.index("slides:")); j = s.index("\n", i)
p.write_text(s[:i] + "  title: " + "一定會折行的超長投影片標題" * 8 + s[j:], encoding="utf-8")
PY
hook "" <<<"$(payload "$hp/deck/deck.yml")"
[ "$rc" -eq 2 ] && grep -q "折行" "$tmp/hook.err" || { echo "FAIL: 標題折行時 hook 應以 2 結束（$rc）" >&2; exit 1; }
hook --stop <<<"{}"
[ "$rc" -eq 2 ] || { echo "FAIL: Stop 應擋下工作樹裡沒過的規格（$rc）" >&2; exit 1; }
cp "$tmp/good-deck.yml" "$hp/deck/deck.yml"
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: 規格修好後 Stop 應通過（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
uv run scripts/hook.py --help > /dev/null
hook "--adapter plain --files $hp/deck/deck.yml" <<<""
[ "$rc" -eq 0 ] || { echo "FAIL: plain adapter 應通過（$rc）" >&2; exit 1; }

# pre-commit 的接法（references/integration.md）：檔名接在 --files 後面，一次多份；壞的那份點名、結束碼 1
cp -R "$hp/deck" "$hp/other"
mv "$hp/other/deck.yml" "$hp/other/talk.yml"
uv run --no-project python - "$hp/other/talk.yml" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")
p.write_text(s.replace("規則只在雲端一份", "呼叫 load_data 取得規則"), encoding="utf-8")
PY
cd "$hp"  # pre-commit 在 repo 根執行，給相對路徑
hook "--adapter plain --files deck/deck.yml other/talk.yml _brand.yml" <<<""
cd "$skill"
[ "$rc" -eq 1 ] && grep -q "talk.yml 建置" "$tmp/hook.err" && ! grep -q "deck.yml 建置" "$tmp/hook.err" \
  || { echo "FAIL: 多份規格應逐份檢查、只點名沒過的那份（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/other"

# 宣告 facts 的規格不快取：供值函式在簡報目錄之外改了，Stop 也要重建
mkdir -p "$hp/scripts"
printf 'def values():\n    return {}\n' > "$hp/scripts/values.py"
printf 'facts: ../scripts/values.py:values\n' | cat - "$tmp/good-deck.yml" > "$hp/deck/deck.yml"
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: facts 規格應通過（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
printf 'def values():\n    return {"unused": "1"}\n' > "$hp/scripts/values.py"
hook --stop <<<"{}"
[ "$rc" -eq 2 ] && grep -q "unused" "$tmp/hook.err" \
  || { echo "FAIL: facts 的供值函式改壞了，Stop 應重建並擋下（$rc）" >&2; exit 1; }
echo "ok   scripts/hook.py"
