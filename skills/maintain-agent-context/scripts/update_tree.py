"""更新用的 worktree 與主工作目錄：開、認、收，判斷是否已併入，快轉；git 的基本函式也在這裡。

update_pr.py、skill_locks.py 與 update_skills.py 都匯入本檔，本檔不匯入它們。
"""

from __future__ import annotations

import json
import os
import secrets
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from _git_forge import RemoteBranch, default_branch

#: 更新 worktree 靠分支前綴或目錄名 `<主工作目錄名><MARK>…` 認：目錄名由 worktrunk 決定時靠前者，
#: detached 或改過分支名靠後者
MARK = ".skills-update-"
BRANCH_PREFIX = "chore/skills-update-"
COMMIT_MESSAGE = "chore(skills): update shared skills"


class CannotRun(Exception):
    """前提不成立或 git 失敗（結束碼 2）。"""


def git(cwd: Path, *args: str, check: bool = True, stdin: str | None = None, index: Path | None = None) -> str:
    env = os.environ if index is None else {**os.environ, "GIT_INDEX_FILE": str(index)}
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, input=stdin, capture_output=True, encoding="utf-8", errors="replace",
        check=False,
    )
    if check and done.returncode:
        raise CannotRun(f"git {' '.join(args)}（{cwd}）：{done.stderr.strip()}")
    return done.stdout


def succeeds(cwd: Path, *args: str) -> bool:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=False).returncode == 0


def names(cwd: Path, *args: str, index: Path | None = None) -> set[str]:
    out = git(cwd, "diff", "--name-only", "--no-renames", "-z", *args, index=index)
    return {p for p in out.split("\0") if p}


def status(cwd: Path) -> list[tuple[str, str]]:
    out = git(cwd, "status", "--porcelain", "--no-renames", "--untracked-files=all", "-z")
    return [(row[:2], row[3:]) for row in out.split("\0") if row]


@dataclass(frozen=True)
class Repo:
    primary: Path
    #: 遠端的預設分支：給 git 用 `.ref`（完整 ref，不會被同名 tag 蓋過），顯示用 `str()`
    target: RemoteBranch
    #: 指定目錄相對於其工作樹根的位置（技能專案可能在子目錄）
    subdir: Path


def open_repo(root: Path) -> Repo:
    """找出主工作目錄與遠端預設分支，並 fetch：不在舊基準上做任何事。"""
    top = Path(git(root, "rev-parse", "--show-toplevel").strip())
    primary = Path(git(root, "worktree", "list", "--porcelain").splitlines()[0].removeprefix("worktree "))
    target = default_branch(primary, ask_remote=True)
    if target is None:
        raise CannotRun("查不到遠端的預設分支；沒有遠端就不會撞，直接跑 skills update")
    git(primary, "fetch", "--quiet", target.remote, f"+refs/heads/{target.name}:{target.ref}")
    return Repo(primary, target, root.resolve().relative_to(top.resolve()))


def update_worktrees(repo: Repo) -> list[tuple[Path, str]]:
    """（路徑, 分支名；detached 時為空字串）。"""
    found: list[tuple[Path, str]] = []
    blocks = git(repo.primary, "worktree", "list", "--porcelain").strip().split("\n\n")
    for block in blocks[1:]:  # 第一個是主工作目錄：就算停在更新分支上也不是更新 worktree
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        path = Path(fields.get("worktree", ""))
        branch = fields.get("branch", "").removeprefix("refs/heads/")
        if branch.startswith(BRANCH_PREFIX) or path.name.startswith(repo.primary.name + MARK):
            found.append((path, branch))
    return found


def quoted(path: Path) -> str:
    """貼進指令用的路徑。Windows 也寫正斜線：Git Bash、PowerShell、cmd 都認得。"""
    return shlex.quote(path.as_posix())


def worktrunk() -> str | None:
    """worktrunk 的執行檔；沒裝回 None。Windows 上 `wt` 是 Windows Terminal，worktrunk 叫 `git-wt`；
    別的工具也用這兩個名字，看版本字串確認。"""
    for name in ("git-wt",) if os.name == "nt" else ("wt", "git-wt"):
        if program := shutil.which(name):
            done = subprocess.run([program, "--version"], capture_output=True, encoding="utf-8", errors="replace", check=False)
            if done.stdout.startswith("wt "):
                return program
    return None


