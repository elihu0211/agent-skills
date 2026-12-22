"""Obsidian 知識庫稽核的內部模組；命令列入口是上一層的 `audit.py`。

- `config`：設定檔的鍵、型別與預設值
- `finding`：稽核結果的資料格式
- `properties`：照 Obsidian 讀 frontmatter 與判定屬性型別
- `vault`：掃描知識庫、解析連結目標
- `links`、`bases`、`notes`：斷鏈與沒收尾的區塊、Bases 語法、欄位與正文骨架
- `template`、`graph`：兩種版面各自的規則
- `report`：規則一覽與文字報告
"""
