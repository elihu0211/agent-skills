---
name: build-project-schedule
description: "以 schedulestyle 引擎把宣告式 YAML 規格（schedule.yml）建成固定版型的專案時程：Excel（主管看的進度總覽、每週計畫、甘特圖、待定案事項）與 Markdown（里程碑表、Mermaid gantt）。只要訊息提到 schedulestyle 或 schedule.yml（schedulestyle build 報錯、改工作日期或修開始日與結束日這類小修也算），先載入這份流程再動手。也用於製作、更新或審查專案時程、開發時程、時程表、進度表、甘特圖（Gantt chart）、里程碑（milestone）或 project schedule：排新專案的時程、每週回報進度與延期、主管要看目前進度與待決事項、把手做的 Excel 時程換成統一模板。"
license: MIT
compatibility: 需要 uv（xlsxwriter、pydantic、pyyaml 由 uv 依 pyproject 安裝）；目視產出用 Excel、LibreOffice 或任一試算表檢視器。
metadata:
  author: elihu0211
---

# 專案時程

時程寫成 `schedule.yml`，由引擎產生 Excel 與 Markdown。規格是唯一來源：版型固定，每份時程長得一樣；不在 Excel 裡直接改，也不另寫 openpyxl 腳本，下次建置會蓋掉。

消費端 repo 的 `AGENTS.md` 若已定義時程目錄或更新日，以該 repo 為準。

## 先判斷請求

| 請求 | 起點 | 交付 |
| :--- | :--- | :--- |
| 製作 | 流程第 1 步 | 建置通過並看過的 Excel |
| 每週更新 | 流程第 4 步 | 更新後的規格與產物，另列出提醒 |
| 換成統一模板 | 讀出舊檔內容寫成規格，再從第 3 步 | 同製作，並逐項比對舊檔沒有漏 |
| 審查 | `validate` 與目視 | 逐條列出問題與改法；使用者沒要求就不改檔 |

## 流程

1. **接上引擎**（每個專案一次）：沒有 `pyproject.toml` 先 `uv init --bare`；`dependencies` 加 `"schedulestyle"`，寫 `[tool.uv.sources]`：`schedulestyle = { path = "<到引擎的相對路徑>", editable = true }`，再 `uv sync`。引擎是本技能的 [`assets/schedule-template/`](assets/schedule-template)。
2. **建立規格**：`uv run schedulestyle new <目錄>`，把範本的虛構內容全部換掉。
3. **填規格**：欄位見 [spec.md](references/spec.md)。里程碑寫「完成後看得到什麼」，用非技術人員看得懂的話。日期、負責人與狀態只用使用者給的或查得到的；缺的就問，估算的在 `note` 寫明。
4. **更新進度**：改 `as-of`、本週的 `status` 與 `note`、完成的里程碑加 `done: true`、定案的事項填 `result`。延期會動到里程碑日期時，先向使用者確認新日期。
5. **建置**：`uv run schedulestyle build <目錄>/schedule.yml`。處理它印出的提醒（過去的週沒更新狀態、待決事項過期、里程碑過期未標完成）。
6. **看過再回報**：開啟 Excel 或轉成圖片看進度總覽；看不到就照實說。

## 規則

- 提交前用 `build --check` 確認產物沒有過期；有人直接改過 Excel，先把改動搬進規格。
- Markdown 只有 `<!-- schedule:begin -->` 與 `<!-- schedule:end -->` 之間由引擎改寫，背景、風險與範圍寫在標記外。
- 品牌色與字型讀專案的 `_brand.yml`，和簡報、文件同一份；版型不開放逐案調整。
- 建置失敗照訊息改規格，不改引擎、不放寬驗證。

## 接上 hook

每個 repo 一次，使用者同意後才裝，接線由 `dispatch-skill-hooks` 技能負責。裝好後改規格會立刻驗證；收尾時跑 `build --check`，產物過期或被直接改過就擋下。提交前與 CI 可直接呼叫 `scripts/hook.py --adapter plain --files <規格…>`。

1. 預覽：`uv run .agents/skills/dispatch-skill-hooks/scripts/hook.py --install --dry-run`。
2. 說明會改哪些檔案並徵求同意。
3. 去掉 `--dry-run` 執行，用 `--status` 確認沒有「還沒接」。沒有同意就不安裝，也不手改設定檔。
