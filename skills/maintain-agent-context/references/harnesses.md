# 各 Agent Harness 指示檔與技能路徑對照

以下記錄各 harness 讀取指示檔與技能目錄的現行行為（核心原則見 [`../SKILL.md`](../SKILL.md)）。

## 指示檔與個人設定

| Harness | 專案共用基準 | 套件／目錄覆寫 | 個人覆寫（不入庫） | 專案專屬機制／備註 |
|---------|--------------|----------------|--------------------|--------------------|
| **所有支援開放標準的 harness** | `AGENTS.md` | 子目錄 `AGENTS.md` | 視工具個人設定 | 優先於特定廠商檔；唯一事實來源 |
| **Claude Code** | 預設自動讀 `AGENTS.md`（v2.1.277+） | 子目錄 `AGENTS.md` | `~/.claude/CLAUDE.md`、`.claude/settings.local.json` | 工作樹或上層若存在 `CLAUDE.md`／`CLAUDE.local.md`／`.claude/CLAUDE.md` 會蓋過並停止讀取 `AGENTS.md`（2026-11-17 核對官方文件） |
| **Cursor** | 讀 `AGENTS.md` | 子目錄 `AGENTS.md` | Cursor User Rules | 路徑限定的規則用 `.cursor/rules/*.mdc`（`globs:` + `alwaysApply: false`）；`.cursorrules` 為淘汰格式 |
| **Gemini CLI / Antigravity** | 讀 `AGENTS.md` 或設定檔指定 | 子目錄規則 | `~/.gemini/` 全域設定與規則 | 設定與 hook 置於 `.gemini/settings.json` |
| **OpenAI Codex CLI** | `AGENTS.md` | 子目錄 `AGENTS.md` | `~/.codex/AGENTS.md` | 原生優先讀 `AGENTS.md` |
| **GitHub Copilot** | `AGENTS.md` / `.github/copilot-instructions.md` | `.github/instructions/*.instructions.md` | — | 需要特定語法時以指引檔指向 `AGENTS.md` |

## 技能目錄與軟連結規則

1. 專案內技能只保留一份實檔在 `.agents/skills/<name>/`。
2. 針對只掃 `.claude/skills/`（或特定目錄）的工具，逐技能建立目錄項目軟連結（**不是**把整個 `skills/` 資料夾整包軟連結）：
   ```bash
   ln -s ../../.agents/skills/<name> .claude/skills/<name>
   ```
3. 使用 `npx skills add` 安裝時：
   - **全域個人（預設）**：`npx skills add <來源> --skill <name> -g -y`（寫入 `~/.agents/skills/`）。
   - **專案共用／雲端 session**：寫入 `.agents/skills/` 與 `skills-lock.json`；任何列於 `skills-lock.json` 的技能不得直接改專案內副本，須回到其 `source` 來源修改並透過 `npx skills update` 或排程 pipeline 更新。
