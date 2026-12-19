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
    assert "if" not in layered  # Grok 是否支援 `if` 沒有依據，寫多條會重複執行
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


def _claude_post(root: Path, skill: str) -> list[dict]:
    groups = _load(root / ".claude/settings.json")["hooks"]["PostToolUse"]
    return [h for g in groups for h in g["hooks"] if f"skills/{skill}/" in h["command"]]


def test_if_rules_cover_edit_and_write(project: Path) -> None:
    assert sorted(h["if"] for h in _claude_post(project, "draw-mermaid-diagrams")) == [
        "Edit(//**/*.md)",
        "Edit(//**/*.qmd)",
        "Write(//**/*.md)",
        "Write(//**/*.qmd)",
    ]
    assert "Write(//**/*.yml)" in {h["if"] for h in _claude_post(project, "draw-layered-diagrams")}


def _seed(root: Path, *handlers: dict) -> None:
    (root / ".claude").mkdir(parents=True)
    data = {"hooks": {"PostToolUse": [{"matcher": "Edit|Write|MultiEdit", "hooks": list(handlers)}]}}
    (root / ".claude/settings.json").write_text(json.dumps(data), encoding="utf-8")


def _old(skill: str, extra: str = "", **more: object) -> dict:
    script = f'"$CLAUDE_PROJECT_DIR"/.agents/skills/{skill}/scripts/hook.py'
    return {"type": "command", "command": f"uv run --quiet --no-project {script} --adapter claude{extra}", **more}


def test_upgrades_previous_wiring_without_duplicates(tmp_path: Path) -> None:
    _seed(
        tmp_path,
        _old("draw-mermaid-diagrams", " --require-frontmatter"),
        _old("draw-layered-diagrams", **{"if": "Edit(**/*.yml)", "timeout": 42}),
    )
    args = ["install", "--skill", "draw-mermaid-diagrams", "--skill", "draw-layered-diagrams", "--root", str(tmp_path)]
    assert host_hooks.main(args) == 0
    mermaid = _claude_post(tmp_path, "draw-mermaid-diagrams")
    assert len(mermaid) == 4
    assert all(h["command"].endswith("--require-frontmatter --check-layout") for h in mermaid)
    layered = _claude_post(tmp_path, "draw-layered-diagrams")
    assert len(layered) == 4 and {h["timeout"] for h in layered} == {42}
    before = (tmp_path / ".claude/settings.json").read_bytes()
    assert host_hooks.main(args) == 0
    assert (tmp_path / ".claude/settings.json").read_bytes() == before


def test_keeps_a_customized_command(tmp_path: Path) -> None:
    custom = _old("draw-mermaid-diagrams", " --check-pele 1.13.0")
    _seed(tmp_path, custom)
    assert host_hooks.main(["install", "--skill", "draw-mermaid-diagrams", "--root", str(tmp_path)]) == 0
    assert _claude_post(tmp_path, "draw-mermaid-diagrams") == [custom]


