#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$DIR/lint_mermaid.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Git Bash 的 /tmp/… 寫進 stdin 的 JSON 後原生 Python 讀不到，Windows 改用 C:/… 形式
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) TMP="$(cygpath -m "$TMP")" ;; esac
# Windows 的 python3 常是 Microsoft Store 空殼，跑不起來時改用 uv 的直譯器
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }

# 1. --help 與 python3 零依賴執行
python3 "$SCRIPT" --help >/dev/null
python3 "$DIR/hook.py" --help >/dev/null

# 2. 合規圖表（透明 subgraph 與語意邊框、調間距的 frontmatter）與技能自己的範本應通過
cat >"$TMP/good.md" <<'EOF'
# Good

```mermaid
---
config:
  flowchart:
    nodeSpacing: 28
---
flowchart LR
    subgraph 現場["現場層"]
        A["API"] --> B[("DB")]
    end
    style 現場 fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style A stroke-dasharray: 5 5
```

```mermaid
sequenceDiagram
    autonumber
    A->>B: 請求
```

```mermaid
pie title 分布
    "甲" : 60
    "乙" : 40
```
EOF

uv run "$SCRIPT" "$TMP/good.md" "$DIR/../references/patterns.md" | grep -q "^OK："

# 3. 寫死 theme: base 與字色、未設透明底 subgraph、只有標題的 subgraph、舊版 init、時序圖 rect 皆應被攔截
cat >"$TMP/bad.md" <<'EOF'
# Bad

```mermaid
%%{init: {'theme': 'base'}}%%
flowchart LR
    subgraph 現場["沒有透明底"]
        A["節點"]:::card
    end
    subgraph "只有標題沒有 ID"
        B
    end
    classDef card fill:#FFFFFF,color:#1E293B
```

```mermaid
---
config:
  theme: base
---
sequenceDiagram
    rect rgb(248, 250, 252)
        A->>B: 呼叫
    end
```
EOF

set +e
uv run "$SCRIPT" "$TMP/bad.md" >"$TMP/bad.out"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: bad.md should exit 1 ($rc)" >&2; exit 1; }
# 問題報在出問題的那一行，而不是圍欄行
grep -q "bad.md:9: \[subgraph-fill\] subgraph 沒有可指名的 ID" "$TMP/bad.out"
grep -q "bad.md:21: \[sequence-rect\]" "$TMP/bad.out"

# 4. --json 輸出可解析、含預期規則且符合共用合約
uv run "$SCRIPT" "$TMP/bad.md" --json >"$TMP/report.json" || true
uv run python -X utf8 - "$TMP/report.json" <<'PY'
import json, sys
data = json.loads(open(sys.argv[1], encoding="utf-8").read())
rules = {i["rule"] for i in data["findings"]}
expected = {"legacy-init", "hardcoded-theme", "hardcoded-color", "subgraph-fill", "sequence-rect"}
missing = expected - rules
assert not missing, f"missing rules: {missing}"
assert data["ok"] is False and data["count"] == len(data["findings"])
assert all(set(f) == {"rule", "file", "line", "message"} for f in data["findings"])
assert data["blocks_checked"] == 2
print("JSON check OK:", sorted(rules))
PY

# --limit 只截斷文字輸出；0 為全部，--json 一律列出全部
python3 "$SCRIPT" "$TMP/bad.md" --limit 1 >"$TMP/limit.out" || true
[ "$(grep -c "bad.md:" "$TMP/limit.out")" -eq 1 ] && grep -q "另有 .* 筆（--limit 0 顯示全部）" "$TMP/limit.out" \
  || { echo "FAIL: --limit 1 should print one finding and the remainder count" >&2; cat "$TMP/limit.out" >&2; exit 1; }
python3 "$SCRIPT" "$TMP/bad.md" --limit 0 >"$TMP/all.out" || true
[ "$(grep -c "bad.md:" "$TMP/all.out")" -gt 1 ]
python3 "$SCRIPT" "$TMP/bad.md" --limit 1 --json >"$TMP/limit.json" || true
python3 -X utf8 -c 'import json, sys; d = json.load(open(sys.argv[1], encoding="utf-8")); assert d["count"] == len(d["findings"]) > 1' "$TMP/limit.json"

# 5. 不存在的路徑是用法錯誤（結束碼 2）；SKIP_DIRS 只套用在給定目錄之下
set +e
python3 "$SCRIPT" "$TMP/nope.md" >/dev/null 2>"$TMP/missing.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "找不到路徑" "$TMP/missing.err" || { echo "FAIL: missing path should exit 2 ($rc)" >&2; exit 1; }
mkdir -p "$TMP/_output/sub"
cp "$TMP/bad.md" "$TMP/_output/sub/bad.md"
if python3 "$SCRIPT" "$TMP/_output" >/dev/null; then
  echo "FAIL: an explicitly given _output directory should still be checked" >&2
  exit 1
