"""scripts/run_evals.py 的判讀：什麼算載入、什麼時候可以提早結束、逾時怎麼算。不呼叫任何模型。"""

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import run_evals  # noqa: E402


def tool(name: str, **inp: str) -> str:
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}})


DONE = json.dumps({"type": "result"})


def test_stops_at_the_expected_skill_without_reading_further():
    def lines():
        yield tool("Skill", skill="other")
        yield tool("Skill", skill="plugin:wanted")
        raise AssertionError("判定已出來還在讀")

    assert run_evals._parse_claude_stream(lines(), frozenset({"wanted"})) == {"other", "wanted"}


def test_reading_skill_md_counts_but_other_files_do_not():
    read = [tool("Read", file_path="/r/.agents/skills/a/SKILL.md"), tool("Read", file_path="/r/skills/b/references/x.md"), DONE]
    assert run_evals._parse_claude_stream(read) == {"a"}


def test_staged_skills_stay_out_of_git(tmp_path):
    run_evals._stage_skills(tmp_path)
    assert (tmp_path / ".claude" / "skills" / "name-files" / "SKILL.md").is_file()
    run_evals.build(tmp_path, {"files": {"a.txt": "1\n", ".agents/skills/mine/SKILL.md": "x\n"}})
    listed = run_evals.subprocess.run(["git", "-C", str(tmp_path), "ls-files"], capture_output=True, encoding="utf-8", check=True)
    assert listed.stdout.split() == [".agents/skills/mine/SKILL.md", "a.txt"]


def test_stream_without_result_is_an_error_not_a_miss():
    assert run_evals._failure(run_evals._parse_claude_stream([tool("Skill", skill="other")]))


@pytest.mark.parametrize(
    ("kind", "used", "passed"),
    [("positive", {"a", "x"}, True), ("positive", {"x"}, False), ("negative", {"a"}, False), ("negative", {"x"}, True), ("negative", set(), True)],
)
def test_near_miss_passes_when_the_skill_is_not_loaded(kind, used, passed):
    assert run_evals._passed(kind, used, frozenset({"a"})) is passed


def test_claude_loads_only_project_settings():
    """同名技能個人層蓋過專案層；少了這個旗標，量到的是家目錄裡已安裝的版本。"""
    cmd = run_evals._build_runner_cmd("claude", "q", None, None, Path("."))
    assert cmd[cmd.index("--setting-sources") + 1] == "project"


@pytest.mark.parametrize(("first", "expected"), [(tool("Skill", skill="wanted"), {"wanted"}), ("", {"<timeout>"})])
def test_a_hanging_runner_is_killed(tmp_path, first, expected):
    script = f"import time; print({first!r}, flush=True); time.sleep(60)"
    started = time.monotonic()
    assert run_evals._run_claude([sys.executable, "-c", script], tmp_path, 3, frozenset({"wanted"})) == expected
    assert time.monotonic() - started < 30
