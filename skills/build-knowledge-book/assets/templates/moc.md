---
type: moc
topics:
  - "[[Index]]"
layer: 專論
order: 0
status: active
updated: YYYY-MM-DD
aliases: []
tags: []
---

# 主題名稱

回到 [[Index]]。一句話說明本主題的知識邊界、核心控制迴圈或原則，以及它與相鄰專論的分工。

> [!abstract]- 全書閱讀路徑與全景畫布
> - **互動畫布**：[[<主題名> 全景架構.canvas|開啟全景互動架構畫布（Canvas）]]（依四平面視覺化全書脈絡）。
> - **快速入門路徑**：依「總論 → 主軸章節 → 實戰手冊」閱讀。

## 目錄

%% 由 .agents/book_nav.py 依各篇 order 產生；手寫的只有「—」後的說明 %%

- [[總論筆記]] — 一句說明（order 1–99）

## 架構總論

```mermaid
---
config:
  look: neo
  flowchart:
    curve: basis
    nodeSpacing: 28
    rankSpacing: 46
---
flowchart LR
  subgraph InputPlane["輸入與準備層"]
    direction TB
    A["階段一"]
  end
  subgraph CorePlane["核心處理層"]
    direction TB
    B["階段二"]
  end
  subgraph GovPlane["評估與治理層"]
    direction TB
    C["驗證與回饋"]
  end
  InputPlane --> CorePlane --> GovPlane
  GovPlane -.-> InputPlane
  style InputPlane fill:transparent,stroke:#2563EB,stroke-width:1.5px
  style CorePlane fill:transparent,stroke:#059669,stroke-width:1.5px
  style GovPlane fill:transparent,stroke:#D97706,stroke-width:1.5px
```

用一句文字重述全景架構的核心資料流與控制迴圈。

## 章節地圖

| 章 | 階段／核心職責 | 對應層 |
| :--- | :--- | :--- |
| 總論 | 全書控制模型與採用順序 | 控制層 |
| [[<主題名> 第一章總覽\|第一章]] | | |

## 本主題筆記（Bases）

```base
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

## 待確認事項

（目前無。）
