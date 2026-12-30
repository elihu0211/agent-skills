#!/usr/bin/env bash
# name-files 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

python3 lint_names.py --help >/dev/null
python3 hook.py --help >/dev/null

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) TMP="$(cygpath -m "$TMP")" ;; esac
# Windows 的 python3 可能是只會開 Microsoft Store 的空殼
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }
# 宿主帶入的專案根會蓋過測試給的 cwd；變數名稱取自宿主清單（Windows 的 Python 輸出帶 CR）
unset $(python3 -c 'import _hook_runtime as hr; print(*hr.host_env())' | tr -d '\r')

# 1. 合法：kebab-case、工具規定名稱、語言原始碼、`_` 開頭的工具標記、多段副檔名、
#    結尾以外的 copy／old、目錄 final/、`.` 開頭目錄裡的工具設定、vendored 的 _extensions/
mkdir -p "$TMP/docs/_partials" "$TMP/src" "$TMP/.agents" "$TMP/final" "$TMP/.github/ISSUE_TEMPLATE" \
  "$TMP/_extensions/quarto-ext/fontawesome/assets/WebFonts"
touch "$TMP/README.md" "$TMP/AGENTS.md" "$TMP/Dockerfile" "$TMP/_quarto.yml" "$TMP/Gemfile.lock" \
  "$TMP/Pipfile.lock" "$TMP/CITATION.cff"
touch "$TMP/docs/01-getting-started.md" "$TMP/docs/_partial-note.qmd" "$TMP/docs/_partials/intro.qmd" \
  "$TMP/docs/copy-editing-guide.md" "$TMP/docs/old-growth-forest.md" "$TMP/docs/archive.tar.gz" \
  "$TMP/docs/site.min.css" "$TMP/final/report.md"
touch "$TMP/src/my_module.py" "$TMP/src/MyComponent.tsx" "$TMP/.github/ISSUE_TEMPLATE/Bug_Report.md" \
  "$TMP/_extensions/quarto-ext/fontawesome/_extension.yml" "$TMP/_extensions/quarto-ext/fontawesome/assets/WebFonts/FA.woff2"
cat > "$TMP/.agents/name-files.json" <<'JSON'
{
  "allow_names": ["CustomLegacy.md"],
  "ignore_globs": ["fixtures/**"]
}
JSON
touch "$TMP/CustomLegacy.md"
mkdir -p "$TMP/fixtures"
touch "$TMP/fixtures/Bad Name Final.txt"

OUT_OK=$(python3 lint_names.py --json --root "$TMP" "$TMP")
python3 -X utf8 - "$OUT_OK" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["ok"] is True and d["count"] == 0, d
PY
python3 lint_names.py --root "$TMP" | grep -q "^OK："
# 單一路徑與目錄掃描一致：.github 裡的檔案兩種模式都不查
python3 lint_names.py --root "$TMP" .github/ISSUE_TEMPLATE/Bug_Report.md >/dev/null

# 2. 違規：空白、非 ASCII、版本字樣（含 .tex、.sh）、Windows 保留名稱與結尾句點、壞目錄只報一次、路徑過長
mkdir -p "$TMP/reports/Bad Dir" "$TMP/reports/$(printf 'a%.0s' {1..120})/$(printf 'b%.0s' {1..80})"
touch "$TMP/reports/My Report.md" "$TMP/reports/中文報告.md" "$TMP/reports/design-final.md" "$TMP/reports/arch-v2.md" \
  "$TMP/reports/Thesis_Final_v3.tex" "$TMP/reports/deploy_v2.sh" "$TMP/reports/nul.txt" "$TMP/reports/trail." \
  "$TMP/reports/Bad Dir/one.md" "$TMP/reports/Bad Dir/two.md" \
  "$TMP/reports/$(printf 'a%.0s' {1..120})/$(printf 'b%.0s' {1..80})/c.md"

set +e
OUT_BAD=$(python3 lint_names.py --json --limit 1 --root "$TMP" reports 2>/dev/null); RC_BAD=$?
TEXT_BAD=$(python3 lint_names.py --limit 1 --root "$TMP" reports 2>/dev/null)
set -e
[ "$RC_BAD" -eq 1 ]
python3 -X utf8 - "$OUT_BAD" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
got = {(f["rule"], f["file"]) for f in d["findings"]}
expected = {
    ("whitespace", "reports/My Report.md"),
    ("non-ascii", "reports/中文報告.md"),
    ("version-word", "reports/design-final.md"),
    ("version-word", "reports/arch-v2.md"),
    ("version-word", "reports/Thesis_Final_v3.tex"),
    ("version-word", "reports/deploy_v2.sh"),
    ("windows-reserved", "reports/nul.txt"),
    ("windows-trailing", "reports/trail."),
    ("whitespace", "reports/Bad Dir"),
}
assert expected <= got, expected - got
assert sum(1 for f in d["findings"] if f["file"].startswith("reports/Bad Dir")) == 1, d
assert any(f["rule"] == "path-too-long" for f in d["findings"]), d
assert d["count"] == len(d["findings"]) > 1  # --json 不受 --limit 截斷
assert all(set(f) == {"rule", "file", "line", "message"} for f in d["findings"])
PY
grep -q "另有" <<<"$TEXT_BAD"
grep -q "^FAIL：" <<<"$TEXT_BAD"

