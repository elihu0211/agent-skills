# 各 Agent Harness 指示檔與技能路徑對照

各 harness 讀哪些檔案（放置原則見 [`../SKILL.md`](../SKILL.md)）。每一列附官方來源；除另外註明，皆於 2026-12-22 核對。這些行為會隨版本改變，要引用時以來源頁的現況為準。

## 目錄

- [指示檔](#指示檔)
- [各 harness 要注意的](#各-harness-要注意的)
- [技能目錄](#技能目錄)

## 指示檔

| Harness | 專案共用 | 子目錄 | 個人（不入庫） | 來源 |
|---------|----------|--------|----------------|------|
| **Claude Code** | `AGENTS.md`、`.claude/AGENTS.md`（v2.1.277 起），前提是工作目錄與上層都沒有 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md` | 讀到該目錄的檔案時載入它的 `AGENTS.md`，前提相同 | `~/.claude/CLAUDE.md`（不影響 `AGENTS.md`）；`.claude/settings.local.json` | [memory](https://code.claude.com/docs/en/memory) |
| **Grok Build 桌面版**（Agents Window，原 Cursor） | `AGENTS.md`；`CLAUDE.md` 同樣會讀 | 子目錄的 `AGENTS.md` | Customize → Rules 的 User Rules | [Rules](https://docs.grok.com/build/agents-window/rules) |
| **Grok Build 終端版**（`grok`） | 從 repo 根到工作目錄，每層的 `AGENTS.md`、`CLAUDE.md`、`CLAUDE.local.md`、`.claude/CLAUDE.md` 等全部載入，越深越優先 | 同左（到工作目錄為止） | `~/.grok/` | [Project rules](https://docs.grok.com/build/features/project-rules) |
| **Antigravity** | 從工作區到 repo 根，每層的 `AGENTS.md`、`GEMINI.md`，以及 `.agents/` 裡的同名檔與 `.agents/rules/*.md` | 不讀工作區以下的子目錄 | `~/.gemini/AGENTS.md`、`~/.gemini/GEMINI.md`、`~/.gemini/config/` | [Rules](https://antigravity.google/docs/rules) |
| **Gemini CLI** | `GEMINI.md`；要讀 `AGENTS.md` 須在 `settings.json` 的 `context.fileName` 列入 | 存取到某目錄時，掃該目錄與上層的同名檔 | `~/.gemini/GEMINI.md` | [GEMINI.md](https://geminicli.com/docs/cli/gemini-md/) |
| **OpenAI Codex** | 從專案根到工作目錄，每層依序找 `AGENTS.override.md`、`AGENTS.md`、`project_doc_fallback_filenames`，至多取一份 | 同左（到工作目錄為止），越近越優先 | `~/.codex/AGENTS.md`（2026-12-06 核對） | [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md) |
| **GitHub Copilot** | `.github/copilot-instructions.md`；`AGENTS.md`，或根目錄單一的 `CLAUDE.md`／`GEMINI.md` | 最近的 `AGENTS.md` 優先；`.github/instructions/**/*.instructions.md` 以 `applyTo` 限定路徑 | Copilot CLI：`~/.copilot/copilot-instructions.md` | [Repository custom instructions](https://docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions) |

## 各 harness 要注意的

- **Claude Code**：
  - 要兩者都讀，在 `CLAUDE.md` 以 `@AGENTS.md` 匯入（路徑相對於該檔，最多四層），或把 `/config` 的 **Project instructions** 設為 `claude-md-and-agents-md`。匯入寫在第一行是本技能的規定，讓守衛認得出轉接檔，不是 Claude Code 的要求。
  - `CLAUDE.local.md` 是官方支援的個人檔，但它存在時 `AGENTS.md` 就停讀，所以本技能不建它。
  - 不讀 `AGENTS.local.md`、`AGENTS.override.md` 與 `.agents/`。
- **Grok Build 桌面版**：路徑限定規則用 `.cursor/rules/*.mdc`（frontmatter 為 `description`、`globs`、`alwaysApply`），同目錄的 `.md` 不被讀。根目錄 `.cursorrules` 官方標為舊制、將淘汰。
- **Grok Build 終端版**：
  - `AGENTS.md` 與 `CLAUDE.md` 並存時兩份都載入，內容重複或互相矛盾都會進脈絡。
  - 另讀 `.grok/rules/`、`.claude/rules/`、`.cursor/rules/` 的規則檔與根目錄 `.cursorrules`；被 git 忽略的檔案略過。`grok inspect` 列出實際載入了什麼。
- **Antigravity**：單檔上限 24,000 bytes，合計 20,000 tokens。
- **Gemini CLI**：官方公告 2026-06-18 起不再服務免費與 Google One 使用者，由 Antigravity CLI 取代。
- **OpenAI Codex**：合計超過 `project_doc_max_bytes`（預設 32 KiB）後不再加入。

## 技能目錄

| Harness | 專案 | 個人 | 來源 |
|---------|------|------|------|
| **Claude Code** | `.claude/skills/` | `~/.claude/skills/`；同名時個人優先於專案（2026-12-30 核對） | [Skills](https://code.claude.com/docs/en/skills) |
| **Grok Build**（兩個介面） | `.agents/skills/`、`.cursor/skills/`、`.claude/skills/`；終端版另有 `.grok/skills/` | 家目錄的同名目錄 | 同上表的文件站與 `grok` 2.0.21 內附指南 |
| **Antigravity** | `.agents/skills/` | `~/.agents/skills/`、`~/.gemini/config/skills/` | [Skills](https://antigravity.google/docs/skills) |
| **Gemini CLI** | `.agents/skills/`、`.gemini/skills/`（同名時前者優先） | `~/.agents/skills/`、`~/.gemini/skills/` | [Skills](https://geminicli.com/docs/cli/skills/) |
| **OpenAI Codex** | `.agents/skills/`（工作目錄到 repo 根） | `~/.agents/skills/` | [Skills](https://learn.chatgpt.com/docs/build-skills) |
| **GitHub Copilot** | `.agents/skills/`、`.github/skills/`、`.claude/skills/` | `~/.agents/skills/`、`~/.copilot/skills/` | [Agent skills](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills) |

表中只有 Claude Code 不讀 `.agents/skills/`，所以要逐技能建立連結（它會跟隨軟連結）：

```bash
ln -s ../../.agents/skills/<name> .claude/skills/<name>
```
