---
type: moc
topics:
  - "[[主題名稱]]"
order: 100
status: active
updated: YYYY-MM-DD
aliases:
  - Chapter English Name
tags: []
---

# 主題名稱 章名總覽

回到 [[主題名稱]]。說明本章在全書資料流或知識依賴中的位置、負責解決的問題，以及與前後章節的交接介面。

> [!abstract] 本章輸入、輸出與核心不變量
> - **輸入**：前一章或外部來源提供的事實／資料格式。
> - **輸出**：交給下一章的標準化產物或決策結果。
> - **核心不變量**：本章必須守住的一至兩條硬性邊界。

## 本章架構流程

```mermaid
---
config:
  look: neo
---
flowchart LR
  IN["本章輸入"] --> P1["第一節核心步驟"] --> P2["第二節核心步驟"] --> OUT["交給下一章"]
```

用一句文字重述本章內部流程與輸出介面。

## 筆記索引

| 主題 | 對應職責 | 筆記 |
| :--- | :--- | :--- |
| 概念或流程一 | | [[第一節筆記名稱]]：一句話摘要 |
| 實作或指南二 | | [[第二節筆記名稱]]：一句話摘要 |

## 本章筆記（Bases）

```base
filters:
  and:
    - 'list(topics).contains(this.file.asLink())'
properties:
  note.order:
    displayName: 節序
  note.type:
    displayName: 類型
  note.status:
    displayName: 狀態
  note.updated:
    displayName: 更新時間
views:
  - type: table
    name: "本章所有節"
    sort:
      - property: note.order
        direction: ASC
    order:
      - note.order
      - file.name
      - note.type
      - note.status
      - note.updated
```

## 待確認事項

（目前無。）