# 3. 純函式：Windows 保留字元、大小寫撞名（不分大小寫的檔案系統建不出兩個檔，改用不存在的路徑測）
python3 -X utf8 - "$TMP" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, ".")
import lint_names as ln
rules = ln.load_rules(Path(sys.argv[1]))
assert [r for r, _ in ln.segment_issues("a:b.md", is_file=True, rules=rules)] == ["windows-char"]
assert [r for r, _ in ln.segment_issues("COM1.py", is_file=True, rules=rules)] == ["windows-reserved"]
assert ln.segment_issues("con-fig.md", is_file=True, rules=rules) == []
assert ln._case_twins(Path(sys.argv[1]) / "none", "readme.md", ["README.md", "other.md"]) == ["README.md"]
assert ln._case_twins(Path(sys.argv[1]), "README.md", ["README.md"]) == []
PY

# 4. 用法錯誤：路徑不存在、設定檔格式錯誤或鍵名打錯 → 結束碼 2
set +e
python3 lint_names.py --root "$TMP" nope.md >/dev/null 2>"$TMP/err1"; RC1=$?
mkdir -p "$TMP/cfgbad/.agents" && echo '{"allow_names": [' > "$TMP/cfgbad/.agents/name-files.json"
python3 lint_names.py --root "$TMP/cfgbad" >/dev/null 2>"$TMP/err2"; RC2=$?
echo '{"allow-names": []}' > "$TMP/cfgbad/.agents/name-files.json"
python3 lint_names.py --root "$TMP/cfgbad" >/dev/null 2>"$TMP/err3"; RC3=$?
set -e
[ "$RC1" -eq 2 ] && grep -q "找不到路徑" "$TMP/err1"
[ "$RC2" -eq 2 ] && grep -q "JSON 格式錯誤" "$TMP/err2"
[ "$RC3" -eq 2 ] && grep -q "不認得的鍵 'allow-names'" "$TMP/err3"

