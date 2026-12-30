"""測試共用：git 設定、環境變數與 gh 都和這台機器隔離；不連網。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
import _hook_runtime as hr  # noqa: E402
import update_pr  # noqa: E402
import update_skills  # noqa: E402
import update_tree  # noqa: E402

# 宿主帶給掛鉤的變數（名稱取自宿主清單）與本技能自己讀的變數
_CLEARED = (*hr.host_env(), "ALLOW_CLAUDE_MD")

# PATH 上的 bash 在 Windows 可能是 WSL 的、或根本沒有；用 Git 附的那一支
GIT_ROOT = next((p for p in Path(shutil.which("git")).parents if (p / "usr" / "bin").is_dir()), None)
BASH = str(GIT_ROOT / "bin" / "bash.exe") if os.name == "nt" else "bash"


#: `.cmd` 收到的參數重新逐一加引號再交給 bash：MSYS 對沒加引號的參數做 glob 與大括號展開
#: （`{owner}` 會掉大括號，`.[]` 會讓它當掉）
_QUOTED = '''import subprocess, sys
def quoted(arg):
    line = subprocess.list2cmdline([arg])
    return line if line.startswith('"') else '"' + line + "\\\\" * (len(line) - len(line.rstrip("\\\\"))) + '"'
sys.exit(subprocess.run(" ".join(map(quoted, sys.argv[1:]))).returncode)
'''


def executable(path: Path, script: str) -> None:
    """寫一支假的 bash 程式。Windows 不認 shebang，另外放一支 `.cmd` 交給 bash 跑。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8", newline="\n")
    path.chmod(0o755)
    if os.name == "nt":
        launcher = path.with_name("_quoted.py")
        launcher.write_text(_QUOTED, encoding="utf-8")
        shim = f'@"{sys.executable}" "{launcher}" "{BASH}" "{path}" %*\n'
        path.with_name(f"{path.name}.cmd").write_text(shim, encoding="utf-8")


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8")
    assert r.returncode == 0, f"git {' '.join(args)}：{r.stderr}"
    return r.stdout.strip()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path.resolve()


@pytest.fixture(autouse=True)
def isolated(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
    # 執行者的全域 ignore 可能含 .claude/；預設分支刻意不叫 main，程式不能靠猜名稱
    ignore = write(root / "etc" / "ignore", "")
    # Git for Windows 預設不建軟連結，測試的 repo 要建得出來
    symlinks = "\tsymlinks = true\n" if os.name == "nt" else ""
    config = write(
        root / "etc" / "gitconfig",
        f"[init]\n\tdefaultBranch = trunk\n[user]\n\tname = t\n\temail = t@example.com\n"
        f"[core]\n\texcludesFile = {ignore.as_posix()}\n{symlinks}[maintenance]\n\tauto = false\n",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (root / "bin").mkdir()
    path = [str(root / "bin"), os.environ["PATH"]]
    if os.name == "nt":
        path.insert(1, str(GIT_ROOT / "bin"))
    monkeypatch.setenv("PATH", os.pathsep.join(path))


# ---- 更新流程：臨時的 bare origin、主工作目錄與另一個 clone；更新指令與 gh 都是假的

DEMO = "pkg/.agents/skills/demo"  # 技能專案在 repo 的子目錄
LOCK = "pkg/skills-lock.json"
UPDATE = "printf 'v2\\n' > .agents/skills/demo/SKILL.md; printf 'new\\n' > '.agents/skills/demo/新 檔.md'; rm -f .agents/skills/demo/old.md"
BUMP = f"{UPDATE}; sed 's/\"1\"/\"2\"/' skills-lock.json > l && mv l skills-lock.json"
PR_URL = "https://example.test/pull/1"


def lock(source: str, version: int) -> str:
    entry = {"source": source, "sourceType": "github", "computedHash": str(version)}
    return json.dumps({"skills": {"demo": entry}}) + "\n"


class World:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
        self.origin, self.primary, self.other = root / "origin.git", root / "primary", root / "other"
        self.gh = root / "gh"
        self.output = ""
        self._patch, self._capfd = monkeypatch, capfd
        git(root, "init", "-q", "--bare", str(self.origin))
        git(root, "clone", "-q", str(self.origin), str(self.primary))
        write(self.primary / DEMO / "SKILL.md", "v1\n")
        write(self.primary / DEMO / "old.md", "old\n")
        write(self.primary / LOCK, lock("acme/skills", 1))
        write(self.primary / "README.md", "doc\n")
        self.push(self.primary, "v1")
        git(root, "clone", "-q", str(self.origin), str(self.other))

    def push(self, tree: Path, message: str) -> None:
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", message)
        git(tree, "push", "-q", "origin", "HEAD:trunk")

    def land(self, message: str = "squashed") -> None:
        """另一個 clone 用自己的 commit 併入同樣內容（等同 squash 併入）。"""
        git(self.other, "pull", "-q")
        subprocess.run([BASH, "-c", UPDATE], cwd=self.other / "pkg", check=True)
        self.push(self.other, message)

    def run(self, *args: str, answer: str | None = None) -> int:
        """`answer` 是終端機前的人的回答；None 代表沒有終端機。該問卻沒問會失敗。"""
        asked: list[str] = []

        def reply(prompt: str) -> str:
            asked.append(prompt)
            return answer or ""

        self._patch.setattr(update_skills, "interactive", lambda: answer is not None)
        self._patch.setattr("builtins.input", reply)
        self._patch.chdir(self.primary / "pkg")
        self._capfd.readouterr()
        code = update_skills.main(args)
        captured = self._capfd.readouterr()
        self.output, self.asked = captured.out + captured.err, asked
        return code

    def start(self, *args: str, update: str = UPDATE, answer: str | None = None) -> int:
        return self.run("start", *args, "--", "bash", "-c", update, answer=answer)

    def trusting(self, update: str = BUMP) -> int:
        return self.start("--trust", "acme/skills", update=update)

    @property
    def tree(self) -> Path:
        (path,) = self.primary.parent.glob("primary.skills-update-*")
        return path

    @property
    def tidy(self) -> bool:
        """沒有更新 worktree、沒有更新分支、主工作目錄乾淨且等於遠端。"""
        p = self.primary
        return (
            len(git(p, "worktree", "list").splitlines()) == 1
            and not git(p, "branch", "--list", "chore/*")
            and not git(p, "status", "--porcelain")
            and git(p, "rev-parse", "HEAD") == git(self.origin, "rev-parse", "trunk")
        )

    def published(self, file: str = "SKILL.md") -> str:
        return git(self.origin, "show", f"trunk:{DEMO}/{file}")

    def github(self, *rules: str) -> None:
        """這個 repo 在 GitHub 上，預設分支有這些規則。"""
        write(self.gh / "rules", json.dumps([{"type": r} for r in rules]))

    def pull_request(self, **fields: object) -> None:
        """之後 `gh pr view` 看到的 PR（head 由假 gh 填入目前的更新分支）；預設是檢查全過、可併入。"""
        view = {
            "state": "OPEN", "isDraft": False, "mergeStateStatus": "CLEAN", "reviewDecision": "",
            "statusCheckRollup": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}],
        }  # fmt: skip
        write(self.gh / "view", json.dumps(view | fields))

    def worktrunk(self, real: object) -> Path:
        """裝上假的 worktrunk：樹建在它自己設定的 `trees/` 下。回傳那個目錄。"""
        trees = self.primary.parent / "trees"
        for name in ("wt", "git-wt"):
            executable(self.primary.parent / "bin" / name, f"""#!/bin/bash
[ "$1" = --version ] && {{ echo "wt v0.0.0"; exit 0; }}
primary=$2 branch=$5 base=$7
path="{trees.as_posix()}/$(basename "$primary").${{branch//\\//-}}-wt"
git -C "$primary" worktree add -q --no-track -b "$branch" "$path" "$base" >&2 || exit 1
printf '{{"path": "%s"}}\\n' "$path"
""")  # fmt: skip
        self._patch.setattr(update_tree, "worktrunk", real)
        return trees

    def pre_push(self, script: str) -> None:
        write(self.primary / ".git/hooks/pre-push", f"#!/bin/sh\n{script}\n").chmod(0o755)