fi
mkdir -p "$TMP/root/_output"
cp "$TMP/bad.md" "$TMP/root/_output/bad.md"
python3 "$SCRIPT" "$TMP/root" | grep -q "檢查 0 檔"

# 6. Quarto {mermaid}、classDef + class 透明底、巢狀圍欄忽略與 hook.py
cat >"$TMP/quarto_and_class.qmd" <<'EOF'
# Quarto + classDef

````markdown
```mermaid
%%{init: {'theme': 'base'}}%%
flowchart LR
    A --> B
```
````

```{mermaid}
flowchart LR
    subgraph S1["透明類別"]
        A --> B
    end
    classDef clear fill:transparent,stroke:#2563EB,stroke-width:1.5px
    class S1 clear
```
EOF

python3 "$SCRIPT" "$TMP/quarto_and_class.qmd" >/dev/null

printf '{"tool_input":{"file_path":"%s"}}' "$TMP/quarto_and_class.qmd" | python3 "$DIR/hook.py" --adapter claude | grep -q additionalContext
set +e
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/bad.md" | python3 "$DIR/hook.py" --adapter claude >/dev/null 2>"$TMP/hook.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "legacy-init" "$TMP/hook.err" || { echo "FAIL: hook should return 2 on bad mermaid ($rc)" >&2; exit 1; }

# 7. --check-pele：用替身打包檔驗證接線（不下載）；行號指到出錯行，.qmd 與 `.` 目錄不歸 Pele 管
cat >"$TMP/pele-stub.js" <<'EOF'
var pele = { parse: function (text) {
  var i = text.split("\n").findIndex(function (l) { return l.indexOf(" -> ") >= 0; });
  if (i >= 0) { var e = new Error("Parse error on line " + (i + 1) + ":\nExpecting LINK"); e.line = i + 1; throw e; }
}, render: function () { return { svg: '<svg viewBox="0 0 2000 100"></svg>' }; } };
EOF
printf '# t\n\n```mermaid\nflowchart LR\n    A -> B\n```\n' >"$TMP/arrow.md"
cp "$TMP/arrow.md" "$TMP/arrow.qmd"
set +e
python3 "$SCRIPT" "$TMP/arrow.md" "$TMP/arrow.qmd" --check-pele "$TMP/pele-stub.js" >"$TMP/pele.out"
rc=$?
set -e
[ "$rc" -eq 1 ] && grep -q 'arrow.md:5: \[pele-syntax\].*Expecting LINK' "$TMP/pele.out" && ! grep -q 'arrow.qmd' "$TMP/pele.out" \
  || { echo "FAIL: --check-pele should report only the .md block ($rc)" >&2; cat "$TMP/pele.out" >&2; exit 1; }

set +e
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/arrow.md" | python3 "$DIR/hook.py" --adapter claude --check-pele "$TMP/pele-stub.js" >/dev/null 2>"$TMP/pele-hook.err"
rc=$?
python3 "$SCRIPT" "$TMP/arrow.md" --check-pele latest >/dev/null 2>"$TMP/spec.err"
rc_spec=$?
set -e
[ "$rc" -eq 2 ] && grep -q "pele-syntax" "$TMP/pele-hook.err" || { echo "FAIL: hook should block on pele-syntax ($rc)" >&2; exit 1; }
[ "$rc_spec" -eq 2 ] && grep -q "版本號" "$TMP/spec.err" || { echo "FAIL: non-version spec should exit 2 ($rc_spec)" >&2; exit 1; }
mkdir -p "$TMP/proj/.tools" && cp "$TMP/arrow.md" "$TMP/proj/.tools/arrow.md"
(cd "$TMP/proj" && CLAUDE_PROJECT_DIR="$TMP/proj" python3 "$DIR/hook.py" --adapter plain --check-pele "$TMP/pele-stub.js" --files .tools/arrow.md >/dev/null) \
  || { echo "FAIL: dot directories are not Obsidian notes" >&2; exit 1; }

# 8. 版本號走 npm 下載一次、之後讀快取（替身 npm；Windows 的 npm 是 .cmd，替身不適用）
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ;; *)
  mkdir -p "$TMP/bin"
  cat >"$TMP/bin/npm" <<'EOF'
