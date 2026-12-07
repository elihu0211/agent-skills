# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""量測每個技能的觸發率：對 evals/<skill>.json 的每個情境執行指定 runner CLI，
檢查 agent 是否載入了預期的技能（呼叫 Skill 工具，或讀該技能的 SKILL.md）。
另外跑 evals/_negatives.json 的對照情境，量測誤觸發。

每次都在全新的暫時 git repo 裡執行，只放進版控裡的技能檔（與消費端安裝到的內容相同）。
claude 以 plan 模式並禁用 Bash、Edit、Write；codex 以 read-only 沙箱；gemini 與自訂指令沿用該 CLI 的預設。
除 claude 讀串流事件外，其餘 runner 以輸出中出現 `skills/<名稱>/SKILL.md` 判定載入，可能低估。

單次執行逾時（超過 --timeout 秒）或出錯時，那一次另列在「錯誤/逾時」欄，不算進該情境的通過數，
也不算進分母；表格後列出各次失敗的原因，總結行寫出錯誤與逾時各幾次。
所有執行都失敗時（例如找不到 runner 指令、帳號額度用完）才中止並說明原因，
避免把整批失敗誤判成 0% 觸發率。

用法：
  uv run scripts/run_evals.py [--runner claude|gemini|codex|cmd] [--runs 3] [--model <名稱>] [--only <skill>]
                              [--timeout 240]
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
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from _repo import ROOT, eval_files, negatives, utf8_stdio

_SKILL_PATH_RE = re.compile(r"skills[/\\]([a-z0-9-]+)[/\\]SKILL\.md")


def _stage_skills(tmp_dir: Path) -> None:
    """以 `.agents/skills/` 為主本，並為只掃 `.claude/skills/` 的工具逐技能建立 symlink。"""
    agents_skills = tmp_dir / ".agents" / "skills"
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "skills"], capture_output=True, text=True, check=True
    ).stdout.split("\0")
    for rel in filter(None, tracked):
        dst = agents_skills / Path(rel).relative_to("skills")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)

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
    model: str | None = None,
    runner_cmd: str | None = None,
    setup: dict | None = None,
    timeout: float = 240,
) -> set[str]:
    """回傳這次對話裡被呼叫的技能名稱集合；逾時回傳 {"<timeout>"}，出錯回傳 {"<error: …>"}。"""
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
            proc = subprocess.run(cmd, check=False, cwd=tmp, capture_output=True, text=True, timeout=timeout)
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


def _failure(used: set[str]) -> str | None:
    """這次執行逾時或出錯時回傳原因（如 `<timeout>`），正常完成回傳 None。"""
    return next((u for u in sorted(used) if u.startswith(("<error", "<timeout"))), None)


def main() -> None:
    utf8_stdio()
    ap = argparse.ArgumentParser(description="量測各技能在指定 agent CLI runner 的實際觸發率")
    ap.add_argument("--runner", choices=("claude", "gemini", "codex", "cmd"), default="claude", help="執行的 CLI runner（預設 claude）")
    ap.add_argument("--runner-cmd", default=None, help="當 --runner=cmd 時的命令樣板（支援 {query}、{cwd}、{model}）")
    ap.add_argument("--runs", type=int, default=3, help="每個情境跑幾次（預設 3）")
    ap.add_argument("--model", default=None, help="交給 runner 的模型名稱（預設用該 CLI 自己的預設）")
    ap.add_argument("--only", metavar="SKILL", help="只跑這個技能的情境（不跑對照組）")
    ap.add_argument("--timeout", type=float, default=240, help="單次執行的上限秒數，超過記為逾時、不計入分母（預設 240）")
    args = ap.parse_args()
    if args.runs < 1:
        ap.error("--runs 必須至少為 1")
    if args.timeout <= 0:
        ap.error("--timeout 必須大於 0")

    jobs = []  # (kind, skill, case_id, query, setup)
    for f in eval_files():
        data = json.loads(f.read_text(encoding="utf-8"))
        if args.only and data["skill"] != args.only:
            continue
        for c in data["cases"]:
            jobs.append(("optional" if c.get("trigger") is False else "positive", data["skill"], c["id"], c["query"], c.get("setup")))
    if not args.only:
        for i, q in enumerate(negatives()):
            jobs.append(("negative", "-", f"neg-{i + 1}", q, None))
    if not jobs:
        ap.error(f"evals/ 裡沒有技能 {args.only} 的情境")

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
                        timeout=args.timeout,
                    ),
                ),
                tasks,
            )
        )

    failures = [reason for _, used in results if (reason := _failure(used))]
    if len(failures) == len(results):
        # 每次都失敗多半是 runner 本身的問題（找不到指令、額度用完），不等於 0% 觸發率；直接中止，避免誤導
        raise SystemExit(
            f"量測中止，{args.runner} 的 {len(results)} 次執行全部失敗：\n  " + "\n  ".join(sorted(set(failures)))
        )

    skill_names = {p.stem for p in eval_files()}
    table: dict[tuple, list[bool]] = {}
    seen: dict[tuple, set[str]] = {}
    failed: dict[tuple, list[str]] = {}
    for (kind, skill, cid, _, _s), used in results:
        key = (kind, skill, cid)
        table.setdefault(key, [])
        seen.setdefault(key, set())
        if reason := _failure(used):
            # 逾時或出錯的那一次另計，不算通過、也不算進分母
            failed.setdefault(key, []).append(reason)
            continue
        hit = (skill in used) if kind in ("positive", "optional") else not (used & skill_names)
        table[key].append(hit)
        seen[key] |= used

    w_skill = max(len(k[1]) for k in table) + 2
    w_cid = max(len(k[2]) for k in table) + 2
    print(f"{'類型':<9}{'技能':<{w_skill}}{'情境':<{w_cid}}{'通過':<8}{'錯誤/逾時':<10}實際呼叫")
    pos_hit = pos_all = neg_hit = neg_all = 0
    for key in sorted(table):
        kind, skill, cid = key
        hits, done = sum(table[key]), len(table[key])
        n_failed = len(failed.get(key, []))
        print(
            f"{kind:<9}{skill:<{w_skill}}{cid:<{w_cid}}{f'{hits}/{done}':<8}{n_failed or '-':<10}"
            f"{', '.join(sorted(seen[key])) or '-'}"
        )
        if kind == "positive":
            pos_hit += hits; pos_all += done
        elif kind == "optional":
            pass
        else:
            neg_hit += hits; neg_all += done

    if failed:
        print("\n錯誤/逾時明細：")
        for (kind, skill, cid), reasons in sorted(failed.items()):
            counts = "；".join(f"{r} ×{n}" for r, n in sorted(Counter(reasons).items()))
            print(f"  {kind} {skill} {cid}：{counts}")

    n_timeout = failures.count("<timeout>")
    print(f"\n觸發率（應觸發）：{pos_hit}/{pos_all}")
    if neg_all:
        print(f"正確不觸發（對照）：{neg_hit}/{neg_all}")
    print(
        f"錯誤/逾時（不計入分母）：錯誤 {len(failures) - n_timeout} 次、逾時 {n_timeout} 次，"
        f"共 {len(failures)}/{len(results)} 次執行"
    )


if __name__ == "__main__":
    main()
