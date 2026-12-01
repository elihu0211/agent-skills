# 文件檢查

`doclint.py` 是唯一的入口：`uv run scripts/doclint.py [路徑…] [--stage source|pdf|all] [--only 名稱,…] [--json] [--list]`。

- **對象**：每個路徑都往上找到所屬的文件庫，再整庫檢查。跨檔的檢查（連結、章節引用、文獻鍵、浮動體）不會因為只給一份檔案而漏看別份。給的目錄不屬於任何庫時（如專案根），就檢查它底下的全部文件庫。給的路徑有些已刪除（hook 的檔案清單常見）時只略過那幾個；全部都不存在才算路徑打錯，回結束碼 2。收在隱藏或非內容目錄裡的另一個 Quarto 專案（如技能附的範本）不算在內：直接給它的路徑（hook 的檔案清單）會略過並在 stderr 說明，要檢查它就到那個目錄裡執行。判斷以目前工作目錄所在的專案為準，所以在隱藏目錄下的 worktree 裡工作照常檢查。
- **預設只跑來源層**（`--stage source`）：不需要 PDF，適合 push 前跑。`--stage pdf` 讀編好的 PDF。
- **結束碼**：0 通過｜1 內容違規｜2 跑不起來，例如路徑或設定錯、PDF 沒產出或比來源舊、缺外部工具、檢查本身出錯。`--json` 列出每個結果的 `check`、`library`、`ok`、`blocked`、`skipped` 與 `findings`（含檔案與行號）。

## 檢查一覽

| 名稱 | 層 | 守什麼 | 前提（不成立就略過） |
| --- | --- | --- | --- |
| `links` | source | Markdown 連結、include 與 `\href` 的相對路徑指向存在的檔案；展示用路徑（`\texttt{}`、行內程式碼裡的 `.qmd`／`.md`）可相對任一上層或文件庫；連結文字等於目標 `title`（可省略開頭短代號）；`§N` 是目標實有的節 | 無 |
| `forbidden-chars` | source | xelatex＋中文字型印不出的字元（○、圓圈數字） | 無 |
| `punctuation` | source | 中文字後緊接的 `, ; : (` 用全形；`.md` 的程式碼不算 | 無 |
| `section-numbering` | source | `## N.` 連續不重複、順序正確；`\ref`／`@sec-` 錨點存在；散文 `§N` 與短代號 `\texttt{03-05} §4` 指到實有的節（短代號可跨庫） | 無 |
| `table-columns` | source | 文字欄用 `X`、`p{}` 換掉、`\hsize` 係數配平、l/c/r 欄總寬有上限 | 無 |
| `table-template` | source | 表格型別、標題位置與跨頁機制合模板 | 無 |
| `tikz-layout` | source | 每張圖掛 `diagram/layout`，不寫 `at (1.2,3)` 這類數值絕對座標 | 無 |
| `mermaid` | source | Mermaid 圖支援深淺色、不寫死色碼 | 無 |
| `citations` | source | `[@key]` 都在書目檔；不手寫作者年份；raw LaTeX 區塊裡的引用不會被處理 | 庫繼承到 `bibliography` |
| `doc-type` | source | frontmatter `type` 是庫宣告的詞彙；`paper-type` 的文件要有文獻與編號章節；`_` 開頭的片段不驗 | 庫宣告了 `types` |
| `layout` | pdf | 表格欄被壓成一兩字寬、內容印到紙外 | 引擎是 xelatex |
| `float-adjacency` | pdf | 沒有交叉引用的圖表和導入它的段落在同一頁 | 引擎是 xelatex |

不適用的檢查寫進該庫的 `doc-lint.skip`。`skip` 裡寫了不存在的檢查名稱，回結束碼 2，不會默默忽略。

## 產物層怎麼找 PDF

PDF 的位置是 `project.output-dir`（沒寫就在來源旁）加上來源相對專案根的路徑；frontmatter 的 `output-file` 會改檔名。名稱以 `_` 開頭的片段不會單獨編譯，它的內容出現在 include 它的文件裡。沒人 include 的片段回 2，因為沒有 PDF 可驗。PDF 沒產出或比來源舊時也回 2：拿過期的產物驗，全綠也不算數。

## 設定

| 位置 | 鍵 | 意思 |
| --- | --- | --- |
| 文件庫 `_metadata.yml` 的 `doc-lint` | `types`、`paper-type`、`skip` | 文體詞彙、須有文獻的文體、略過的檢查 |
| 專案 `_quarto.yml` 的 `doc-lint` | `extra-checks` | 專案自己的檢查模組目錄 |
| | `link-ignore` | 連結例外清單檔：一行一個目標，結尾 `/` 的是前綴，`#` 起是註解 |
| | `exclude-dirs` | 再加的非內容目錄名稱（預設已有 `references`、`assets`、`_assets`、`scripts`、`_output` 與各種快取） |
| | `short-code` | 文件短代號的正規表示式，預設 `\d{2}-(?:\d{2}|A\d)` |
| 專案 `_quarto.yml` 或文件庫 `_metadata.yml` 的 `doc-lint` | `thresholds` | 覆寫檢查門檻（見下節）；文件庫的蓋過專案的 |

設定以 YAML 讀取。寫了未知的鍵、型別錯、或同一層有重複的鍵，都回 2，不猜測。

## 門檻

各檢查的判定門檻（表格欄寬上限、字級換算比例、tabularx 列數上限、文獻至少幾處、壓扁的判定、浮動體指紋長度與頁差）
寫在技能的 `scripts/lint/thresholds.yml`，每個值的校準理由寫在同一份檔案裡，程式碼不寫死數字。預設值以 13pt 字級、A4
公文版心校準；字級或版心不同的庫在自己的 `_metadata.yml` 覆寫，整個專案都不同時寫在 `_quarto.yml`：

```yaml
doc-lint:
  thresholds:
    table-columns:
      bare-columns-max: 52        # 12pt、版心較寬：l/c/r 欄放得下更多字
      font-size-ratio:
        small: 0.92               # 對照表逐鍵合併，沒寫的沿用預設
```

- 只能覆寫預設檔列出的檢查與鍵，型別要相同；寫錯鍵名或型別回 2，不默默沿用預設。
- 門檻是校準值，不是放行違規的開關：違規先改內容；只有版心或字級不同、預設值確實不適用時才覆寫，並在同一行註解寫理由。`bibliography` 與 `pdf-engine` 是 Quarto 自己的鍵，依 Quarto 的規則從上層繼承，近的優先。

## 專案自己的檢查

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

幾支檢查共用的函式放在同目錄、名稱以 `_` 開頭的模組（如 `_repos.py`），檢查以 `import _repos` 取用；`_` 開頭的不當檢查載入。

`lint.finding` 提供找庫、讀檔（`read_text`：遇到非法 UTF-8 回 2）、`sources`／`markdown_sources`、`frontmatter`、`config`、`pdf_for` 等共用函式。檢查丟出 `Blocked` 或任何例外都回 2，不會冒充內容違規。模組缺 `NAME`、`STAGE`、`HINT`、`run`，或名稱重複時，整個 `doclint` 都會停下。