#!/bin/sh
echo call >>"$NPM_LOG"
mkdir -p "$3/node_modules/pele/dist" && cp "$PELE_STUB" "$3/node_modules/pele/dist/pele.global.js"
EOF
  chmod +x "$TMP/bin/npm"
  for _ in 1 2; do
    PATH="$TMP/bin:$PATH" XDG_CACHE_HOME="$TMP/cache" NPM_LOG="$TMP/npm.log" PELE_STUB="$TMP/pele-stub.js" \
      python3 "$SCRIPT" "$TMP/good.md" --check-pele 9.9.9 >/dev/null
  done
  [ "$(grep -c call "$TMP/npm.log")" -eq 1 ] || { echo "FAIL: pele should be installed once" >&2; exit 1; }
  ;;
esac

# 9. --check-layout 量渲染出的尺寸（替身 mmdc 寫出指定大小的 SVG；Windows 的 mmdc 是 .cmd，替身不適用）
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ;; *)
  mkdir -p "$TMP/mm"
  cat >"$TMP/mm/mmdc" <<'EOF'
#!/bin/sh
printf '<svg viewBox="0 0 %s %s"></svg>' "$SVG_W" "$SVG_H" >"$4"
EOF
  chmod +x "$TMP/mm/mmdc"
  printf '```mermaid\nflowchart TB\n    A --> B\n```\n' >"$TMP/size.md"
  printf '```mermaid\nsequenceDiagram\n    A->>B: x\n```\n' >"$TMP/seq.md"
  layout() { w="$1" h="$2"; shift 2; PATH="$TMP/mm:$PATH" SVG_W="$w" SVG_H="$h" python3 "$SCRIPT" "$@" --check-layout >"$TMP/layout.out"; }
  layout 1200 1300 "$TMP/size.md" || { echo "FAIL: a readable diagram should pass" >&2; cat "$TMP/layout.out" >&2; exit 1; }
  if layout 1900 200 "$TMP/size.md" || ! grep -q 'layout-wide' "$TMP/layout.out"; then
    echo "FAIL: a diagram whose text shrinks below 9px should fail" >&2; exit 1
  fi
  if layout 600 1500 "$TMP/size.md" || ! grep -q 'layout-tall' "$TMP/layout.out"; then
    echo "FAIL: a flowchart taller than two screens should fail" >&2; exit 1
  fi
  # 1300px 寬的圖在預設 800px 欄寬讀得了，欄寬改小就太擠；掛鉤收同一個參數
  layout 1300 200 "$TMP/size.md" || { echo "FAIL: 1300px should fit the default column" >&2; exit 1; }
  if layout 1300 200 "$TMP/size.md" --column-px 700 || ! grep -q 'layout-wide.*700px' "$TMP/layout.out"; then
    echo "FAIL: --column-px should set the reading column" >&2; exit 1
  fi
  set +e
  printf '{"tool_input":{"file_path":"%s"}}' "$TMP/size.md" |
    PATH="$TMP/mm:$PATH" SVG_W=1300 SVG_H=200 python3 "$DIR/hook.py" --adapter claude --check-layout --column-px 700 >/dev/null 2>"$TMP/column-hook.err"
  rc=$?
  python3 "$SCRIPT" "$TMP/size.md" --check-layout --column-px 0 >/dev/null 2>"$TMP/column.err"
  rc_zero=$?
  set -e
  [ "$rc" -eq 2 ] && grep -q "layout-wide" "$TMP/column-hook.err" || { echo "FAIL: hook should take --column-px ($rc)" >&2; exit 1; }
  [ "$rc_zero" -eq 2 ] && grep -q "正整數" "$TMP/column.err" || { echo "FAIL: --column-px 0 should exit 2 ($rc_zero)" >&2; exit 1; }
  layout 600 3000 "$TMP/seq.md" || { echo "FAIL: a long sequence diagram is not layout-tall" >&2; exit 1; }
  set +e
  printf '{"tool_input":{"file_path":"%s"}}' "$TMP/size.md" |
    PATH="$TMP/mm:$PATH" SVG_W=600 SVG_H=1500 python3 "$DIR/hook.py" --adapter claude --check-layout >/dev/null 2>"$TMP/layout-hook.err"
  rc=$?
  set -e
  [ "$rc" -eq 2 ] && grep -q "layout-tall" "$TMP/layout-hook.err" || { echo "FAIL: hook should block on layout-tall ($rc)" >&2; exit 1; }
  # Obsidian 筆記由 Pele 量版面：回報 layout-wide，而且不呼叫 mmdc
  mkdir -p "$TMP/mm2"
  printf '#!/bin/sh\ntouch "$MMDC_USED"\nexit 1\n' >"$TMP/mm2/mmdc"
  chmod +x "$TMP/mm2/mmdc"
  set +e
  PATH="$TMP/mm2:$PATH" MMDC_USED="$TMP/mmdc.used" python3 "$SCRIPT" "$TMP/size.md" --check-pele "$TMP/pele-stub.js" --check-layout >"$TMP/pele-layout.out"
  rc=$?
  set -e
  [ "$rc" -eq 1 ] && grep -q "layout-wide" "$TMP/pele-layout.out" && [ ! -e "$TMP/mmdc.used" ] \
    || { echo "FAIL: Obsidian layout should be measured by Pele ($rc)" >&2; cat "$TMP/pele-layout.out" >&2; exit 1; }
  # Pele 的預設欄寬是 Obsidian 的 700px，比 mmdc 的窄；--column-px 蓋過它
  sed 's/0 0 2000 100/0 0 1300 100/' "$TMP/pele-stub.js" >"$TMP/pele-1300.js"
  if python3 "$SCRIPT" "$TMP/size.md" --check-pele "$TMP/pele-1300.js" --check-layout >"$TMP/pele-column.out" \
    || ! grep -q 'layout-wide.*700px' "$TMP/pele-column.out"; then
    echo "FAIL: Pele should default to the 700px Obsidian column" >&2; cat "$TMP/pele-column.out" >&2; exit 1
  fi
  python3 "$SCRIPT" "$TMP/size.md" --check-pele "$TMP/pele-1300.js" --check-layout --column-px 800 >/dev/null \
    || { echo "FAIL: --column-px should override the Pele default" >&2; exit 1; }
  # 知識庫裡沒給 --check-pele 的掛鉤（例如使用者層）不拿 mmdc 量，免得誤擋
  mkdir -p "$TMP/vault/.obsidian" "$TMP/vault/notes"
  cp "$TMP/size.md" "$TMP/vault/notes/size.md"
  printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/notes/size.md" |
    PATH="$TMP/mm:$PATH" SVG_W=600 SVG_H=1500 python3 "$DIR/hook.py" --adapter claude --check-layout >/dev/null \
    || { echo "FAIL: hook should not measure vault notes with mmdc" >&2; exit 1; }
  ;;