def test_user_level(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    args = ["install", "--skill", "draw-mermaid-diagrams", "--user"]
    with pytest.raises(SystemExit, match="先安裝技能"):
        host_hooks.main(args)
    script = tmp_path / ".claude/skills/draw-mermaid-diagrams/scripts/hook.py"
    script.parent.mkdir(parents=True)
    script.write_text('add_argument("--stop")\nadd_argument("--check-layout")\n', encoding="utf-8")
    assert host_hooks.main(args) == 0
    commands = {h["command"] for h in _claude_post(tmp_path, "draw-mermaid-diagrams")}
    assert commands == {
        'uv run --quiet --no-project "$HOME"/.claude/skills/draw-mermaid-diagrams/scripts/hook.py'
        " --adapter claude --check-layout"
    }
    assert not (tmp_path / ".grok").exists() and not (tmp_path / ".gemini").exists()
    with pytest.raises(SystemExit, match="user_args"):
        host_hooks.main(["install", "--skill", "structure-docs", "--user"])


def test_every_declared_flag_exists_in_its_hook() -> None:
    for spec_path in (ROOT / "skills").glob("*/host-hook.json"):
        spec = _load(spec_path)
        script = spec_path.parent / "scripts/hook.py"
        for user in (False, True):
            assert host_hooks.outdated_flags(script, spec, user=user) == [], spec["skill"]


def test_refuses_to_wire_an_outdated_skill_copy(tmp_path: Path) -> None:
    script = tmp_path / ".agents/skills/draw-mermaid-diagrams/scripts/hook.py"
    script.parent.mkdir(parents=True)
    script.write_text('add_argument("--stop")\nadd_argument("--require-frontmatter")\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="--check-layout"):
        host_hooks.main(["install", "--skill", "draw-mermaid-diagrams", "--root", str(tmp_path)])
    assert not (tmp_path / ".claude").exists()


def _deck(extra: str = "", **more: object) -> dict:
    script = '"$CLAUDE_PROJECT_DIR"/.agents/skills/build-tech-deck/scripts/hook.py'
    return {"type": "command", "command": f"uv run --quiet {script} --adapter claude{extra}", **more}


def test_upgrade_migrates_only_what_is_wired(tmp_path: Path) -> None:
    tikz = {"statusMessage": "TikZ 圖", "timeout": 600}
    _seed(
        tmp_path,
        _deck(**{"if": "Edit(**/*.yml)", "statusMessage": "簡報", "timeout": 300}),
        _old("guard-tikz-figures", **{"if": "Edit(**/*.qmd)", **tikz}),
        _old("guard-tikz-figures", **{"if": "Edit(**/*.tex)", **tikz}),
        {"type": "command", "command": "echo keep-me"},
    )
    args = ["upgrade", "--root", str(tmp_path)]
    assert host_hooks.main(args) == 0
    deck = _claude_post(tmp_path, "build-tech-deck")
    assert [h["if"] for h in deck] == [f"{t}(//**/*.{x})" for x in ("yml", "yaml") for t in ("Edit", "Write")]
    assert {(h["command"], h["statusMessage"], h["timeout"]) for h in deck} == {(_deck()["command"], "簡報", 300)}
    figures = _claude_post(tmp_path, "guard-tikz-figures")
    assert [h["if"] for h in figures] == [f"{t}(//**/*.{x})" for x in ("qmd", "tex") for t in ("Edit", "Write")]
    assert {h["statusMessage"] for h in figures} == {"TikZ 圖"}
    data = _load(tmp_path / ".claude/settings.json")
    assert set(data["hooks"]) == {"PostToolUse"}
    assert {"type": "command", "command": "echo keep-me"} in data["hooks"]["PostToolUse"][0]["hooks"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [".claude"]
    before = (tmp_path / ".claude/settings.json").read_bytes()
    assert host_hooks.main(args) == 0
    assert (tmp_path / ".claude/settings.json").read_bytes() == before


def test_upgrade_keeps_command_when_copy_is_behind(tmp_path: Path) -> None:
    script = tmp_path / ".agents/skills/draw-mermaid-diagrams/scripts/hook.py"
    script.parent.mkdir(parents=True)
    script.write_text('add_argument("--stop")\nadd_argument("--require-frontmatter")\n', encoding="utf-8")
    old = _old("draw-mermaid-diagrams", " --require-frontmatter")
    _seed(tmp_path, old)
    assert host_hooks.main(["upgrade", "--root", str(tmp_path)]) == 0
    assert _claude_post(tmp_path, "draw-mermaid-diagrams") == [old]


def test_dispatched_project_is_not_wired_per_skill(tmp_path):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    entry = '"$CLAUDE_PROJECT_DIR"/.agents/skills/dispatch-skill-hooks/scripts/hook.py'
    settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"command": entry}]}]}}), encoding="utf-8")
    before = settings.read_text(encoding="utf-8")
    assert host_hooks.main(["install", "--skill", "structure-docs", "--root", str(tmp_path)]) == 0
    assert settings.read_text(encoding="utf-8") == before


def test_dispatcher_catalog_matches_root():
    assert (ROOT / "skills/dispatch-skill-hooks/scripts/host-hooks.json").read_bytes() == (ROOT / "host-hooks.json").read_bytes()
