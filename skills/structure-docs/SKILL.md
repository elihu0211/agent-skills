---
name: structure-docs
description: >-
  以 Diátaxis 架構組織 repo 的文件。用於新增、拆分、整理、更新或審查 docs/ 下的文件，
  撰寫維運手冊、指南、參考或決策紀錄，更新既有決策，在文件寫入版本或清單，
  或一份文件把操作步驟與背景理由混在一起時。
license: MIT
compatibility: 需要 python3（≥ 3.11）；偵測已採用 ADR 異動時會使用 git。
metadata:
  author: elihu0211
---

# 文件結構（Diátaxis）

每份文件只做一件事。先選類型，再動筆。可用 [`scripts/check_docs.py`](scripts/check_docs.py) 與 [`scripts/hook.py`](scripts/hook.py) 自動檢查索引登記、相對連結與決策只增不改。

| 類型 | 讀者想要 | 寫成 | 不放 |
|------|----------|------|------|
| 教學（Tutorial） | 邊做邊學，從頭到尾 | 有順序的步驟，結果看得見 | 背景、選項 |
| 操作指南（How-to） | 完成一件任務 | 給有能力的讀者的步驟 | 教學、理由 |
| 參考（Reference） | 查東西 | 精簡、結構與被描述的對象一致 | 指示、意見 |
| 說明（Explanation） | 理解為什麼 | 散文、取捨、被否決的選項 | 要執行的指令 |

來源：[diataxis.fr](https://diataxis.fr)。決策紀錄屬於「說明」。整合設定見 [references/integration.md](references/integration.md)。

## 規則

1. **一個檔案一種類型**：需要兩種就拆開，用連結而非重複。
2. **每份文件登記**在該 repo 的文件索引（預設 `docs/README.md`，目錄預設 `docs/`，可在 `AGENTS.md` 或 `.agents/structure-docs.json` 覆寫）並標明類型；索引不存在就建立。它是唯一索引，`AGENTS.md` 不列檔案。
3. **會漂移的值指向來源檔**（版本、數量、主機名稱、檔案清單）。必須釘選的值只在使用它的步驟寫一次，並附理由。
4. **決策只增不改**：每筆帶狀態（`已採用`／`Accepted`、`規劃中`／`Proposed`、`接受的缺口`／`Accepted Gap`、`已取代`／`Superseded`）。要改就新增一筆，並把舊的標為`已取代`／`Superseded`。
5. **文件與它描述的程式碼或清單在同一個變更裡一起改。**
6. **保持簡短**：讀者無法據以行動、也無法在別處查到的內容就刪；深入內容連到官方文件。

## 完成條件

新增或審查後，每份文件都答得出三件事：它是哪一類型、登記在文件索引（如 `docs/README.md`）的哪一列、它描述的程式碼或清單是否已在同一個變更裡更新；執行 `python3 scripts/check_docs.py --json` 應全數通過。

## repo 慣例優先

消費端 repo 的 `AGENTS.md` 若自訂文件結構、目錄路徑、狀態用語或風格（語言、編號、建置工具），照它；工具設定可用 `.agents/structure-docs.json` 覆寫。文件是單一體裁出版物的 repo（例如專著文庫）不必套用四分法。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
