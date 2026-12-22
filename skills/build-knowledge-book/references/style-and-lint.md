# 排版、寫作與檢查

## 目錄

- [排版](#排版)
- [寫作](#寫作)
- [檢查](#檢查)
- [自動檢查](#自動檢查)

## 排版

| 規則 | 錯誤寫法 | 正確寫法 | 為什麼 |
| :--- | :--- | :--- | :--- |
| `cjk-emphasis-delimiter` | `**子塊（child chunk）**小` | `**子塊**（child chunk）小` | 見下 |
| `cjk-emphasis-delimiter` | `**續期不等於輪替。**舊密文` | `**續期不等於輪替**。舊密文` | 見下 |
| `cjk-emphasis-delimiter` | ``**`stdio`**模式`` | ``**`stdio`** 模式`` | 反引號也算標點 |
| `unbalanced-emphasis` | `A12******89` | `` `A12******89` `` | 星號被當成粗體符號 |
| `table-unescaped-pipe` | 表格裡的別名連結，直線前沒有反斜線 | 直線前加反斜線 | 否則直線會切開儲存格 |
| `missing-blank-before-table` | 表格緊貼上一行文字 | 表格前空一行 | Obsidian 當成一般文字，GitHub 卻畫得出表格 |
| `raw-html-in-prose` | `第一行<br/>第二行` | 空一行分段 | HTML 標籤換個閱讀器就可能失效；表格儲存格裡可以用 |
| `heading-level-skip`、`multiple-h1`、`bold-in-heading` | H2 後面直接接 H4 | 逐級往下、一篇一個 H1、標題不加粗 | 大綱與連結靠標題階層 |
| `leftover-placeholder` | 留著 `{{parent}}` 或 `%% 填：… %%` | 填好或刪掉 | 草稿可以留提示，變數一律要代入 |

中文粗體露出星號，來自 [CommonMark 0.31.2 §6.2](https://spec.commonmark.org/0.31.2/#emphasis-and-strong-emphasis) 的定界符規則：

- 開頭的 `**` 後面緊接標點時，前面要是空白或標點。
- 結尾的 `**` 前面緊接標點時，後面要是空白或標點。

GitHub 照這個規則，Obsidian 即時預覽也會露出星號；Obsidian 閱讀檢視比較寬鬆，畫得出粗體（桌面版 1.15.1 實測，2026-12-22）。只看閱讀檢視會漏掉這個問題，所以交給腳本查。`~~刪除線~~` 在 GitHub 也受同樣限制；`==標記==` 是 Obsidian 自己的語法，只查有沒有成對。

## 寫作

- **一篇一個問題**：標題說得出內容；要分兩個部分才講得完時，考慮拆成兩篇。
- **關係用圖，比較用表**：圖後面緊接一句結論，看不到圖的人也讀得懂。同樣幾個欄位重複出現時改用表格。
- **指令放代碼區塊**：一行一條、貼上就能執行，不放進表格。用途寫在區塊後面，因為 zsh 互動模式預設不把 `#` 當註解，整塊貼上會出錯。
- **只寫現況與原因**：不寫「今天改了什麼」，歷程留給 git。會變動的事實附查證日期。
- **一件事只寫在一篇**：其他地方用連結。

## 檢查

```bash
uv run scripts/lint_notes.py <筆記或目錄> --all
```

不加旗標時查上表各項。選配的三項：

| 旗標 | 規則 | 查什麼 |
| :--- | :--- | :--- |
| `--check-architecture` | `mermaid-missing-conclusion` | Mermaid 圖後面緊接一句結論 |
| `--check-content` | `changelog-prose` | 「今天已修正」「本日把 X 改為 Y」這類工作日誌措辭；日期詞與動作要在同一個子句，「版本日」這類詞不算 |
| `--check-commands` | `shell-block-comment` | 指令區塊裡的 `#` 註解；以 shebang 開頭或定義函式的區塊視為腳本，`platforms` 沒有 macOS 的筆記也不查 |

`--all` 三項都開，`--json` 輸出結構化結果，`--include-templates` 連 `_templates/` 一起查。`.` 開頭的目錄、`node_modules` 與 `_assets` 不查。

## 自動檢查

`scripts/hook.py` 在編輯後檢查剛改的筆記，加 `--stop` 則在收尾時檢查工作樹改過的筆記，選配旗標與上表相同。

接線交給 `dispatch-skill-hooks`。本技能預設不啟用，因為它會檢查專案裡每一份 `.md`；要用的知識庫在 `.agents/dispatch-hooks.json` 開啟：

```json
{ "enable": ["build-knowledge-book"] }
```
