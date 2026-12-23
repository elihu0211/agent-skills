#!/usr/bin/env bash
# build-tech-deck 測試：範本引擎的 pytest（建置、零折行、白話命名、字數上限表、schema、命令列），
# 加上 scripts/lint.py 入口的正反向煙霧測試。
set -euo pipefail
cd "$(dirname "$0")/.."
skill=$(pwd)
TEMPLATE=assets/deck-template
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) tmp="$(cygpath -m "$tmp")" ;; esac
# Windows 的 python3 可能是只會開 Microsoft Store 的空殼
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }

# 平行跑，但設上限：開太多行程，記憶體小的機器與 CI 反而變慢
engine_tests() { uv run --isolated --with pytest --with pytest-xdist --with jsonschema pytest -q -n auto --maxprocesses 4; }

retitle() {  # $1：規格檔；$2：換上的第一頁標題。範本的內容怎麼改都找得到，反向測試不綁範本的句子
  uv run --no-project python -X utf8 - "$1" "$2" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")
i = s.index("  title:", s.index("slides:")); j = s.index("\n", i)
p.write_text(s[:i] + "  title: " + sys.argv[2] + s[j:], encoding="utf-8")
PY
}

# 靜態檢查：lint、格式與型別，引擎程式碼不退化；技能的入口腳本（hook、lint）也跑 ruff
(cd "$TEMPLATE" && uvx ruff check . && uvx ruff format --check . && uv run --isolated --with pyright pyright deckstyle)
uvx ruff check --isolated scripts  # 只用 ruff 預設規則，不受本機設定影響

(cd "$TEMPLATE" && engine_tests)

# 裝進別的專案：宿主專案根的 _quarto.yml 沒有作者、語言也不同，範本的測試只讀範本自帶的設定，照樣要過
installed="$tmp/host/.agents/skills/build-tech-deck/assets"
mkdir -p "$tmp/host/.git" "$installed"
printf 'project:\n  type: book\n  output-dir: _site\nlang: en\n' > "$tmp/host/_quarto.yml"
tar -C assets --exclude=.venv --exclude=__pycache__ --exclude=.pytest_cache --exclude=_output -cf - deck-template \
  | tar -C "$installed" -xf -
(cd "$installed/deck-template" && engine_tests)

# 假專案：.git 標出專案根，帶範本附的品牌與作者設定
mkdir -p "$tmp/.git" "$tmp/deck"
cp "$TEMPLATE/_brand.yml" "$TEMPLATE/_quarto.yml" "$tmp/"
cp -R "$TEMPLATE/deckstyle/templates/default/." "$tmp/deck/"
uv run --isolated --project "$TEMPLATE" deckstyle build "$tmp/deck" -o "$tmp/ok.pptx"
uv run scripts/lint.py "$tmp/ok.pptx"
uv run scripts/lint.py --help > /dev/null

# 反向：投影片出現程式識別字，lint 入口要以結束碼 1 失敗
retitle "$tmp/deck/deck.yml" "規則改由 load_data 供應"
uv run --isolated --project "$TEMPLATE" deckstyle build "$tmp/deck" -o "$tmp/bad.pptx" --no-lint
rc=0
uv run scripts/lint.py "$tmp/bad.pptx" > "$tmp/lint.out" 2>&1 || rc=$?
[ "$rc" -eq 1 ] && grep -q "load_data" "$tmp/lint.out" \
  || { echo "FAIL: scripts/lint.py 應以 1 結束並點名程式識別字（$rc）：$(cat "$tmp/lint.out")" >&2; exit 1; }
echo "ok   scripts/lint.py"

# hook：PostToolUse 通過回 additionalContext、版面違規以 2 結束、不是簡報規格就不動；
# Stop 依 git 找工作樹裡改過的規格，沒過以 2 結束，修好後通過
hp="$tmp/hookproj"
mkdir -p "$hp/deck"
git -C "$hp" init -q
cp "$TEMPLATE/_brand.yml" "$TEMPLATE/_quarto.yml" "$hp/"
cp -R "$TEMPLATE/deckstyle/templates/default/." "$hp/deck/"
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
retitle "$hp/deck/deck.yml" "$(printf '一定會折行的超長投影片標題%.0s' 1 2 3 4 5 6 7 8)"
hook "" <<<"$(payload "$hp/deck/deck.yml")"
[ "$rc" -eq 2 ] && grep -q "折行" "$tmp/hook.err" || { echo "FAIL: 標題折行時 hook 應以 2 結束（$rc）" >&2; exit 1; }
hook --stop <<<"{}"
[ "$rc" -eq 2 ] || { echo "FAIL: Stop 應擋下工作樹裡沒過的規格（$rc）" >&2; exit 1; }
cp "$tmp/good-deck.yml" "$hp/deck/deck.yml"
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: 規格修好後 Stop 應通過（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
uv run scripts/hook.py --help > /dev/null
# hook 印的違規清單取自引擎的 `issues`（折行、白話命名、文字互壓一視同仁），不自己逐項格式化而漏掉新檢查
uv run --isolated --project "$TEMPLATE" python -X utf8 - "$skill" <<'PY'
import json, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pptx import Presentation
from pptx.util import Inches

