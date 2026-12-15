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
DISABLE_TELEMETRY=1 npx skills add <來源倉庫或路徑> --skill build-quarto-docs -y
```

單人本機可加 `-g` 裝至 `~/.agents/skills/build-quarto-docs/`，團隊共用或雲端 session 裝進專案 `.agents/skills/build-quarto-docs/`（版本與雜湊記在 `skills-lock.json`）。專案直接引用技能目錄裡的檔案，不複製也不手動連結。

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
- 沒寫 `pdf-engine` 時 Quarto 用 lualatex；中文文件要 XeLaTeX 就明寫 `pdf-engine: xelatex`。
- 書目樣式 `assets/csl/` 取自 [citation-style-language/styles](https://github.com/citation-style-language/styles)（CC BY-SA 3.0）。2026-12-02 與上游 master 比對：`chicago-author-date.csl` 與最後改它的提交 `1aaf551f864d50e875a617b4faf2bf5da30f3f15`（2026-04-14）位元相同；`apa.csl` 的內容與最後改它的提交 `3c6698d791a83016d699f50cbbea857f6ee3d2f8`（2026-10-02）相同，只有 `<updated>` 不同（本檔 2026-10-02T20:29:11，上游 2026-02-07）。

## 文件庫的 `_metadata.yml`

文件庫要宣告 `doc-lint`；不宣告的目錄層設定（如共用作者）不算文件庫。單層專案（文件直接放在專案根）改在根 `_quarto.yml` 宣告 `root-library: true`（見 [checks.md](checks.md#設定)）：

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

建議分三層接線，皆可獨立使用且不綁定單一廠商：

1. **Quarto 原生 `post-render`（完全跨平台、不依賴 AI 宿主）**：在專案根 `_quarto.yml` 的 `project:` 底下掛產物層檢查，每次 `quarto render` 結束自動驗證 PDF：

```yaml
project:
  type: default
  output-dir: _output
  post-render:
    - "uv run --quiet --no-project .agents/skills/build-quarto-docs/scripts/doclint.py --stage pdf ."
```

post-render 失敗會讓整次 `quarto render` 失敗，且只驗這次編出的 PDF（依 `QUARTO_PROJECT_OUTPUT_FILES`，見 [checks.md](checks.md#產物層怎麼找-pdf)）。

2. **Git / CI（pre-commit / pre-push）**：

```yaml
repos:
  - repo: local
    hooks:
      - id: doclint
        name: 文件守門（來源層）
        entry: uv run --quiet --no-project .agents/skills/build-quarto-docs/scripts/doclint.py
        language: system
        files: \.(qmd|md|bib)$|(^|/)_(metadata|quarto)\.ya?ml$|(^|/)_brand\.ya?ml$
        require_serial: true
        stages: [pre-push]
```

不用 pre-commit 時，也可在 `.githooks/pre-push`（`git config core.hooksPath .githooks`）呼叫 `uv run --quiet --no-project .agents/skills/build-quarto-docs/scripts/doclint.py .`。

3. **AI 編輯器即時 Hook（選用，支援 Claude Code／Grok Build（原 Cursor）／Gemini CLI／Antigravity CLI）**：

- Claude Code（`.claude/settings.json`）：`PostToolUse` / `Stop` 執行 `uv run --quiet --no-project "$CLAUDE_PROJECT_DIR"/.agents/skills/build-quarto-docs/scripts/hook.py --adapter claude [--stop]`
- Grok Build（`.grok/hooks/build-quarto-docs.json`）：事件在 `host-hook.json`。`python scripts/host_hooks.py install --skill build-quarto-docs --root <專案>` 寫入 `PostToolUse` 與 `Stop`，`--adapter claude`
- Gemini CLI（`.gemini/settings.json`）：`AfterTool` / `AfterAgent` 執行 `uv run --quiet --no-project "$GEMINI_PROJECT_DIR"/.agents/skills/build-quarto-docs/scripts/hook.py --adapter gemini [--stop]`

路徑以專案安裝（`.agents/skills/build-quarto-docs`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/build-quarto-docs`。

hook 只要有檢查查到違規就擋下，即使另有檢查跑不起來；只有跑不起來而沒有違規時改為提醒。改到 `.bib` 時檢查整個專案的文件庫。

Antigravity CLI 用 `.agents/hooks.json`：指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/build-quarto-docs/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PostToolUse` 沒有附加脈絡的欄位：檢查沒過時，回饋訊息會取代那次工具結果（開頭註明工具已執行）；通過時不回內容，執行環境問題只寫到 stderr。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "build-quarto-docs": {
    "PostToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/build-quarto-docs/scripts/hook.py --adapter antigravity",
            "timeout": 120
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/build-quarto-docs/scripts/hook.py --adapter antigravity --stop",
        "timeout": 120
      }
    ]
  }
}
```

## Windows 與換電腦

- 先跑 `uv run <技能目錄>/scripts/doctor.py`，缺什麼照它列的指令裝。Windows 的 Quarto、Poppler 可用 `winget` 裝，TeX 用 `quarto install tinytex`。字型建議「為所有使用者安裝」（裝進 `%WINDIR%\Fonts`）：TeX Live（含 TinyTeX）的 XeTeX 在 Windows 經 fontconfig 讀這個目錄（2026-12-02 核對 TinyTeX 附的 `tlpkg/tlpostcode/xetex.pl`）；只為目前使用者安裝的字型它讀不讀得到，未在 Windows 實測。
- 腳本一律以 `uv run` 執行，不依賴 shebang 或系統的 `python3`。輸出固定為 UTF-8，主控台用 cp950 也不會變亂碼。
- 技能資產的路徑一律用 `/`，Quarto 在 Windows 也認得。
- Claude Code 的技能入口 `.claude/skills/<名稱>` 是符號連結。Windows 要先開「開發人員模式」並設 `git config --global core.symlinks true`，再 clone。編譯與守門不用符號連結。