def add_worktree(repo: Repo, worktree_dir: Path | None) -> tuple[Path, str]:
    """從遠端預設分支開更新 worktree，回傳（路徑, 分支名）。"""
    if worktree_dir is None and (program := worktrunk()):
        branch = BRANCH_PREFIX + secrets.token_hex(4)
        done = subprocess.run(
            [program, "-C", str(repo.primary), "switch", "--create", branch, "--base", repo.target.ref,
             "--no-cd", "--no-hooks", "--format", "json"],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
            check=False,
        )  # fmt: skip
        if done.returncode:
            raise CannotRun(f"worktrunk 建不了 worktree：{done.stderr.strip()}")
        return Path(json.loads(done.stdout)["path"]), branch
    parent = worktree_dir or repo.primary.parent  # 和主工作目錄同層，相對路徑查找的結果一致
    tree = Path(tempfile.mkdtemp(prefix=repo.primary.name + MARK, dir=parent))
    branch = BRANCH_PREFIX + tree.name.rsplit("-", 1)[1]
    git(repo.primary, "worktree", "add", "--quiet", "--no-track", "-b", branch, str(tree), repo.target.ref)
    return tree, branch


def fork_point(repo: Repo, tree: Path) -> str:
    return git(tree, "merge-base", "HEAD", repo.target.ref).strip()


def is_landed(repo: Repo, tree: Path) -> bool:
    """更新改過的檔案，是否在遠端預設分支的某個 commit 上一模一樣（直推、squash、rebase 都認得）。"""
    base = fork_point(repo, tree)
    changed = names(tree, base, "HEAD")
    if not changed:
        return True
    later = git(tree, "rev-list", f"{base}..{repo.target.ref}").split()
    return any(not changed & names(tree, "HEAD", commit) for commit in later)


def differing(cwd: Path, target: str, paths: set[str]) -> set[str]:
    """工作目錄內容和 target 不同的路徑。借暫存 index 讓 git 自己比（含未追蹤、刪除、連結、檔案模式）。"""
    index = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-path", "index").strip())
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "index"
        shutil.copy2(index, scratch)  # 保留 mtime，git 的 racy 判斷才有效
        git(cwd, "update-index", "--add", "--remove", "-z", "--stdin", stdin="\0".join(paths) + "\0", index=scratch)
        return paths & names(cwd, "--cached", target, index=scratch)


def sync_primary(repo: Repo) -> list[str]:
    """主工作目錄快轉到遠端；擋路的本機改動只有和遠端內容相同的才丟掉。回傳要人處理的事。"""
    primary, target = repo.primary, repo.target
    if git(primary, "rev-parse", "--is-bare-repository").strip() == "true":
        return []
    current = git(primary, "branch", "--show-current").strip()
    if current != target.name:
        print(f"主工作目錄在 {current or 'detached HEAD'}，不是 {target.name}，沒有動它")
        return []
    if not succeeds(primary, "merge-base", "--is-ancestor", "HEAD", target.ref):
        print(f"主工作目錄有 {target} 沒有的 commit，沒有動它")
        return []

    incoming = names(primary, "HEAD", target.ref)
    blocking = [(state, path) for state, path in status(primary) if path in incoming]
    if blocking:
        if differ := differing(primary, target.ref, {path for _, path in blocking}):
            listing = "\n".join(f"  {p}" for p in sorted(differ))
            return [f"主工作目錄這些改動和 {target} 不同，沒有快轉、也沒有動任何檔案：\n{listing}"]
        if tracked := [path for state, path in blocking if state != "??"]:
            spec = "\0".join(tracked) + "\0"
            git(primary, "--literal-pathspecs", "restore", "--source=HEAD", "--staged", "--worktree",
                "--pathspec-from-file=-", "--pathspec-file-nul", stdin=spec)  # fmt: skip
        for state, path in blocking:
            if state == "??":
                (primary / path).unlink()
    git(primary, "merge", "--quiet", "--ff-only", target.ref)
    print(f"主工作目錄已在 {git(primary, 'log', '-1', '--format=%h %s').strip()}")
    return []


def remove_worktree(repo: Repo, tree: Path, branch: str, *, force: bool = False) -> bool:
    if not succeeds(repo.primary, "worktree", "remove", *(["--force"] if force else []), str(tree)):
        return False
    if branch.startswith(BRANCH_PREFIX):  # 內容已確認併入（或是本腳本剛建的空分支）；squash 併入時 -d 會拒絕
        git(repo.primary, "branch", "--quiet", "-D", branch)
    return True
