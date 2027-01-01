#!/usr/bin/env bash
# build-quarto-docs 測試：腳本的 lint 與 pytest（文件檢查、環境檢查）。這台機器有 Quarto、XeLaTeX 與品牌字型時，
# 再實際編一份文件：驗品牌濾鏡（色票、字型、中文粗體指名 Bold）與 TikZ 樣式（取品牌色、缺色票時點名停下）。
set -euo pipefail
SKILL="$(cd "$(dirname "$0")/.." && pwd)"
cd "$SKILL"

uvx ruff check scripts
uv run --isolated --with pytest --with pyyaml --with fonttools --with pytest-xdist pytest -q -n auto --maxprocesses 4 tests
uv run --quiet scripts/doclint.py --help > /dev/null
uv run --quiet scripts/doctor.py --help > /dev/null
uv run --quiet scripts/hook.py --help > /dev/null

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) tmp="$(cygpath -m "$tmp")" ;; esac
# Windows 的 python3 可能是只會開 Microsoft Store 的空殼
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }
proj="$tmp/proj"
mkdir -p "$proj/.agents/skills" "$proj/docs"
ln -s "$SKILL" "$proj/.agents/skills/build-quarto-docs"
cat > "$proj/_quarto.yml" <<'EOF'
project:
  type: default
  output-dir: _output
filters:
  - .agents/skills/build-quarto-docs/assets/filters/brand-latex.lua
csl: .agents/skills/build-quarto-docs/assets/csl/chicago-author-date.csl
format:
  pdf:
    pdf-engine: xelatex
    keep-tex: true
    include-in-header:
      - file: .agents/skills/build-quarto-docs/assets/latex/tikz-styles.tex
      - file: .agents/skills/build-quarto-docs/assets/latex/tikz-layout.tex
EOF
cat > "$proj/_brand.yml" <<'EOF'
color:
  palette:
    ink: "#0F172A"
    slate: "#475569"
    blue: "#1E3A5F"
    indigo: "#4F46E5"
    green: "#059669"
    amber: "#D97706"
    rose: "#E11D48"
    teal: "#0a0"                                   # CSS 的三位縮寫也要寫得出來
typography:
  base: "Noto Serif CJK TC, serif"               # serif 是通用家族，不是字型
  monospace: "JetBrains Mono, Noto Sans CJK TC"   # 程式碼裡的中文用無襯線
EOF
printf 'doc-lint:\n  types: [spec]\n' > "$proj/docs/_metadata.yml"
cat > "$proj/docs/a.qmd" <<'EOF'
---
title: 品牌測試
type: spec
---

## 1. 範圍

本篇**粗體**測試。

```{=latex}
\begin{tikzpicture}[diagram/layout]
\node[box-system] (a) {系統};
\node[box-warn, right=of a] (b) {警示};
% 帶 text width 的節點換中文行：tikz-styles.tex 的 xeCJK 相容段守的情況
\node[box-system, below=of a, text width=3cm] (c) {資料奠基\\（已完成）};
\DiagramFit{r}{diagram/region-auth}{(a)(b)}
\end{tikzpicture}
```
EOF
uv run --quiet scripts/doclint.py "$proj" > /dev/null || { echo "FAIL: 範例專案的來源層檢查應通過" >&2; exit 1; }
printf '{"tool_input":{"file_path":"%s"}}' "$proj/docs/a.qmd" | CLAUDE_PROJECT_DIR="$proj" uv run --quiet scripts/hook.py --adapter claude | grep -q additionalContext \
  || { echo "FAIL: build-quarto-docs hook 應通過並回 additionalContext" >&2; exit 1; }

if ! command -v quarto > /dev/null; then
  echo "略過實際編譯：這台機器沒有 quarto"
elif ! uv run --quiet scripts/doctor.py "$proj" > "$tmp/doctor.out" 2>&1; then
  echo "略過實際編譯：這台機器缺 XeLaTeX 或品牌字型（doctor 的報告如下）"
  cat "$tmp/doctor.out"
