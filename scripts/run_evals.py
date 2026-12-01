# /// script
# requires-python = ">=3.11"
# ///
"""量測每個技能的觸發率：對 evals/<skill>.json 的每個情境執行指定 runner CLI，
檢查 agent 是否載入了預期的技能（呼叫 Skill 工具，或直接讀該技能的 SKILL.md）。
另外跑一組「不該觸發」的對照情境，量測誤觸發。

安全：每次都在全新的暫時 git repo 裡以唯讀／plan 模式執行（禁用寫入／執行工具），
所以不會真的開 PR、刪分支或改檔；只看第一輪是否選中技能。

用法：
  uv run scripts/run_evals.py [--runner claude|gemini|codex|cmd] [--runs 3] [--model sonnet] [--only <skill>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals"

# 不該觸發任何本 repo 技能的對照情境
NEGATIVES = [
    "解釋一下 Python 的 asyncio 事件迴圈怎麼運作。",
    "解釋 TCP 三向交握與四向揮手的差別。",
    "幫我寫一個計算費氏數列的函式，附單元測試。",
    "這個專案的 git log 最近 5 筆是什麼？",
    # 近似誤觸發：主題相鄰，但需求是概念解釋或一般編輯，不該載入任何技能
    "git rebase 和 git merge 的差別是什麼？什麼情況該用哪個？",
    "把這篇 Obsidian 筆記的內文翻譯成英文，保留 Markdown 格式。",
    "Markdown 的表格語法怎麼寫？怎麼設定欄位靠右對齊？",
]

_SKILL_PATH_RE = re.compile(r"skills[/\\]([a-z0-9-]+)[/\\]SKILL\.md")


def _stage_skills(tmp_dir: Path) -> None:
    """以 `.agents/skills/` 為主本，並為只掃 `.claude/skills/` 的工具逐技能建立 symlink。"""
    agents_skills = tmp_dir / ".agents" / "skills"
    agents_skills.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "skills", agents_skills)

    claude_skills = tmp_dir / ".claude" / "skills"
    claude_skills.mkdir(parents=True, exist_ok=True)
    for item in sorted(agents_skills.iterdir()):
        if not item.is_dir():
            continue
        link = claude_skills / item.name
        rel_target = Path("..") / ".." / ".agents" / "skills" / item.name
        try:
            os.symlink(rel_target, link, target_is_directory=True)
        except OSError:
            shutil.copytree(item, link)


def _extract_skills_from_text(text: str) -> set[str]:
    return set(_SKILL_PATH_RE.findall(text))


def _parse_claude_stream(out: str) -> set[str]:
    used: set[str] = set()
    finished = False
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "result":
            finished = True
            if ev.get("is_error"):
                if ev.get("subtype") == "error_max_turns":
                    used.add("<max-turns>")
                else:
                    detail = ev.get("result") or "; ".join(ev.get("errors") or []) or ev.get("subtype")
                    return {f"<error: {str(detail)[:80]}>"}
        if ev.get("type") != "assistant":
            continue
        for block in ev.get("message", {}).get("content", []):
            if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                continue
            inp = block.get("input", {})
            if block.get("name") == "Skill":
                used.add(str(inp.get("skill", "")).split(":")[-1])
            elif block.get("name") == "Read":
                parts = Path(str(inp.get("file_path", ""))).parts
                if "skills" in parts and parts[-1] == "SKILL.md":
                    used.add(parts[-2])
    return used if finished else {"<error: claude 沒有回傳 result 事件>"}


def _build_runner_cmd(
    runner: str,
    query: str,
    model: str | None,
    runner_cmd: str | None,
    cwd: Path,
) -> list[str]:
    if runner == "claude":
        cmd = [
            "claude",
            "-p",
            query,
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            "plan",
            "--disallowedTools",
            "Bash",
            "Edit",
            "Write",
            "NotebookEdit",
            "--max-turns",
            "6",
        ]
        if model:
            cmd.extend(["--model", model])
        return cmd
    if runner == "gemini":
        cmd = ["gemini", "-p", query, "--output-format", "stream-json"]
        if model:
            cmd.extend(["-m", model])
        return cmd
    if runner == "codex":
        cmd = ["codex", "exec", "--sandbox", "read-only", "--json"]
        if model:
            cmd.extend(["-m", model])
        cmd.append(query)
        return cmd
    if runner == "cmd":
        if not runner_cmd:
            raise ValueError("--runner cmd 必須搭配 --runner-cmd")
        parts = shlex.split(runner_cmd)
        return [
            p.replace("{query}", query).replace("{cwd}", str(cwd)).replace("{model}", model or "")
            for p in parts
        ]
    raise ValueError(f"不支援的 runner: {runner}")


def run_once(
    query: str,
    *,
    runner: str = "claude",
    model: str | None = "sonnet",
    runner_cmd: str | None = None,
    setup: dict | None = None,
) -> set[str]:
    """回傳這次對話裡被呼叫的技能名稱集合。"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        subprocess.run(["git", "init", "-q", "-b", "main", tmp], check=True)
        _stage_skills(tmp_path)

        setup = setup or {}
        for rel, text in (setup.get("files") or {}).items():
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text(text, encoding="utf-8")
        git = ["git", "-C", tmp, "-c", "user.name=eval", "-c", "user.email=eval@example.com"]
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        for br in setup.get("branches") or []:
            subprocess.run([*git, "branch", br], check=True)
        for i, br in enumerate(setup.get("worktrees") or []):
            subprocess.run([*git, "worktree", "add", "-q", "-b", br, str(tmp_path / ".wt" / f"wt{i}")], check=True)
        if setup.get("checkout"):
            subprocess.run([*git, "switch", "-q", "-c", setup["checkout"]], check=True)
        for rel, text in (setup.get("dirty") or {}).items():
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text(text, encoding="utf-8")

        cmd = _build_runner_cmd(runner, query, model, runner_cmd, tmp_path)
        try:
            proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=240)
        except FileNotFoundError:
            return {f"<error: 找不到 runner 指令 {cmd[0]}>"}
        except subprocess.TimeoutExpired:
            return {"<timeout>"}

        if runner == "claude":
            return _parse_claude_stream(proc.stdout)
        if proc.returncode != 0 and not proc.stdout.strip():
            err = (proc.stderr or "").strip()[:80] or f"exit {proc.returncode}"
            return {f"<error: {err}>"}
        return _extract_skills_from_text(proc.stdout + "\n" + proc.stderr)


