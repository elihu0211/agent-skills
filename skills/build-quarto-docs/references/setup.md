# 接線：專案、文件庫與守門

## 目錄

1. [安裝](#安裝)
2. [專案的 `_quarto.yml`](#專案的-_quartoyml)
3. [文件庫的 `_metadata.yml`](#文件庫的-_metadatayml)
4. [專案自己的前置](#專案自己的前置)
5. [守門的接法](#守門的接法)
6. [Windows 與換電腦](#windows-與換電腦)

## 安裝

```bash
DISABLE_TELEMETRY=1 npx skills add elihu0211/agent-skills --skill build-quarto-docs -a codex -y
```

技能裝在 `.agents/skills/build-quarto-docs/`，版本與內容雜湊記在 `skills-lock.json`。專案直接引用技能目錄裡的檔案（下節的路徑），不複製也不連結：副本收不到修正，符號連結在 Windows 要另開權限。

## 專案的 `_quarto.yml`

一個專案只有根目錄這一份。下面的路徑都相對專案根：

```yaml
project:
  type: default
  output-dir: _output            # PDF 依來源路徑鏡射到這裡；不寫就放在來源旁
  render:
    - "docs/**/*.qmd"

filters:
  - .agents/skills/build-quarto-docs/assets/filters/brand-latex.lua

bibliography: references.bib     # 也可以寫在各庫的 _metadata.yml
csl: .agents/skills/build-quarto-docs/assets/csl/chicago-author-date.csl   # 或 apa.csl

format:
  pdf:
    pdf-engine: xelatex
    include-in-header:
      - file: .agents/skills/build-quarto-docs/assets/latex/tikz-styles.tex   # 先樣式
      - file: .agents/skills/build-quarto-docs/assets/latex/tikz-layout.tex   # 再佈局
      - file: shared/preamble.tex                                             # 專案自己的封面、頁首頁尾

doc-lint:                         # 專案層的守門設定，全部可省略
  extra-checks: tools/doc-checks  # 專案自己的檢查模組（介面見 checks.md）
  link-ignore: tools/link-ignore.txt
  exclude-dirs: [sources]         # 加到預設的非內容目錄
  short-code: '\d{2}-(?:\d{2}|A\d)'   # 文件短代號，預設即此
```

- Quarto 會把 `include-in-header` 的內容串在一起，`_metadata.yml` 寫的會接在專案的後面，不會取代它。把技能的兩個檔放在根 `_quarto.yml`，各庫只加自己需要的套件。
- `_metadata.yml` 裡的相對路徑以那個目錄為基準解析。所以技能資產的路徑寫在根 `_quarto.yml`，各庫不再寫一次。
- Quarto 不讀隱藏目錄（如 `.claude/worktrees/`）底下的 `_quarto.yml`。在這種 worktree 裡編譯，整份專案設定會被略過。

## 文件庫的 `_metadata.yml`

文件庫要宣告 `doc-lint`；不宣告的目錄層設定（如共用作者）不算文件庫：

```yaml
format:
  pdf:
    documentclass: scrartcl
    papersize: a4
doc-lint:
  types: [paper, spec, reference]   # frontmatter type 的合法詞彙；不寫就不驗文體
  paper-type: paper                 # types 之中須有文獻與編號章節的那一個
  skip: [mermaid]                   # 本庫不適用的檢查（理由寫註解）
```

沒有要設定的庫寫 `doc-lint: {}`。子目錄另有宣告就是另一個庫，有自己的設定，外層庫走訪時不會進去。

## 專案自己的前置

封面、頁首頁尾與機關或課程名稱屬於專案，放在專案自己的前置檔，排在技能的兩個 TikZ 檔之後。這類字串改讀 Quarto 的中繼資料（`title`、`author`，或自訂鍵配上 `template-partials`），不要寫死在前置裡。標題字型用 `\sffamily`，它對應品牌的 `headings`；不要另外宣告字型家族。

## 守門的接法

來源層掛在 push 前，產物層在編完 PDF 後手動跑。pre-commit：

```yaml
repos:
  - repo: local
    hooks:
      - id: doclint
        name: 文件守門（來源層）
        entry: uv run --quiet .agents/skills/build-quarto-docs/scripts/doclint.py
        language: system
        files: \.(qmd|md|bib)$|(^|/)_(metadata|quarto)\.yml$|(^|/)_brand\.yml$
        require_serial: true        # 整庫檢查：同一批檔案不要被拆給多個行程
        stages: [pre-push]
      - id: doclint-pdf
        name: 文件守門（產物層，quarto render 之後）
        entry: uv run --quiet .agents/skills/build-quarto-docs/scripts/doclint.py --stage pdf
        language: system
        pass_filenames: false
        stages: [manual]
```

不用 pre-commit 時，在 Git hook（`.githooks/pre-push`，`git config core.hooksPath .githooks`）呼叫同一個指令 `uv run --quiet .agents/skills/build-quarto-docs/scripts/doclint.py .`。Windows 的 Git 會用 Git Bash 執行 hook。

## Windows 與換電腦

- 先跑 `doctor.py`，缺什麼照它列的指令裝。Windows 的 Quarto、Poppler 可用 `winget` 裝，TeX 用 `quarto install tinytex`。字型要「為所有使用者安裝」，XeLaTeX 才找得到。
- 腳本一律以 `uv run` 執行，不依賴 shebang 或系統的 `python3`。輸出固定為 UTF-8，主控台用 cp950 也不會變亂碼。
- 技能資產的路徑一律用 `/`，Quarto 在 Windows 也認得。
- Claude Code 的技能入口 `.claude/skills/<名稱>` 是符號連結。Windows 要先開「開發人員模式」並設 `git config --global core.symlinks true`，再 clone。編譯與守門不用符號連結。
