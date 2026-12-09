# 接上守門與 CLI 合約

## 目錄

- [check.py](#checkpy)：參數、結束碼、輸出
- [編譯模式與快取](#編譯模式與快取)
- [hook.py](#hookpy)：跨宿主整合（Claude Code、Grok Build（原 Cursor）、Gemini CLI、Antigravity CLI、Git）
- [接到建置、pre-push 與 CI](#接到建置pre-push-與-ci)
- [測試與 fixture](#測試與-fixture)

## check.py

```
uv run <技能目錄>/scripts/check.py FILE_OR_DIR... [--mode auto|quarto|latex] [--preamble FILE]...
       [--engine ENGINE] [--min-gap LEN] [--max-width LEN] [--json] [--limit N] [--timeout SEC]
       [--cache-dir DIR | --no-cache] [--keep-pdf PDF | --from-pdf PDF] [--static-only]
```

| 參數 | 說明 |
|------|------|
| `FILE_OR_DIR` | `.qmd`（只抽 `{=latex}`／`{=tex}` raw block 裡的圖）或 `.tex`；目錄遞迴找含 `tikzpicture` 的檔案，略過 `.` 與 `_` 開頭的目錄、`node_modules`、`site_libs`（Quarto 網站的 JS／CSS）、`*_files` 與自己暫放的 `tikz-guard-*` 檔。底線開頭的 `_*.qmd` 片段照常檢查 |
| `--mode` | `auto`（預設）：上層有 `_quarto.yml` 用 `quarto`，否則 `latex` |
| `--preamble` | `latex` 模式的前置檔，可重複；也可給完整文件（取 `\begin{document}` 之前）。沒給時，來源本身是完整文件就用它的前置，否則只載入 `tikz` 與常用函式庫 |
| `--engine` | TeX 引擎名稱或路徑；預設 `quarto` 模式沿用專案設定（由 Quarto 產出的 PDF 判斷），`latex` 模式 `xelatex`。PATH 找不到時，另找 [`../assets/platforms.yml`](../assets/platforms.yml) 列的各作業系統標準安裝位置（TinyTeX、TeX Live、MiKTeX、Quarto；Windows 照 `PATHEXT` 試副檔名），要加位置改那份檔案 |
| `--min-gap` | 節點最小間距，預設 `2pt`；單位 `pt`、`bp`、`mm`、`cm`、`in` |
| `--max-width` | 圖寬上限，例如 `16cm`；不給就不檢查 |
| `--json` | 單一 JSON 物件（欄位見下） |
| `--limit` | 最多列幾個問題，預設 30；`0` 列全部 |
| `--timeout` | 每次 Quarto／TeX 執行的秒數上限，預設 300 |
| `--cache-dir`／`--no-cache` | 量測快取，預設 `${XDG_CACHE_HOME:-~/.cache}/tikz-guard`；Windows 沒設 `XDG_CACHE_HOME` 時是 `%LOCALAPPDATA%\tikz-guard` |
| `--keep-pdf`／`--from-pdf` | 除錯用：另存編出的 PDF；或不編譯、直接量存下的 PDF。只能配一個來源檔 |
| `--static-only` | 只跑讀原始碼的靜態規則（`abs-coord`、`pos-near-arrow`、`invalid-allow`），不需要 TeX；不加時完整檢查也跑這三條 |

**結束碼**：`0` 通過｜`1` 圖有問題（含圖本身編譯失敗）｜`2` 執行環境問題（找不到檔案、TeX 或 Quarto，前置編不過，逾時）。

**文字輸出**：問題寫到 stderr，一行一個：`✗ 檔案:行號 標籤 [規則] 訊息`，最後一行是總結；通過時 stdout 印 `✓ N 張圖（M 個檔案，…）：沒有壓疊`，括號裡寫這次編譯幾張、其餘取自快取（`--static-only` 改印 `：靜態規則通過`，`--from-pdf` 寫量自哪份 PDF；全檔都沒有 `tikzpicture` 時改寫 `沒有找到 tikzpicture` 到 stderr）。警告（缺字、略過的圖、`.qmd` 裡 raw block 外的圖）以 `!` 開頭。

**JSON 輸出**（stdout）：

```json
{"ok": false, "files": 2, "figures": 14, "compiled": 3, "omitted": 0, "warnings": [],
 "issues": [{"file": "docs/a.qmd", "line": 51, "figure": 1, "label": "fig:case",
             "rule": "label-on-node", "message": "…", "nodes": ["「節點甲」"]}]}
```

`line` 是 `\begin{tikzpicture}` 所在行，`figure` 是該檔第幾張圖，`label` 取同一個 figure 環境的 `\label`（優先 `fig` 開頭，如 `fig:`、`fig-`），沒有時取外層 Quarto 區塊的 `#fig-…`。結束碼 `2` 時印 `{"ok": false, "error": "…"}`。

## 編譯模式與快取

- **quarto**：在來源檔旁暫放 `tikz-guard-<亂數>.qmd`，帶著來源 frontmatter 中會進 LaTeX 前置的鍵（`format`、字型、`geometry`、`include-in-header` 等），以 `quarto render --to pdf -M keep-tex:true` 取得專案實際的前置。暫存檔不能以 `_` 開頭：Quarto 專案略過 `_` 開頭的檔案（[專案文件](https://quarto.org/docs/projects/quarto-projects.html)），明指這種檔名 render 時也不套用 `_quarto.yml` 的 `include-in-header`（2026-12-02 以 Quarto 1.11.9 實測）。結束時刪掉暫存檔、它的 `.tex`／PDF 與 `.quarto/` 下新出現的檔案，並還原 `.quarto/xref/INDEX`。
- **前置快取**：依 Quarto 版本（它的 LaTeX 範本隨版本改）、`_quarto*.yml`、沿路的 `_metadata.yml`、它們提到的 `.tex`／`.sty`／`.cls`／`.lua`／`.latex`／`.yml`／`.yaml`（含品牌濾鏡）與 `\input`/`\include`、品牌（`_brand.yml`、`_brand/`）、沿路 `_extensions/` 下的擴充與上述 frontmatter（含它提到的同類檔案）的雜湊快取，都沒變就不再呼叫 Quarto；改品牌色、濾鏡或升級 Quarto 會讓前置與每張圖重新量。
- **latex**：以前置檔加上大頁面設定直接編譯。
- 共用同一份前置的圖在一次 TeX 執行裡編完；某張圖編不過就記成 `compile`，拿掉它重編其餘的。
- **量測快取**：每張圖量出的圖形與字依「前置、引擎、PyMuPDF 版本、來源目錄、圖原始碼、引用的本地檔」的雜湊存起來，只重編改過的圖。引用的本地檔是前置與圖以 `\input`、`\include`、`\usepackage`、`\documentclass`、`\usetikzlibrary` 這類指令讀進來、在來源與前置的目錄找得到的檔案（遞迴追下去）。圖形分類與規則判斷每次重算、不進快取，所以升級 Shapely 或改門檻不必清快取。

## hook.py

跨宿主編輯器 Hook。被改的檔案是 `.qmd`／`.tex` 且含 `\begin{tikzpicture}` 時才檢查：

| 情況 | hook 的輸出 | 結束碼 |
|------|-------------|--------|
| 不是要檢查的檔、或圖都通過 | 有檢查時印通過摘要（Claude Code、Gemini CLI 以 `additionalContext` 交給 agent；Antigravity 回 `{}`；`plain` 印到 stdout） | `0` |
| 圖有壓疊 | 問題清單與 `references/rules.md` 的路徑，依宿主格式回饋給 agent：Claude Code 與 Grok Build 編輯後寫到 stderr、Grok Build 收尾用 `followup_message`、Gemini CLI 用 `decision: deny`、Antigravity 編輯後用 `overwriteResult`、收尾用 `decision: continue` | Claude Code `2`、Grok Build 編輯後 `2`、其餘 `0`；`plain` 為 `1` |
| 執行環境問題（找不到 uv、Quarto、TeX，逾時，stdin 不是 JSON） | 警告，不擋編輯：Claude Code、Gemini CLI 印 `{"systemMessage": "…"}`，Grok Build、Antigravity 寫到 stderr | `0`（`plain` 為 `2`） |

收尾檢查已因這個 hook 續跑過一次仍沒過時，改成提醒、不再阻擋。

| 參數 | 說明 |
|------|------|
| `--adapter` | `auto`（預設，依輸入判斷）、`claude`、`cursor`、`gemini`、`antigravity`、`plain` |
| `--files PATH...` | 不讀 stdin，直接檢查這些檔案或目錄（plain 模式，給 pre-commit 與命令列用） |
| `--stop` | 收尾事件：依 git 檢查工作樹裡改過、新增或未追蹤且含 `tikzpicture` 的 `.qmd`／`.tex` |
| `--static-on-edit` | 編輯後只跑靜態規則（不啟動 TeX），完整的量測留給 `--stop` |
| `--limit N` | 最多回饋幾個問題，預設 20 |
| `--timeout SEC` | 整次檢查的秒數上限，預設 540；要比宿主給 hook 的時限短，逾時才以警告收場而不是被宿主砍掉 |
| `-- …` | 之後的參數原樣交給 `check.py`（例如 `-- --mode latex --preamble tex/preamble.tex --max-width 16cm`）。接宿主時相對路徑從專案根算，`plain` 模式從目前目錄算 |

路徑以專案安裝（`.agents/skills/guard-tikz-figures`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/guard-tikz-figures`。下列宿主設定依各宿主文件核對：[Claude Code hooks](https://code.claude.com/docs/en/hooks)（2026-12-02）、[Grok Build hooks](https://docs.grok.com/build/agents-window/hooks) 與 [Gemini CLI hooks](https://geminicli.com/docs/hooks/)（2026-12-09，含事件名稱、`timeout` 單位與預設）。

宿主現況（2026-12-09 核對）：

- **Grok Build**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

**Claude Code（`.claude/settings.json`）**：`timeout` 以秒計（command hook 預設 600）。PostToolUse 的結束碼 `2` 不會撤銷這次編輯，只把 stderr 交給 Claude 要它修；Stop 的結束碼 `2` 讓 Claude 繼續工作。`if` 只在工具事件（PostToolUse 等）生效，寫在 Stop 的 handler 上會讓它永遠不跑，所以 Stop 不寫 `if`。

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/guard-tikz-figures/scripts/hook.py --adapter claude",
            "timeout": 600
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/guard-tikz-figures/scripts/hook.py --adapter claude --stop",
            "timeout": 600
          }
        ]
      }
    ]
  }
}
```

**Grok Build（`.cursor/hooks.json`）**：`timeout` 以秒計，沒寫時用平台預設（文件沒給數字），所以明寫。

```json
{
  "version": 1,
  "hooks": {
    "afterFileEdit": [
      {"command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/guard-tikz-figures/scripts/hook.py --adapter cursor", "timeout": 600}
    ],
    "stop": [
      {"command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/guard-tikz-figures/scripts/hook.py --adapter cursor --stop", "timeout": 600}
    ]
  }
}
```

**Gemini CLI（`.gemini/settings.json`）**：`timeout` 以毫秒計、預設 60000（一分鐘），比 TeX 編譯短，所以明寫十分鐘。

```json
{
  "hooks": {
    "AfterTool": [
      {
        "matcher": "write_file|replace",
        "hooks": [
          {"type": "command", "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/guard-tikz-figures/scripts/hook.py --adapter gemini", "timeout": 600000}
        ]
      }
    ],
    "AfterAgent": [
      {
        "hooks": [
          {"type": "command", "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/guard-tikz-figures/scripts/hook.py --adapter gemini --stop", "timeout": 600000}
        ]
      }
    ]
  }
}
```

**Antigravity CLI（`.agents/hooks.json`）**：指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/guard-tikz-figures/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PostToolUse` 沒有附加脈絡的欄位：檢查沒過時，回饋訊息會取代那次工具結果（開頭註明工具已執行）；通過時不回內容，執行環境問題只寫到 stderr。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "guard-tikz-figures": {
    "PostToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/guard-tikz-figures/scripts/hook.py --adapter antigravity",
            "timeout": 600
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/guard-tikz-figures/scripts/hook.py --adapter antigravity --stop",
        "timeout": 600
      }
    ]
  }
}
```

## 接到建置、pre-push 與 CI

三處都呼叫同一個指令，差別只在給的範圍：

```bash
uv run --quiet --no-project .agents/skills/guard-tikz-figures/scripts/check.py docs papers --max-width 16cm
```

- **建置檢查**：放在 render 之前，結束碼非 `0` 就停；結束碼 `2` 代表機器缺 TeX 或 Quarto，要修環境，不要略過。
- **pre-push**：同一個指令；快取讓沒改的圖不重編。要只看這次推送改到的檔案時，把 `git diff --name-only @{push}.. -- '*.qmd' '*.tex'` 的結果當參數。
- **CI**：runner 要有 TeX（例如先 `quarto install tinytex`）；沒有 TeX 時 `check.py` 以結束碼 `2` 結束，不會默默通過。只想在沒有 TeX 的 runner 擋靜態規則時用 `--static-only`。

## 測試與 fixture

`scripts/test.sh` 跑 ruff、兩支腳本的 `--help` 與 `scripts/tests/` 的 pytest。fixture 在 `assets/fixtures/`：`clean.tex` 每張圖都要通過，`rules.tex` 每條幾何規則各有一張違規圖，`doc.qmd` 驗 raw block 抽圖、行號與標籤；每張圖以 `% expect: <規則>` 標出預期，測試比對回報的規則集合是否完全相同。有 TeX 時重新編譯並確認夾帶的 PDF 沒有過期，另驗快取、hook 擋下與 quarto 模式不留暫存檔；沒有 TeX 的 CI 改量夾帶的 PDF。改了 fixture 要重產 PDF：

```bash
uv run scripts/check.py assets/fixtures/rules.tex --mode latex --no-cache --keep-pdf assets/fixtures/rules.pdf
```