from deckstyle import lint, pipeline

sys.path.insert(0, str(Path(sys.argv[1]) / "scripts"))
import hook

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "o.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for top, text in ((1.0, "第一張卡片的說明文字"), (1.2, "第二張卡片壓上來")):
        slide.shapes.add_textbox(Inches(1), Inches(top), Inches(4), Inches(0.5)).text_frame.text = text
    prs.save(out)
    result = pipeline.Result(out, 1, overlap=lint.lint_overlap(out))
    assert result.overlap, "測試用的簡報要真的有文字互壓"
    fake = SimpleNamespace(returncode=1, stdout=json.dumps(result.as_dict()), stderr="")
    spec = Path(tmp) / "deck.yml"
    spec.write_text("slides: []\n", encoding="utf-8")
    proj = Path(tmp) / "proj"
    proj.mkdir()
    with mock.patch.object(hook.subprocess, "run", return_value=fake):
        status, msg = hook.check(spec, proj, 30)
    assert status == "fail" and "文字互壓" in msg, (status, msg)
print("ok   hook 轉述引擎的違規清單")
PY
hook "--adapter plain --files $hp/deck/deck.yml" <<<""
[ "$rc" -eq 0 ] || { echo "FAIL: plain adapter 應通過（$rc）" >&2; exit 1; }

# pre-commit 的接法（references/integration.md）：檔名接在 --files 後面，一次多份；壞的那份點名、結束碼 1
cp -R "$hp/deck" "$hp/other"
mv "$hp/other/deck.yml" "$hp/other/talk.yml"
retitle "$hp/other/talk.yml" "規則改由 load_data 供應"
cd "$hp"  # pre-commit 在 repo 根執行，給相對路徑
hook "--adapter plain --files deck/deck.yml other/talk.yml _brand.yml" <<<""
cd "$skill"
[ "$rc" -eq 1 ] && grep -q "talk.yml 建置" "$tmp/hook.err" && ! grep -q "deck.yml 建置" "$tmp/hook.err" \
  || { echo "FAIL: 多份規格應逐份檢查、只點名沒過的那份（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/other"

# 不是專案的簡報不檢查：技能更新會改到技能自己的範例規格，點開頭的目錄（如 .agents/skills/）裡的也略過；
# 用一份一建置就會失敗的規格證明它沒被建置（略過時 plain 不印任何東西）
mkdir -p "$hp/.agents/skills/demo"
printf 'slides:\n- title: 範例\n  blocks:\n  - block: no-such-block\n' > "$hp/.agents/skills/demo/deck.yml"
hook "--adapter plain --files $hp/.agents/skills/demo/deck.yml $skill/$TEMPLATE/deckstyle/templates/default/deck.yml" <<<""
[ "$rc" -eq 0 ] && [ ! -s "$tmp/hook.out" ] && [ ! -s "$tmp/hook.err" ] \
  || { echo "FAIL: 技能目錄與 .agents/ 裡的規格不該檢查（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: Stop 不該檢查 .agents/ 裡的規格（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/.agents"

# 依賴 deckstyle 的專案沒有 uv.lock：--frozen 會讓 uv 以結束碼 1 報錯，hook 要先擋下、回報環境問題（結束碼 2）
mkdir -p "$hp/talks"
printf '[project]\nname = "talks"\nversion = "0"\nrequires-python = ">=3.11"\ndependencies = ["deckstyle"]\n\n[tool.uv.sources]\ndeckstyle = { path = "%s" }\n' \
  "$skill/$TEMPLATE" > "$hp/talks/pyproject.toml"
cp "$tmp/good-deck.yml" "$hp/talks/deck.yml"
hook "--adapter plain --files $hp/talks/deck.yml" <<<""
[ "$rc" -eq 2 ] && grep -q "uv.lock" "$tmp/hook.err" \
  || { echo "FAIL: 專案沒有 uv.lock 應回報環境問題（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/talks"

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
