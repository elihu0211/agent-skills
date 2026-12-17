# 七套模板、骨架與 Bases 多視圖規格

## 目錄

- [模板與 Diátaxis 對應](#模板與-diátaxis-對應)
- [強制正文骨架與尾段順序](#強制正文骨架與尾段順序)
- [多視圖 Obsidian Bases 語法範本](#多視圖-obsidian-bases-語法範本)
- [寫作反模式對照](#寫作反模式對照)

## 模板與 Diátaxis 對應

所有模板存放於技能的 `assets/templates/`，可由 `scaffold_book.py init-templates` 一鍵部署：

| 知識形狀／讀者需求 | `type` | 模板 | 圖／表／散文比重 |
| :--- | :--- | :--- | :--- |
| 瀏覽全書結構與閱讀順序 | `moc` | `moc.md` | 閱讀路徑 Callout ＋ 四平面 `flowchart LR` ＋ 章節地圖表 ＋ 三視圖 Bases |
| 了解單章範圍、輸入與輸出 | `moc` | `chapter-moc.md` | 不變量 Callout ＋ 章架構圖 ＋ `## 筆記索引` 表 ＋ 章內 Bases |
| 理解原理、架構設計與方案取捨 | `concept` | `concept.md` | 結構／時序／狀態／ER 圖優先 ＋ 比較表 ＋ 散文只寫「為什麼」 |
| 依步驟部署、設定或排查異常 | `guide` | `guide.md` | 操作決策流程圖 ＋ 指令代碼區塊（區塊後條列說明）＋ DITA＋KCS 四欄（症狀／環境／根因／解法） |
| 查詢客觀規格、欄位或技能分工 | `reference` | `reference.md` | 關聯圖輔助 ＋ 中性完整表格（不夾個人議論） |
| 快速核對全書名詞與固定譯名 | `reference` | `glossary.md` | 跨階段關聯圖 ＋ 中文譯名取捨表 ＋ 分章術語表 |
| 記錄真實異常、影響與防呆改進 | `postmortem` | `postmortem.md` | 傳播時序圖 ＋ 根因表 ＋ 預防／偵測對策表（不歸咎個人） |

## 強制正文骨架與尾段順序

```markdown
---
type: concept
topics:
  - "[[主題或章入口名稱]]"
order: 101
status: evergreen
updated: YYYY-MM-DD
aliases: []
tags: []
---

# 筆記檔名（必須與 H1 完全一致）

回到 [[topics[0]]]。一句話定義問題與位置。

%% 若為成書主題，book_nav 會自動插入在此下方，勿把 Callout 插到首段上面 %%

> [!abstract] 核心不變量（選用）

## 正文章節（以圖、表為主）

## 查證補記（YYYY-MM-DD）（可選）

## 待確認事項

（目前無。）

## 參考來源（可選）
```

結尾順序若把 `## 參考來源` 放到 `## 待確認事項` 之前，或漏寫 `## 待確認事項`，知識庫嚴格稽核會以 `tail_sections`／`required_sections` 擋下。

## 多視圖 Obsidian Bases 語法範本

主題總入口（`moc.md`）建議使用三視圖儀表板（在 `properties:` 下對筆記欄位加 `note.`、對公式加 `formula.`，`direction` 一律大寫 `ASC` 或 `DESC`）：

```yaml
filters:
  and:
    - 'file.inFolder(this.file.folder)'
    - 'file.name != this.file.name'
    - 'file.ext == "md"'
formulas:
  chapter: 'if(order < 100, "00 總論", "第 " + (order / 100).floor().toString() + " 章")'
properties:
  formula.chapter:
    displayName: 章節
  note.topics:
    displayName: 所屬章
  note.type:
    displayName: 類型
  note.status:
    displayName: 狀態
  note.updated:
    displayName: 更新時間
views:
  - type: table
    name: "依章節分組"
    groupBy:
      property: formula.chapter
      direction: ASC
    sort:
      - property: note.order
        direction: ASC
    order:
      - file.name
      - note.type
      - note.status
      - note.updated
  - type: table
    name: "全書閱讀順序"
    sort:
      - property: note.order
        direction: ASC
    order:
      - file.name
      - formula.chapter
      - note.topics
      - note.type
      - note.status
      - note.updated
  - type: cards
    name: "章節入口卡片"
    filters: 'type == "moc"'
    sort:
      - property: note.order
        direction: ASC
    order:
      - file.name
      - formula.chapter
      - note.status
      - note.updated
```

章節入口（`chapter-moc.md`）改以 `'list(topics).contains(this.file.asLink())'` 篩選直屬子節，避免混入內文偶然連結到該章的其他筆記。

## 寫作反模式對照

| 反模式 | 問題 | 修正做法 |
| :--- | :--- | :--- |
| 用純散文條列 5 個元件各自有哪 4 個參數 | 難以平行掃描比較 | 改寫為 4 欄屬性表，必要時補一張關係圖 |
| 圖表只貼著看卻沒有任何文字說明 | 閱讀與無障礙檢索無法只靠文字理解 | 每張圖下方緊接一句重述關鍵結論的文字 |
| 記錄「幾月幾日改了哪裡、修好幾個問題」 | 知識隨時間腐敗成過時工作日誌 | 只寫目前架構與背後取捨原因，歷史留給 git |
| 在筆記之間重複複製同一份技能或工具安裝指令 | 一處修改導致多處漂移 | 遵循 Single Source of Truth，只在一篇擁有完整說明，其餘留 `[[短名]]` 連結 |
