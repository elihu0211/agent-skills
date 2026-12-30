# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""量測每個技能的觸發率：對 evals/<skill>.json 的每個情境執行指定 runner CLI，
檢查 agent 是否載入了預期的技能（呼叫 Skill 工具，或直接讀該技能的 SKILL.md）。
對照情境量測誤觸發：標了 `"trigger": false` 的不該載入那個技能，evals/_negatives.json 的不該載入任何技能。

每次都在全新的暫時 git repo 裡執行，只放進版控裡的技能檔（與消費端安裝到的內容相同）。
情境的 `setup`（檔案、分支、遠端、未提交的變更）先建好才開始，格式見 scripts/_eval_setup.py；建不出來那次算錯誤。
claude 以 plan 模式並禁用 Bash、Edit、Write；codex 以 read-only 沙箱；gemini 與自訂指令沿用該 CLI 的預設。
claude 只載入專案層設定、不連 MCP：同名技能由個人層蓋過專案層（https://code.claude.com/docs/en/skills，
2026-12-30 核對），不隔離的話，量到的是家目錄裡已安裝的版本。其他 runner 沒有隔離，執行前先移開全域安裝的同名技能。
結果確定就結束那次執行：應觸發情境載入預期技能、對照情境載入不該載入的技能，所以「實際呼叫」只列到那一刻為止。
除 claude 讀串流事件外，其餘 runner 以輸出中出現 `skills/<名稱>/SKILL.md` 判定載入，可能低估。

單次執行逾時（超過 --timeout 秒）或出錯時，那一次另列在「錯誤/逾時」欄，不算進該情境的通過數，
也不算進分母；表格後列出各次失敗的原因，總結行寫出錯誤與逾時各幾次。
所有執行都失敗時（例如找不到 runner 指令、帳號額度用完）才中止並說明原因，
避免把整批失敗誤判成 0% 觸發率。

用法：
  uv run scripts/run_evals.py [--runner claude|gemini|codex|cmd] [--runs 3] [--model <名稱>] [--only <skill>]
                              [--timeout 240] [--workers 6]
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
import threading
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from _eval_setup import SetupError, build
from _repo import ROOT, eval_files, negatives, utf8_stdio

_SKILL_PATH_RE = re.compile(r"skills[/\\]([a-z0-9-]+)[/\\]SKILL\.md")


def _stage_skills(tmp_dir: Path) -> None:
    """以 `.agents/skills/` 為主本，並為只掃 `.claude/skills/` 的工具逐技能建立 symlink。

    受測技能不進 git：情境描述的是專案自己的檔案，混進幾百個技能檔，agent 為了認識專案
    就會去讀它們，被記成載入。
    """
    agents_skills = tmp_dir / ".agents" / "skills"
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "skills"], capture_output=True, encoding="utf-8", check=True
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
    ignored = "".join(f"/{base}/skills/{item.name}\n" for item in agents_skills.iterdir() for base in (".agents", ".claude"))
    exclude = tmp_dir / ".git" / "info" / "exclude"  # 之後 build() 的 git init 會保留既有的這個檔
    exclude.parent.mkdir(parents=True)
    exclude.write_text(ignored, encoding="utf-8")


def _extract_skills_from_text(text: str) -> set[str]:
    return set(_SKILL_PATH_RE.findall(text))


def _parse_claude_stream(lines: Iterable[str], stop_on: frozenset[str] = frozenset()) -> set[str]:
    """逐行讀 stream-json 事件；載入 `stop_on` 裡任一技能就立刻回傳，不等對話結束。"""
    used: set[str] = set()
    finished = False
    for line in lines:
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
        if used & stop_on:
            return used
    return used if finished else {"<error: claude 沒有回傳 result 事件>"}


