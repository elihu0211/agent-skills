#!/usr/bin/env bash
# refine-chinese-prose 腳本測試（CI 以 skills/*/scripts/test.sh 執行）。
set -euo pipefail
cd "$(dirname "$0")"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) TMP="$(cygpath -m "$TMP")" ;; esac
# Windows 的 python3 可能是只會開 Microsoft Store 的空殼
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }

python3 check_prose.py --help >/dev/null
python3 check_prose.py --list | grep -q '^long-sentence: '

# 1. 每條規則各有一個會觸發的反例；程式碼、表格、引文、註解、前言與引號裡的詞不算
python3 -X utf8 - <<'PY'
import check_prose as cp

def rules(text):
    return {f.rule for f in cp.check_text(text, "t.md")}

long = "這是一個很長而且沒有停頓的句子" * 6
bad = {
    "long-sentence": long + "。",
    "long-paragraph": "這一句不長。" * 45,
    "dense-numbers": "數量是 " + "、".join(str(n) for n in range(10)) + "。",
    "many-asides": "甲（一）、乙（二）、丙（三）、丁（四）。",
    "stacked-disclaimers": "這不代表成效，也不宣稱通用，更不主張領先。",
    "diary": "我們首先訪談，接著整理，然後開會。",
    "self-question": "## 為什麼要加快取？\n",
    "empty-phrase": "值得注意的是，成本下降。",
    "nominalized": "我們進行分析。",
    "unresolved-placeholder": "成效是〈待補：上線後件數〉。",
    "contrast-pattern": "這不是甲而是乙。\n\n這不是丙而是丁。\n\n不僅快，更省。",
}
assert set(bad) == set(cp.RULES)
for rule, text in bad.items():
    assert rule in rules(text), (rule, rules(text))

clean = [
    "換線占停機時間的四成，是第一個該處理的項目。",
    "```text\n首先接著然後，進行分析。\n```\n",
    "| 首先 | 接著 | 然後 |\n| --- | --- | --- |\n",
    "> 值得注意的是，這是引文。\n",
    "<!-- 值得注意的是，\n這是註解 -->\n",
    "---\ntitle: 為什麼要加快取？\n---\n\n快取讓查詢變快。\n",
    "刪掉「值得注意的是」與「進行分析」。",
    "1. 首先停止服務，接著備份，然後重啟。",
    "回應時間大幅降低到 0.6 秒。",
    "The first step is to run it, then stop. " * 10,
    "見 [設定說明](https://example.com/?q=1)。",
]
for text in clean:
    assert not rules(text), (text, rules(text))

# 行號指到段落開頭；前言與註解不影響行號；CRLF 相同
text = "---\ntitle: t\n---\n\n<!-- 一\n二 -->\n\n值得注意的是，成本下降。\n"
assert [f.line for f in cp.check_text(text, "t")] == [8]
assert [f.line for f in cp.check_text(text.replace("\n", "\r\n"), "t")] == [8]
PY

# 2. 命令列合約：結束碼、JSON、目錄掃描略過隱藏目錄、--limit 只截斷文字
printf '換線占停機時間的四成。\n' > "$TMP/ok.md"
python3 check_prose.py "$TMP/ok.md" >/dev/null
mkdir -p "$TMP/docs/.cache"
printf '值得注意的是，成本下降。\n\n我們進行分析。\n' > "$TMP/docs/a.qmd"
cp "$TMP/docs/a.qmd" "$TMP/docs/.cache/b.md"
set +e
OUT="$(python3 check_prose.py --json "$TMP/docs")"; RC=$?
TEXT="$(python3 check_prose.py --limit 1 "$TMP/docs")"
python3 check_prose.py "$TMP/none.md" >/dev/null 2>"$TMP/err"; RC_MISSING=$?
python3 check_prose.py >/dev/null 2>&1; RC_EMPTY=$?
set -e
[ "$RC" -eq 1 ] && [ "$RC_MISSING" -eq 2 ] && [ "$RC_EMPTY" -eq 2 ]
grep -q "找不到" "$TMP/err"
grep -q "另有 1 筆" <<<"$TEXT"
python3 -X utf8 - "$OUT" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d["count"] == 2 and [f["line"] for f in d["findings"]] == [1, 3], d
PY

echo "refine-chinese-prose：全部通過"
