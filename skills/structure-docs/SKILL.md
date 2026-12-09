---
name: structure-docs
description: "以 Diátaxis 架構組織 repo 的 docs/。用於規劃、拆分或審查 docs/ 的文件結構，\
  撰寫維運手冊、指南、參考、故障排除或 docs/ 裡的決策紀錄（含改選後更新既有決策），在文件寫入版本或清單這類會漂移的值，\
  或一份文件把操作步驟與背景理由混在一起時。"
license: MIT
compatibility: 需要 python3（≥ 3.11）；偵測已採用 ADR 異動與 Stop hook 時使用 git；搭配 hook 建議使用 uv。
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

來源：[diataxis.fr](https://diataxis.fr)。決策紀錄屬於「說明」。故障排除屬於「操作指南」，寫法見規則 7。各框架的出處與核對日期見 [references/sources.md](references/sources.md)；整合設定見 [references/integration.md](references/integration.md)。

## 規則

1. **一個檔案一種類型，而且自足**：需要兩種就拆開，用連結而非重複。開頭一句交代這份給誰、做什麼、需要什麼前提，並連到上下游文件，讀者從任何一份進來都接得上（Mark Baker〈Every Page is Page One〉）。
2. **每份文件登記在單一索引**：預設 `docs/README.md`（目錄與索引可在 `AGENTS.md` 或 `.agents/structure-docs.json` 覆寫），標明 Diátaxis 類型並放相對連結；索引不存在就建立。`AGENTS.md` 不列檔案。
3. **會漂移的值指向來源檔**（版本、數量、主機名稱、檔案清單）。必須釘選的值只在使用它的步驟寫一次，並附理由。
4. **決策只增不改**：每筆帶狀態（`已採用`／`Accepted`、`規劃中`／`Proposed`、`接受的缺口`／`Accepted Gap`、`已棄用`／`Deprecated`、`已取代`／`Superseded`）。要改就新增一筆；舊的只改狀態為`已取代`／`Superseded`（或`已棄用`／`Deprecated`），並加一行指向取代者（如 `Superseded by ADR 3`，可附連結），本文不動。依據：Nygard〈Documenting Architecture Decisions〉（2011）：決策被推翻時保留舊檔、標為 superseded 並指向取代者（2026-12-02 核對原文）。新決策至少有標題、脈絡、決策、狀態、後果五段（Nygard）；要記錄如何驗證決策已落實或誰被諮詢時，用 MADR 4 的選填段落（Confirmation、decision-makers／consulted／informed）。消費端已有格式就照它。
5. **文件與它描述的程式碼或清單在同一個變更裡一起改。**
6. **保持簡短**：讀者無法據以行動、也無法在別處查到的內容就刪；深入內容連到官方文件。
7. **故障排除從症狀寫起**：每條以讀者看到的症狀開頭（錯誤訊息原文與發生的環境：版本、平台、設定），再列可能原因，每個原因配一個解法；一個症狀可有多組原因與解法，環境寫明是為了區分症狀相同、解法不同的情況。依據：DITA 1.3 troubleshooting 主題（condition → cause → remedy）與 KCS 文章結構（Issue／Environment／Resolution／Cause）。

## 驗證腳本

```bash
python3 scripts/check_docs.py [--root 專案根] [--docs-dir docs] [--index docs/README.md] [--base REF] [--limit N] [--json]
```

只檢查文件目錄下的 `.md`（略過 `.` 開頭子目錄；`.qmd`、`.mdx` 等不看）：

- **索引登記**（`missing-index`、`unindexed-doc`）：索引裡要有一個相對連結指到該文件；只提到檔名的文字不算。
- **相對連結**（`broken-link`）：連結目標要存在；支援行內與參照式寫法（`[文字][標籤]`、`[標籤][]`、`[標籤]` 配 `[標籤]: 路徑`；沒被引用的定義不算連結）、`<含 空白.md>`、`%20` 編碼、`#錨點` 與連結標題，略過程式碼區塊與外部網址。
- **已採用 ADR 只增不改**（`accepted-adr-modified`、`accepted-adr-status-invalid`）：與 `HEAD` 比對（`--base REF` 改比 REF 與 `HEAD` 的 merge-base，已提交的改寫才抓得到；改名或刪除的檔不比對），只允許改狀態行（`狀態：…` 單行，或 `## 狀態`／`## Status` 標題下第一行；維持 `Accepted` 或改為 `Superseded`／`Deprecated`）、加空行或指向取代者的行（`Superseded by …`、`已由 … 取代`）。ADR 指位於 `adr_dir`（設定檔）、`adr/`／`adrs/`／`decisions/` 目錄或其子目錄，或檔名有 `adr`／`decision`／`decisions`／`決策` 字詞的文件；其他文件即使有 `Status:` 行也不鎖。

問題逐筆印到 stdout（`檔案:行: [規則] 說明`；`--limit` 預設 50，`0` 為全部，只截斷文字）；`--json` 印 `{"ok", "count", "findings": [{"rule", "file", "line", "message"}], "docs_dir", "index_file", "doc_count"}`，列出全部。結束碼：`0` 無問題、`1` 有問題、`2` 用法或環境錯誤（文件目錄不存在、設定檔格式錯誤或有不認得的鍵、`--base` 解析不到）。`--docs-dir`、`--index` 與設定檔都相對於 `--root`。修改腳本後執行 `bash scripts/test.sh`。

## repo 慣例優先

消費端 repo 的 `AGENTS.md` 若自訂文件結構、目錄路徑、狀態用語或風格（語言、編號、建置工具），照它；工具設定可用 `.agents/structure-docs.json` 覆寫（鍵見 [references/integration.md](references/integration.md)）。文件是單一體裁出版物的 repo（例如專著文庫）不必套用四分法。
