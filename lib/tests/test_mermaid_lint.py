"""mermaid_lint：draw-mermaid-diagrams 與 build-quarto-docs 共用的 Mermaid 深／淺色規則。"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import brand_common as bc  # noqa: E402
import mermaid_lint as ml  # noqa: E402

PATTERNS = Path(__file__).resolve().parents[2] / "skills" / "draw-mermaid-diagrams" / "references" / "patterns.md"


def rules(block: str) -> list[tuple[str, int]]:
    return [(i.rule, i.line) for i in ml.lint_block("a.md", 10, block)]


FRONTMATTER = "---\nconfig:\n  flowchart:\n    nodeSpacing: 28\n---\n"


def test_issues_point_at_the_offending_line():
    block = "%%{init: {'theme': 'base'}}%%\nflowchart LR\n  subgraph S1\n    A\n  end\n  style A fill:#fff\n"
    # 圍欄在第 10 行，區塊第 0 行在第 11 行
    assert sorted(rules(block)) == [("hardcoded-color", 16), ("legacy-init", 11), ("subgraph-fill", 13)]


@pytest.mark.parametrize("setting", ["theme: base", "look: neo"])
def test_hardcoded_theme_reported_on_its_frontmatter_line(setting):
    block = f"---\nconfig:\n  layout: elk\n  {setting}\n---\nflowchart LR\n  A\n"
    assert rules(block) == [("hardcoded-theme", 14)]


def test_subgraph_without_an_addressable_id_is_reported():
    quoted = 'flowchart LR\n  subgraph "Quoted title only"\n    A\n  end\n  style A fill:transparent\n'
    assert rules(quoted) == [("subgraph-fill", 12)]
    bare = "flowchart LR\n  subgraph\n    A\n  end\n"
    assert rules(bare) == [("subgraph-fill", 12)]


def test_subgraph_ids_follow_mermaid():
    ok = (
        'flowchart LR\n  subgraph 現場["現場層"]\n  end\n  subgraph "Solo"\n  end\n  subgraph Plain\n  end\n'
        "  style 現場 fill:transparent\n  style Solo fill:none\n  classDef c fill:transparent\n  class Plain c\n"
    )
    assert rules(ok) == []


def test_sequence_rect_only_in_sequence_diagrams():
    assert rules(FRONTMATTER + "sequenceDiagram\n  rect rgb(1, 2, 3)\n  end\n") == [("sequence-rect", 17)]
    assert rules(FRONTMATTER + "flowchart LR\n  rect rgb(1, 2, 3)\n") == []


def test_example_inside_an_outer_fence_is_not_a_diagram():
    text = "````markdown\n```mermaid\nflowchart LR\n```\n````\n```{mermaid}\nflowchart LR\n```\n"
    assert ml.extract_blocks_from_text(text) == [(6, "flowchart LR")]


def test_unclosed_fence_keeps_last_line():
    text = "```mermaid\nflowchart LR\n  style A fill:#fff"
    blocks = ml.extract_blocks_from_text(text)
    assert blocks == [(1, "flowchart LR\n  style A fill:#fff")]
    assert [(i.rule, i.line) for i in ml.lint_block("a.md", 1, blocks[0][1])] == [("hardcoded-color", 3)]


def test_quarto_option_lines_before_frontmatter_are_skipped():
    head = "%%| label: fig-a\n%%| fig-cap: 圖\n"
    themed = head + "---\nconfig:\n  layout: elk\n  theme: base\n---\nflowchart LR\n  A\n"
    assert rules(themed) == [("hardcoded-theme", 16)]
    sequence = head + FRONTMATTER + "sequenceDiagram\n  rect rgb(1, 2, 3)\n  end\n"
    assert rules(sequence) == [("sequence-rect", 19)]


@pytest.mark.parametrize(
    ("before", "indent"),
    [
        ("1. 步驟\n\n", 4),
        ("- 甲\n  - 乙\n\n", 4),
        ("- 甲\n  - 乙\n    - 丙\n\n", 6),
        ("10. 步驟\n延續行\n\n", 4),
        ("- 項目\n\n  段落\n\n", 4),
    ],
)
def test_fence_indented_inside_a_list_is_a_diagram(before, indent):
    pad = " " * indent
    body = ["```mermaid", "---", "config:", "  layout: elk", "---", "flowchart LR", "  A", "```"]
    text = before + "".join(f"{pad}{ln}\n" for ln in body)
    start = before.count("\n") + 1
    block = "---\nconfig:\n  layout: elk\n---\nflowchart LR\n  A"
    assert ml.extract_blocks_from_text(text) == [(start, block)]
    assert ml.lint_block("a.md", start, block) == []


def test_fence_on_the_list_marker_line_is_a_diagram():
    assert ml.extract_blocks_from_text("- ```mermaid\n  flowchart LR\n  ```\n") == [(1, "flowchart LR")]


@pytest.mark.parametrize(
    "text",
    [
        "段落\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "- 項目\n\n段落\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "- 項目\n## 標題\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "- 項目\n\n      ```mermaid\n      flowchart LR\n      ```\n",
        "- - -\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "版本\n2. 不能打斷段落\n\n    ```mermaid\n    flowchart LR\n    ```\n",
    ],
)
def test_indented_code_block_is_not_a_diagram(text):
    assert ml.extract_blocks_from_text(text) == []


def test_unclosed_fence_in_a_list_ends_with_the_list_item():
    text = "- 項目\n\n  ```text\n  內容\n段落\n\n```mermaid\nflowchart LR\n```\n"
    assert ml.fences(text.splitlines()) == [(2, 3, "text"), (6, 8, "mermaid")]


@pytest.mark.parametrize(("name", "dropped"), [("a.qmd", True), ("a.md", False)])
def test_mmdc_gets_what_the_renderer_would_see(monkeypatch, name, dropped):
    """Quarto 會拿掉 `%%|` 選項列再交給 Mermaid；一般 Markdown 閱讀器不會。"""
    seen: list[str] = []

    def fake_run(cmd, **_):
        seen.append(Path(cmd[cmd.index("-i") + 1]).read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ml.subprocess, "run", fake_run)
    options = "%%| label: fig-a\n%%| fig-cap: 圖\n"
    diagram = FRONTMATTER + "flowchart LR\n  A"
    assert ml.check_mmdc(name, 1, options + diagram) == []
    assert seen == [diagram if dropped else options + diagram]


@pytest.mark.parametrize(
    ("error", "shown", "install"),
    [
        (
            "Could not find chrome-headless-shell (ver. 158.0.8127.88). This can occur if either\n"
            " 1. you did not perform an installation (e.g. `npx puppeteer browsers install chrome-headless-shell`) or",
            "Could not find chrome-headless-shell (ver. 158.0.8127.88)",
            "chrome-headless-shell@158.0.8127.88",
        ),
        ("Could not find Chrome (ver. 158.0.8127.88).", "Could not find Chrome", "chrome@158.0.8127.88"),
        ("Tried to find the browser at the configured path (/nope/chrome), but no", "(/nope/chrome)", None),
        (
            "Failed to launch the browser process:  Code: 127\n\nstderr:\nlibnss3.so: cannot open shared object file\n\n"
            "TROUBLESHOOTING: https://pptr.dev/troubleshooting\n",
            "Code: 127 | libnss3.so: cannot open shared object file",
            None,
        ),
    ],
)
def test_browser_failure_is_an_environment_issue(monkeypatch, error, shown, install):
    """mmdc 開不了瀏覽器不是圖的語法錯誤：報成 mmdc-env，而且不再逐張試；只有沒裝瀏覽器時才附安裝指令。"""
    calls: list[list[str]] = []

    def fake_run(cmd, **_):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "Generating single mermaid chart\n", f"\nError: {error}\n")

    monkeypatch.setattr(ml.subprocess, "run", fake_run)
    issues = ml.check_mmdc_file("a.md", [(line, "flowchart LR\n  A") for line in (1, 9, 17)])
    assert [(i.rule, i.line) for i in issues] == [("mmdc-env", 1)]
    assert shown in issues[0].message
    assert re.findall(r"puppeteer browsers install (\S+?)[）`]", issues[0].message) == ([install] if install else [])
    assert len(calls) == 2  # 整批一次，逐張只到第一張


def test_pattern_strokes_are_visible_on_light_and_dark():
    """範本的邊框色都來自色票表，而且對深、淺底色都有 WCAG 2.2 SC 1.4.11 要求的 3:1。"""
    text = PATTERNS.read_text(encoding="utf-8")
    table = set(re.findall(r"\| `(#[0-9A-F]{6})` \|", text))
    assert table and set(re.findall(r"stroke:(#\w+)", text)) <= table
    for color in table:
        for background in ("#ffffff", "#0d1117"):
            assert bc.contrast_ratio(color, background) >= 3, (color, background)
