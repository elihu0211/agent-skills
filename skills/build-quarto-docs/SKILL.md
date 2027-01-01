---
name: build-quarto-docs
description: "Quarto＋XeLaTeX 報告、論文與專論文件庫的共用引擎：品牌濾鏡讓 PDF 與 TikZ 的字型、色碼讀 _brand.yml，\
  doclint 守來源層與 PDF 產物層，另附書目樣式與跨平台環境檢查。\
  用於新建或整併 Quarto 文件庫，讓 PDF 字型與色碼改讀品牌，\
  修正 doclint 或 push 前文件守門回報的死連結、章節跳號、書目沒有的引用鍵、表格欄被壓扁，\
  修正 PDF 上原樣印出的 Markdown 記號、演算法多出的空行號、中文字之間多出的空白，\
  修正 PDF 缺字（外文字母不見、重音錯位、上標印成空白），在 Windows 或新電腦確認編得出文件，或把專案自己的文件檢查接到同一套介面時。"
license: MIT
compatibility: 需要 uv（pyyaml、fonttools 由腳本的 PEP 723 宣告安裝）；編譯需要 Quarto 1.7 以上（品牌濾鏡用到 1.7 起的 quarto.brand 介面）與 XeLaTeX（TinyTeX、TeX Live 或 MiKTeX）；`--stage pdf` 需要 poppler 的 pdftotext（doctor 視其為選用，缺時來源層仍可過）。macOS、Windows、Linux 皆可。
metadata:
  author: elihu0211
---

# Quarto 文件庫引擎

一個 Quarto 專案（根目錄一份 `_quarto.yml`）底下可以有多個文件庫，每個庫是一個宣告了 `doc-lint` 的 `_metadata.yml` 目錄。字型與顏色只寫在專案的品牌檔（`_brand.yml`，或 `_quarto.yml` 的 `brand` 指定的檔），PDF 文件、TikZ 圖與其他讀品牌的輸出（簡報、分層圖）同一套。技能附的資產由專案直接引用技能目錄裡的檔案，不複製，所以 `npx skills update` 更新技能後專案就跟上。

消費端 repo 的 `AGENTS.md` 若另有文件庫的目錄或文體規則，以該 repo 為準。

## 流程

1. **接線**（一次）：用 skills CLI 裝進專案。在根 `_quarto.yml` 加品牌濾鏡（`filters`）、TikZ 樣式與佈局、通用版面與套件（`include-in-header`：`tikz-styles.tex` → `tikz-layout.tex` → `doc-preamble.tex` → `doc-packages.tex`）、書目樣式（`csl`）與原生 `project.post-render`；在品牌檔寫色票與 `typography`；各文件庫在 `_metadata.yml` 宣告 `doc-lint`。單層專案接線、Git hook 與編輯器 hook 見 [references/setup.md](references/setup.md)。
2. **換電腦先檢查環境**：`uv run <技能目錄>/scripts/doctor.py`。它從目前目錄往上找專案，逐項回報 Quarto、XeLaTeX、pdftotext 與品牌字型（含中文字型的 Bold 字重）裝了沒，缺的照它列的指令裝。缺必要項結束碼 1；找不到專案或品牌檔讀不懂結束碼 2；加 `--json` 給程式讀。
   寫 API 參考、業務規格或架構規格從 [references/writing-template.md](references/writing-template.md) 的模板起手。
3. **寫文件時守來源層**：`uv run <技能目錄>/scripts/doclint.py [路徑…]`（或接跨宿主 `scripts/hook.py`）。給檔案或目錄都行，它會找到所屬的文件庫再整庫檢查。push 前跑一次；可掛在 [pre-commit 框架](https://pre-commit.com) 的 `stages: [pre-push]`，或 `.githooks/pre-push`（見 [setup.md](references/setup.md)）。
4. **編完守產物層**：`quarto render` 之後跑 `doclint.py --stage pdf`。它從 PDF 讀出被壓扁的表格欄、印到紙外的內容與和導入段落分頁的浮動體；接在 `post-render` 的執行細節與略過規則見 [references/checks.md](references/checks.md)。
5. **照提示修**：每支檢查違規時會附修法。改內容，不改門檻；確定不適用的檢查，在該庫的 `doc-lint.skip` 寫明，理由寫在同一行註解。各檢查守什麼與設定鍵見 [checks.md](references/checks.md)。

## 規則

- **品牌是唯一來源**：字型名稱與色碼只寫在品牌檔，`_quarto.yml`、`_metadata.yml` 與文件都不寫（`brand-source` 檢查守）。濾鏡會把每個色票寫成 LaTeX 的 `brand-<名稱>`，把 `base`、`headings`、`monospace` 的字型組依位置（英數, 中文）填進正文、標題（sans）與等寬字型欄位，並把中文粗體指名為「<家族> Bold」。XeLaTeX 沒有逐字後備，品牌字型沒有的字元會印成方框、消失或重音跑位（`glyph-coverage` 檢查照 xeCJK 的分類逐字比對）。
- **TikZ 用語意色與相對定位**：節點與連線只用 `tikz-styles.tex` 的樣式與 `cBlue`、`cGreen` 這類語意色，每張圖掛 `diagram/layout`，外框用 `\DiagramFit`，不寫數值絕對座標。圖裡的元件互壓由技能 `draw-tikz-diagrams` 量測後擋下。品牌與 TikZ 的對應見 [references/brand.md](references/brand.md)。
- **書目寫在書目檔**：`bibliography` 寫在設定裡（Quarto 把專案、各層與文件的書目串在一起），正文以 `[@key]` 引用，不手寫「（作者, 年）」。raw LaTeX 區塊裡的 `[@key]` 不會被處理。
- **範圍由庫自己宣告**：新增文件庫只要放一份帶 `doc-lint` 的 `_metadata.yml`，不必改 hook 或清單。沒宣告的目錄層設定（如共用作者）不算文件庫。
- **結束碼分三種**：0 是通過，1 是內容違規，2 是檢查跑不起來（路徑、設定、缺 PDF 或工具、檢查本身出錯）。不要把 2 當成內容問題去修文件。
- **專案特有的檢查走同一介面**：依 [extra-checks.md](references/extra-checks.md) 寫成模組放進 `_quarto.yml` 的 `doc-lint.extra-checks` 指的目錄，由 `doclint.py` 一起跑，不另寫入口腳本。
- 驗證本技能：`bash scripts/test.sh`（有 Quarto、XeLaTeX 與品牌字型時另做一次實際編譯）。
