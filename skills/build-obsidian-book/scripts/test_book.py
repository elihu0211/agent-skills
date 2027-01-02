"""範本、骨架、排版檢查與 hook 的測試：python3 test_book.py（或 bash test.sh）"""

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import book
import lint_notes

SKILLS = HERE.parents[1]
AUDIT = SKILLS / "audit-obsidian-vault" / "scripts" / "audit.py"
MERMAID = SKILLS / "draw-mermaid-diagrams" / "scripts" / "lint_mermaid.py"
SCRIPT, LINT, HOOK = HERE / "scaffold_book.py", HERE / "lint_notes.py", HERE / "hook.py"


@contextmanager
def folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as d:
        yield Path(d).resolve()


def run(script: Path, *args: object, stdin: str = "", env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    command = [sys.executable, str(script), *map(str, args)]
    return subprocess.run(command, input=stdin, capture_output=True, encoding="utf-8", env=env, check=False)


def uv_run(script: Path, *args: object) -> subprocess.CompletedProcess:
    """相依由腳本的 inline metadata 安裝。"""
    command = ["uv", "run", "--quiet", str(script), *map(str, args)]
    return subprocess.run(command, capture_output=True, encoding="utf-8", check=False)


def rules(text: str, *checks: str) -> list[tuple[int, str]]:
    return [(line, rule) for line, rule, _ in lint_notes.check_text(text, checks)]


def make_book(vault: Path, *extra: str) -> Path:
    topic = vault / "專論" / "檢索增強生成"
    done = run(SCRIPT, "scaffold-book", topic, "--chapters", "資料準備,檢索", "--with-glossary", *extra)
    assert done.returncode == 0, done.stderr
    return topic


# ---- 範本 ----


def test_templates_cover_the_note_types():
    types = {name: book.TYPE.findall((book.TEMPLATES / name).read_text(encoding="utf-8")) for name in book.template_names()}
    assert types == {
        "chapter-moc.md": ["moc"],
        "concept.md": ["concept"],
        "glossary.md": ["reference"],
        "guide.md": ["guide"],
        "moc.md": ["moc"],
        "postmortem.md": ["postmortem"],
        "reference.md": ["reference"],
    }


def test_templates_follow_our_own_rules():
    for name in book.template_names():
        text = (book.TEMPLATES / name).read_text(encoding="utf-8")
        assert lint_notes.check_text(text, lint_notes.OPTIONAL_CHECKS, template=True) == [], name
        assert not re.search(r"#[0-9A-Fa-f]{6}\b", text), f"{name} 寫死色碼"


def test_init_templates_keeps_existing_files():
    with folder() as d:
        target = d / "_templates"
        assert "新增 7 份、覆寫 0 份、略過 0 份" in run(SCRIPT, "init-templates", target).stdout
        assert run(SCRIPT, "check-templates", target).returncode == 0
        (target / "concept.md").write_text("自訂\n", encoding="utf-8")
        assert "略過 7 份" in run(SCRIPT, "init-templates", target).stdout
        assert (target / "concept.md").read_text(encoding="utf-8") == "自訂\n"
        (target / "guide.md").unlink()
        drift = run(SCRIPT, "check-templates", target, "--json")
        found = {(f["rule"], Path(f["file"]).name) for f in json.loads(drift.stdout)["findings"]}
        assert drift.returncode == 1 and found == {("template-drift", "concept.md"), ("template-missing", "guide.md")}
        assert "新增 1 份、覆寫 6 份" in run(SCRIPT, "init-templates", target, "--force").stdout
        assert run(SCRIPT, "check-templates", target).returncode == 0


# ---- 骨架 ----


def test_scaffold_names_orders_and_links():
    with folder() as d:
        dry = make_book(d, "--dry-run")
        assert not dry.exists()
        topic = make_book(d)
        orders = {p.stem: re.findall(r"^order: (.*)$", p.read_text(encoding="utf-8"), re.MULTILINE) for p in topic.glob("*.md")}
        assert orders == {
            "檢索增強生成": ["1"],
            "檢索增強生成 資料準備總覽": ["100"],
            "檢索增強生成 檢索總覽": ["200"],
            "檢索增強生成 術語": ["300"],
        }
        moc = (topic / "檢索增強生成.md").read_text(encoding="utf-8")
        assert moc.count("\n| [[檢索增強生成 ") == 3 and "[[檢索增強生成 檢索總覽\\|第 2 章　檢索]]" in moc
        assert not lint_notes.VARIABLE.search(moc)
        (topic / "檢索增強生成.md").write_text("已經寫好的內容\n", encoding="utf-8")
        make_book(d)
        assert (topic / "檢索增強生成.md").read_text(encoding="utf-8") == "已經寫好的內容\n"


def test_front_matter_group_sorts_before_chapters():
    """Bases 依分組標題的文字排序；標題以數字開頭才會排在「第 N 章」前面。"""
    with folder() as d:
        moc = (make_book(d) / "檢索增強生成.md").read_text(encoding="utf-8")
        front, chapter = re.search(r"""chapter: 'if\(order < 100, "([^"]+)", "([^"]+)" \+""", moc).groups()
        assert front == "00 總論" and chapter == "第 "


def test_project_overrides_conventions():
    with folder() as d:
        (d / ".agents").mkdir()
        legacy = d / ".agents" / "knowledge-book.json"
        legacy.write_text(json.dumps({"index": "LegacyHome", "chapter_step": 20}), encoding="utf-8")
        assert json.loads(run(SCRIPT, "audit-config", d).stdout)["index"] == "LegacyHome.md"

        config = d / ".agents" / "obsidian-book.json"
        overrides = {"index": "Home", "chapter_step": 10, "chapter_name": "{topic} {chapter} (Overview)"}
        config.write_text(json.dumps(overrides), encoding="utf-8")
        topic = make_book(d)
        chapter = (topic / "檢索增強生成 檢索 (Overview).md").read_text(encoding="utf-8")
        assert "\norder: 20\n" in chapter
        assert "order < 10," in (topic / "檢索增強生成.md").read_text(encoding="utf-8")
        audit = json.loads(run(SCRIPT, "audit-config", d).stdout)
        assert (audit["index"], audit["chapter_step"]) == ("Home.md", 10)
        assert audit["chapter_name_pattern"] == r"{topic} .+ \(Overview\)"
        for bad, needle in (('{"chapter_name": "{topic}"}', "{chapter}"), ('{"step": 1}', "不認得的鍵"), ('{"chapter_step": 1}', "2 以上")):
            config.write_text(bad, encoding="utf-8")
            done = run(SCRIPT, "audit-config", d)
            assert done.returncode == 2 and needle in done.stderr, done.stderr


def test_bad_chapter_names_are_usage_errors():
    with folder() as d:
        for chapters, needle in ((",", "至少須提供一個章名"), ("輸入/輸出", "不能含"), ("甲,甲", "章名重複")):
            done = run(SCRIPT, "scaffold-book", d / "主題", "--chapters", chapters)
            assert done.returncode == 2 and needle in done.stderr, done.stderr
        assert not (d / "主題").exists()


def test_scaffolded_vault_passes_every_checker():
    """骨架、章內筆記的四份範本與產生的設定放在同一個知識庫，三個檢查器都沒有意見。"""
    if not (AUDIT.is_file() and MERMAID.is_file()):
        print("     略過：旁邊沒有 audit-obsidian-vault 與 draw-mermaid-diagrams")
        return
    with folder() as d:
        topic = make_book(d)
        chapter = topic / "檢索增強生成 檢索總覽.md"
        rows = ""
        common = {**book.load_book(d), "date": "2026-12-01", "parent": f"[[{chapter.stem}]]"}
        for n, template in enumerate(("concept.md", "guide.md", "reference.md", "postmortem.md"), 201):
            title = f"檢索筆記 {n}"
            (topic / f"{title}.md").write_text(book.render(template, {**common, "title": title, "order": n}), encoding="utf-8")
            rows += f"| [[{title}]] | 示範 |\n"
        head = "| 筆記 | 回答的問題 |\n| :--- | :--- |\n"
        text = chapter.read_text(encoding="utf-8")
        assert head in text
        chapter.write_text(text.replace(head, head + rows), encoding="utf-8")
        (d / "Index.md").write_text("---\ntype: moc\nupdated: 2026-12-01\n---\n# Index\n\n[[檢索增強生成]]\n", encoding="utf-8")
        (d / ".obsidian-audit.json").write_text(run(SCRIPT, "audit-config", d).stdout, encoding="utf-8")

        lint = run(LINT, d, "--all")
        assert lint.returncode == 0, lint.stdout
        mermaid = run(MERMAID, d)
        assert mermaid.returncode == 0 and "4 個 Mermaid 區塊" in mermaid.stdout, mermaid.stdout
        audit = uv_run(AUDIT, d, "--strict", "--json")
        assert audit.returncode == 0 and json.loads(audit.stdout)["notes"] == 9, audit.stdout + audit.stderr

        chapter.write_text(text, encoding="utf-8")  # 章入口漏列筆記要被稽核抓到
        audit = uv_run(AUDIT, d, "--strict", "--json")
        assert {f["rule"] for f in json.loads(audit.stdout)["findings"]} == {"unlisted-note"}


# ---- 排版檢查 ----


def test_lint_accepts_correct_notes():
    text = """---
type: concept
status: active
---
# 切塊策略

**子塊**（child chunk）負責被搜到，**父塊** 負責回答；`**原樣**`、`A12******89` 與 $1-\\alpha$ 不受影響。
==重點（標記）==後面接文字，~~舊名~~ 也可以。

| 項目 | 筆記 |
| :--- | :--- |
| **`stdio`** | [[傳輸方式\\|別名]]<br>第二行 |

```mermaid
flowchart LR
  a["甲"] --> b["乙<br/>換行"]
```

圖後面這句寫結論。

***

## 第一節

### 小節
"""
    assert rules(text, *lint_notes.OPTIONAL_CHECKS) == []


def test_lint_reports_each_layout_problem():
    for line, rule in {
        "**子塊（child chunk）**小": "cjk-emphasis-delimiter",
        "**金鑰續期不等於輪替。**舊密文仍在": "cjk-emphasis-delimiter",
        "**`stdio`**模式": "cjk-emphasis-delimiter",
        "字**「引號」**字": "cjk-emphasis-delimiter",
        "~~刪除（x）~~後文": "cjk-emphasis-delimiter",
        "A12******89": "unbalanced-emphasis",
        "漏掉**結尾": "unbalanced-emphasis",
        "漏掉==結尾": "unbalanced-emphasis",
        "| 1 | [[目標|別名]] |": "table-unescaped-pipe",
        "第一行<br/>第二行": "raw-html-in-prose",
        "回到 {{parent}}。": "leftover-placeholder",
        "%% 填：一句話定義。 %%": "leftover-placeholder",
        "## **加粗**": "bold-in-heading",
        "### 跳階": "heading-level-skip",
        "# 第二個": "multiple-h1",
    }.items():
        assert rules(f"# 標題\n\n{line}\n") == [(3, rule)], line
    assert rules("# 標題\n\n說明\n| a |\n| - |\n") == [(4, "missing-blank-before-table")]


def test_draft_notes_may_keep_hints_but_not_variables():
    body = "# 標題\n\n```mermaid\nflowchart LR\n  %% 填：換成實際元件\n  a --> b\n```\n\n%% 填：結論。 %%\n"
    assert rules("---\nstatus: seed\n---\n" + body, "architecture") == []
    active = [(n, r) for n, r in rules("---\nstatus: active\n---\n" + body, "architecture")]
    assert active == [(8, "leftover-placeholder"), (10, "mermaid-missing-conclusion"), (12, "leftover-placeholder")]
    assert rules('---\nstatus: seed\norder: "{{order}}"\n---\n# 標題\n') == [(3, "leftover-placeholder")]


def test_changelog_prose_needs_a_dated_action():
    diary = [
        "本日已修正這段。", "本日調整了順序。", "這一段於本日更新。", "設定檔本日已更新。", "今日我們已新增兩節。",
        "今天把預設的 port 改為 8080。", "今天將圖表的配色調整過。", "上述問題已全部修好。",
    ]
    prose = [
        "版本日相同的資料要分開存，再新增一欄標示來源。",  # 「版本日」是一個詞
        "同一版本日更新的欄位排在最後，樣本日調整過的另列。",
        "今天是截止日，系統會把逾期的項目移除。",  # 動作在另一個子句
        "今天多數瀏覽器已改成預設加密連線。",  # 「今天」指現今
        "今日的主流做法是新增一層快取。",
    ]
    assert [rules(f"# 標題\n\n{s}\n", "content") for s in diary] == [[(3, "changelog-prose")]] * len(diary)
    assert [s for s in prose if rules(f"# 標題\n\n{s}\n", "content")] == []


def test_optional_checks_are_off_by_default():
    text = "# 標題\n\n本日已修正這段。\n\n```mermaid\nflowchart LR\n```\n\n## 下一節\n\n```bash\n# 先更新\nbrew update\nbrew upgrade # 再升級\n```\n"
    assert rules(text) == []
    assert rules(text, "content") == [(3, "changelog-prose")]
    assert rules(text, "architecture") == [(7, "mermaid-missing-conclusion")]
    assert rules(text, "commands") == [(12, "shell-block-comment"), (14, "shell-block-comment")]


def test_commands_check_skips_scripts_strings_and_other_platforms():
    clean = """```bash
echo "a # b" | cat
echo foo#bar
open "https://example.com/#frag"
cat <<'X'
# heredoc 內容
X
```

```bash
#!/usr/bin/env bash
# 存成檔案的腳本
echo ok
```
"""
    assert rules(clean, "commands") == []
    commented = "```bash\n# 註解\n```\n"
    assert rules("---\nplatforms: [Windows]\n---\n" + commented, "commands") == []
    assert rules("---\nplatforms: [macOS, Windows]\n---\n" + commented, "commands") == [(5, "shell-block-comment")]
    assert rules("> [!tip]\n> ```bash\n> # 註解\n> ```\n", "commands") == [(3, "shell-block-comment")]


def test_lint_cli_contract():
    with folder() as d:
        (d / "_templates").mkdir()
        for rel in ("好.md", "壞.md", "_templates/範本.md"):
            (d / rel).write_text("# 標題\n" + ("" if rel == "好.md" else "\n漏掉**結尾\n"), encoding="utf-8")
        done = run(LINT, d, "--json")
        data = json.loads(done.stdout)
        assert done.returncode == 1 and data["notes_checked"] == 2 and data["count"] == 1
        assert set(data["findings"][0]) == {"rule", "file", "line", "message"} and data["findings"][0]["file"] == "壞.md"
        assert json.loads(run(LINT, d, "--json", "--include-templates").stdout)["count"] == 2
        assert run(LINT, d / "好.md").returncode == 0
        missing = run(LINT, d / "沒有")
        assert missing.returncode == 2 and "找不到筆記路徑" in missing.stderr


# ---- hook ----


def test_hook_checks_only_changed_notes():
    with folder() as d:
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        (d / "壞.md").write_text("# 標題\n\n**子塊（child）**小\n", encoding="utf-8")
        payload = json.dumps({"cwd": str(d), "tool_input": {"file_path": str(d / "壞.md")}})
        env = {k: v for k, v in os.environ.items() if not k.endswith("_PROJECT_DIR")}
        edit = run(HOOK, "--adapter", "claude", env=env, stdin=payload)
        assert edit.returncode == 2 and "cjk-emphasis-delimiter" in edit.stderr, edit
        stop = run(HOOK, "--adapter", "claude", "--stop", env=env, stdin=json.dumps({"cwd": str(d)}))
        assert stop.returncode == 2 and "壞.md:3" in stop.stderr, stop
        plain = run(HOOK, "--adapter", "plain", "--check-architecture", "--files", d / "壞.md", env=env)
        assert plain.returncode == 1
        (d / "壞.md").write_text("# 標題\n", encoding="utf-8")
        assert run(HOOK, "--adapter", "claude", "--stop", env=env, stdin=json.dumps({"cwd": str(d)})).returncode == 0


if __name__ == "__main__":
    failed = 0
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            try:
                test()
                print("ok  ", name)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print("FAIL", name, repr(exc))
    sys.exit(1 if failed else 0)
