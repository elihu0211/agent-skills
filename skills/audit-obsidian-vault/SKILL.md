---
name: audit-obsidian-vault
description: "唯讀稽核 Obsidian 知識庫：斷鏈、孤兒筆記、讀不出來的 frontmatter、撞名的 aliases、缺少的章首或主題首頁、空白的 Bases 表格。用於健檢或修復知識庫，搬移筆記或資料夾改名後連結失效，Bases 表格整張空白或屬性不見了，檢查每一章缺哪些檔案，或程式碼區塊裡的 `[[ ]]` 被誤報成斷鏈時。"
license: MIT
compatibility: 需要 uv（pyyaml 由腳本的 PEP 723 宣告安裝）。稽核腳本唯讀；收尾檢查與人工搬移修復時需要 git。
metadata:
  author: elihu0211
---

# 稽核 Obsidian 知識庫

檢查知識庫的跨筆記連結、屬性與結構。腳本唯讀，修復由你依下方順序動手。單篇排版與成書範本交給 `build-obsidian-book`；`.canvas` 幾何壓疊交給 `guard-obsidian-canvas`。

## 選版面

| 版面 | 知識庫長相 |
|---|---|
| `template`（預設） | 每個主題一個資料夾，內有主題首頁、總論與各章資料夾 |
| `graph` | 筆記平放在 `<分區>/<主題>/`，檔名全庫唯一，以 `topics` 屬性連到 MOC，清單用 Bases |

設定檔已寫 `layout` 就照它。沒有設定檔時看資料夾：有 `topics` 屬性與 `type: moc` 的是 `graph`。兩種都不像時先問使用者，不要硬套而報出整庫的結構錯誤。

主題首頁、總論、章首與總入口的檔名、欄位詞彙、章號步長都在 `.obsidian-audit.json` 或 `.agents/audit.json` 宣告，各鍵與範例見 [references/config.md](references/config.md)。

## 執行

```bash
uv run scripts/audit.py <知識庫路徑>
```

路徑相對於本技能目錄，`--help` 列出全部旗標。常用的有：

- `--strict`：警告也算失敗。
- `--json`：完整的結構化結果，每筆有 `rule`、`file`、`line`、`message`、`level`；要逐筆處理或統計時用它，文字輸出每類只列 20 筆。
- `--layout template|graph`：這次改用指定版面。

結束碼：`0` 通過；`1` 有錯誤（加 `--strict` 時含警告）；`2` 用法或環境錯誤，先修設定或路徑，不是知識庫有問題。

每條規則查什麼、屬於錯誤或警告，以及連結、屬性、Bases 照 Obsidian 哪個行為判定，見 [references/rules.md](references/rules.md)。要在收尾或 `pre-commit` 自動檢查，依 [references/integration.md](references/integration.md) 接線。

## 修復順序

前一步會改變後一步的結果，每步做完重跑一次。

1. **讀不出來的內容**：`unreadable`、`bad-yaml`、`unclosed-block`。屬性讀不出來，或後半篇被當成程式碼時，後面的規則都不準。
2. **檔名與結構**：補齊缺的首頁與章首，處理重複或禁用的檔名。搬移用 `git mv`，並與大幅改寫分成不同的 commit：git 靠內容相似度認出改名，同一個 commit 又搬又改寫，歷史可能接不上。
3. **連結與 Bases**：把指向舊名稱的 `[[wikilink]]` 改到新位置，修正 `base-error`。
4. **圖譜與欄位**：補 `topics`、`updated` 與必填欄位，撞名的別名改成唯一。
5. **正文與順序**：H1、首段、必備章節與結尾順序。順序值重號或超出章號區間時順延同章後面的筆記，不改章入口。

## 規則

- 不為了讓報告通過而刪筆記、清空欄位或把資料夾加進 `ignored_dirs`；缺的內容問使用者或標成待補。
- 孤兒看的是有沒有筆記連到它：從相關筆記加一個指向它的連結。在孤兒自己身上加連結不會消除。
- 目標不存在的連結先找是不是改名或搬走；確定沒有這篇，才改成純文字或新增筆記。
- 錯誤為 0 才算修好；警告逐項修正，或向使用者說明保留的理由。
- 改了本技能的腳本，跑 `bash scripts/test.sh`。