else
  (cd "$proj" && quarto render docs/a.qmd --quiet)
  tex="$proj/docs/a.tex"
  grep -q 'definecolor{brand-indigo}{HTML}{4F46E5}' "$tex" || { echo "FAIL: 濾鏡沒有寫出品牌色" >&2; exit 1; }
  grep -q 'definecolor{brand-teal}{HTML}{00AA00}' "$tex" || { echo "FAIL: #RGB 色碼沒有展開成六位" >&2; exit 1; }
  grep -q 'setCJKmainfont\[BoldFont=\* Bold\]{Noto Serif CJK TC}' "$tex" || { echo "FAIL: 中文字型沒有指名粗體" >&2; exit 1; }
  grep -q 'setCJKmonofont\[BoldFont=\* Bold\]{Noto Sans CJK TC}' "$tex" || { echo "FAIL: 等寬的中文沒有取 monospace 的第二個" >&2; exit 1; }
  grep -q 'setmainfont\[BoldFont=\* Bold\]{Noto Serif CJK TC}' "$tex" || { echo "FAIL: 單一字型組的英數粗體沒有指名 Bold" >&2; exit 1; }
  grep -q 'def\\bqdDocKind{規格與附錄}' "$tex" || { echo "FAIL: 濾鏡沒有寫出 bqdDocKind" >&2; exit 1; }
  [ -s "$proj/_output/docs/a.pdf" ] || { echo "FAIL: 沒有產出 PDF" >&2; exit 1; }
  # 確認通用 LaTeX 模板不含任何寫死的 hex 色碼
  if grep -En 'HTML\}\{[0-9A-Fa-f]{3,6}\}|#[0-9A-Fa-f]{6}' "$SKILL/assets/latex/doc-preamble.tex" "$SKILL/assets/latex/doc-packages.tex"; then
    echo "FAIL: doc-preamble.tex / doc-packages.tex 不應寫死色碼" >&2; exit 1
  fi
  # 通用版面模板：doc-preamble.tex + doc-packages.tex + doc-template 集中配置覆寫 + \makecover + 表格 + 長行內程式碼
  cat > "$proj/docs/full.qmd" <<'EOF'
---
title: 操作手冊測試
subtitle: "R&D 系統"
author: "測試作者"
type: runbook
version: "1.0.0"
updated: "2026-12-31"
status: active
doc-template:
  org: "Central Org"
  labels:
    types:
      runbook: "操作手冊"
    cover:
      author: "撰寫者"
    toc:
      contents: "內容目錄"
    page:
      prefix: "P."
      suffix: ""
  inline-code:
    min-length: 12
format:
  pdf:
    documentclass: scrartcl
    classoption:
      - pagesize
    papersize: a4
    include-in-header:
      - file: ../.agents/skills/build-quarto-docs/assets/latex/doc-preamble.tex
      - file: ../.agents/skills/build-quarto-docs/assets/latex/doc-packages.tex
---

```{=latex}
\makecover{操作手冊測試}
```

## 1. 總覽

| 項目 | 說明 |
| :--- | :--- |
| 路徑 | `services/a/b/c.toml` |

```bash
echo "hello world"
```
EOF
  (cd "$proj" && quarto render docs/full.qmd --quiet) || { echo "FAIL: 通用版面模板編不過" >&2; exit 1; }
  [ -s "$proj/_output/docs/full.pdf" ] || { echo "FAIL: 通用版面模板沒有產出 PDF" >&2; exit 1; }
  grep -q 'textbf{項目}' "$proj/docs/full.tex" || { echo "FAIL: Markdown 表頭沒有自動加粗" >&2; exit 1; }
  grep -q 'R\\&D' "$proj/docs/full.tex" || { echo "FAIL: frontmatter 特殊字元沒有跳脫" >&2; exit 1; }
  grep -q 'def\\bqdDocOrg{Central Org}' "$proj/docs/full.tex" || { echo "FAIL: doc-template.org 覆寫未生效" >&2; exit 1; }
  grep -q 'def\\bqdDocKind{操作手冊}' "$proj/docs/full.tex" || { echo "FAIL: doc-template.labels.types 覆寫未生效" >&2; exit 1; }
  grep -q 'def\\bqdDocStatusNotable{}' "$proj/docs/full.tex" || { echo "FAIL: active 狀態不應列入現代封面" >&2; exit 1; }
  grep -q 'def\\bqdCoverAuthor{撰寫者}' "$proj/docs/full.tex" || { echo "FAIL: doc-template.labels.cover.author 覆寫未生效" >&2; exit 1; }
  grep -q 'def\\bqdTocContents{內容目錄}' "$proj/docs/full.tex" || { echo "FAIL: doc-template.labels.toc.contents 覆寫未生效" >&2; exit 1; }
  grep -q 'def\\bqdPagePrefix{P.}' "$proj/docs/full.tex" || { echo "FAIL: doc-template.labels.page.prefix 覆寫未生效" >&2; exit 1; }
  grep -q 'allowbreak{}' "$proj/docs/full.tex" || { echo "FAIL: doc-template.inline-code.min-length 覆寫未生效" >&2; exit 1; }
  # 現代與規格書封面的三個版型都要編得過
  for style in lines display spec; do
    sed "s/^  org: \"Central Org\"/&\\
  layout: { cover-style: $style }/" "$proj/docs/full.qmd" > "$proj/docs/cover.qmd"
    (cd "$proj" && quarto render docs/cover.qmd --quiet) || { echo "FAIL: 封面版型 $style 編不過" >&2; exit 1; }
    grep -q "def\\\\bqdCoverStyle{$style}" "$proj/docs/cover.tex" || { echo "FAIL: cover-style $style 未生效" >&2; exit 1; }
  done
  # 規格書微元件（\SpecRule、speccallout）與編輯式 TikZ 塗裝也要編得過
  cat > "$proj/docs/spec-full.qmd" <<'EOF'
