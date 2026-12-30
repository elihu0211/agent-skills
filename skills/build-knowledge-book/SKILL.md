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

知識庫的 `AGENTS.md` 與稽核設定：它的資料夾分層、欄位詞彙與範本優先於本技能。再依任務選一條，指令路徑相對於本技能目錄：

- **只修排版**：跑 `uv run scripts/lint_notes.py <筆記或目錄> --all`，照 [references/style-and-lint.md](references/style-and-lint.md) 的規則修到通過。
- **放或同步範本**：讀 [references/templates.md](references/templates.md)，用 `uv run scripts/scaffold_book.py init-templates <知識庫>/_templates` 放，既有檔案不覆寫。已有範本時先跑同一支腳本的 `check-templates` 找出不同的檔，和 `assets/templates/` 的同名檔比對，問過才加 `--force` 全部覆寫。
- **開書或整理成書**：走下面步驟。

## 步驟

1. **放範本**：知識庫還沒有範本時，先照上一節放。
2. **排章**：先懂哪一章才看得懂下一章，就照那個順序排。已有散落筆記時，先列出每篇回答的問題，再分章；同一個問題只留一篇。把章名與順序給使用者確認後才建檔。
3. **建骨架**：`uv run scripts/scaffold_book.py scaffold-book <知識庫>/<分區>/<主題> --chapters "章一,章二" --with-glossary`，再從總入口連到主題 MOC。同一分區已有別的書時加 `--topic-order N`，N 是這本的次序。
4. **寫內容**：依 [references/templates.md](references/templates.md) 選範本、依 [references/style-and-lint.md](references/style-and-lint.md)〈寫作〉下筆，把 `%% 填：… %%` 逐一換成內容，用不到的章節刪掉。每寫一篇就在章入口的「筆記索引」加一列。寫完才把 `status` 從 `seed` 改掉。
5. **檢查**：三項都要通過。
   - 單篇排版：`uv run scripts/lint_notes.py <主題目錄> --all`
   - 連結、欄位、必備章節、章節順序與章入口漏列：用 `audit-obsidian-vault` 稽核整個知識庫，加上 `--strict`：欄位與章節順序的問題是警告，不加就不算失敗。還沒有稽核設定時，先以 `uv run scripts/scaffold_book.py audit-config <知識庫>` 產生與範本一致的設定，存成 `.obsidian-audit.json`。
   - 圖表：用 `draw-mermaid-diagrams` 的檢查；有全景畫布時用 `guard-obsidian-canvas` 檢查。
6. **看成品**：在 Obsidian 開啟主題 MOC 與一篇章入口，確認圖、表格與 Bases 都有內容。沒有 Obsidian 可用時，告訴使用者這一步還沒做。

## 規則

- 不編內容：範本欄位缺資料時留著提示並維持 `status: seed`，或寫進「待確認事項」，不用範例文字充數。
- 改了本技能的腳本或範本，跑 `bash scripts/test.sh`。
