"""測試共用：每個測試一份合成 repo（含本機遠端），git 設定與環境變數都與這台機器隔離。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

# 只留系統指令與 git：看不到 wt

# PATH 上的 bash 在 Windows 可能是 WSL 的；用 Git 附的那一支。git.exe 在安裝目錄下的深度不一，往上找
GIT_ROOT = next((p for p in Path(shutil.which("git")).parents if (p / "usr" / "bin").is_dir()), None)
BASH = str(GIT_ROOT / "bin" / "bash.exe") if os.name == "nt" else "/bin/bash"
_CLEARED = (
    "CLAUDE_PROJECT_DIR", "CURSOR_PROJECT_DIR", "GEMINI_PROJECT_DIR", "CURSOR_VERSION", "GEMINI_CLI",
    "DEFAULT_BRANCH", "PROTECTED_BRANCHES_RE", "PR_QUERY", "STALE_MARKER_SECS", "LEASE_TTL_SECS",
)  # fmt: skip


def executable(path: Path, script: str, interpreter: str) -> Path:
    """寫一支假程式。Windows 不認 shebang，另外放一支 `.cmd` 交給直譯器跑。"""
    path.write_text(script, encoding="utf-8", newline="\n")
    path.chmod(0o755)
    if os.name != "nt":
        return path
    shim = path.with_name(f"{path.name}.cmd")
    shim.write_text(f'@"{interpreter}" "{path}" %*\n', encoding="utf-8")
    return shim


# 只留系統指令與 git：看不到 wt
SYSTEM_PATH = os.pathsep.join([str(GIT_ROOT / "cmd"), str(GIT_ROOT / "usr" / "bin")]) if os.name == "nt" else "/usr/bin:/bin:/usr/sbin:/sbin"


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path

    def git(self, *args: str, cwd: Path | None = None) -> str:
        r = subprocess.run(["git", *args], cwd=cwd or self.path, capture_output=True, encoding="utf-8")
        assert r.returncode == 0, f"git {' '.join(args)}：{r.stderr}"
        return r.stdout.strip()

    def sha(self, rev: str = "HEAD") -> str:
        return self.git("rev-parse", "--verify", rev)

    def commit(self, message: str, **files: str | bytes | None) -> str:
        """寫入檔案（None＝刪除；`__` 代表 `/`、`_dot_` 代表 `.`）後提交，回傳 SHA。"""
        for name, content in files.items():
            path = self.path / name.replace("__", "/").replace("_dot_", ".")
            if content is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.sha()

    def branch(self, name: str, start: str = "main") -> None:
        self.git("switch", "-q", "-c", name, start)

    def squash(self, branch: str, **extra: str | bytes | None) -> str:
        """squash 合併進 main（可多帶別的變更），更新本機記錄的 origin/main，回傳那顆 commit。"""
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--squash", f"refs/heads/{branch}")
        sha = self.commit(f"squash: {branch}", **extra)
        self.git("update-ref", "refs/remotes/origin/main", sha)
        return sha

    def advance(self, message: str = "別人的工作", **files: str | bytes | None) -> str:
        self.git("switch", "-q", "main")
        sha = self.commit(message, **files)
        self.git("update-ref", "refs/remotes/origin/main", sha)
        return sha

    def gone(self, *branches: str) -> None:
        """設成「推上過、遠端分支已刪」：有 upstream 設定，但沒有那個遠端追蹤分支。"""
        for b in branches:
            self.git("config", f"branch.{b}.remote", "origin")
            self.git("config", f"branch.{b}.merge", f"refs/heads/{b}")

    def publish(self) -> None:
        self.git("push", "-q", "origin", "refs/heads/main:refs/heads/main")

    def has_branch(self, name: str) -> bool:
        return bool(self.git("for-each-ref", f"refs/heads/{name}"))


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("template")
    env = {**os.environ, "GIT_CONFIG_GLOBAL": str(_gitconfig(root)), "GIT_CONFIG_NOSYSTEM": "1"}

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)

    git("init", "-q", "--bare", "-b", "main", "origin.git")
    git("init", "-q", "-b", "main", "repo")
    for name, text in {
        "docs/a.txt": "base\n",
        "code.txt": "l1\nl2\n",
        "old/data.yaml": "".join(f"line {i}\n" for i in range(60)),
    }.items():
        path = root / "repo" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git("-C", "repo", "add", "-A")
    git("-C", "repo", "commit", "-qm", "base")
    git("-C", "repo", "remote", "add", "origin", "ORIGIN_URL")
    git("-C", "repo", "push", "-q", str(root / "origin.git"), "main")
    git("-C", "repo", "update-ref", "refs/remotes/origin/main", "main")
    git("-C", "repo", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    return root


def _gitconfig(root: Path) -> Path:
    path, ignore = root / "gitconfig", root / "gitignore"
    ignore.touch()  # 執行者的全域 ignore 不該影響結果
    path.write_text(
        "[user]\n\tname = tester\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n[maintenance]\n\tauto = false\n"
        f"[core]\n\texcludesFile = {ignore.as_posix()}\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(_gitconfig(tmp_path)))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("ACTIVE_WINDOW_SECS", "0")  # 測試裡的 reflog 都是剛寫的


@pytest.fixture
def repo(template: Path, tmp_path: Path) -> Repo:
    """main 有一顆 commit 並已推上 `origin`（tmp_path/origin.git）。"""
    # 解析過的路徑：macOS 的暫存目錄是 symlink，git 回報的是實體路徑
    root = tmp_path.resolve()
    shutil.copytree(template / "origin.git", root / "origin.git")
    shutil.copytree(template / "repo", root / "repo")
    config = root / "repo" / ".git" / "config"
    config.write_text(config.read_text(encoding="utf-8").replace("ORIGIN_URL", (root / "origin.git").as_posix()), encoding="utf-8")
    return Repo(root / "repo")


@pytest.fixture
def fake_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """在 PATH 最前面放假程式：`fake_bin("gh", "echo hi")`，回傳它的路徑。"""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")

    def install(name: str, script: str) -> Path:
        return executable(folder / name, f"#!/bin/bash\n{script}\n", BASH)

    return install


@pytest.fixture
def no_wt(monkeypatch: pytest.MonkeyPatch) -> None:
    """這台機器有沒有裝 wt 都一樣：佔用判定與 plan.sh 都看不到它。"""
    monkeypatch.setenv("PATH", SYSTEM_PATH)


@pytest.fixture
def prs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """以 PR_QUERY 注入 PR：`prs("feat/x", number=1, merge=sha, head=sha)`；`prs.asked()` 是查過的分支。"""
    folder = tmp_path / "prs"
    folder.mkdir()
    log = folder / "asked.log"
    log.touch()
    stub = folder / "query"
    stub = executable(
        stub,
        f'#!/bin/bash\nprintf "%s\\n" "$2" >> "{log.as_posix()}"\nf="{folder.as_posix()}/${{2//\\//-}}.json"\n[ -f "$f" ] && cat "$f" || echo "[]"\n',
        BASH,
    )
    monkeypatch.setenv("PR_QUERY", str(stub))

    class Prs:
        def __call__(self, branch: str, *, number: int, merge: str, head: str, state: str = "merged") -> None:
            data = [{"number": number, "state": state, "merge_commit_sha": merge, "head_sha": head}]
            (folder / f"{branch.replace('/', '-')}.json").write_text(json.dumps(data), encoding="utf-8")

        def asked(self) -> list[str]:
            return log.read_text(encoding="utf-8").split()

    return Prs()
