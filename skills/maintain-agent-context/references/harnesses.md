# 各 Agent Harness 指示檔與技能路徑對照

以下記錄各 harness 讀取指示檔的行為（核心原則見 [`../SKILL.md`](../SKILL.md)）。每一列都附官方來源與核對日；這些行為會隨版本改變，引用前以來源頁的現況為準。

## 指示檔與個人設定

| Harness | 專案共用 | 子目錄 | 個人（不入庫） | 要注意的 | 來源（核對日） |
|---------|----------|--------|----------------|----------|----------------|
| **Claude Code** | 工作目錄與上層都沒有 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md` 時，讀 `AGENTS.md` 與 `.claude/AGENTS.md`（v2.1.277 起） | 讀到某子目錄的檔案、且該目錄沒有上述三種檔時，載入該目錄的 `AGENTS.md` | `~/.claude/CLAUDE.md`（不影響 `AGENTS.md` 的讀取） | 三種檔任一存在就只讀 `CLAUDE.md` 系列；`CLAUDE.md` 第一行寫 `@AGENTS.md`（匯入路徑相對於該檔）可兩者兼得。`/config` 的 **Project instructions** 設為 `claude-md-and-agents-md` 時兩者都讀。不讀 `AGENTS.local.md`、`AGENTS.override.md` 與 `.agents/` | [memory](https://code.claude.com/docs/en/memory)（2026-12-06） |
| **Cursor** | `AGENTS.md`；也以相同方式讀 `CLAUDE.md` | 子目錄 `AGENTS.md`，與上層合併、越近越優先 | Customize → Rules 的 User Rules | 路徑限定規則用 `.cursor/rules/*.mdc`（frontmatter：`description`、`globs`、`alwaysApply`），同目錄的 `.md` 不被讀；根目錄 `.cursorrules` 為舊制、將淘汰 | [Rules](https://cursor.com/docs/context/rules)（轉址至 docs.grok.com）、[Rules help](https://cursor.com/help/customization/rules)（2026-12-02） |
| **Gemini CLI** | 預設讀 `GEMINI.md`；要讀 `AGENTS.md` 須在 `settings.json` 的 `context.fileName` 列入 | 存取到某目錄時，掃該目錄與上層到信任根的同名檔 | `~/.gemini/GEMINI.md` | 該站註明 Gemini CLI 已於 2026-06-18 對免費與 Google One 使用者改由 Antigravity CLI 取代；Antigravity 的行為未核對 | [GEMINI.md](https://geminicli.com/docs/cli/gemini-md/)（2026-12-02） |
| **OpenAI Codex** | 從專案根（通常是 git 根）走到工作目錄，每層依序找 `AGENTS.override.md`、`AGENTS.md`、`project_doc_fallback_filenames`，每層至多一份 | 同左，越近的排在越後面、優先 | `~/.codex/AGENTS.override.md`，沒有才讀 `~/.codex/AGENTS.md` | 合計超過 `project_doc_max_bytes`（預設 32 KiB）後不再加入 | [AGENTS.md](https://developers.openai.com/codex/guides/agents-md)（轉址至 learn.chatgpt.com，2026-12-06） |
| **GitHub Copilot** | `.github/copilot-instructions.md`；`AGENTS.md`（也可改用 repo 根的單一 `CLAUDE.md` 或 `GEMINI.md`） | 最近的 `AGENTS.md` 優先；`.github/instructions/*.instructions.md` 以 `applyTo` 限定路徑 | — | 路徑限定指引在 GitHub.com 上只用於 cloud agent 與 code review | [Repository custom instructions](https://docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions)（2026-12-02） |

## 技能目錄與軟連結規則

1. 專案內技能只保留一份實檔在 `.agents/skills/<name>/`。
2. 針對只掃 `.claude/skills/`（或特定目錄）的工具，逐技能建立目錄項目軟連結（**不是**把整個 `skills/` 資料夾整包軟連結）：
   ```bash
   ln -s ../../.agents/skills/<name> .claude/skills/<name>
   ```
3. 使用 `npx skills add` 安裝時：
   - **全域個人（預設）**：`npx skills add <來源> --skill <name> -g -y`（寫入 `~/.agents/skills/`）。
   - **專案共用／雲端 session**：寫入 `.agents/skills/` 與 `skills-lock.json`；任何列於 `skills-lock.json` 的技能不得直接改專案內副本，須回到其 `source` 來源修改並透過 `npx skills update` 或排程 pipeline 更新。
