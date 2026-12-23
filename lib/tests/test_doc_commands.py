"""文件裡家目錄安裝的 pre-commit `entry` 照 pre-commit 的方式執行：以 shlex 拆開、不經過 shell，所以 `$HOME` 不會展開。"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2] / "skills"
ENTRY = re.compile(r"^ +entry: '(.*~/\.agents/skills/.*)'$", re.MULTILINE)
DOCS = [(p.parents[1].name, m) for p in sorted(SKILLS.glob("*/references/integration.md")) for m in ENTRY.findall(p.read_text(encoding="utf-8"))]


@pytest.mark.parametrize(("skill", "entry"), DOCS, ids=[skill for skill, _ in DOCS])
def test_home_install_entry_runs(tmp_path: Path, skill: str, entry: str) -> None:
    copy = tmp_path / ".agents" / "skills" / skill
    shutil.copytree(SKILLS / skill, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "_output"))
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    for key, sub in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python")):  # 換 HOME 後沿用本機的 uv 目錄
        env[key] = subprocess.run(["uv", sub, "dir"], capture_output=True, encoding="utf-8", check=True).stdout.strip()
    command = [*shlex.split(entry.replace("''", "'")), "--help"]  # YAML 單引號字串裡 '' 代表 '
    done = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", errors="replace", check=False)
    assert done.returncode == 0 and "usage:" in done.stdout, done.stderr
