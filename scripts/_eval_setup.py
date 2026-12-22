"""把 evals 情境的 `setup` 建成 git repo，讓 agent 看到的狀態和 query 說的一致。

依這個順序建，鍵都可省略：

- files：{路徑: 內容}，寫入後成為第一個 commit
- branches：[名稱]；worktrees：[分支名稱]，建在 `.wt/`；checkout：新建並切換過去的分支
- commands：[bash 指令]，在 repo 根逐條執行；要有遠端、合併過的 PR 或更多 commit 時用。
  遠端放 `.git/origin.git`，工作樹才不會多出檔案
- dirty：{路徑: 內容}，最後才寫入、不提交
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

KEYS = {"files", "branches", "worktrees", "checkout", "commands", "dirty"}
TIMEOUT = 60  # 秒；每一條指令
IDENTITY = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER") for key, value in (("NAME", "eval"), ("EMAIL", "eval@example.com"))}


class SetupError(Exception):
    """某一步沒做成；環境和情境描述不符，不該拿去量測。"""


def _run(repo: Path, *command: str) -> None:
    # 繼承來的 GIT_DIR 之類（例如從 git hook 裡執行）會讓指令改到別的 repo，全部拿掉
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | IDENTITY
    try:
        subprocess.run(
            command, cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
            timeout=TIMEOUT, check=True,
        )  # fmt: skip
    except subprocess.CalledProcessError as e:
        reason = (e.stderr.strip() or f"結束碼 {e.returncode}").splitlines()[-1]
        raise SetupError(f"{command[-1]!r}：{reason}") from e
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SetupError(f"{command[-1]!r}：{e}") from e


def _write(repo: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")


def build(repo: Path, setup: dict[str, Any]) -> None:
    """在 `repo`（可以已有檔案，會一起進第一個 commit）建出 `setup` 描述的狀態。"""
    _run(repo, "git", "init", "-q", "-b", "main")
    _write(repo, setup.get("files", {}))
    _run(repo, "git", "add", "-A")
    _run(repo, "git", "commit", "-q", "--allow-empty", "-m", "init")
    for branch in setup.get("branches", []):
        _run(repo, "git", "branch", branch)
    for i, branch in enumerate(setup.get("worktrees", [])):
        _run(repo, "git", "worktree", "add", "-q", f".wt/wt{i}", "-b", branch)
    if "checkout" in setup:
        _run(repo, "git", "switch", "-q", "-c", setup["checkout"])
    for command in setup.get("commands", []):
        _run(repo, "bash", "-euo", "pipefail", "-c", command)
    _write(repo, setup.get("dirty", {}))