# 5. hook.py --guard：新建違規檔案應攔截；修改已存在的歷史遺留檔案放行；壞輸入只提醒
touch "$TMP/reports/Existing Bad.md"
OUT_NEW=$(printf '{"cwd":"%s","tool_name":"Write","tool_input":{"file_path":"%s/reports/New Bad.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter claude)
grep -q '"permissionDecision": "deny"' <<<"$OUT_NEW"

OUT_EXIST=$(printf '{"cwd":"%s","tool_name":"Edit","tool_input":{"file_path":"%s/reports/Existing Bad.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter claude)
[ -z "$OUT_EXIST" ]

OUT_GEMINI=$(printf '{"cwd":"%s","tool_name":"write_file","tool_input":{"file_path":"%s/reports/spec-final.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --guard --adapter gemini)
grep -q '"decision": "deny"' <<<"$OUT_GEMINI"

OUT_JUNK=$(printf 'not json' | python3 hook.py --guard --adapter claude)
grep -q systemMessage <<<"$OUT_JUNK"

# 不帶 --guard／--check 旗標時也維持只攔新建檔
OUT_DEFAULT_EXIST=$(printf '{"cwd":"%s","tool_name":"Edit","tool_input":{"file_path":"%s/reports/Existing Bad.md"}}' "$TMP" "$TMP" \
  | python3 hook.py --adapter claude)
[ -z "$OUT_DEFAULT_EXIST" ]

# 直接傳入 .github 目錄不應計入檢查檔案數
OUT_DOTDIR=$(python3 lint_names.py --root "$TMP" .github)
grep -q "檢查 0 個檔案" <<<"$OUT_DOTDIR"

# ignore_globs 跨平台區分大小寫
# 另開一個根目錄：不分大小寫的檔案系統上，FIXTURES 和前面的 fixtures 是同一個目錄
mkdir -p "$TMP/case/.agents" "$TMP/case/FIXTURES" && touch "$TMP/case/FIXTURES/Bad Upper.txt"
cp "$TMP/.agents/name-files.json" "$TMP/case/.agents/"
set +e
python3 lint_names.py --root "$TMP/case" FIXTURES >/dev/null 2>&1; RC_CASE=$?
set -e
[ "$RC_CASE" -eq 1 ]

# 6. hook.py --files（pre-commit、命令列）連既有檔一起查
set +e
(cd "$TMP" && python3 "$OLDPWD/hook.py" --files "reports/Existing Bad.md" 2>/dev/null); RC_FILES=$?
(cd "$TMP" && python3 "$OLDPWD/hook.py" --guard --files "reports/Existing Bad.md" 2>/dev/null); RC_GUARD=$?
set -e
[ "$RC_FILES" -eq 1 ]
[ "$RC_GUARD" -eq 1 ]
(cd "$TMP" && python3 "$OLDPWD/hook.py" --files README.md docs/01-getting-started.md)
# 一次很多檔案時只列前 30 筆，並寫出還有幾筆
set +e
OUT_MANY=$(cd "$TMP" && python3 "$OLDPWD/hook.py" --files bad_{1..35}.md 2>&1)
set -e
[ "$(grep -c '^- ' <<<"$OUT_MANY")" -eq 30 ]
grep -q "另有 5 筆" <<<"$OUT_MANY"

# 7. 語言與工具慣例：放原始碼的目錄可用 snake_case、Vue／Svelte 元件、Jenkinsfile
L="$TMP/lang"
mkdir -p "$L/my_package/sub_pkg" "$L/__tests__" "$L/src"
touch "$L/my_package/py.typed" "$L/my_package/sub_pkg/mod.py" "$L/__tests__/a.test.js" \
  "$L/src/UserCard.vue" "$L/src/Widget.svelte" "$L/Jenkinsfile" "$L/Vagrantfile"
mkdir -p "$L/lib/my_feature" && touch "$L/lib/my_feature/my_widget.dart"
python3 lint_names.py --root "$L" >/dev/null
python3 lint_names.py --root "$L" my_package/py.typed >/dev/null
# 沒放原始碼的目錄、非 snake_case 的原始碼目錄照樣報
mkdir -p "$L/my_notes" "$L/MyPackage" && touch "$L/my_notes/a.md" "$L/MyPackage/mod.py"
OUT_LANG=$(python3 lint_names.py --json --root "$L" || true)
python3 -X utf8 - "$OUT_LANG" <<'PY'
import json, sys
got = {(f["rule"], f["file"]) for f in json.loads(sys.argv[1])["findings"]}
assert got == {("not-kebab-case", "my_notes"), ("not-kebab-case", "MyPackage")}, got
PY
# guard：新建 Python 套件放行（目錄還不存在），新建 snake_case 文件目錄照擋
guard() {
  printf '{"cwd":"%s","tool_name":"Write","tool_input":{"file_path":"%s/%s"}}' "$L" "$L" "$1" \
    | python3 hook.py --guard --adapter claude
}
[ -z "$(guard new_package/__init__.py)" ]
grep -q '"permissionDecision": "deny"' <<<"$(guard new_notes/a.md)"

# 8. 工具規定的名稱可以是檔名的一段；其餘各段與可攜規則照查
N="$TMP/names"
mkdir -p "$N/.agents"
touch "$N/README.rst" "$N/LICENSE.txt" "$N/Dockerfile.dev" "$N/test.Dockerfile" "$N/Pipfile.lock" "$N/Chart.yaml"
python3 lint_names.py --root "$N" >/dev/null
touch "$N/README.中文.md" "$N/Dockerfile.My_Env" "$N/Query.graphqls"
names() {
  python3 lint_names.py --json --root "$N" |
    python3 -X utf8 -c 'import json,sys; print(sorted((f["rule"], f["file"]) for f in json.load(sys.stdin)["findings"]))' || true
}
[ "$(names)" = "[('non-ascii', 'README.中文.md'), ('not-kebab-case', 'Dockerfile.My_Env'), ('not-kebab-case', 'Query.graphqls')]" ]
# 專案追加的語言副檔名：命名照語言慣例，可攜規則照查；少了開頭的點是用法錯誤
echo '{"language_exts": [".graphqls"], "allow_names": ["My_Env"]}' > "$N/.agents/name-files.json"
[ "$(names)" = "[('non-ascii', 'README.中文.md')]" ]
# 工具規定的名稱接版本字樣照擋；lock、環境名與範例檔照過
V="$TMP/versions"
mkdir -p "$V/Makefile.old"
touch "$V/README.old.md" "$V/LICENSE.bak" "$V/Dockerfile.final" "$V/README.v2.md" "$V/Makefile.old/a.md" \
  "$V/Gemfile.lock" "$V/Dockerfile.dev" "$V/Dockerfile.copy-assets" "$V/README.rst"
[ "$(N="$V" names)" = "[('version-word', 'Dockerfile.final'), ('version-word', 'LICENSE.bak'), ('version-word', 'Makefile.old'), ('version-word', 'README.old.md'), ('version-word', 'README.v2.md')]" ]
echo '{"language_exts": ["graphqls"]}' > "$N/.agents/name-files.json"
set +e
python3 lint_names.py --root "$N" >/dev/null 2>"$TMP/err4"; RC4=$?
set -e
[ "$RC4" -eq 2 ] && grep -q "要以 . 開頭" "$TMP/err4"

echo "name-files test.sh OK"
