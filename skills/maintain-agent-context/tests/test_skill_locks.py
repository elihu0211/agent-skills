"""skill_locks.py：技能衍生的 uv.lock 隨更新重鎖。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from conftest import BUMP, DEMO, World, write


def project(name: str, dependency: str = "", path: str = "") -> str:
    text = f'[project]\nname = "{name}"\nversion = "1"\nrequires-python = ">=3.11"\n'
    if dependency:
        text += f'dependencies = ["{dependency}"]\n[tool.uv.sources]\n{dependency} = {{ path = "{path}" }}\n'
    return text


#: 新版技能的引擎多了一個相依（本機路徑，解析不連網）
ADD_DEPENDENCY = (
    f"{BUMP}; mkdir -p .agents/skills/demo/extra; "
    f"printf '%s' '{project('extra')}' > .agents/skills/demo/extra/pyproject.toml; "
    f"printf '%s' '{project('engine', 'extra', '../extra')}' > .agents/skills/demo/engine/pyproject.toml"
)


def uv_lock(directory: Path, *args: str) -> int:
    return subprocess.run(["uv", "lock", "--project", str(directory), *args], capture_output=True, check=False).returncode


def add_uv_project(world: World, directory: str, source: str) -> Path:
    env = world.primary / directory
    write(env / "pyproject.toml", project("env", "engine", source))
    assert uv_lock(env) == 0
    return env


@pytest.fixture
def engine(gated: World, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("UV_OFFLINE", "1")
    write(gated.primary / DEMO / "engine/pyproject.toml", project("engine"))
    return gated


def test_relocks_what_the_skill_update_made_stale(engine: World) -> None:
    env = add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    engine.push(engine.primary, "uv project")

    assert engine.trusting(ADD_DEPENDENCY) == 0 and engine.tidy
    assert uv_lock(env, "--check") == 0 and 'name = "extra"' in (env / "uv.lock").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="Windows 的 git 預設不建連結")
def test_relocks_through_a_link_into_the_skill(engine: World) -> None:
    (engine.primary / "engine-link").symlink_to("pkg/.agents/skills/demo/engine")
    env = add_uv_project(engine, "env", "../engine-link")
    engine.push(engine.primary, "uv project")

    # 經連結時 uv 以連結的位置解析引擎自己的相對路徑，所以這裡只改版本，不加巢狀的 path 相依
    newer = project("engine").replace('version = "1"', 'version = "2"')
    update = f"{BUMP}; printf '%s' '{newer}' > .agents/skills/demo/engine/pyproject.toml"
    assert engine.trusting(update) == 0 and engine.tidy and uv_lock(env, "--check") == 0


def test_repairs_a_lock_that_is_already_stale(engine: World) -> None:
    """鎖定檔早就過期、技能沒有新版：也要收斂，不能一直卡在守門。"""
    env = add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    write(engine.primary / DEMO / "extra/pyproject.toml", project("extra"))
    write(engine.primary / DEMO / "engine/pyproject.toml", project("engine", "extra", "../extra"))
    engine.push(engine.primary, "stale lock")
    assert uv_lock(env, "--check") != 0

    assert engine.trusting("true") == 0 and engine.tidy and uv_lock(env, "--check") == 0


def test_leaves_locks_that_do_not_depend_on_skills(engine: World) -> None:
    write(engine.primary / "lib/pyproject.toml", project("engine"))
    env = add_uv_project(engine, "env", "../lib")
    write(engine.primary / "lib/pyproject.toml", project("engine", "extra", "../extra"))
    write(engine.primary / "extra/pyproject.toml", project("extra"))
    engine.push(engine.primary, "unrelated stale lock")
    before = (env / "uv.lock").read_text(encoding="utf-8")

    assert engine.trusting() == 0 and (env / "uv.lock").read_text(encoding="utf-8") == before


def test_relock_in_place(engine: World) -> None:
    """自己跑 skills update 的腳本與 CI：--check 只列出，relock 直接改目前的 checkout。"""
    env = add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    engine.push(engine.primary, "uv project")
    assert engine.run("relock", "--check") == 0
    write(engine.primary / DEMO / "extra/pyproject.toml", project("extra"))
    write(engine.primary / DEMO / "engine/pyproject.toml", project("engine", "extra", "../extra"))
    before = (env / "uv.lock").read_text(encoding="utf-8")

    assert engine.run("relock", "--check") == 1 and "env/uv.lock" in engine.output
    assert (env / "uv.lock").read_text(encoding="utf-8") == before
    assert engine.run("relock") == 0 and uv_lock(env, "--check") == 0


def test_unresolvable_dependency_leaves_nothing(engine: World) -> None:
    add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    engine.push(engine.primary, "uv project")
    broken = f"printf '%s' '{project('engine', 'ghost', '../ghost')}' > .agents/skills/demo/engine/pyproject.toml"

    assert engine.trusting(broken) == 2 and engine.tidy
