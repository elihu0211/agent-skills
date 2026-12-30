# 接上守門與 CLI 合約

## 目錄

- [check.py](#checkpy)：參數、結束碼、輸出
- [容差的覆寫順序](#容差的覆寫順序)
- [編譯模式與快取](#編譯模式與快取)
- [hook.py](#hookpy)：編輯與收尾時自動檢查
- [接到建置、pre-push 與 CI](#接到建置pre-push-與-ci)
- [測試與範例檔](#測試與範例檔)

## check.py

```
uv run <技能目錄>/scripts/check.py FILE_OR_DIR... [--mode auto|quarto|latex] [--preamble FILE]...
       [--engine ENGINE] [--min-gap LEN] [--max-width LEN] [--json] [--limit N] [--timeout SEC]
       [--cache-dir DIR | --no-cache] [--keep-pdf PDF | --from-pdf PDF] [--static-only]
```

| 參數 | 說明 |
|------|------|
| `FILE_OR_DIR` | `.qmd`（只抽 `{=latex}`／`{=tex}` raw block 裡的圖）或 `.tex`；目錄遞迴找含 `tikzpicture` 的檔案，略過 `.` 開頭的目錄、`node_modules`、`site_libs`（Quarto 網站的 JS／CSS）、`*_files`、Quarto 的輸出與外掛（`_site`、`_book`、`_manuscript`、`_output`、`_freeze`、`_extensions`）與自己暫放的 `tikz-guard-*` 檔。include 用的片段（`_*.qmd`、`_chapters/` 裡的 `.qmd`）照常檢查；`_` 開頭目錄裡的 `.tex` 可能是輸出或待代入的樣板，要檢查就直接指定 |
| `--mode` | `auto`（預設）：上層有 `_quarto.yml` 用 `quarto`，否則 `latex` |
| `--preamble` | `latex` 模式的前置檔，可重複；也可給完整文件（取 `\begin{document}` 之前）。沒給時，來源本身是完整文件就用它的前置，否則只載入 `tikz` 與常用函式庫 |
| `--engine` | TeX 引擎名稱或路徑；預設 `quarto` 模式沿用專案設定（由 Quarto 產出的 PDF 判斷），`latex` 模式 `xelatex`。PATH 找不到時，另找 [`../assets/platforms.yml`](../assets/platforms.yml) 列的各作業系統標準安裝位置（TinyTeX、TeX Live、MiKTeX、Quarto；Windows 照 `PATHEXT` 試副檔名），要加位置改那份檔案 |
| `--min-gap` | 節點最小間距；單位 `pt`、`bp`、`mm`、`cm`、`in`。沒給時見[容差的覆寫順序](#容差的覆寫順序) |
| `--max-width` | 圖寬上限，例如 `16cm`。沒給時同上，預設不檢查 |
| `--json` | 單一 JSON 物件（欄位見下） |
| `--limit` | 最多列幾個問題，預設 30；`0` 列全部 |
| `--timeout` | 每次 Quarto／TeX 執行的秒數上限，預設 300 |
| `--cache-dir`／`--no-cache` | 量測快取，預設 `${XDG_CACHE_HOME:-~/.cache}/tikz-guard`；Windows 沒設 `XDG_CACHE_HOME` 時是 `%LOCALAPPDATA%\tikz-guard` |
| `--keep-pdf`／`--from-pdf` | 除錯用：另存編出的 PDF；或不編譯、直接量存下的 PDF。只能配一個來源檔 |
| `--static-only` | 只跑讀原始碼的靜態規則（`abs-coord`、`pos-near-arrow`、`invalid-allow`），不需要 TeX；不加時完整檢查也跑這三條 |

**結束碼**：`0` 通過｜`1` 圖有問題（含圖本身編譯失敗）｜`2` 執行環境問題（找不到檔案、TeX 或 Quarto，前置編不過，逾時，`.tikz-guard.yml` 寫錯）。

**文字輸出**：問題寫到 stderr，一行一個：`✗ 檔案:行號 標籤 [規則] 訊息`，最後一行是總結；通過時 stdout 印 `✓ N 張圖（M 個檔案，…）：沒有壓疊`，括號裡寫這次編譯幾張、其餘取自快取（`--static-only` 改印 `：靜態規則通過`，`--from-pdf` 寫量自哪份 PDF；全檔都沒有 `tikzpicture` 時改寫 `沒有找到 tikzpicture` 到 stderr）。警告（缺字、略過的圖、`.qmd` 裡 raw block 外的圖）以 `!` 開頭。

**JSON 輸出**（stdout）：

```json
{"ok": false, "files": 2, "figures": 14, "compiled": 3, "omitted": 0, "warnings": [],
 "issues": [{"file": "docs/a.qmd", "line": 51, "figure": 1, "label": "fig:case",
             "rule": "label-on-node", "message": "…", "nodes": ["「節點甲」"]}]}
```

`line` 是 `\begin{tikzpicture}` 所在行，`figure` 是該檔第幾張圖，`label` 取同一個 figure 環境的 `\label`（優先 `fig` 開頭，如 `fig:`、`fig-`），沒有時取外層 Quarto 區塊的 `#fig-…`。結束碼 `2` 時印 `{"ok": false, "error": "…"}`。

## 容差的覆寫順序

同一個容差有多處寫到時，取最前面的：

1. **命令列**：只有 `--min-gap` 與 `--max-width`。
2. **專案的 `.tikz-guard.yml`**：從來源檔所在目錄往上找最近的一份，找到 git 工作樹的根為止。只寫要改的鍵，每個容差都能改；鍵名或值寫錯時以結束碼 `2` 停下。
3. **技能的 `assets/tolerances.yml`**：全部鍵的預設值與依據。

版心寬這類整個專案共用的要求可以寫進 `.tikz-guard.yml`，建置、pre-push、CI 與 hook 就都用同一個值；只給命令列的話，由派發器啟動的 hook 看不到。各鍵用在哪條規則見 [rules.md](rules.md)。

## 編譯模式與快取

- **quarto**：在來源檔旁暫放 `tikz-guard-<亂數>.qmd`，帶著來源 frontmatter 中會進 LaTeX 前置的鍵（`format`、字型、`geometry`、`include-in-header` 等），以 `quarto render --to pdf -M keep-tex:true` 取得專案實際的前置。暫存檔不能以 `_` 開頭：Quarto 專案略過 `_` 開頭的檔案（[專案文件](https://quarto.org/docs/projects/quarto-projects.html)），明指這種檔名 render 時也不套用 `_quarto.yml` 的 `include-in-header`（2026-12-02 以 Quarto 1.11.9 實測）；`_` 或 `.` 開頭的目錄裡的檔案也一樣（2026-12-29 以 Quarto 1.11.10 實測），所以來源在這種目錄（如 `_chapters/`）時，暫存檔改放最近一層不在其中的目錄，也就是 include 它的主文件通常所在的位置。結束時刪掉暫存檔、它的 `.tex`／PDF 與 `.quarto/` 下新出現的檔案，並還原 `.quarto/xref/INDEX`。
- **前置快取**：依 Quarto 版本（它的 LaTeX 範本隨版本改）、`_quarto*.yml`、沿路的 `_metadata.yml`、它們提到的 `.tex`／`.sty`／`.cls`／`.lua`／`.latex`／`.yml`／`.yaml`（含品牌濾鏡）與 `\input`/`\include`、品牌（`_brand.yml`、`_brand/`）、沿路 `_extensions/` 下的擴充與上述 frontmatter（含它提到的同類檔案）的雜湊快取，都沒變就不再呼叫 Quarto；改品牌色、濾鏡或升級 Quarto 會讓前置與每張圖重新量。
- **latex**：以前置檔加上大頁面設定直接編譯。
- 共用同一份前置的圖在一次 TeX 執行裡編完；某張圖編不過就記成 `compile`，拿掉它重編其餘的。
- **量測快取**：每張圖量出的圖形與字依「前置、引擎、TeX 套件狀態、PyMuPDF 版本、來源目錄、圖原始碼、引用的本地檔」的雜湊存起來，只重編改過的圖。TeX 套件狀態取 kpathsea 的 `ls-R` 與 `texlive.tlpdb` 的大小與修改時間：套件升降版可能讓原本編得過的圖編不過，之後全部重編一次。引用的本地檔是前置與圖以 `\input`、`\include`、`\usepackage`、`\documentclass`、`\usetikzlibrary` 這類指令讀進來、在來源與前置的目錄找得到的檔案（遞迴追下去）。圖形分類與規則判斷每次重算、不進快取，所以升級 Shapely 或改容差不必清快取。

## hook.py

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

被改的檔案是 `.qmd`／`.tex` 且含 `\begin{tikzpicture}` 時才檢查：

| 情況 | 交給 agent 或使用者的內容 | `plain` 結束碼 |
|------|---------------------------|----------------|
| 不是要檢查的檔、或圖都通過 | 有檢查時給 agent 一行通過摘要 | `0` |
| 圖有壓疊 | 問題清單與 `references/rules.md` 的路徑，要 agent 修 | `1` |
| 執行環境問題（找不到 uv、Quarto、TeX，逾時，stdin 不是 JSON） | 只警告使用者，不擋編輯 | `2` |

收尾檢查已因這個 hook 續跑過一次仍沒過時，改成提醒、不再阻擋。

| 參數 | 說明 |
|------|------|
| `--adapter` | 宿主協定，由派發器帶入；命令列用 `plain` |
| `--files PATH...` | 不讀 stdin，直接檢查這些檔案或目錄（plain 模式，給 pre-commit 與命令列用） |
| `--stop` | 收尾事件：依 git 檢查工作樹裡改過、新增或未追蹤且含 `tikzpicture` 的 `.qmd`／`.tex` |
| `--static-on-edit` | 編輯後只跑靜態規則（不啟動 TeX），完整的量測留給 `--stop` |
| `--limit N` | 最多回饋幾個問題，預設 20 |
| `--timeout SEC` | 整次檢查的秒數上限。預設照 `host-hook.json` 宣告的時限（提早幾秒收工，逾時以警告收場而不是被砍掉），直接執行時 540；給了只能再縮短 |
| `-- …` | 之後的參數原樣交給 `check.py`（例如 `-- --mode latex --preamble tex/preamble.tex --max-width 16cm`）。接宿主時寫在 `.agents/dispatch-hooks.json` 的 `args`，相對路徑從專案根算；`plain` 模式從目前目錄算 |

## 接到建置、pre-push 與 CI

三處都呼叫同一個指令，差別只在給的範圍：

```bash
uv run --quiet --no-project .agents/skills/guard-tikz-figures/scripts/check.py docs papers --max-width 16cm
```

- **建置檢查**：放在 render 之前，結束碼非 `0` 就停；結束碼 `2` 代表機器缺 TeX 或 Quarto，要修環境，不要略過。
- **pre-push**：同一個指令；快取讓沒改的圖不重編。要只看這次推送改到的檔案時，把 `git diff --name-only @{push}.. -- '*.qmd' '*.tex'` 的結果當參數。
- **CI**：runner 要有 TeX（例如先 `quarto install tinytex`）；沒有 TeX 時 `check.py` 以結束碼 `2` 結束，不會默默通過。只想在沒有 TeX 的 runner 擋靜態規則時用 `--static-only`。

## 測試與範例檔

`scripts/test.sh` 跑 ruff、兩支腳本的 `--help` 與 `scripts/tests/` 的 pytest。範例檔在 `assets/fixtures/`，每張圖以 `% expect: <規則>` 標出預期（該通過的寫 `none`），測試比對回報的規則集合是否完全相同：

- `rules.tex`：每條規則至少一組，先是壓疊的畫法，緊接著同一張圖的修法，可以直接照抄修法。測試以 `--max-width 10cm` 執行，並確認每條規則都有成對的範例。
- `clean.tex`：四張都要通過的圖，收集容易被誤判成壓疊的畫法：流程圖、匯流排、序列圖，以及編號圓圈與線端圓點這類記號。
- `doc.qmd`：驗 raw block 抽圖、行號與標籤。

有 TeX 時重新編譯並確認夾帶的 PDF 沒有過期，另驗快取、hook 擋下與 quarto 模式不留暫存檔；沒有 TeX 的 CI 改量夾帶的 PDF。改了範例檔要重產同名的 PDF，例如：

```bash
uv run scripts/check.py assets/fixtures/rules.tex --mode latex --no-cache --keep-pdf assets/fixtures/rules.pdf
```
