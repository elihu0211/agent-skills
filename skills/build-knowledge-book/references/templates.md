# 範本、命名與編號

## 目錄

- [選範本](#選範本)
- [範本裡的變數與提示](#範本裡的變數與提示)
- [命名與編號](#命名與編號)
- [改成知識庫自己的慣例](#改成知識庫自己的慣例)
- [Bases 視圖](#bases-視圖)

## 選範本

先問讀者這時要什麼，再選範本。前四類對應 [Diátaxis](https://diataxis.fr/) 的分類（2026-12-22 核對）；書用不到教學（tutorial），需要時另寫一篇由你帶著做的課程。

| 讀者要什麼 | 範本 | `type` | 寫什麼、不寫什麼 |
| :--- | :--- | :--- | :--- |
| 完成一件事 | `guide.md` | `guide` | 操作指南（how-to）：給已有基礎的人，只寫動作與確認方法；不講原理 |
| 查一個事實 | `reference.md` | `reference` | 參考：中立描述，結構跟著對象本身走；不寫步驟與意見 |
| 查一個詞 | `glossary.md` | `reference` | 參考的一種：每個術語一句定義，完整說明用連結 |
| 弄懂為什麼 | `concept.md` | `concept` | 說明（explanation）：背景、原因與取捨，可以有觀點；不寫步驟 |
| 從頭讀、找一章 | `moc.md`、`chapter-moc.md` | `moc` | 導覽，Diátaxis 之外的延伸：範圍、順序與連結；不重寫筆記內容 |
| 知道出過什麼事 | `postmortem.md` | `postmortem` | 事件紀錄，也是延伸：欄位取自 Google SRE 的[事後檢討範例](https://sre.google/sre-book/example-postmortem/)；對事不對人 |

一篇同時想做兩件事時拆成兩篇，用連結相接。`guide.md` 的故障排除表分開寫症狀、發生條件、原因與解法，因為同一個症狀常有不同成因，讀者要靠條件對上自己的情況。

## 範本裡的變數與提示

- `{{title}}`、`{{date}}` 是 Obsidian 核心外掛 Templates 的內建變數，在 app 裡插入範本時自動代入（[說明](https://obsidian.md/help/plugins/templates)，2026-12-22 核對）。
- `{{parent}}`、`{{order}}`、`{{layer}}`、`{{chapter_rows}}` 由 `scaffold-book` 代入；在 app 裡手動插入範本時自己填。沒代入的變數會被 `lint_notes.py` 擋下。
- `%% 填：… %%` 是給作者的提示，閱讀檢視不顯示。`status` 還是 `seed` 的草稿可以留著，其他狀態留著就會被擋下。

每份範本都以「待確認事項」收尾，有外部來源的再加「參考來源」，讀者固定在最後面找得到還不確定的事。

## 命名與編號

| 對象 | 檔名 | `order` |
| :--- | :--- | :--- |
| 主題 MOC | `<主題>.md` | 主題之間的順序 |
| 總論筆記，掛在主題 MOC 下 | 說得出內容的短名 | `1`–`99` |
| 第 N 章入口 | `<主題> <章名>總覽.md` | `N×100` |
| 第 N 章的筆記 | 說得出內容的短名 | `N×100+1` 起，最多 99 篇 |
| 術語章，排最後 | `<主題> 術語.md` | 最後一章的下一個百位 |

`topics` 第一項指向所屬的入口，內文第一個連結也指向它。在中間插入筆記時，順延同章後面的 `order`，不改章入口的號碼。

## 改成知識庫自己的慣例

在知識庫放 `.agents/knowledge-book.json`，只寫要改的鍵；預設值在技能的 `assets/book.json`：

| 鍵 | 預設 | 作用 |
| :--- | :--- | :--- |
| `index` | `Index` | 總入口的筆記名 |
| `layer` | `專論` | 主題 MOC 的 `layer` |
| `draft_status` | `seed` | 代表草稿的 `status` 值 |
| `chapter_step` | `100` | 兩章之間的編號間隔 |
| `chapter_name` | `{topic} {chapter}總覽` | 章入口的檔名 |
| `glossary_name` | `{topic} 術語` | 術語章的檔名 |

```json
{
  "index": "Home",
  "chapter_name": "{topic} - {chapter}"
}
```

改完重跑 `init-templates --force` 與 `audit-config`，範本與稽核設定才會一起更新。

## Bases 視圖

- 主題 MOC 有兩個視圖：「依章分組」用 `order` 算出章號，「待完成」只列草稿。
- 章入口用 `list(topics).contains(this.file.asLink())` 找出把這一章寫進 `topics` 的筆記，不會混入只是在內文提到這一章的筆記。
- 視圖的 `order` 是顯示哪些欄位，資料列的順序寫在 `sort`。
- Bases 的查詢結果不是連結，圖譜與反向連結都看不到，所以章入口仍要在「筆記索引」逐篇列出。
