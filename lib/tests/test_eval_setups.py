"""每個 evals 情境的 `setup` 都建得出來；建不出來時，量測的就不是 query 說的那個狀態。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import _eval_setup as es  # noqa: E402

FILES = [p for p in sorted((ROOT / "evals").glob("*.json")) if not p.name.startswith("_")]
SETUPS = {f"{p.stem}:{c['id']}": c["setup"] for p in FILES for c in json.loads(p.read_text(encoding="utf-8"))["cases"] if "setup" in c}
needs_bash = pytest.mark.skipif(sys.platform == "win32", reason="Windows 的 bash 可能是 WSL，路徑對不上")
needs_posix_names = pytest.mark.skipif(sys.platform == "win32", reason="情境刻意用了 Windows 建不出來的檔名")
# https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file
NOT_ON_WINDOWS = re.compile(r'[<>:"|?*\\\x00-\x1f]|(?:^|/)(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:[./]|$)|[ .](?:/|$)', re.I)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8", check=True).stdout.strip()


def marks(setup: dict) -> list:
    names = [*setup.get("files", {}), *setup.get("dirty", {})]
    return [needs_bash] * ("commands" in setup) + [needs_posix_names] * any(map(NOT_ON_WINDOWS.search, names))


def test_names_windows_rejects() -> None:
    bad = ["notes/aux.md", "notes/10:30 會議.md", "NUL", "a /b.md", "docs./x"]
    good = ["docs/auxiliary.md", ".github/ci.yml", "a b.md", "會議.md", "x/console.py"]
    assert [n for n in bad + good if NOT_ON_WINDOWS.search(n)] == bad


@pytest.mark.parametrize("name", [pytest.param(n, marks=marks(s)) for n, s in SETUPS.items()])
def test_every_setup_builds(tmp_path: Path, name: str) -> None:
    es.build(tmp_path, SETUPS[name])


@needs_bash
def test_commands_run_after_checkout_and_before_dirty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))  # 從 git hook 裡執行時會繼承到
    repo = tmp_path / "repo"
    repo.mkdir()
    clone = ["git clone -q --bare . .git/origin.git", "git remote add origin .git/origin.git", "git push -q -u origin feat/x"]
    commit = "echo 2 > a.txt && git commit -qam second"
    es.build(repo, {"files": {"a.txt": "1\n"}, "checkout": "feat/x", "commands": [*clone, commit], "dirty": {"a.txt": "3\n"}})
    monkeypatch.delenv("GIT_DIR")
    assert git(repo, "log", "--format=%s %an", "origin/feat/x..") == "second eval"
    assert (git(repo, "show", "HEAD:a.txt"), git(repo, "status", "--porcelain")) == ("2", "M a.txt")
    assert not (tmp_path / "elsewhere").exists()


@needs_bash
@pytest.mark.parametrize("command", ["false | true", "echo $UNSET_NAME", "git push -q origin main"])
def test_a_failing_command_stops_the_setup(tmp_path: Path, command: str) -> None:
    with pytest.raises(es.SetupError):
        es.build(tmp_path, {"commands": [command], "dirty": {"a.txt": ""}})
    assert not (tmp_path / "a.txt").exists()
