#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查要建立或編輯的 agent 指示檔與技能副本是否違反「AGENTS.md 是單一來源」。

擋下的情形：
- `.agents/skills/<name>/` 底下的檔案，且 `<name>` 列在專案根 `skills-lock.json` 的 `skills`（安裝副本要改來源）。
- `.cursorrules`（舊制）與 `CLAUDE.local.md`（Claude Code 支援它，但它會讓 `AGENTS.md` 停讀；個人覆寫放 `~/.claude/CLAUDE.md`）。
- 該檔所在目錄往上到專案根有 `AGENTS.md` 時的 `CLAUDE.md`、`.claude/CLAUDE.md`：Claude Code 見到它就不讀
  `AGENTS.md`。第一個非空行是匯入那份 `AGENTS.md` 的 `@路徑`（轉接檔）時放行；`.agents/maintain-agent-context.json`
  寫 `{"allow_claude_md": true}` 或設 `ALLOW_CLAUDE_MD=1` 時放行。
專案根以外的檔案（如 `~/.claude/CLAUDE.md`）一律放行。

命令列另外以 `check_skill_links` 檢查整個專案的逐技能軟連結（磁碟現況，`hook.py --stop` 也用它）：
專案根有 `.agents/skills/<name>/SKILL.md` 時，`.claude/skills/<name>` 須是指向 `../../.agents/skills/<name>` 的
軟連結且未被 git 忽略；`.claude/skills` 不得整體是軟連結；`.claude/skills/` 底下不得有懸空連結。
沒有 `.agents/skills/`，或 `.agents/maintain-agent-context.json` 寫 `{"claude_skill_links": false}` 時不檢查。

`find_update_residue`（只給 `hook.py --stop` 提醒用，不算違規）：主工作目錄停在遠端預設分支，卻有未提交的安裝副本
或 `skills-lock.json`。同一批更新由別處併入後會無法快轉。連結 worktree、功能分支、沒有遠端、或設定檔寫
`{"skill_update_residue": false}` 時不提醒。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import default_branch  # noqa: E402
from _hook_runtime import utf8_stdio  # noqa: E402
from skill_layout import CLAUDE_SKILLS_DIR, CONFIG_FILE, LOCK_FILE, SKILLS_DIR, locked_skills  # noqa: E402


class ConfigError(ValueError):
    """設定檔或鎖定檔格式錯誤。"""


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path}：無法解析 JSON（{e}）") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}：最上層須為 JSON 物件")
    return data


def _nearest_agents_md(target: Path, root: Path) -> Path | None:
    cur = target.parent
    while True:
        for cand in (cur / "AGENTS.md", cur / ".claude" / "AGENTS.md"):
            if cand.is_file():
                return cand
        if cur == root or cur.parent == cur:
            return None
        cur = cur.parent


def _imports_agents_md(target: Path, text: str, expected_agents: Path) -> bool:
    """第一個非空行是 `@路徑`，且路徑（相對於這個檔案，同 Claude Code 的匯入規則）指到該份 AGENTS.md。"""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if not first.startswith("@") or " " in first:
        return False
    ref = (target.parent / first[1:]).resolve()
    return ref.is_file() and ref == expected_agents.resolve()


