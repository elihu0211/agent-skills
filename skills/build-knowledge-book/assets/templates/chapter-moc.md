---
type: moc
topics:
  - "{{parent}}"
order: "{{order}}"
status: "{{draft_status}}"
updated: "{{date}}"
aliases: []
tags: []
---

# {{title}}

回到 {{parent}}。%% 填：本章回答什麼問題、讀之前要先懂哪一章。 %%

## 本章流程

```mermaid
---
config:
  look: neo
---
flowchart LR
  %% 填：換成本章的實際步驟或元件
  input["前一章交來什麼"] --> work["本章處理什麼"] --> output["交給下一章什麼"]
```

%% 填：一句話說出看圖要得到的結論。 %%

## 筆記索引

%% 填：每篇一列，依閱讀順序排。 %%

| 筆記 | 回答的問題 |
| :--- | :--- |

## 本章筆記

```base
filters:
  and:
    - 'list(topics).contains(this.file.asLink())'
properties:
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
    name: 本章筆記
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

%% 填：還沒查證或還沒決定的事；沒有就寫「無」。 %%
