# 檢查項目與設定

## 指令

```bash
uv run <技能目錄>/scripts/lint_names.py [路徑 ...] [--root 專案根] [--limit N] [--json]
```

相對路徑以 `--root` 為基準（預設目前目錄），回報的路徑也相對於它。目錄的問題報在目錄路徑上，只報一次。

問題逐筆印到 stdout；`--limit` 只截斷文字（預設 50，`0` 為全部）。`--json` 列出全部：`{"ok", "count", "findings": [{"rule", "file", "line", "message"}]}`。

結束碼：`0` 無問題；`1` 有問題；`2` 用法或環境錯誤（路徑不存在、設定檔有錯）。

## 規則

| 規則 | 查什麼 | 工具規定的名稱 | 原始碼 |
| :--- | :--- | :--- | :--- |
| `not-kebab-case` | 大寫、底線或其他符號；`.tar.gz` 這類多段副檔名逐段查 | 不查 | 不查 |
| `version-word` | 結尾是 `final`、`copy`、`old`、`bak` 或 `v` 加數字；只看結尾，`copy-editing-guide` 不算 | 完整名稱不查 | 不查 |
| `whitespace`、`non-ascii` | 空白、ASCII 以外的字元 | 不查 | 查 |
| `windows-reserved` | 裝置名稱，加副檔名也算 | 不查 | 查 |
| `windows-char`、`windows-trailing` | `< > : " / \ \| ? *` 與控制字元；結尾是空白或句點 | 不查 | 查 |
| `case-collision` | 同目錄有只差大小寫的名稱 | 查 | 查 |
| `path-too-long` | 相對路徑超過上限 | 查 | 查 |

- 目錄裡（含子目錄）有原始碼時，目錄名稱可用 `snake_case`。
- 工具規定的名稱可以是整個檔名，也可以是以 `.` 分隔的其中一段：清單裡有 `Dockerfile`，`Dockerfile.dev` 與 `test.Dockerfile` 就通過；其餘各段照查，`README.old.md` 與 `Dockerfile.final` 仍是 `version-word`。
- `.` 開頭的檔案與目錄是工具設定，不查。`ignore_dirs` 裡的目錄也不查，直接指定裡面的檔案也一樣。

## 設定

內建資料在 [`../assets/naming-rules.json`](../assets/naming-rules.json)。專案用 `.agents/name-files.json` 追加，每個鍵都可省略；鍵名或型別不對時停下，不套用預設值。

| 鍵 | 作用 |
| :--- | :--- |
| `allow_names` | 追加工具規定的名稱（整個檔名，或以 `.` 分隔的一段） |
| `language_exts` | 追加依語言慣例命名的副檔名，以 `.` 開頭 |
| `ignore_dirs` | 追加要略過的目錄名稱，任何深度都算 |
| `ignore_globs` | 略過符合樣式的路徑或檔名，相對於專案根，區分大小寫 |
| `max_path_length` | 取代路徑長度上限；預設 200，因為 Windows 的 260 字元還要算進 clone 的位置 |

```json
{
  "allow_names": ["Pulumi.yaml"],
  "language_exts": [".graphqls"],
  "ignore_globs": ["fixtures/**"]
}
```
