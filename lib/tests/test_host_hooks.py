"""host_hooks.py 依清單寫入宿主檔：Grok 用 Claude 形狀，不寫 .cursor/hooks.json。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import host_hooks  # noqa: E402


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _handler(data: dict, event: str, matcher: str | None) -> dict:
    for group in data["hooks"][event]:
        if matcher is None or group.get("matcher") == matcher:
            return group["hooks"][0]
    raise AssertionError(f"找不到 {event} {matcher}")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    dest = tmp_path / "proj"
    dest.mkdir()
    assert host_hooks.main(["install", "--all", "--root", str(dest)]) == 0
    return dest


def test_catalog_copies_match() -> None:
    left = (ROOT / "host-hooks.json").read_bytes()
    right = (ROOT / "skills/build-tech-deck/scripts/host-hooks.json").read_bytes()
    assert left == right


def test_grok_shape(project: Path) -> None:
    names = sorted(p.name for p in (project / ".grok/hooks").glob("*.json"))
    assert "build-tech-deck.json" not in names
    assert len(names) == 11
    assert not (project / ".cursor/hooks.json").exists()

    stop = _handler(_load(project / ".grok/hooks/structure-docs.json"), "Stop", None)
    assert stop["command"] == (
        'uv run --quiet --no-project "$CLAUDE_PROJECT_DIR"/.agents/skills/'
        "structure-docs/scripts/hook.py --adapter claude --stop"
    )
    assert "matcher" not in _load(project / ".grok/hooks/structure-docs.json")["hooks"]["Stop"][0]

    pre = _load(project / ".grok/hooks/open-pull-request.json")["hooks"]["PreToolUse"][0]
    assert pre["matcher"] == "Bash"
    assert pre["hooks"][0]["command"].endswith("--adapter claude --guard")

    events = _load(project / ".grok/hooks/clean-merged-branches.json")["hooks"]
    assert set(events) == {"SessionStart", "SessionEnd", "PreToolUse"}

    mermaid_stop = _load(project / ".grok/hooks/draw-mermaid-diagrams.json")["hooks"]["Stop"][0]
    assert "matcher" not in mermaid_stop
    assert "--require-frontmatter" in mermaid_stop["hooks"][0]["command"]

    layered = _handler(
        _load(project / ".grok/hooks/draw-layered-diagrams.json"),
        "PostToolUse",
        "Edit|Write|MultiEdit",
    )
    assert layered["if"] == "Edit(**/*.yml)"
    assert layered["timeout"] == 300

    tikz = _handler(
        _load(project / ".grok/hooks/guard-tikz-figures.json"),
        "PostToolUse",
        "Edit|Write|MultiEdit",
    )
    assert tikz["timeout"] == 600


def test_claude_and_gemini_share_one_file(project: Path) -> None:
    claude = _load(project / ".claude/settings.json")["hooks"]
    assert "Stop" in claude and "PreToolUse" in claude and "SessionStart" in claude
    gemini = _handler(_load(project / ".gemini/settings.json"), "BeforeTool", "run_shell_command")
    assert "GEMINI_PROJECT_DIR" in gemini["command"]
    assert "--adapter gemini" in gemini["command"]


def test_second_install_is_idempotent(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert host_hooks.main(["install", "--all", "--root", str(project)]) == 0
    captured = capsys.readouterr()
    assert captured.err.strip() == "已接上"
    assert captured.out == ""
    pre = _load(project / ".grok/hooks/open-pull-request.json")["hooks"]["PreToolUse"][0]["hooks"]
    assert len(pre) == 1
