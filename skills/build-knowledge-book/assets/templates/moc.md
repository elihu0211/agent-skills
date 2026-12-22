---
type: moc
topics:
  - "{{parent}}"
layer: "{{layer}}"
order: "{{order}}"
status: "{{draft_status}}"
updated: "{{date}}"
aliases: []
tags: []
---

# {{title}}

回到 {{parent}}。%% 填：一句話說明本主題涵蓋什麼、不涵蓋什麼。 %%

## 全貌

```mermaid
---
config:
  look: neo
---
flowchart LR
  %% 填：換成本主題的主要部分與實際關係
  source["從哪裡來"] --> topic["本主題處理什麼"] --> result["交出什麼"]
```

%% 填：一句話說出看圖要得到的結論。 %%

## 目錄

| 章 | 回答的問題 |
| :--- | :--- |
{{chapter_rows}}

## 全部筆記

```base
filters:
  and:
    - 'file.inFolder(this.file.folder)'
    - 'file.name != this.file.name'
    - 'file.ext == "md"'
formulas:
  chapter: 'if(order < {{chapter_step}}, "總論", "第 " + (order / {{chapter_step}}).floor().toString() + " 章")'
properties:
  formula.chapter:
    displayName: 章
  note.order:
    displayName: 順序
  note.type:
    displayName: 類型
  note.status:
    displayName: 狀態
  note.updated:
    displayName: 更新日期
views:
  - type: table
    name: 依章分組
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
    name: 待完成
    filters: 'status == "{{draft_status}}"'
    sort:
      - property: note.order
        direction: ASC
    order:
      - note.order
      - file.name
      - note.updated
```

## 待確認事項

%% 填：還沒查證或還沒決定的事；沒有就寫「無」。 %%
