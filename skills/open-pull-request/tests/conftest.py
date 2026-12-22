"""測試共用：預設分支叫 trunk 的合成 repo，以及依檔案回應、記錄參數的假 gh。不連網。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

_CLEARED = (
    "CLAUDE_PROJECT_DIR", "CURSOR_PROJECT_DIR", "GEMINI_PROJECT_DIR", "CURSOR_VERSION", "GEMINI_CLI",
    "PR_ALLOW_DIRECT_PUSH", "ALLOW_NO_VERIFY", "PROTECTED_BRANCHES_RE",
)  # fmt: skip


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"git {' '.join(args)}：{r.stderr}"
    return r.stdout.strip()


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = t\n\temail = t@example.com\n[maintenance]\n\tauto = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """停在功能分支 feat/x；遠端預設分支是 trunk，本機也記得（`origin/HEAD`）。"""
    root = tmp_path.resolve()
    bare, path = root / "github.com" / "acme" / "demo.git", root / "repo"
    git(root, "init", "-q", "--bare", "-b", "trunk", str(bare))
    git(root, "init", "-q", "-b", "trunk", str(path))
    git(path, "commit", "-q", "--allow-empty", "-m", "init")
    git(path, "remote", "add", "origin", str(bare))
    git(path, "push", "-q", "-u", "origin", "trunk")
    git(path, "remote", "set-head", "origin", "trunk")
    git(path, "switch", "-q", "-c", "feat/x")
    return path


class FakeGh:
    """`gh.reply("pr view", {...})` 設定回應；`gh.fail("pr view", "訊息")` 讓它失敗；`gh.calls` 是收到的參數。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.log = root / "calls.log"
        root.mkdir()
        self.log.touch()

    def _path(self, command: str, suffix: str) -> Path:
        return self.root / (command.replace(" ", "-").replace("/", "_") + suffix)

    def reply(self, command: str, data: object) -> None:
        self._path(command, ".err").unlink(missing_ok=True)
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        self._path(command, ".out").write_text(text, encoding="utf-8")

    def fail(self, command: str, message: str) -> None:
        self._path(command, ".err").write_text(message, encoding="utf-8")

    @property
    def calls(self) -> list[list[str]]:
        return [line.split("\x1f") for line in self.log.read_text(encoding="utf-8").splitlines()]

    def sent(self, *prefix: str) -> list[list[str]]:
        return [c for c in self.calls if c[: len(prefix)] == list(prefix)]


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    """預設情境：三種合併方式都允許、必要的 check 是 ci、PR 42 開著。"""
    fake = FakeGh(tmp_path / "gh-replies")
    folder = tmp_path / "bin"
    folder.mkdir()
    exe = folder / "gh"
    exe.write_text(
        f'#!/bin/bash\n(IFS=$\'\\x1f\'; printf "%s\\n" "$*") >> "{fake.log}"\n'
        f'key="$1-$2"; key="${{key%%\\?*}}"; f="{fake.root}/${{key//\\//_}}"\n'
        '[ -f "$f.err" ] && { cat "$f.err" >&2; exit 1; }\n[ -f "$f.out" ] || { echo "HTTP 404" >&2; exit 1; }\ncat "$f.out"\n',
        encoding="utf-8",
    )
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    fake.reply("repo view", {
        "nameWithOwner": "acme/demo", "defaultBranchRef": {"name": "trunk"}, "deleteBranchOnMerge": True,
        "squashMergeAllowed": True, "mergeCommitAllowed": True, "rebaseMergeAllowed": True,
    })  # fmt: skip
    fake.reply("api repos/{owner}/{repo}", {"allow_auto_merge": True})
    fake.reply("api repos/{owner}/{repo}/branches/trunk", {"name": "trunk", "protected": True})
    fake.reply("api repos/{owner}/{repo}/rules/branches/trunk", [
        {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci"}]}},
    ])  # fmt: skip
    fake.reply("pr create", "https://github.com/acme/demo/pull/42")
    fake.reply("pr merge", "")
    fake.reply("pr view", {
        "number": 42, "url": "https://github.com/acme/demo/pull/42", "state": "OPEN", "isDraft": False,
        "baseRefName": "trunk", "autoMergeRequest": {"enabledAt": "2026-01-01"}, "mergeStateStatus": "BLOCKED",
        "mergeCommit": None, "headRefOid": "deadbeef",
    })  # fmt: skip
    fake.reply("pr checks", [{"name": "ci", "state": "SUCCESS", "bucket": "pass", "link": "x"}])
    return fake
