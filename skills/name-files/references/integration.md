# 接上檔名檢查

## 編輯時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

只擋新建檔案：`--guard` 只檢查尚不存在的路徑（除非加 `--strict-existing`），編輯既有的歷史遺留檔名不會被打斷。`--check`（編輯後）新舊檔案都查；`--files`（pre-commit、命令列）也一律連既有檔一起查。

## 專案例外

`.agents/name-files.json` 追加到技能內建的 `assets/naming-rules.json`：

```json
{
  "allow_names": ["LegacyDoc.md"],
  "ignore_globs": ["fixtures/**"],
  "ignore_dirs": ["vendor"],
  "max_path_length": 180
}
```

`allow_names` 追加工具規定名稱、`ignore_dirs` 追加略過的目錄名稱（任何深度）、`ignore_globs` 以相對專案根的路徑或檔名比對、`max_path_length` 取代預設的路徑長度上限。只接受這四個鍵；JSON 格式錯誤、鍵名打錯或型別不對時，`lint_names.py` 以結束碼 `2` 停下，hook 改成提醒、不擋。

## pre-commit 與 CI

```yaml
repos:
  - repo: local
    hooks:
      - id: name-files-lint
        name: 可攜式檔名檢查
        entry: uv run --quiet --no-project .agents/skills/name-files/scripts/lint_names.py
        language: system
        pass_filenames: true
```

全域安裝（技能只在家目錄）時，pre-commit 不經過 shell、不展開 `$HOME`，`entry` 改由 Python 展開家目錄：

```yaml
        entry: 'uv run --quiet --no-project --python ">=3.11" python -c "import os, runpy; runpy.run_path(os.path.expanduser(''~/.agents/skills/name-files/scripts/lint_names.py''), run_name=''__main__'')"'
```

結束碼（`lint_names.py` 與 `hook.py --adapter plain --files` 相同）：`0` 通過、`1` 有問題、`2` 輸入或設定錯誤。