@pytest.fixture
def world(root: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> World:
    w = World(root, monkeypatch, capfd)
    # 預設當作沒裝 worktrunk：本機裝的那套會照使用者設定把樹建到別處
    monkeypatch.setattr(update_tree, "worktrunk", lambda: None)
    # 沒有 rules 檔就當作沒登入；pr create 之後 pr list 才查得到。沒設定 view 檔時查不到 PR 狀態（不併入）。
    # pr merge 在 origin 上用更新分支的 tree 疊一個新 commit，等同 squash 併入
    monkeypatch.setattr(update_pr, "MERGE_POLL", 0)
    monkeypatch.setattr(update_pr, "MERGE_TIMEOUT", 0)
    monkeypatch.setattr(update_pr, "CHECKS_GRACE", 0)
    executable(root / "bin" / "gh", f"""#!/bin/bash
cd "{w.gh.as_posix()}" 2>/dev/null && [ -f rules ] || {{ echo "not logged in" >&2; exit 1; }}
case "$1 $2" in
  "api "*/rules/branches/trunk*) cat rules ;;
  "pr list") case "$*" in *"--state merged"*) cat merged 2>/dev/null; true ;; *) [ ! -f pr ] || cat pr ;; esac ;;
  "pr create") printf '%s\\n' "$*" > created; echo {PR_URL} | tee pr ;;
  "pr view")
    [ -f view ] || exit 1
    head=$(git -C "{w.origin.as_posix()}" for-each-ref --format='%(objectname)' 'refs/heads/chore/*')
    sed "s/^{{/{{\\"headRefOid\\": \\"$head\\", /" view ;;
  "pr merge")
    printf '%s\\n' "$*" > merge-args
    cd "{w.origin.as_posix()}"
    head=$(git for-each-ref --format='%(objectname)' 'refs/heads/chore/*')
    new=$(git -c user.name=gh -c user.email=gh@example.test commit-tree "$head^{{tree}}" -p trunk -m squash)
    git update-ref refs/heads/trunk "$new"
    echo "$head" > "{w.gh.as_posix()}/merged"
    rm "{w.gh.as_posix()}/pr"
    sed 's/"OPEN"/"MERGED"/' "{w.gh.as_posix()}/view" > "{w.gh.as_posix()}/v" && mv "{w.gh.as_posix()}/v" "{w.gh.as_posix()}/view" ;;
  "repo view") cat repo 2>/dev/null || echo '{{}}' ;;
  *) exit 1 ;;
esac
""")  # fmt: skip
    return w


@pytest.fixture
def gated(world: World) -> World:
    world.pre_push("exit 0")
    return world
