# 接線：專案、文件庫與守門

## 目錄

1. [專案的 `_quarto.yml`](#專案的-_quartoyml)
2. [文件庫的 `_metadata.yml`](#文件庫的-_metadatayml)
3. [專案自己的前置](#專案自己的前置)
4. [守門的接法](#守門的接法)
5. [Windows 與換電腦](#windows-與換電腦)

## 專案的 `_quarto.yml`

先把技能裝進專案（`npx skills add <來源> --skill build-quarto-docs -y`，不加 `-g`）：設定裡的資產路徑相對專案根，要能進版控並在 CI 生效。一個專案只有根目錄這一份 `_quarto.yml`：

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
    documentclass: scrartcl
    classoption:
      - pagesize
    pdf-engine: xelatex
    papersize: a4
    include-in-header:
      - file: .agents/skills/build-quarto-docs/assets/latex/tikz-styles.tex    # 先樣式
      - file: .agents/skills/build-quarto-docs/assets/latex/tikz-layout.tex    # 再佈局
      - file: .agents/skills/build-quarto-docs/assets/latex/doc-preamble.tex   # 通用封面、頁首頁尾、章節樣式
      - file: .agents/skills/build-quarto-docs/assets/latex/doc-packages.tex   # 通用表格、程式碼換行、圖表標籤與交叉引用
      - file: shared/preamble.tex                                              # 專案自己的額外覆寫（選用）

doc-lint:                         # 專案層的守門設定，全部可省略
  extra-checks: tools/doc-checks  # 專案自己的檢查模組（介面見 extra-checks.md）
  link-ignore: tools/link-ignore.txt
  exclude-dirs: [sources]         # 加到預設的非內容目錄
  short-code: '\d{2}-(?:\d{2}|A\d)'   # 文件短代號，預設即此
```

- Quarto 會把 `include-in-header` 的內容串在一起，`_metadata.yml` 寫的會接在專案的後面，不會取代它。把技能的四個檔放在根 `_quarto.yml`，各庫只加自己需要的套件。
- `_metadata.yml` 裡的相對路徑以那個目錄為基準解析。所以技能資產的路徑寫在根 `_quarto.yml`，各庫不再寫一次。
- `pdf-engine: xelatex` 要明寫：Quarto 沒寫時用的不是 XeLaTeX，而品牌濾鏡、TikZ 樣式與 `glyph-coverage` 都照 XeLaTeX＋xeCJK 做。
- 書目樣式 `assets/csl/` 逐位元取自 [citation-style-language/styles](https://github.com/citation-style-language/styles)（CC BY-SA 3.0），2026-12-22 核對與 master 相同。重查：`curl -fsSL https://raw.githubusercontent.com/citation-style-language/styles/master/apa.csl | cmp - <技能目錄>/assets/csl/apa.csl`（另一份換檔名）；要改樣式就複製到專案裡改，`csl` 指向自己的那份。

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

通用封面、頁首頁尾、`scrlayer-scrpage`、中文目錄與表格外觀已內建在 `assets/latex/doc-preamble.tex` 與 `assets/latex/doc-packages.tex`，不寫死色碼、標籤字串或機關名稱：
- 所有預設值都集中在 `_quarto.yml` 的 `doc-template:` 區塊覆寫（可於 `_metadata.yml` 或單篇 frontmatter 再覆寫）：

  ```yaml
  doc-template:
    org: "My Team"
    labels:
      types: { runbook: 維運手冊 }
      status: { active: 現行 }
      cover: { author: 作者, updated: 修訂日期, version: 版次, status: 狀態 }
      toc: { contents: 目錄, figures: 圖目錄, tables: 表目錄 }
      page: { prefix: "第", suffix: "頁" }
      floats: { figure: 圖, table: 表, algorithm: 演算法 }
    inline-code:
      enabled: true
      min-length: 18
    layout:
      parindent: 2em
      parskip: 3pt
      head-rule: 0.4pt
      foot-rule: 0.4pt
      cover-rule: 2.4pt
      cover-style: classic   # classic、lines、display、spec
      emergencystretch: 3em
  ```

- 濾鏡 `brand-latex.lua` 採兩階段執行：先由 `Meta` 輸出 `\bqdDoc*`／標籤／版面巨集，再由 `Code`／`Table` 處理長行內程式碼自動斷行與 Markdown 管線表表頭加粗。
- 封面版型由 `doc-template.layout.cover-style` 選，空欄位不印：`classic`（預設，上下色線）、`lines`（上緣細線幾何，不填色）、`display`（超大標題與留白）、`spec`（編輯式規格書：單條 `0.6pt` 頂線、光學中心標題、頁底水平多欄中繼資料）。`lines`、`display`、`spec` 都不用色塊，不另印文件類別（標題已寫明；技術報告的類別與編號照印），狀態只在不是 `active` 時印出，內文全部靠左：不縮排首行、表格靠左不鋪底色、程式碼區塊不鋪底色。`spec` 另外在章節標題下加 `0.4pt` 淡灰底線、頁首右端印版次（`v<version>`）、圖表標題靠左，並把 TikZ 節點改成白底細框的編輯式塗裝（不動座標與尺寸）。
- 一般文件在開頭呼叫 `\makecover{標題}`（可選 `\makecover[tocdepth]{標題}`）；技術報告先呼叫 `\reportcover{編號}{英文題名}` 再接 `\makecover{標題}`，摘要後呼叫 `\makereportlists`。
- 只有需要專案客製封面或額外套件時，才在 `doc-packages.tex` 之後掛專案自己的 `shared/preamble.tex`。標題字型用 `\sffamily`（對應品牌的 `headings`），不要另外宣告字型家族。

## 守門的接法

三層各自獨立，都呼叫同一套檢查：

1. **編完驗 PDF（Quarto 的 `post-render`）**：在專案根 `_quarto.yml` 的 `project:` 底下掛產物層檢查：

   ```yaml
   project:
     type: default
     output-dir: _output
     post-render:
       - "uv run --quiet --no-project .agents/skills/build-quarto-docs/scripts/doclint.py --stage pdf ."
   ```

   檢查沒過會讓整次 `quarto render` 失敗；只驗這次編出的 PDF（見 [checks.md](checks.md#產物層怎麼找-pdf)）。

2. **push 前驗來源（Git／CI）**：pre-commit 框架的設定如下；不用它時，在 `.githooks/pre-push`（`git config core.hooksPath .githooks`）執行同一個 `entry` 並給路徑 `.`。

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

3. **agent 改檔當下驗來源（選用）**：裝技能 `dispatch-skill-hooks`，由它的派發器依本技能的 `host-hook.json` 在編輯後與收尾時呼叫 `scripts/hook.py`；宿主設定的寫法、支援的宿主與停用方式都看那個技能。本技能特有的行為：
   - 看 `.qmd`、`.md`、`.bib` 與 Quarto、文件庫、品牌的設定檔；改到 `.bib` 或專案設定時檢查整個專案的文件庫。
   - 只跑來源層；產物層留給 `post-render`。
   - 有檢查查到違規就擋下，即使另有檢查跑不起來；只有跑不起來而沒有違規時改為提醒。
   - 整次檢查的上限照 `host-hook.json` 宣告的時限（直接執行時 600 秒），`--timeout SEC` 只能再縮短；文件庫大到編輯後查不完時，在派發器停用編輯後那一條，只留收尾。

## Windows 與換電腦

- 先跑 `uv run <技能目錄>/scripts/doctor.py`，缺什麼照它列的指令裝。Windows 的 Quarto、Poppler 可用 `winget` 裝，TeX 用 `quarto install tinytex`。字型建議「為所有使用者安裝」（裝進 `%WINDIR%\Fonts`）：TeX Live（含 TinyTeX）的 XeTeX 在 Windows 經 fontconfig 讀這個目錄（依 TinyTeX 附的 `tlpkg/tlpostcode/xetex.pl`，2026-12-02 核對）；只為目前使用者安裝的字型它讀不讀得到，未在 Windows 實測。
- 腳本一律以 `uv run` 執行，不依賴 shebang 或系統的 `python3`。輸出固定為 UTF-8，主控台用 cp950 也不會變亂碼。
- 技能資產的路徑一律用 `/`，Quarto 在 Windows 也認得。
