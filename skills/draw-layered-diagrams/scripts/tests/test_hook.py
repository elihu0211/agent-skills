"""hook.py：編輯後檢查規格（預設不畫圖）、--render-on-edit 重畫、收尾依 git 驗規格與 PNG、品牌改了驗整個專案。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

from conftest import EXAMPLES, SCRIPTS

HOOK = SCRIPTS / "hook.py"


def hook(project, *args, payload=None, chrome=None) -> subprocess.CompletedProcess:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    if chrome:
        env["CHROME_PATH"] = str(chrome)
    stdin = "{}" if payload is None else json.dumps({"tool_input": {"file_path": str(payload)}})
    return subprocess.run([sys.executable, str(HOOK), *args], input=stdin, env=env, capture_output=True, text=True,
                          encoding="utf-8", check=False)


def git(project, *args):
    subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)


def test_edit_and_stop_cycle(tmp_path, fake_chrome):
    git(tmp_path, "init", "-q")
    spec = tmp_path / "d.yml"
    shutil.copy(EXAMPLES / "three-tier-web.yml", spec)
    done = hook(tmp_path, "--stop", chrome=fake_chrome)
    assert done.returncode == 2 and "PNG" in done.stderr
    done = hook(tmp_path, payload=spec, chrome=fake_chrome)
    assert done.returncode == 0 and "additionalContext" in done.stdout and not (tmp_path / "d.png").exists()
    done = hook(tmp_path, "--render-on-edit", payload=spec, chrome=fake_chrome)
    assert done.returncode == 0 and "additionalContext" in done.stdout and (tmp_path / "d.png").is_file()
    done = hook(tmp_path, "--stop", chrome=fake_chrome)
    assert done.returncode == 0, done.stderr
    assert hook(tmp_path, "--adapter", "plain", "--files", str(spec), chrome=fake_chrome).returncode == 0


def test_bad_spec_blocks_and_other_files_pass(tmp_path):
    git(tmp_path, "init", "-q")
    bad = tmp_path / "bad.yml"
    bad.write_text("title: 壞\nbands:\n  - color: nope\n", encoding="utf-8")
    done = hook(tmp_path, payload=bad)
    assert done.returncode == 2 and "bands[1].color" in done.stderr
    done = hook(tmp_path, payload=tmp_path / ".git" / "config")
    assert done.returncode == 0 and not done.stdout.strip()


def test_environment_error_warns_without_blocking(tmp_path):
    """截圖失敗是這台機器的問題，不是規格的錯：警告、不擋編輯。"""
    git(tmp_path, "init", "-q")
    spec = tmp_path / "d.yml"
    shutil.copy(EXAMPLES / "three-tier-web.yml", spec)
    done = hook(tmp_path, "--render-on-edit", payload=spec, chrome=shutil.which("true"))
    assert done.returncode == 0 and "systemMessage" in done.stdout and "截圖失敗" in done.stdout