def _issue(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def check_target(target: Path, project_root: Path, content: str | None = None) -> list[dict[str, str]]:
    """回傳違規清單，每筆含 code、path、message。`content` 是整檔寫入的新內容；編輯既有檔時為 None。"""
    root = project_root.resolve()
    target = target.resolve()
    if not target.is_relative_to(root):
        return []
    rel = target.relative_to(root)
    issues: list[dict[str, str]] = []

    # 傳字串：WindowsPath 和 PurePosixPath 不同類，直接比永遠是 False
    if rel.is_relative_to(SKILLS_DIR.as_posix()) and len(rel.parts) > len(SKILLS_DIR.parts):
        name = rel.parts[len(SKILLS_DIR.parts)]
        entry = locked_skills(_read_json(root / LOCK_FILE)).get(name)
        if entry is not None:
            src = entry.get("source") if isinstance(entry, dict) else None
            issues.append(_issue(
                "locked-skill-copy", rel.as_posix(),
                f"`{SKILLS_DIR / name}` 列在 `{LOCK_FILE}`，是安裝副本{f'（來源：{src}）' if src else ''}，下次更新會被蓋掉。"
                "請到來源 repo 修改，再更新這份副本。",
            ))

    if target.name == ".cursorrules":
        issues.append(_issue(
            "legacy-cursorrules", rel.as_posix(),
            "`.cursorrules` 是舊制；共用規範請寫進 `AGENTS.md`，路徑限定規則請改用 `.cursor/rules/*.mdc`。",
        ))
    elif target.name == "CLAUDE.local.md":
        issues.append(_issue(
            "claude-local-md", rel.as_posix(),
            "不建 `CLAUDE.local.md`：它存在時 Claude Code 就不讀 `AGENTS.md`。個人覆寫請放 `~/.claude/CLAUDE.md`。",
        ))
    elif target.name == "CLAUDE.md" and (agents := _nearest_agents_md(target, root)) is not None:
        if content is None and target.is_file():
            content = target.read_text(encoding="utf-8", errors="replace")
        allowed = _read_json(root / CONFIG_FILE).get("allow_claude_md") is True or os.environ.get("ALLOW_CLAUDE_MD") == "1"
        if not allowed and not (content is not None and _imports_agents_md(target, content, agents)):
            ref = Path(os.path.relpath(agents, target.parent)).as_posix()
            issues.append(_issue(
                "shadow-claude-md", rel.as_posix(),
                f"專案已有 `{agents.relative_to(root).as_posix()}`：建立 `{rel.as_posix()}` 會讓 Claude Code 停讀它。"
                f"共用規範請寫進 `AGENTS.md`；確實需要 Claude 專屬內容時，讓這個檔案的第一行是 `@{ref}`。",
            ))
    return issues


def _git_ignored(root: Path, rels: list[str]) -> set[str]:
    """`rels`（相對專案根）裡被 git 忽略且未追蹤的路徑；不在 git repo 或找不到 git 時回傳空集合。"""
    if not rels:
        return set()
    try:
        r = subprocess.run(
            ["git", "check-ignore", "-z", "--stdin"],
            cwd=root,
            input="\0".join(rels) + "\0",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return set()
    # 0：有路徑被忽略；1：都沒有；128：不在 repo 等錯誤
    return {x for x in r.stdout.split("\0") if x} if r.returncode == 0 else set()


#: 訊息裡建議的指令。Git Bash 的 `ln -s` 預設是複製，要指定才建軟連結
_LN = "MSYS=winsymlinks:nativestrict ln" if os.name == "nt" else "ln"


def check_skill_links(project_root: Path) -> list[dict[str, str]]:
    """檢查 `.claude/skills/` 的逐技能軟連結（看磁碟現況）。回傳格式同 `check_target`。"""
    root = project_root.resolve()
    agents_dir = root / SKILLS_DIR
    if not agents_dir.is_dir():
        return []
    if _read_json(root / CONFIG_FILE).get("claude_skill_links") is False:
        return []
    names = sorted(d.name for d in agents_dir.iterdir() if (d / "SKILL.md").is_file())
    claude_dir = root / CLAUDE_SKILLS_DIR
    up = "../" * len(CLAUDE_SKILLS_DIR.parts)
    if claude_dir.is_symlink():
        return [_issue(
            "whole-skills-dir-link", str(CLAUDE_SKILLS_DIR),
            f"`{CLAUDE_SKILLS_DIR}` 整體連結到 `{os.readlink(claude_dir)}`；請刪掉它，改建目錄並逐技能連結"
            f"（`{_LN} -s {up}{SKILLS_DIR}/<name> {CLAUDE_SKILLS_DIR}/<name>`）。",
        )]

    issues: list[dict[str, str]] = []
    linked: list[str] = []
    for name in names:
        link = claude_dir / name
        rel = f"{CLAUDE_SKILLS_DIR}/{name}"
        want = f"{up}{SKILLS_DIR}/{name}"
        if link.is_symlink():
            if not link.exists():
                continue  # 懸空連結在下面統一回報
            got = os.readlink(link)
            if os.path.normpath(got).replace("\\", "/") == want:
                linked.append(rel)
                continue
            issues.append(_issue(
                "wrong-skill-link", rel,
                f"`{rel}` 指向 `{got}`；請改成相對連結 `{want}`（`{_LN} -sfn {want} {rel}`），換機器或 clone 後才找得到。",
            ))
        elif link.is_file() and link.read_text(encoding="utf-8", errors="replace").strip() == want:
            issues.append(_issue(
                "wrong-skill-link", rel,
                f"`{rel}` 是 git 在關掉軟連結時留下的文字檔（`core.symlinks=false`，Windows 常見）；Windows 先開啟開發人員模式，"
                f"再執行 `git config core.symlinks true`，刪掉這個檔後 `git checkout -- {rel}`。",
            ))
        elif link.exists():
            issues.append(_issue(
                "wrong-skill-link", rel,
                f"`{rel}` 是實體檔案或目錄；技能實檔只放 `{SKILLS_DIR}/{name}/`，請刪掉它改建軟連結（`{_LN} -s {want} {rel}`）。",
            ))
        else:
            issues.append(_issue(
                "missing-skill-link", rel,
                f"`{SKILLS_DIR}/{name}` 沒有對應的 `{rel}`，Claude Code 找不到這個技能；"
                f"請建立 `mkdir -p {CLAUDE_SKILLS_DIR} && {_LN} -s {want} {rel}` 並加入版控。",
            ))

    if claude_dir.is_dir():
        for entry in sorted(claude_dir.iterdir()):
            if entry.is_symlink() and not entry.exists():
                rel = f"{CLAUDE_SKILLS_DIR}/{entry.name}"
                issues.append(_issue(
                    "dangling-skill-link", rel,
                    f"`{rel}` 指向不存在的 `{os.readlink(entry)}`；技能已移除就刪掉連結，否則修正目標。",
                ))

    for rel in sorted(_git_ignored(root, linked)):
        issues.append(_issue(
            "ignored-skill-link", rel,
            f"`{rel}` 被 git 忽略（常見於全域 ignore 的 `.claude/`），不會進版控；請以 `git add -f {rel}` 加入。",
        ))
    return issues


def _git_out(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def find_update_residue(project_root: Path) -> list[str]:
    """主工作目錄停在預設分支時，列在 `skills-lock.json` 的副本與鎖定檔裡尚未提交的路徑。"""
    root = project_root.resolve()
    skills = locked_skills(_read_json(root / LOCK_FILE))
    if not skills or _read_json(root / CONFIG_FILE).get("skill_update_residue") is False:
        return []
    dirs = _git_out(root, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if dirs is None or len(set(dirs.splitlines())) != 1:  # 不在 repo，或在連結 worktree
        return []
    default = default_branch(root)
    if default is None or (_git_out(root, "branch", "--show-current") or "").strip() != default.name:
        return []
    paths = [LOCK_FILE, *(f"{SKILLS_DIR}/{name}" for name in skills)]
    out = _git_out(root, "status", "--porcelain", "--no-renames", "--untracked-files=all", "-z", "--", *paths)
    return [row[3:] for row in (out or "").split("\0") if row]


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", help="要檢查的檔案路徑（相對路徑以 --root 為準）；不給也會檢查整個專案的逐技能連結")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    try:
        issues = [it for f in args.files for it in check_target(root / f, root)]
        issues += check_skill_links(root)
    except ConfigError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"ok": not issues, "issues": issues}, ensure_ascii=False, indent=2))
    else:
        for it in issues:
            print(f"[{it['code']}] {it['path']}: {it['message']}", file=sys.stderr)
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
