# 專案自己的檢查

在 `extra-checks` 指的目錄放 `.py` 模組，介面和技能附的檢查相同：

```python
"""每個庫都要有 README.md。"""   # 第一行是 --list 的說明
from lint.finding import Finding, Result, label

NAME = "readme"          # 不得和既有檢查重名
STAGE = "source"         # source 或 pdf
SCOPE = "library"        # library 逐庫（預設）；project 整個專案跑一次
HINT = "  補上 README.md。"


def run(root, args=None):
    res = Result(NAME, label(root))
    if not (root / "README.md").is_file():
        res.findings.append(Finding("缺 README.md", root))
    return res
```

`run` 的 `args` 是 `doclint` 解析好的命令列引數；技能附的檢查用不到，介面仍保留它。幾支檢查共用的函式放在同目錄、名稱以 `_` 開頭的模組（如 `_repos.py`），檢查以 `import _repos` 取用；`_` 開頭的不當檢查載入。

專案自己的檢查從 `lint.finding` 匯入共用的東西：

| 名稱 | 用途 |
| --- | --- |
| `Finding`、`Result`、`label` | 違規、結果與輸出用的庫名 |
| `read_text`、`frontmatter` | 讀檔（非法 UTF-8 丟 `Blocked`）與讀 frontmatter |
| `sources`、`markdown_sources` | 庫裡的 `.qmd`，與 `.qmd`＋`.md` |
| `library_root`、`libraries_in`、`nearest_library`、`declares_library`、`is_entry` | 找庫與判定庫的規則 |
| `project_root`、`project_config`、`config` | 專案根、專案層設定、庫的設定 |
| `pdf_for` | 來源對應的 PDF 位置 |
| `Blocked`、`ConfigError` | 跑不起來、設定讀不懂（都回 2） |
| `LIBRARY_MARK`、`NON_CONTENT_DIRS` | 庫設定檔的慣用名稱與預設的非內容目錄 |

檢查丟出 `Blocked`、`ConfigError` 或任何例外都回 2，不會冒充內容違規。模組缺 `NAME`、`STAGE`、`HINT`、`run`，或名稱重複時，整個 `doclint` 都會停下。