esac

# 10. mmdc 開不了瀏覽器是環境問題：命令列照樣列出靜態問題，再以結束碼 2 結束；掛鉤照樣擋靜態問題，沒有才放行並說明版面沒有量
mkdir -p "$TMP/nobrowser"
printf '#!/bin/sh\necho "Error: Could not find chrome-headless-shell (ver. 1)." >&2\nexit 1\n' >"$TMP/nobrowser/mmdc"
printf '@echo Error: Could not find chrome-headless-shell (ver. 1). 1>&2\r\n@exit /b 1\r\n' >"$TMP/nobrowser/mmdc.cmd"
chmod +x "$TMP/nobrowser/mmdc"
nobrowser() { PATH="$(cd "$TMP/nobrowser" && pwd):$PATH" python3 "$@"; }
set +e
nobrowser "$SCRIPT" "$TMP/bad.md" --check-mmdc --json >"$TMP/nobrowser.json" 2>"$TMP/nobrowser.err"
rc=$?
nobrowser "$DIR/hook.py" --adapter plain --check-layout --files "$TMP/bad.md" 2>"$TMP/nobrowser-hook.err"
rc_bad=$?
nobrowser "$DIR/hook.py" --adapter plain --check-layout --files "$TMP/good.md" >"$TMP/nobrowser-hook.out"
rc_good=$?
set -e
[ "$rc" -eq 2 ] && grep -q "puppeteer browsers install chrome-headless-shell@1）" "$TMP/nobrowser.err" && grep -q "移除 --check-mmdc" "$TMP/nobrowser.err" \
  || { echo "FAIL: a missing browser should exit 2 ($rc)" >&2; cat "$TMP/nobrowser.err" >&2; exit 1; }
python3 -X utf8 -c 'import json, sys; d = json.load(open(sys.argv[1], encoding="utf-8")); assert not d["ok"] and {"legacy-init", "mmdc-env"} <= {f["rule"] for f in d["findings"]}' "$TMP/nobrowser.json" \
  || { echo "FAIL: static issues should still be reported without a browser" >&2; exit 1; }
[ "$rc_bad" -eq 1 ] && grep -q "legacy-init" "$TMP/nobrowser-hook.err" || { echo "FAIL: hook should still block static issues ($rc_bad)" >&2; exit 1; }
[ "$rc_good" -eq 0 ] && grep -q "版面沒有量：mmdc 開不了瀏覽器" "$TMP/nobrowser-hook.out" \
  || { echo "FAIL: hook should pass and say the layout was not measured ($rc_good)" >&2; exit 1; }

echo "draw-mermaid-diagrams tests passed"
