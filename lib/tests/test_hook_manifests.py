"""每份 `host-hook.json` 與宿主清單對得上：接線只靠這兩份資料，打錯字要在這裡就擋下。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "dispatch-skill-hooks" / "scripts"))
import manifest as dispatcher  # noqa: E402

HOSTS = dispatcher.hr.hosts()
MANIFESTS = sorted((ROOT / "skills").glob("*/host-hook.json"))


@pytest.mark.parametrize("name", HOSTS)
def test_host_is_complete(name: str) -> None:
    host = HOSTS[name]
    assert host.keys() <= {
        "file", "adapter", "section", "flat", "root", "skills", "project_dir", "timeout_unit",
        "payload", "env", "reads", "user", "turn_end", "input", "events", "matcher", "tools",
    }  # fmt: skip
    assert host["events"].keys() <= dispatcher.EVENTS.keys() and set(host.get("flat", [])) <= host["events"].keys()
    assert set(host["tools"]) == set(dispatcher.TOOLS) == set(host.get("matcher", host["tools"]))
    assert set(host.get("reads", [])) <= HOSTS.keys()
    assert "project_dir" in host or "skills" in host  # 指令要找得到技能目錄


def test_no_tool_name_is_an_edit_in_one_host_and_a_shell_in_another() -> None:
    names = {kind: {n for h in HOSTS.values() for n in h["tools"][kind]} for kind in dispatcher.TOOLS}
    assert not names["edit"] & names["shell"]


@pytest.mark.parametrize("path", MANIFESTS, ids=lambda p: p.parent.name)
def test_manifest_parses(path: Path) -> None:
    assert dispatcher.parse_manifest(path.parent.name, json.loads(path.read_text(encoding="utf-8")))
