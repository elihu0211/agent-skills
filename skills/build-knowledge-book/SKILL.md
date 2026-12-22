---
name: build-knowledge-book
description: "建立 Obsidian 筆記範本，並把一個主題建成多章的書：七份範本（moc、chapter-moc、concept、guide、reference、glossary、postmortem）、章節編號與骨架、章入口索引與 Bases 視圖，另附單篇筆記的排版檢查。\
  用於在知識庫初始化或同步筆記範本、開一本多章專書或專論、把散落的筆記整理成有章節總覽與術語表的書，或修正筆記排版：中文粗體的 `**` 露出、表格被 `|` 切開、標題跳階、範本提示沒填完時。"
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）。跨筆記的檢查由 audit-obsidian-vault 負責，圖表由 draw-mermaid-diagrams 負責。
metadata:
  author: elihu0211
---

# 把主題建成一本書

一本書是一個主題資料夾：主題 MOC 是封面與目錄，每章一篇入口，章內每篇筆記只回答一個問題。範本、編號與骨架由腳本產生，內容由你寫。

## 先讀

- 知識庫的 `AGENTS.md` 與稽核設定：它的資料夾分層、欄位詞彙與範本優先於本技能。
- [references/templates.md](references/templates.md)：依讀者需求選範本、命名與編號、怎麼改慣例。
- [references/style-and-lint.md](references/style-and-lint.md)：排版與寫作規則、檢查項目、自動檢查。

## 步驟

指令路徑相對於本技能目錄。

1. **放範本**（知識庫還沒有時）：`uv run scripts/scaffold_book.py init-templates <知識庫>/_templates`。既有檔案不覆寫。
2. **排章**：先懂哪一章才看得懂下一章，就照那個順序排。已有散落筆記時，先列出每篇回答的問題，再分章；同一個問題只留一篇。把章名與順序給使用者確認後才建檔。
3. **建骨架**：`uv run scripts/scaffold_book.py scaffold-book <知識庫>/<分區>/<主題> --chapters "章一,章二" --with-glossary`，再從總入口連到主題 MOC。
4. **寫內容**：依 [references/templates.md](references/templates.md) 為每篇選範本，把 `%% 填：… %%` 逐一換成內容，用不到的章節刪掉。每寫一篇就在章入口的「筆記索引」加一列。寫完才把 `status` 從 `seed` 改掉。
5. **檢查**：三項都要通過。
   - 單篇排版：`uv run scripts/lint_notes.py <主題目錄> --all`
   - 連結、欄位與章節順序：用 `audit-obsidian-vault` 稽核整個知識庫，加上 `--strict`：欄位與章節順序的問題是警告，不加就不算失敗。還沒有稽核設定時，先以 `uv run scripts/scaffold_book.py audit-config <知識庫>` 產生與範本一致的設定，存成 `.obsidian-audit.json`。
   - 圖表：用 `draw-mermaid-diagrams` 的檢查。
6. **看成品**：在 Obsidian 開啟主題 MOC 與一篇章入口，確認圖、表格與 Bases 都有內容。沒有 Obsidian 可用時，告訴使用者這一步還沒做。

## 分工

| 檢查什麼 | 由誰負責 |
| :--- | :--- |
| 一篇筆記內的排版、標題階層、範本殘留 | 本技能的 `lint_notes.py` |
| 筆記之間的關係：斷鏈、欄位詞彙、必備章節、章號與重號、章入口漏列 | `audit-obsidian-vault` |
| Mermaid 語法、配色與尺寸 | `draw-mermaid-diagrams` |
| 選配的全景畫布（`.canvas`） | `guard-obsidian-canvas` |

## 規則

- 不編內容：範本欄位缺資料時留著提示並維持 `status: seed`，或寫進「待確認事項」，不用範例文字充數。
- 圖用來表達關係，後面緊接一句結論；只有先後順序、沒有分支的內容用條列或表格。
- 內文只寫現況與原因，不寫哪天改了什麼；會變動的事實附查證日期。
- 知識庫的 `_templates/` 與內建範本不同時，先看差異是不是使用者刻意改的，問過才用 `--force` 覆寫。
- 改了本技能的腳本或範本，跑 `bash scripts/test.sh`。
