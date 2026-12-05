---
name: maintain-agent-context
description: >-
  決定 agent 指示寫進哪個檔並維護這些檔：預設只用與廠商無關的 AGENTS.md、不建 CLAUDE.md 或 CLAUDE.local.md，個人偏好放 ~/.claude/CLAUDE.md，已安裝的技能改來源、不改副本。
  用於要把建置方式、檢查指令或專案規範寫進 CLAUDE.md、AGENTS.md、.cursorrules 或 .cursor/rules，新增、搬移或整理這些指示檔，或修正 .agents/skills 下已安裝的技能（含錯字；skills-lock.json 登記的技能要改來源）時。
license: MIT
compatibility: 需要 uv（腳本只用 Python 3.11 以上的標準函式庫）；選用 npx skills 管理已安裝技能。
metadata:
  author: elihu0211
---

# 維護 agent 脈絡

以與廠商無關的 `AGENTS.md` 作為單一來源，並透過 [`scripts/guard.py`](scripts/guard.py)／[`scripts/hook.py`](scripts/hook.py) 自動阻止廠商設定分裂或誤改已安裝的技能副本。

## 參考文件

- 技能規格：[Agent Skills 規格](https://agentskills.io/specification)。
- 各 harness（Claude Code、Cursor、Gemini CLI、Codex、Copilot、Antigravity）對照表與軟連結規則：[references/harnesses.md](references/harnesses.md)。
- 在編輯器或 CI 中啟用自動攔截：[references/integration.md](references/integration.md)。

## 規則

1. **`AGENTS.md` 是單一基準，預設不建專屬檔。** 專案共用的建置、測試、規範與子目錄覆寫都寫在根目錄或巢狀 `AGENTS.md`；任何其他規則或技能只連結它，不複製內容。
2. **避免蓋過 `AGENTS.md` 與舊制設定。** 工作目錄或上層有 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md` 時，Claude Code 就不讀 `AGENTS.md`；`.cursorrules` 則是 Cursor 的舊制。確有必要才寫廠商專屬檔（如帶 `globs:` 且 `alwaysApply: false` 的 `.cursor/rules/*.mdc`，或第一行只寫匯入 `AGENTS.md` 的 `@路徑` 的轉接檔）。各工具的行為與來源見 [references/harnesses.md](references/harnesses.md)。
3. **個人覆寫不入庫**，改放使用者自己的設定目錄（如 `~/.claude/CLAUDE.md`、`.claude/settings.local.json`、`~/.codex/AGENTS.md` 或 `~/.gemini/`）。
4. **技能實檔只存在 `.agents/skills/<name>/`**；若工具僅掃 `.claude/skills/` 等特定路徑，改建「逐技能」軟連結（`.claude/skills/<name>` → `../../.agents/skills/<name>`），不整體連結 `skills/` 目錄。
5. **共用技能預設全域安裝，改來源不改副本。** 單人本機用 `npx skills add <來源> --skill <name> -g -y`；僅團隊共用或雲端環境無法讀全域目錄時才裝進 `.agents/skills/` 並以 `skills-lock.json` 追蹤來源。列於 `skills-lock.json` 的副本必須回 `source` 修改再更新。
6. **合併技能更新前審 diff**：技能以 agent 的完整權限執行；更新 pipeline 只開 PR／MR，不直接推上預設主幹。

## 內容該放哪裡

| 內容 | 去處 |
|------|------|
| 確切的安裝／測試／lint 指令 | `AGENTS.md` 的指令區 |
| 該 repo 專屬的流程 | 該 repo 的 `.agents/skills/` 技能 |
| 跨 repo 重用的流程 | 共用技能 repo 的技能，用 `npx skills add` 安裝 |
| 路徑限定的工具專屬指引 | `.cursor/rules/*.mdc`（`alwaysApply: false`）或對應工具的局部指引檔 |
| 套件層級的覆寫 | 該套件旁的巢狀 `AGENTS.md` |
| 個人覆寫（不入庫） | 各工具全域設定或 `.claude/settings.local.json` |

## 技能檢核

- 目錄名 == frontmatter `name`；`description` 寫明做什麼 + 何時用，關鍵用途與觸發詞放前段（規格上限 1,024 字）。
- `SKILL.md` 控制在 500 行內；細節放 `references/`（只連一層，超過 100 行加目錄）、可執行的放 `scripts/`、範本放 `assets/`。
- 腳本要能在 agent 的非互動 shell 執行：不開提示、有 `--help`、失敗時 stderr 說明原因、輸出長度可控（`--limit`）、需要解析時提供 `--json`。
- 連結權威來源（`AGENTS.md`、官方文件），不複製會漂移的事實。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