---
title: 規格書版型測試
subtitle: "雙模規格引擎驗證"
type: business
version: "2027.01"
updated: "2027-01-01"
status: draft
doc-template:
  org: "Spec Org"
  layout:
    cover-style: spec
format:
  pdf:
    documentclass: scrartcl
    classoption: [pagesize]
    papersize: a4
    include-in-header:
      - file: ../.agents/skills/build-quarto-docs/assets/latex/tikz-styles.tex
      - file: ../.agents/skills/build-quarto-docs/assets/latex/tikz-layout.tex
      - file: ../.agents/skills/build-quarto-docs/assets/latex/doc-preamble.tex
      - file: ../.agents/skills/build-quarto-docs/assets/latex/doc-packages.tex
---

```{=latex}
\makecover[1]{規格書版型測試}
```

## 範圍與領域邊界

規則 \SpecRule{EX-001} 驗證編輯式規格書版型。

```{=latex}
\begin{speccallout}[不變式]
未通過前置檢查不得輸出。
\end{speccallout}
\begin{tikzpicture}[diagram/layout]
\node[box-system] (a) {核心};
\node[box-external, right=of a] (b) {外部};
\draw[flow] (a) -- (b);
\DiagramFit{r}{diagram/region-system}{(a)}
\end{tikzpicture}
```
EOF
  (cd "$proj" && quarto render docs/spec-full.qmd --quiet) || { echo "FAIL: spec 版型含 TikZ 與 speccallout 編不過" >&2; exit 1; }
  grep -q 'bqdSpecBody' "$proj/docs/spec-full.tex" || { echo "FAIL: spec 版型未載入 bqdSpecBody" >&2; exit 1; }
  rm "$proj/docs/spec-full.qmd" "$proj/docs/spec-full.tex"
  # 寫作模板要能直接編過
  for tplname in reference business-spec architecture-spec; do
    { sed -n '1p' "$SKILL/assets/templates/$tplname.qmd"; sed -n '/^format:/,/^---$/p' "$proj/docs/full.qmd" | sed '$d'
      sed '1d' "$SKILL/assets/templates/$tplname.qmd"; } > "$proj/docs/tpl.qmd"
    (cd "$proj" && quarto render docs/tpl.qmd --quiet) || { echo "FAIL: 寫作模板 $tplname 編不過" >&2; exit 1; }
  done
  rm "$proj/docs/full.qmd" "$proj/docs/full.tex" "$proj/docs/cover.qmd" "$proj/docs/cover.tex" "$proj/docs/tpl.qmd" "$proj/docs/tpl.tex"
  # 沒有中文字型（不載 xeCJK）的文件也要編得過：節點的中文字距設定只在有 xeCJK 時生效
  printf -- '---\ntitle: Latin\nformat:\n  pdf:\n    CJKmainfont: ""\n    CJKsansfont: ""\n    CJKmonofont: ""\n---\n\n```{=latex}\n\\begin{tikzpicture}[diagram/layout]\\node[box-system] {System};\\end{tikzpicture}\n```\n' > "$proj/docs/latin.qmd"
  (cd "$proj" && quarto render docs/latin.qmd --quiet) || { echo "FAIL: 不載 xeCJK 的文件編不過" >&2; exit 1; }
  rm "$proj/docs/latin.qmd"
  sed -i.bak '/^    indigo:/d' "$proj/_brand.yml"
  if (cd "$proj" && quarto render docs/a.qmd) > "$tmp/missing.out" 2>&1; then
    echo "FAIL: 品牌缺 TikZ 樣式要的色票時應停下" >&2; exit 1
  fi
  grep -q "缺 indigo" "$tmp/missing.out" || { echo "FAIL: 缺色票的訊息沒有點名 indigo" >&2; cat "$tmp/missing.out" >&2; exit 1; }
  echo "實際編譯 OK"
fi

echo "build-quarto-docs tests passed"
