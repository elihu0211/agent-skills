"""hook.py：擋下整批加入、跳過 hook、直接提交或推上受保護分支；看不準的寫法一律擋。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import hook
import pytest
from conftest import SCRIPTS, git

HEREDOC = "git commit -m \"$(cat <<'EOF'\ndon't\nEOF\n)\""


def check(cmd: str, repo: Path, cwd: Path | None = None) -> str | None:
    return hook.detect_violation(cmd, cwd or repo, repo)


# ---- 在功能分支上 -------------------------------------------------------------


@pytest.mark.parametrize(
    "cmd",
    [
        "git add .",
        "git add ./",
        "git add './*'",
        "git add '**'",
        "git add ..",
        "git add :/",
        "git add ':(top)'",
        "git add -A",
        "git add -u",
        "git add --al",
        "git add --no-ignore-removal",
        "git add -- .",
        "git add ':!secrets.env'",
        "git add ':(exclude)*.env' ':^tmp'",
        "git stage .",
        "command git add .",
        'bash -c "git add ."',
        "git commit -am x",
        "git commit -a -m x",
        "git commit --all -m x",
        "git commit --no-verify -m x",
        "git commit --no-verif -m x",
        "git commit -nm x",
        "git push --no-verify origin feat/x",
        "git push --no-veri origin feat/x",
        "git push --all origin",
        "git push --branches origin",
        "git push --mirr origin",
        "git push origin :",
        "git push origin 'refs/heads/*'",
        "git push origin HEAD:refs/heads/trunk",
        "git push origin HEAD:heads/trunk",
        "git push origin HEAD:refs/heads/main",
        "git push origin +main",
        "git push origin HEAD:release/1.0",
        "git push --recurse-submodules check origin trunk",
        "git push --push-opt x origin trunk",
        f"{HEREDOC} && git push origin main",
        f"{HEREDOC}; git add -A",
        f"{HEREDOC} && git push --no-verify origin feat/x",
        "git commit -m $'it\\'s done' && git push origin main",
        "cat <<EOF\n$(git push origin trunk)\nEOF",
        "echo $[1<<2]\ngit push origin trunk",
        'gh pr create --title x --body "$(cat <<EOF\nhi\nEOF\n)"',
        "cat <<EOF > body.md\nhi\nEOF\ngh pr create --body-file body.md",
    ],
)
def test_denied(repo: Path, cmd: str) -> None:
    assert check(cmd, repo)


@pytest.mark.parametrize(
    "cmd",
    [
        "git add hi.txt docs/a.md",
        "git add ./hi.txt './.github/x.md' 'docs/*.md'",
        "git add docs ':!docs/secret.md'",
        "git commit -m x",
        "git commit --amend --no-edit && git commit --allow-empty -m x",
        "git commit -uno -m x",
        "git commit -Sdeadbeef -m x",
        "git commit -U 5 -m x",
        'git commit -m "-n flag"',
        'git commit -m "gh pr create <<EOF"',
        "git push",
        "git push -u origin feat/x",
        "git push -n origin feat/x",
        "git push origin HEAD",
        "gh pr create --title x --body-file body.md",
        "gh pr create --title x --body \"$(cat <<'EOF'\nhi\nEOF\n)\"",
        'echo "gh pr create <<EOF"',
        "cat <<'EOF'\ngh pr create <<EOF\nEOF",
    ],
)
def test_allowed(repo: Path, cmd: str) -> None:
    assert check(cmd, repo) is None


def test_bare_push_follows_the_configured_destination(repo: Path) -> None:
    """功能分支追蹤主幹、又設了 push.default=upstream 時，裸推會推上主幹。"""
    git(repo, "branch", "-q", "--set-upstream-to", "origin/trunk")
    assert check("git push", repo) is None  # 預設的 simple 會拒絕名稱不同的目的地
    git(repo, "config", "push.default", "upstream")
    assert "trunk" in (check("git push", repo) or "")


def test_git_alias(repo: Path) -> None:
    git(repo, "config", "alias.save", "!git add -A && git commit -m wip")
    git(repo, "config", "alias.ship", "push origin HEAD:trunk")
    assert check("git save", repo) and check("git ship", repo)


# ---- 在預設分支上 -------------------------------------------------------------


@pytest.fixture
def on_trunk(repo: Path) -> Path:
    git(repo, "switch", "-q", "trunk")
    return repo


@pytest.mark.parametrize(
    "cmd",
    [
        "git commit -m ok",
        "git push",
        "git push -u origin HEAD",
        "git push origin @",
        # commit 不一定落在新分支
        "git switch -c feat/y; git commit -m y",
        "git switch -c feat/y\ngit commit -m y",
        "git switch -c feat/y || git commit -m y",
        "true || git switch -c feat/y && git commit -m y",
        "git switch -c feat/y || true && git commit -m y",
        "git switch -c feat/y | cat && git commit -m y",
        "(git switch -c feat/y || true) && git commit -m y",
        "! git switch -c feat/y && git commit -m y",
        "git switch feat/x && git commit -m y",
        "git switch -C release/1.0 && git commit -m y",
        'git switch -C "$B" && git commit -m y',
        "git switch -c feat/y --help && git commit -m y",
        "git switch -c feat/y && git switch trunk && git commit -m y",
        "git switch -c feat/y && cd /tmp && git commit -m y",
        "git switch -c feat/y && ./release.sh && git commit -m y",
        'git switch -c feat/y && git commit -m "$(git switch trunk)"',
        "git -C other switch -c feat/y && git commit -m y",
        "git switch -c feat/y && GIT_DIR=/x/.git git commit -m y",
        "git switch -c feat/y && git commit -m a; git commit -m b",
        # 新分支上的 commit 放行，不影響其他規則
        "git switch -c feat/y && git commit -nm y",
        "git switch -c feat/y && git commit -m y && git push origin trunk",
    ],
)
def test_denied_on_default_branch(on_trunk: Path, cmd: str) -> None:
    assert check(cmd, on_trunk)


@pytest.mark.parametrize(
    "cmd",
    [
        "git push origin feat/x",
        "git push --tags",
        "git push origin refs/tags/v1",
        "git switch -c feat/y && git commit -m y",
        "git checkout -b feat/y && git add hi.txt && git commit -m y",
        "git switch -c feat/y origin/trunk &&\ngit commit -m \"$(cat <<'EOF'\nfeat: y\nEOF\n)\"",
    ],
)
def test_allowed_on_default_branch(on_trunk: Path, cmd: str) -> None:
    assert check(cmd, on_trunk) is None


@pytest.mark.parametrize("remote", ["origin", "upstream"])
def test_default_branch_renamed_on_the_remote(on_trunk: Path, remote: str) -> None:
    """遠端把預設分支改名、本機 fetch --prune 之後，`<遠端>/HEAD` 指向已不存在的分支；記錄的名字仍受保護。"""
    if remote != "origin":
        git(on_trunk, "remote", "rename", "origin", remote)
        git(on_trunk, "remote", "add", "origin", "elsewhere")
    git(on_trunk, "update-ref", "-d", f"refs/remotes/{remote}/trunk")
    assert git(on_trunk, "symbolic-ref", f"refs/remotes/{remote}/HEAD") == f"refs/remotes/{remote}/trunk"
    for cmd in ("git commit -m x", "git push", f"git push {remote} trunk"):
        assert check(cmd, on_trunk), cmd
    assert check(f"git push {remote} feat/x", on_trunk) is None


@pytest.mark.parametrize("cmd", ["git commit -m x", "git push origin HEAD:trunk", "git push --all origin"])
def test_denial_names_the_direct_push_setting(on_trunk: Path, cmd: str) -> None:
    """repo 規定直接推主幹時，擋下的訊息要說怎麼放行，而且由使用者設定。"""
    reason = check(cmd, on_trunk) or ""
    assert "direct_push" in reason and "由使用者" in reason


# ---- 指令指到別的目錄 -----------------------------------------------------------


def test_other_directory(on_trunk: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert check("cd ~nobody-here && git push origin main", on_trunk)  # 展不開的家目錄不能讓守衛當掉
    for cmd in (f"git -C {on_trunk} commit -m x", f"cd {on_trunk} && git commit -m x", f"cd {on_trunk}; git push"):
        assert check(cmd, elsewhere, elsewhere), cmd
    same = f"git -C {on_trunk} switch -c feat/y && git -C {on_trunk} commit -m y"
    assert check(same, elsewhere, elsewhere) is None


def test_direct_push_needs_both_repos(on_trunk: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    git(tmp_path, "init", "-q", "-b", "main", str(other))
    settings = on_trunk / hook.CONFIG
    settings.parent.mkdir()
    settings.write_text('{"direct_push": true}\n', encoding="utf-8")
    assert check("git commit -m ok", on_trunk) is None
    assert check("git push origin trunk", on_trunk) is None
    assert check(f"git -C {other} commit -m x", on_trunk)  # 目前專案的設定不套用到別的 repo
    assert hook.detect_violation(f"git -C {on_trunk} commit -m ok", other, other)  # 只有對方宣告也不夠
    (other / hook.CONFIG).parent.mkdir()
    (other / hook.CONFIG).write_text('{"direct_push": true}\n', encoding="utf-8")
    assert check(f"git -C {other} commit -m x", on_trunk) is None


def test_direct_push_setting_covers_linked_worktrees(on_trunk: Path, tmp_path: Path) -> None:
    (on_trunk / hook.CONFIG).parent.mkdir()
    (on_trunk / hook.CONFIG).write_text('{"direct_push": true}\n', encoding="utf-8")
    git(on_trunk, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "develop")
    assert check(f"git -C {tmp_path / 'wt'} commit -m x", on_trunk) is None


@pytest.mark.parametrize("text", ["not json", "[]", '{"direct_push": "yes"}', '{"direct_push": false}'])
def test_direct_push_must_be_exactly_true(on_trunk: Path, text: str) -> None:
    (on_trunk / hook.CONFIG).parent.mkdir()
    (on_trunk / hook.CONFIG).write_text(text, encoding="utf-8")
    assert check("git commit -m x", on_trunk)


# ---- 環境變數 ------------------------------------------------------------------


def test_environment_switches(on_trunk: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PR_ALLOW_DIRECT_PUSH", "1")
    assert check("git push origin trunk", on_trunk) is None
    assert check("git commit --no-verify -m x", on_trunk)
    monkeypatch.setenv("ALLOW_NO_VERIFY", "1")
    assert check("git commit --no-verify -m x", on_trunk) is None
    assert check("git add .", on_trunk)


def test_protected_branches_re(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert check("git push origin HEAD:prod/1.0", repo) is None
    monkeypatch.setenv("PROTECTED_BRANCHES_RE", "^prod/")
    assert check("git push origin HEAD:prod/1.0", repo)
    assert check("git push origin HEAD:trunk", repo)  # 預設分支不靠名稱規則
    monkeypatch.setenv("PROTECTED_BRANCHES_RE", "^(prod")
    assert "PROTECTED_BRANCHES_RE" in (check("git push origin feat/x", repo) or "")


# ---- 以宿主的方式執行 -----------------------------------------------------------


@pytest.mark.parametrize(
    ("adapter", "tool", "expected"),
    [("claude", "Bash", '"permissionDecision": "deny"'), ("gemini", "run_shell_command", '"decision": "deny"')],
)
def test_host_output(repo: Path, adapter: str, tool: str, expected: str) -> None:
    payload = {"cwd": str(repo), "tool_name": tool, "tool_input": {"command": "git push origin trunk"}}
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "hook.py"), "--guard", "--adapter", adapter]
    r = subprocess.run(cmd, input=json.dumps(payload), capture_output=True, encoding="utf-8", check=False)
    assert r.returncode == 0 and expected in r.stdout, r.stderr


@pytest.mark.parametrize(("command", "code"), [("git add .", 1), ("git add hi.txt", 0)])
def test_plain_exit_code(repo: Path, command: str, code: int) -> None:
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "hook.py"), "--guard", "--adapter", "plain"]
    assert subprocess.run([*cmd, "--command", command], cwd=repo, capture_output=True, check=False).returncode == code