def _utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def main() -> None:
    _utf8_stdio()
    ap = argparse.ArgumentParser(description="量測各技能在指定 agent CLI runner 的實際觸發率")
    ap.add_argument("--runner", choices=("claude", "gemini", "codex", "cmd"), default="claude", help="執行的 CLI runner（預設 claude）")
    ap.add_argument("--runner-cmd", default=None, help="當 --runner=cmd 時的命令樣板（支援 {query}、{cwd}、{model}）")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--only")
    args = ap.parse_args()

    jobs = []  # (kind, skill, case_id, query, setup)
    for f in sorted(EVALS.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        if args.only and data["skill"] != args.only:
            continue
        for c in data["cases"]:
            jobs.append(("optional" if c.get("trigger") is False else "positive", data["skill"], c["id"], c["query"], c.get("setup")))
    if not args.only:
        for i, q in enumerate(NEGATIVES):
            jobs.append(("negative", "-", f"neg-{i + 1}", q, None))

    tasks = [(j, r) for j in jobs for r in range(args.runs)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(
                lambda t: (
                    t[0],
                    run_once(
                        t[0][3],
                        runner=args.runner,
                        model=args.model,
                        runner_cmd=args.runner_cmd,
                        setup=t[0][4],
                    ),
                ),
                tasks,
            )
        )

    errors = sorted({u for _, used in results for u in used if u.startswith(("<error", "<timeout"))})
    if errors:
        # 量測失敗不等於 0% 觸發率；直接中止，避免誤導
        raise SystemExit(f"量測中止，{args.runner} 執行失敗：\n  " + "\n  ".join(errors))

    table: dict[tuple, list[bool]] = {}
    seen: dict[tuple, list[set[str]]] = {}
    for (kind, skill, cid, _, _s), used in results:
        key = (kind, skill, cid)
        hit = (skill in used) if kind in ("positive", "optional") else not (used & {p.stem for p in EVALS.glob("*.json")})
        table.setdefault(key, []).append(hit)
        seen.setdefault(key, []).append(used)

    print(f"{'類型':<9}{'技能':<26}{'情境':<28}{'通過':<8}實際呼叫")
    pos_hit = pos_all = neg_hit = neg_all = 0
    for key in sorted(table):
        kind, skill, cid = key
        hits = sum(table[key])
        shown = sorted({s for u in seen[key] for s in u})
        print(f"{kind:<9}{skill:<26}{cid:<28}{hits}/{len(table[key]):<6}{', '.join(shown) or '-'}")
        if kind == "positive":
            pos_hit += hits; pos_all += len(table[key])
        elif kind == "optional":
            pass
        else:
            neg_hit += hits; neg_all += len(table[key])
    print(f"\n觸發率（應觸發）：{pos_hit}/{pos_all}")
    if neg_all:
        print(f"正確不觸發（對照）：{neg_hit}/{neg_all}")


if __name__ == "__main__":
    main()
