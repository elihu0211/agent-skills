# 接上文件結構檢查

`scripts/hook.py` 與 `scripts/check_docs.py` 只檢查機械性不變量（不做主觀的 Diátaxis 文體分類），規則見 [checks.md](checks.md#規則)。

## Agent 收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

hook 預設是 `--stop`：只在工作樹改過（含刪除）文件目錄或索引時檢查；`--check` 不看 git 直接檢查；`--files <路徑>…`（pre-commit 用）只在清單裡有文件目錄或索引時檢查。plain 模式的結束碼與 `check_docs.py` 相同。

## 專案設定

寫在 `.agents/structure-docs.json`，可用的鍵與範例見 [checks.md](checks.md#設定)。設定檔寫錯時，`check_docs.py` 以結束碼 `2` 停下，hook 改成提醒、不擋。

## CI

在 `pull_request` workflow 用 `--base` 指向目標分支；只比 `HEAD` 時，CI 看不到已提交的 ADR 改寫。比對需要歷史，checkout 要設 `fetch-depth: 0`（淺層 clone 找不到 merge-base 時以結束碼 `2` 停下）。

```yaml
# 前一步的 actions/checkout 加上 with: { fetch-depth: 0 }
- name: Docs check
  env:
    BASE_REF: ${{ github.base_ref }}
  run: uv run --quiet --no-project .agents/skills/structure-docs/scripts/check_docs.py --base "origin/$BASE_REF" --json
```