def _run_claude(cmd: list[str], cwd: Path, timeout: float, stop_on: frozenset[str]) -> set[str]:
    proc = subprocess.Popen(
        cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace"
    )
    timed_out = threading.Event()

    def expire() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout, expire)
    timer.start()
    try:
        used = _parse_claude_stream(proc.stdout, stop_on)
    finally:
        timer.cancel()
        proc.kill()
        proc.stdout.close()
        proc.wait()
    # 判定已出來才到時限的不算逾時
    return {"<timeout>"} if timed_out.is_set() and not used & stop_on else used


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
            "--setting-sources",
            "project",
            "--strict-mcp-config",
            "--no-session-persistence",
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
    stop_on: frozenset[str] = frozenset(),
) -> set[str]:
    """回傳這次對話裡被呼叫的技能名稱集合；逾時回傳 {"<timeout>"}，出錯回傳 {"<error: …>"}。

    `stop_on`：載入其中任一技能就算有結果、提早結束（只有 claude 逐事件回報，其他 runner 會跑完）。
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        _stage_skills(tmp_path)
        try:
            build(tmp_path, setup or {})
        except SetupError as e:
            return {f"<error: setup {e}>"}

        cmd = _build_runner_cmd(runner, query, model, runner_cmd, tmp_path)
        try:
            if runner == "claude":
                return _run_claude(cmd, tmp_path, timeout, stop_on)
            proc = subprocess.run(cmd, check=False, cwd=tmp, capture_output=True, encoding="utf-8", timeout=timeout)
        except FileNotFoundError:
            return {f"<error: 找不到 runner 指令 {cmd[0]}>"}
        except subprocess.TimeoutExpired:
            return {"<timeout>"}

        if proc.returncode != 0 and not proc.stdout.strip():
            err = (proc.stderr or "").strip()[:80] or f"exit {proc.returncode}"
            return {f"<error: {err}>"}
        return _extract_skills_from_text(proc.stdout + "\n" + proc.stderr)


def _passed(kind: str, used: set[str], watched: frozenset[str]) -> bool:
    """應觸發：載入了 `watched` 裡的技能；對照：一個都沒有載入。"""
    return bool(used & watched) == (kind == "positive")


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
    ap.add_argument("--only", metavar="SKILL", help="只跑這個技能的情境（不跑 _negatives.json）")
    ap.add_argument("--timeout", type=float, default=240, help="單次執行的上限秒數，超過記為逾時、不計入分母（預設 240）")
    ap.add_argument("--workers", type=int, default=6, help="同時執行幾個 runner（預設 6）")
    args = ap.parse_args()
    if args.workers < 1:
        ap.error("--workers 必須至少為 1")
    if args.runs < 1:
        ap.error("--runs 必須至少為 1")
    if args.timeout <= 0:
        ap.error("--timeout 必須大於 0")

    skill_names = frozenset(p.stem for p in eval_files())
    jobs = []  # (kind, skill, case_id, query, setup, watched)；載入 watched 裡任一技能就有結果
    for f in eval_files():
        data = json.loads(f.read_text(encoding="utf-8"))
        if args.only and data["skill"] != args.only:
            continue
        for c in data["cases"]:
            kind = "negative" if c.get("trigger") is False else "positive"
            jobs.append((kind, data["skill"], c["id"], c["query"], c.get("setup"), frozenset({data["skill"]})))
    if not args.only:
        jobs += [("negative", "-", c["id"], c["query"], c.get("setup"), skill_names) for c in negatives()]
    if not jobs:
        ap.error(f"evals/ 裡沒有技能 {args.only} 的情境")

    tasks = [(j, r) for j in jobs for r in range(args.runs)]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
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
                        stop_on=t[0][5],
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

    table: dict[tuple, list[bool]] = {}
    seen: dict[tuple, set[str]] = {}
    failed: dict[tuple, list[str]] = {}
    for (kind, skill, cid, _, _s, watched), used in results:
        key = (kind, skill, cid)
        table.setdefault(key, [])
        seen.setdefault(key, set())
        if reason := _failure(used):
            # 逾時或出錯的那一次另計，不算通過、也不算進分母
            failed.setdefault(key, []).append(reason)
            continue
        table[key].append(_passed(kind, used, watched))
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
