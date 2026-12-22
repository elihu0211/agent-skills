"""audit.py 回歸測試：uv run --with 'pyyaml>=6' python3 test_audit.py（或 bash test.sh）"""

import io
import json
import re
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _doc_checker import UsageError  # noqa: E402
from audit import diagnose, load_rules, run_audit  # noqa: E402
from vault_audit.config import OPTIONS  # noqa: E402
from vault_audit.report import RULES  # noqa: E402

FM = "---\ntype: moc\nupdated: 2026-01-01\ntags: [moc]\n---\n"


BASE = "views:\n  - type: table\n    name: A\n"


def quiet(*args, **kwargs) -> int:
    with redirect_stdout(io.StringIO()):
        return run_audit(*args, **kwargs)


def rules_of(report, rule: str) -> list[tuple[str, str]]:
    return [(f.file, f.message) for f in report.of(rule)]


def files_of(report, rule: str) -> list[str]:
    return [f.file for f in report.of(rule)]


def make_vault(root: Path, body: str) -> None:
    (root / "Index.md").write_text(FM + "[[庫首頁]]\n" + body, encoding="utf-8")
    (root / "T").mkdir()
    (root / "T" / "庫首頁.md").write_text(FM, encoding="utf-8")
    (root / "T" / "00 總論").mkdir()
    (root / "T" / "00 總論" / "0 章首.md").write_text(FM, encoding="utf-8")


def raises_usage(fn, needle: str) -> None:
    try:
        fn()
    except UsageError as e:
        assert needle in str(e), e
    else:
        raise AssertionError(f"沒有丟 UsageError（預期含 {needle}）")


def test_fenced_no_false_broken_link():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "```bash\n[[ -t 1 ]] && echo tty\n```\n~~~\n[[x]]\n~~~\n行內 `[[ -f a ]]`\n")
        assert quiet(root) == 0


def test_real_broken_link_still_caught_with_line_number():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "\n[[不存在的筆記]]\n")
        assert [(f.file, f.line) for f in diagnose(root).of("broken-link")] == [("Index.md", 8)]
        assert quiet(root) == 1


def test_ignore_is_relative_to_vault_root():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / ".claude" / "worktrees" / "vault"
        root.mkdir(parents=True)
        make_vault(root, "[[不存在的筆記]]\n")
        assert quiet(root) == 1  # vault 位於 .claude 之下仍須掃描
        (root / ".claude").mkdir()
        (root / ".claude" / "n.md").write_text("[[壞連結]]", encoding="utf-8")
        assert len(diagnose(root).of("broken-link")) == 1  # vault 內的 .claude 仍被忽略


def test_custom_names():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "Home.md").write_text(FM + "[[Hub]]\n", encoding="utf-8")
        (root / "T").mkdir()
        (root / "T" / "Hub.md").write_text(FM, encoding="utf-8")
        (root / "T" / "Intro").mkdir()
        (root / "T" / "Intro" / "Start.md").write_text(FM, encoding="utf-8")
        names = {"index": "Home.md", "theme_home": "Hub.md", "overview_dir": "Intro", "chapter_home": "Start.md"}
        assert quiet(root, overrides=names) == 0
        assert quiet(root) == 1  # 預設名稱找不到 → 結構異常
        (root / ".obsidian-audit.json").write_text(json.dumps(names), encoding="utf-8")
        assert quiet(root) == 0  # 同樣的名稱寫在設定檔
        assert quiet(root, overrides={"index": "Index.md"}) == 1  # 命令列蓋過設定檔
        (root / ".obsidian-audit.json").write_text('{"theme_home": " "}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "theme_home 不可為空")


def test_attachment_embed_not_broken():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "![[diagram.png]]\n")
        (root / "T" / "diagram.png").write_bytes(b"\x89PNG")
        assert diagnose(root).of("broken-link") == []
        (root / "T" / "diagram.png").unlink()
        assert [f.message for f in diagnose(root).of("broken-link")] == ["[[diagram.png]] 找不到目標"]


def test_graph_attachments_under_assets_resolve():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        (root / "_assets").mkdir()
        (root / "_assets" / "圖.png").write_bytes(b"\x89PNG")
        concept = root / "10 專論" / "主題A" / "概念一.md"
        concept.write_text(concept.read_text(encoding="utf-8") + "![[圖.png]] ![[_assets/圖.png]]\n", encoding="utf-8")
        assert diagnose(root, rules=GRAPH_RULES).of("broken-link") == []


def test_aliases_forms():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]] [[乙]]\n")
        (root / "T" / "甲.md").write_text("---\naliases:\n  - x\n  - \"共\"\nupdated: 2026-01-01\n---\n", encoding="utf-8")
        (root / "T" / "乙.md").write_text("---\naliases: 共\nupdated: 2026-01-01\n---\n", encoding="utf-8")
        assert [f.message for f in diagnose(root).of("alias-conflict")] == ["別名 共 撞名：T/乙.md, T/甲.md"]


def test_graph_max_depth_zero_disables_depth_check():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        deep = root / "10 專論" / "主題A" / "a" / "b"
        deep.mkdir(parents=True)
        (deep / "深層.md").write_text(
            '---\ntype: concept\ntopics:\n  - "[[主題A]]"\nstatus: active\nupdated: 2026-11-30\n---\n',
            encoding="utf-8",
        )
        assert diagnose(root, rules={**GRAPH_RULES, "max_depth": 0}).of("deep-nesting") == []


def property_report(frontmatter: str, types: str | None = None):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]]\n")
        (root / "T" / "甲.md").write_text(f"---\nupdated: 2026-01-01\n{frontmatter}---\n", encoding="utf-8")
        if types is not None:
            (root / ".obsidian").mkdir()
            (root / ".obsidian" / "types.json").write_text(types, encoding="utf-8")
        report = diagnose(root)
        return report.of("bad-property"), report.of("bad-yaml"), quiet(root), quiet(root, strict=True)


def test_unquoted_colon_in_list_item_is_reported_not_dropped():
    bad, broken, plain, strict = property_report("aliases:\n  - Microsoft Certified: Engineer\n  - AI-300\n")
    assert [(f.file, f.line) for f in bad] == [("T/甲.md", 3)] and "加引號" in bad[0].message, bad
    assert broken == [] and (plain, strict) == (0, 1)


def test_nested_values_are_unsupported():
    bad, *_ = property_report("topics: [[主題]]\nmeta:\n  author: x\nnums: [1, 2]\n")
    assert [f.message.split(" ", 1)[0] for f in bad] == ["topics", "meta", "nums"], bad


def test_yaml_12_scalars_are_text():
    bad, broken, _, strict = property_report("aliases: [yes, on, 2026-01-01, 1:30]\ntags:\nflag: true\ncount: 012\n")
    assert bad == [] and broken == [] and strict == 0, bad


def test_unreadable_frontmatter_is_an_error():
    for frontmatter in ("title: a: b\n", "aliases: [a]\naliases: [b]\n", "- item\n"):
        _, broken, plain, _ = property_report(frontmatter)
        assert [f.level for f in broken] == ["error"] and plain == 1, (frontmatter, broken)


def test_types_json_drives_type_checks():
    frontmatter = "Due: YYYY-MM-DD\nrank: 第一\ndone: yes\nwhen: 2026-02-30\n"
    assert property_report(frontmatter)[0] == []  # 沒指定型別時 Obsidian 不警告
    types = '{"types": {"due": "date", "rank": "number", "done": "checkbox", "when": "date"}}'
    bad, *_ = property_report(frontmatter, types)
    assert [f.message.split(" ", 1)[0] for f in bad] == ["Due", "rank", "done", "when"], bad
    bad, *_ = property_report("aliases: 1\n", '{"types": {"aliases": "number"}}')
    assert [f.message.startswith("aliases 須為文字清單") for f in bad] == [True]  # app 固定指定，蓋過檔案
    bad, *_ = property_report("", "{")
    assert [f.file for f in bad] == [".obsidian/types.json"]


def test_timestamp_updated_and_empty_frontmatter_still_accepted():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]] [[乙]]\n")
        (root / "T" / "甲.md").write_text("---\nupdated: 2026-01-01T10:00:00+08:00\n---\n", encoding="utf-8")
        (root / "T" / "乙.md").write_text("---\n---\n內文\n\n---\n後段\n", encoding="utf-8")
        report = diagnose(root)
        assert files_of(report, "missing-updated") == ["T/乙.md"] and report.of("bad-yaml") == []


def content_report(body: str, target: str = ""):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]] [[乙]]\n")
        front = "---\nupdated: 2026-01-01\n---\n"
        (root / "T" / "甲.md").write_text(front + body, encoding="utf-8")
        (root / "T" / "乙.md").write_text(front + target, encoding="utf-8")
        return diagnose(root)


def test_anchor_links_follow_obsidian_heading_matching():
    target = "# 乙\n## `uv run`: 安裝（macOS）\n### 子節\n> ## 引言裡\n段落 ^abc-1\n\nSetext\n---\n```\n## 假的\n```\n"
    good = (
        "[[乙#`uv run`: 安裝（macOS）]] [[乙#uv run 安裝（macOS）]] [[乙#子節]] [[乙#uv run: 安裝（macOS）#子節|別名]]\n"
        "[[乙#引言裡]] [[乙#^ABC-1]] [[乙#Setext]] ![[乙#子節]] [[#本篇節]]\n| [[乙#子節\\|表格]] |\n`[[乙#沒有]]`\n## 本篇節\n"
    )
    report = content_report(good, target)
    assert report.of("broken-anchor") == [], report.of("broken-anchor")
    bad = "[[乙#沒有]]\n[[乙#假的]]\n[[乙#子節#uv run: 安裝（macOS）]]\n[[#沒有]]\n[[乙#^nope]]\n"
    report = content_report(bad, target)
    assert [f.line for f in report.of("broken-anchor")] == [4, 5, 6, 7, 8], report.of("broken-anchor")
    assert report.failed(True) and not report.failed(False)


def test_unclosed_blocks_and_comments():
    for body, line in (("文\n```bash\necho\n", 5), ("%% 開頭\n後文\n", 4)):
        assert [f.line for f in content_report(body).of("unclosed-block")] == [line], body
    closed = "%% 註解 %%\n%%\n多行\n%%\n```\n%%\n```\n行內 `%%` 不算\n"
    assert content_report(closed).of("unclosed-block") == []


def test_unclosed_wikilinks():
    bad = "[[乙\n![[乙|圖\n[[乙]] 與 [[丙\n"
    assert [f.line for f in content_report(bad).of("unclosed-block")] == [4, 5, 6]
    good = "[[乙]] ![[乙|圖]] | [[乙\\|表]] | `[[` \\[\\[字面\n```sh\n[[ -n x\n```\n"
    assert content_report(good).of("unclosed-block") == []


def test_markdown_links_resolve_like_obsidian():
    good = (
        "[旁邊](乙.md) [標題](乙.md#節) [根路徑](T/乙.md) [斜線開頭](/T/乙.md) [只有名字](乙.md \"說明\") [百分號](%E4%B9%99.md)\n"
        "[尖括號](<乙.md>) [資料夾](../T/) [網址](https://example.com/x.md) [信](mailto:a@example.com) [本頁](#節)\n"
        "[[乙]](A/B) `[x](沒有.md)` 期望值 $E[X](t.a)$ 引用[1](見下) [版本](1.05)\n```\n[x](沒有.md)\n```\n"
    )
    assert content_report(good).of("broken-link") == [], content_report(good).of("broken-link")
    bad = "[a](沒有.md)\n![圖](../_assets/none.png)\n[b](T/沒有%20這篇.md#節)\n[[乙]] [`碼`](<有 空格.md>)\n"
    report = content_report(bad)
    assert [f.line for f in report.of("broken-link")] == [4, 5, 6, 7], report.of("broken-link")
    assert report.failed(True) and not report.failed(False)


def test_only_notes_resolve_without_extension():
    """名稱含「.」時先比原樣，其餘一律找同名的 .md；補上或省略 .md 都不會連到其他類型的檔案。"""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]]\n")
        (root / "LICENSE").write_text("x", encoding="utf-8")
        (root / "圖.canvas").write_text("{}", encoding="utf-8")
        (root / "T" / "00 總論" / "v1.2.md").write_text(FM + "[[甲]]\n", encoding="utf-8")
        page = root / "T" / "00 總論" / "甲.md"
        page.write_text(FM + "[[甲.md]] [[V1.2]] [[v1.2.md]] [[圖.canvas]] [x](../../圖.canvas) [y](v1.2.md)\n", encoding="utf-8")
        assert diagnose(root).of("broken-link") == []
        page.write_text(FM + "[[LICENSE.md]]\n[[LICENSE]]\n[[圖]]\n[a](../../LICENSE.md)\n[b](圖.canvas.md)\n", encoding="utf-8")
        assert [f.message for f in diagnose(root).of("broken-link")] == [
            "[[LICENSE.md]] 找不到目標", "[[LICENSE]] 找不到目標", "[[圖]] 找不到目標",
            "](../../LICENSE.md) 找不到目標", "](圖.canvas.md) 找不到目標",
        ]


def test_destination_longer_than_a_file_name_is_a_broken_link():
    report = content_report(f"[1](註：{'長' * 300}/其他)\n")  # 單段超過 255：Python 3.13 以前的 Path.exists() 會拋例外
    assert [f.line for f in report.of("broken-link")] == [4]


def test_updated_must_be_a_real_date():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]]\n")
        (root / "T" / "甲.md").write_text("---\nupdated: 2026-02-31\n---\n", encoding="utf-8")
        assert files_of(diagnose(root), "missing-updated") == ["T/甲.md"]


def test_template_missing_index_fails():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        (root / "Index.md").unlink()
        assert files_of(diagnose(root), "missing-index") == ["Index.md"]
        assert quiet(root) == 1


def test_alias_conflicts_and_strict_exit_code():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]] [[乙]]\n")
        (root / "T" / "甲.md").write_text(FM.replace("tags", "aliases: [共用]\ntags"), encoding="utf-8")
        (root / "T" / "乙.md").write_text(FM.replace("tags", "aliases: [共用]\ntags"), encoding="utf-8")
        assert len(diagnose(root).of("alias-conflict")) == 1
        assert quiet(root) == 0  # 撞名只是警告
        assert quiet(root, strict=True) == 1


def test_orphans_only_fail_in_strict():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        (root / "T" / "孤島.md").write_text(FM, encoding="utf-8")
        assert files_of(diagnose(root), "orphan") == ["T/孤島.md"]
        assert quiet(root) == 0
        assert quiet(root, strict=True) == 1


def test_configured_doc_files_are_not_orphans():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        (root / "T" / "CONTRIBUTING.md").write_text("# 貢獻\n[[不存在]]\n", encoding="utf-8")
        (root / "README.md").write_text("# 說明\n", encoding="utf-8")
        assert files_of(diagnose(root), "orphan") == ["T/CONTRIBUTING.md"]
        r = diagnose(root, rules={"doc_files": ["CONTRIBUTING.md"]})
        assert r.of("orphan") == [] and r.of("broken-link") == []  # 說明檔不當筆記：不掃連結、不算孤兒


def test_theme_filter_is_exact_name_and_repo_dirs_are_not_hardcoded():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        for name in ("scripts-notes", "scripts", "template"):
            (root / name).mkdir()
        labels = {f.file for f in diagnose(root).of("structure")}
        assert {"scripts-notes", "scripts", "template"} <= labels
        r = diagnose(root, rules={"ignored_dirs": ["scripts", "template"]})
        assert {f.file for f in r.of("structure")} == {"scripts-notes"}


def test_json_output_follows_the_shared_contract():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[壞一]] [[壞二]]\n")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = run_audit(root, as_json=True, limit=1)
        data = json.loads(buf.getvalue())
        assert code == 1 and data["ok"] is False and data["layout"] == "template"
        broken = [f for f in data["findings"] if f["rule"] == "broken-link"]
        assert len(broken) == 2 and data["count"] == len(data["findings"])  # --json 不受 limit 截斷
        assert list(broken[0]) == ["rule", "file", "line", "message", "level"] and broken[0]["level"] == "error"


def test_text_limit_reports_remaining():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, " ".join(f"[[壞{i}]]" for i in range(5)))
        buf = io.StringIO()
        with redirect_stdout(buf):
            run_audit(root, limit=2)
        assert "還有 3 筆" in buf.getvalue()


def make_area_vault(root: Path, body: str) -> None:
    """分區版：根目錄 / A 區 / 主題 T / 章 01 X。"""
    (root / "Index.md").write_text(FM + "[[T/庫首頁]]\n" + body, encoding="utf-8")
    theme = root / "10 區" / "T"
    (theme / "00 總論").mkdir(parents=True)
    (theme / "庫首頁.md").write_text(FM + "[[T/00 總論/0 章首]]\n", encoding="utf-8")
    (theme / "00 總論" / "0 章首.md").write_text(FM, encoding="utf-8")


def test_area_folder_groups_themes():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_area_vault(root, "")
        r = diagnose(root)
        assert r.counts == {"themes": 1, "areas": 1}
        assert r.of("structure") == [] and r.of("broken-link") == []
        assert quiet(root) == 0


def test_area_theme_missing_pieces_are_reported_with_path():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_area_vault(root, "")
        (root / "10 區" / "T" / "01 章").mkdir()
        (root / "10 區" / "U").mkdir()  # 分區內另一個主題，缺庫首頁與總論
        found = rules_of(diagnose(root), "structure")
        assert ("10 區/T/01 章", "缺少 0 章首.md") in found
        assert ("10 區/U", "缺少 庫首頁.md") in found


def test_path_links_resolve_by_suffix_like_obsidian():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_area_vault(root, "[[T/00 總論/0 章首|總論]] [[10 區/T/庫首頁]] [[區外/庫首頁]]\n")
        assert [f.message for f in diagnose(root).of("broken-link")] == ["[[區外/庫首頁]] 找不到目標"]


def test_link_case_matches_duplicate_detection():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[MyNote]] [[t/MYNOTE]]\n")
        (root / "T" / "mynote.md").write_text(FM, encoding="utf-8")
        r = diagnose(root)
        assert r.of("broken-link") == [] and r.of("orphan") == []


def test_flat_vault_is_unchanged_by_area_support():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        assert diagnose(root).counts == {"themes": 1, "areas": 0}


def test_rules_are_off_by_default():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        (root / "T" / "雜.md").write_text("---\ntype: whatever\nfoo: 1\nupdated: 2026-01-01\ntags: [孤]\n---\n[[庫首頁]]\n", encoding="utf-8")
        r = diagnose(root)
        assert r.of("bad-type") == [] and r.of("bad-keys") == [] and r.of("lone-tag") == []
        assert r.of("missing-keys") == [] and r.of("non-integer") == []


def test_vocabulary_rules():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[雜]]\n")
        (root / "T" / "雜.md").write_text("---\ntype: whatever\ntitle: x\nupdated: 2026-01-01\ntags: [孤]\n---\n", encoding="utf-8")
        rules = {"types": ["moc", "concept"], "allowed_keys": ["tags", "type", "updated"], "min_tag_uses": 2, "require_topic_tag": True}
        r = diagnose(root, rules=rules)
        assert any(f.file == "T/雜.md" and "whatever" in f.message for f in r.of("bad-type"))
        assert any(f.file == "T/雜.md" and "title" in f.message for f in r.of("bad-keys"))
        assert any("標籤 孤" in f.message for f in r.of("lone-tag"))
        assert ("T/雜.md", "缺所屬主題標籤 T") in rules_of(r, "missing-topic-tag")
        assert quiet(root) == 0  # 詞彙規則只是警告
        assert run_audit_with(root, rules, strict=True) == 1


def test_required_and_integer_keys():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[甲]] [[乙]] [[丙]] [[丁]]\n")
        note = "---\nupdated: 2026-01-01\n{}---\n"
        (root / "T" / "甲.md").write_text(note.format("order: 203\n"), encoding="utf-8")
        (root / "T" / "乙.md").write_text(note.format(""), encoding="utf-8")
        (root / "T" / "丙.md").write_text(note.format("order: 2.5\n"), encoding="utf-8")
        (root / "T" / "丁.md").write_text(note.format("order: [1, 2]\n"), encoding="utf-8")
        rules = {"required_keys": ["order"], "integer_keys": ["order"]}
        r = diagnose(root, rules=rules)
        missing = files_of(r, "missing-keys")
        assert "T/乙.md" in missing and "T/甲.md" not in missing
        assert "Index.md" not in missing  # 總入口不檢查必填
        assert rules_of(r, "non-integer") == [("T/丁.md", "order 須為整數（實際：1、2）"), ("T/丙.md", "order 須為整數（實際：2.5）")]
        assert all(f.level == "warning" for f in r.of("missing-keys") + r.of("non-integer"))
        assert run_audit_with(root, rules) == 0
        assert run_audit_with(root, rules, strict=True) == 1


def test_required_keys_by_glob_and_enum_keys():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "[[技能甲]] [[技能乙]] [[技能丙]] [[丁]]\n")
        note = "---\nupdated: 2026-01-01\n{}---\n"
        (root / "T" / "技能甲.md").write_text(note.format("trigger: 自動\nplacement: [全域, 專案層]\n"), encoding="utf-8")
        (root / "T" / "技能乙.md").write_text(note.format("trigger: 手動\nplacement: [全域, 雲端]\n"), encoding="utf-8")
        (root / "T" / "技能丙.md").write_text(note.format("placement: [全域]\n"), encoding="utf-8")
        (root / "T" / "丁.md").write_text(note.format(""), encoding="utf-8")  # 不在 glob 範圍
        rules = {
            "required_keys_by_glob": {"T/技能*.md": ["trigger", "placement"]},
            "enum_keys": {"trigger": ["自動", "斜線"], "placement": ["全域", "專案層", "要用時"]},
        }
        r = diagnose(root, rules=rules)
        assert rules_of(r, "missing-keys") == [("T/技能丙.md", "缺必填欄位：trigger")]
        assert sorted(rules_of(r, "bad-enum")) == [
            ("T/技能乙.md", "placement 的值不在詞彙內：雲端（可用：全域、專案層、要用時）"),
            ("T/技能乙.md", "trigger 的值不在詞彙內：手動（可用：自動、斜線）"),
        ]
        assert all(f.level == "warning" for f in r.of("bad-enum"))
        assert run_audit_with(root, rules) == 0
        assert run_audit_with(root, rules, strict=True) == 1
        raises_usage(lambda: run_audit_with(root, {"enum_keys": {"trigger": "自動"}}), "'enum_keys' 須為物件（值為字串陣列）")


def run_audit_with(root: Path, rules: dict, **kw) -> int:
    cfg = root / "rules.json"
    cfg.write_text(json.dumps(rules), encoding="utf-8")
    return quiet(root, config=str(cfg), **kw)


def test_home_keys_and_config_file():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        (root / ".agents").mkdir()
        (root / ".agents" / "audit.json").write_text(json.dumps({"home_keys": ["layer"], "min_tag_uses": 2}), encoding="utf-8")
        rules = load_rules(root)
        assert rules["home_keys"] == ["layer"]
        r = diagnose(root, rules=rules)
        assert ("T/庫首頁.md", "缺 layer") in rules_of(r, "missing-home-keys")
        assert not any("moc" in f.message for f in r.of("lone-tag"))  # moc 與主題名不算孤立


def test_config_precedence_obsidian_audit_json_first():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / ".agents").mkdir()
        (root / ".agents" / "audit.json").write_text('{"layout": "graph"}', encoding="utf-8")
        (root / ".obsidian-audit.json").write_text('{"min_tag_uses": 3}', encoding="utf-8")
        assert load_rules(root)["layout"] == "template" and load_rules(root)["min_tag_uses"] == 3


def test_bad_config_is_a_usage_error():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        raises_usage(lambda: load_rules(root, str(root / "missing.json")), "找不到設定檔")
        (root / ".obsidian-audit.json").write_text('{"layout": "graph",}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "JSON 格式錯誤")
        (root / ".obsidian-audit.json").write_text('{"layout": "Graph"}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "'layout' 須為 'template' 或 'graph'")
        (root / ".obsidian-audit.json").write_text('{"max-depth": 2}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "不認得的鍵 'max-depth'")


GRAPH_RULES = {
    "layout": "graph",
    "types": ["moc", "concept", "guide", "reference", "postmortem"],
    "statuses": ["seed", "active", "evergreen", "deprecated"],
    "layers": ["專論", "工具", "平台"],
    "platforms_values": ["macOS", "Windows", "Linux"],
    "require_platforms_folders": ["20 工具", "30 平台"],
    "allowed_keys": ["type", "topics", "platforms", "layer", "status", "updated", "aliases", "tags"],
    "forbidden_filenames": ["庫首頁.md", "0 章首.md"],
    "max_depth": 3,
}


def make_graph_vault(root: Path) -> None:
    (root / "Index.md").write_text(
        "---\ntype: moc\nstatus: evergreen\nupdated: 2026-11-30\n---\n[[主題A]]\n",
        encoding="utf-8",
    )
    tdir = root / "10 專論" / "主題A"
    tdir.mkdir(parents=True)
    (tdir / "主題A.md").write_text(
        '---\ntype: moc\ntopics:\n  - "[[Index]]"\nlayer: 專論\nstatus: evergreen\nupdated: 2026-11-30\n---\n[[概念一]]\n',
        encoding="utf-8",
    )
    (tdir / "概念一.md").write_text(
        '---\ntype: concept\ntopics:\n  - "[[主題A]]"\nstatus: evergreen\nupdated: 2026-11-30\n---\n內容\n',
        encoding="utf-8",
    )


def test_graph_clean_passes_strict():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        assert run_audit_with(root, GRAPH_RULES, strict=True) == 0


def test_graph_forbidden_shells_duplicate_and_depth():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        (root / "10 專論" / "主題A" / "庫首頁.md").write_text(
            '---\ntype: moc\ntopics:\n  - "[[Index]]"\nstatus: active\nupdated: 2026-11-30\n---\n',
            encoding="utf-8",
        )
        other = root / "20 工具" / "工具A"
        other.mkdir(parents=True)
        (other / "概念一.md").write_text(
            '---\ntype: guide\ntopics:\n  - "[[主題A]]"\nplatforms: [macOS]\nstatus: active\nupdated: 2026-11-30\n---\n',
            encoding="utf-8",
        )
        deep = root / "10 專論" / "主題A" / "01 子目錄"
        deep.mkdir()
        (deep / "深層.md").write_text(
            '---\ntype: concept\ntopics:\n  - "[[主題A]]"\nstatus: active\nupdated: 2026-11-30\n---\n',
            encoding="utf-8",
        )
        rep = diagnose(root, rules=GRAPH_RULES)
        assert "10 專論/主題A/庫首頁.md" in files_of(rep, "forbidden-shell")
        assert len(rep.of("duplicate-name")) == 1
        assert files_of(rep, "deep-nesting") == ["10 專論/主題A/01 子目錄/深層.md"]
        assert run_audit_with(root, GRAPH_RULES) == 1


def test_graph_base_validation_and_broken_links():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        moc = root / "10 專論" / "主題A" / "主題A.md"
        moc.write_text(
            moc.read_text(encoding="utf-8")
            + "\n[[斷裂]]\n```base\nproperties:\n  status:\n    displayName: 狀態\nviews:\n  - type: table\n"
            "    groupBy:\n      property: status\n      direction: desc\n    sort:\n      - property: file.name\n"
            "        direction: asc\n```\n",
            encoding="utf-8",
        )
        rep = diagnose(root, rules=GRAPH_RULES)
        assert [f.message for f in rep.of("broken-link")] == ["[[斷裂]] 找不到目標"]
        messages = [f.message for f in rep.of("base-error")]
        assert not any("前綴" in m for m in messages)  # properties 鍵可省略 note.（官方語法頁）
        assert any(m.startswith("groupBy.direction 須為 ASC 或 DESC") for m in messages)
        assert any(m.startswith("sort direction 須為 ASC 或 DESC") for m in messages)
        assert run_audit_with(root, GRAPH_RULES) == 1


def test_graph_standalone_base_files_are_validated():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        (root / "10 專論" / "清單.base").write_text(BASE, encoding="utf-8")
        assert diagnose(root, rules=GRAPH_RULES).of("base-error") == []
        (root / "10 專論" / "壞.base").write_text("filters: [\n", encoding="utf-8")
        (root / "_templates").mkdir()
        (root / "_templates" / "範本.base").write_text("filters: [\n", encoding="utf-8")
        assert files_of(diagnose(root, rules=GRAPH_RULES), "base-error") == ["10 專論/壞.base"]


def test_graph_broken_topic_is_reported_once():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        concept = root / "10 專論" / "主題A" / "概念一.md"
        concept.write_text(concept.read_text(encoding="utf-8").replace("[[主題A]]", "[[沒有這個MOC]]"), encoding="utf-8")
        rep = diagnose(root, rules=GRAPH_RULES)
        assert [(f.file, f.line) for f in rep.of("broken-link")] == [("10 專論/主題A/概念一.md", 4)]
        assert not any(f.file == "10 專論/主題A/概念一.md" for f in rep.of("missing-topics"))


def test_graph_platforms_topics_unreachable_moc_and_json():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        tool = root / "20 工具" / "工具A"
        tool.mkdir(parents=True)
        (tool / "缺欄位.md").write_text(
            '---\ntype: guide\ntopics:\n  - "[[概念一]]"\nstatus: active\nupdated: 2026-11-30\n---\n',
            encoding="utf-8",
        )
        (root / "10 專論" / "主題A" / "孤立MOC.md").write_text(
            '---\ntype: moc\ntopics:\n  - "[[Index]]"\nstatus: active\nupdated: 2026-11-30\naliases: [概念一]\n---\n',
            encoding="utf-8",
        )
        rep = diagnose(root, rules=GRAPH_RULES)
        assert ("20 工具/工具A/缺欄位.md", "缺 platforms") in rules_of(rep, "bad-platforms")
        assert any("非 MOC" in f.message for f in rep.of("missing-topics"))
        assert "10 專論/主題A/孤立MOC.md" in files_of(rep, "unreachable-moc")
        assert [f.message for f in rep.of("alias-conflict")] == ["別名 概念一 撞名：10 專論/主題A/孤立MOC.md, 10 專論/主題A/概念一.md"]
        assert run_audit_with(root, GRAPH_RULES, strict=True) == 1


SKELETON_RULES = {
    **GRAPH_RULES,
    "allowed_keys": [*GRAPH_RULES["allowed_keys"], "order"],
    "h1_matches_filename": True,
    "lead_links_topic": True,
    "required_sections": ["待確認事項"],
    "required_sections_types": ["moc", "concept"],
    "tail_sections": ["查證補記", "待確認事項", "參考來源"],
}


def note(fm: str, body: str) -> str:
    return f"---\n{fm}status: evergreen\nupdated: 2026-11-30\n---\n{body}"


def test_graph_skeleton_rules_are_off_by_default():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)  # 沒有 H1、首段與待確認事項
        (root / "10 專論" / "主題A" / "概念一.md").write_text(
            note('type: concept\ntopics:\n  - "[[主題A]]"\ntags: [主題A]\nlayer: 專論\nplatforms: [macOS]\n', "# 別名\n## 參考來源\n## 相關\n"),
            encoding="utf-8",
        )
        rep = diagnose(root, rules={**GRAPH_RULES, "layers": []})
        new_rules = ("h1-mismatch", "lead-link", "missing-section", "section-order", "topic-tag", "stray-layer", "order-mismatch", "chapter-name")
        assert [f.rule for f in rep.findings if f.rule in new_rules] == []
        assert run_audit_with(root, {**GRAPH_RULES, "layers": []}, strict=True) == 0


def test_graph_h1_lead_and_sections():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        t = root / "10 專論" / "主題A"
        (t / "主題A.md").write_text(
            note('type: moc\ntopics:\n  - "[[Index]]"\nlayer: 專論\n', "# 主題A\n\n回到 [[Index]]。\n\n[[概念一]] [[壞一]] [[壞二]] [[事故]]\n\n## 待確認事項\n"),
            encoding="utf-8",
        )
        (t / "概念一.md").write_text(
            note('type: concept\ntopics:\n  - "[[主題A]]"\n', "# 概念一\n\n回到 [[主題A|上層]]。\n\n## 相關筆記\n\n## 查證補記（2026-12-01）\n\n## 待確認事項\n\n## 參考來源\n"),
            encoding="utf-8",
        )
        (t / "壞一.md").write_text(
            note('type: concept\ntopics:\n  - "[[主題A]]"\n', "# 別的標題\n\n回到 [[Index]]。\n\n## 待確認事項\n\n## 相關筆記\n\n## 參考來源\n\n## 查證補記（2026-12-01）\n"),
            encoding="utf-8",
        )
        (t / "壞二.md").write_text(
            note('type: concept\ntopics:\n  - "[[主題A]]"\n', "# 壞二\n\n```mermaid\nflowchart LR\n  A --> B\n```\n\n回到 [[主題A]]。\n"),
            encoding="utf-8",
        )
        (t / "事故.md").write_text(  # postmortem 不在 required_sections_types
            note('type: postmortem\ntopics:\n  - "[[主題A]]"\n', "# 事故\n回到 [[主題A]]。\n"),
            encoding="utf-8",
        )
        rep = diagnose(root, rules=SKELETON_RULES)
        assert [(f.file, f.line) for f in rep.of("h1-mismatch")] == [("10 專論/主題A/壞一.md", 8)]
        assert rules_of(rep, "lead-link") == [
            ("10 專論/主題A/壞一.md", "首段連到 [[Index]]，應先連回 topics 第一項 [[主題A]]"),
            ("10 專論/主題A/壞二.md", "首段沒有連結，應先連回 topics 第一項 [[主題A]]"),
        ]
        assert files_of(rep, "missing-section") == ["10 專論/主題A/壞二.md"]
        assert [(f.file, f.line) for f in rep.of("section-order")] == [("10 專論/主題A/壞一.md", 14), ("10 專論/主題A/壞一.md", 18)]
        assert "「相關筆記」排在結尾章節「待確認事項」之後" in rep.of("section-order")[0].message
        assert "「查證補記（2026-12-01）」須在「參考來源」之前" in rep.of("section-order")[1].message
        assert run_audit_with(root, SKELETON_RULES, strict=True) == 1


def test_graph_order_and_chapter_entries():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        t = root / "10 專論" / "主題A"
        (root / "Index.md").write_text(note("type: moc\n", "[[主題A]] [[主題B]]\n"), encoding="utf-8")
        (root / "10 專論" / "主題B").mkdir()
        (root / "10 專論" / "主題B" / "主題B.md").write_text(  # 與主題A 同為 order 1：總入口底下不比
            note('type: moc\ntopics:\n  - "[[Index]]"\nlayer: 專論\norder: 1\n', ""), encoding="utf-8"
        )
        links = "[[主題A 第一章總覽]] [[第二章入口]] [[概念一]] [[散篇]]"
        (t / "主題A.md").write_text(note('type: moc\ntopics:\n  - "[[Index]]"\nlayer: 專論\norder: 1\n', links), encoding="utf-8")
        entries = {"主題A 第一章總覽": 100, "第二章入口": 250}
        for name, order in entries.items():
            (t / f"{name}.md").write_text(note(f'type: moc\ntopics:\n  - "[[主題A]]"\norder: {order}\n', ""), encoding="utf-8")
        kids = {"一之一": ("主題A 第一章總覽", 101), "一之二": ("主題A 第一章總覽", 201), "一之三": ("主題A 第一章總覽", 101), "二之一": ("第二章入口", 251)}
        for name, (parent, order) in kids.items():
            (t / f"{name}.md").write_text(note(f'type: concept\ntopics:\n  - "[[{parent}]]"\norder: {order}\n', ""), encoding="utf-8")
        (t / "概念一.md").write_text(note('type: concept\ntopics:\n  - "[[主題A]]"\norder: 1\n', ""), encoding="utf-8")
        (t / "散篇.md").write_text(  # 沒有章入口的章（如依來源分群）：掛主題 MOC 時不比區間
            note('type: concept\ntopics:\n  - "[[主題A]]"\norder: 1001\n', ""), encoding="utf-8"
        )
        rules = {**GRAPH_RULES, "allowed_keys": [*GRAPH_RULES["allowed_keys"], "order"], "chapter_step": 100, "chapter_name_pattern": "{topic} .+總覽"}
        rep = diagnose(root, rules=rules)
        assert rules_of(rep, "order-mismatch") == [
            ("10 專論/主題A/一之二.md", "order: 201 不在章入口 主題A 第一章總覽（100）的區間 101–199"),
            ("10 專論/主題A/一之三.md", "order: 101 與 一之一 重複（同屬 主題A 第一章總覽）"),
            ("10 專論/主題A/第二章入口.md", "章入口的 order 須為 100 的倍數（實際：250）"),
        ]
        assert files_of(rep, "chapter-name") == ["10 專論/主題A/第二章入口.md"]
        assert diagnose(root, rules={**rules, "chapter_step": None}).of("order-mismatch") == []


def test_chapter_entry_is_checked_before_it_has_notes():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        fm = '---\ntype: {}\ntopics: ["[[{}]]"]\norder: {}\nupdated: 2026-12-01\n---\n'
        write_all(root, {
            "Index.md": "---\ntype: moc\nupdated: 2026-12-01\n---\n[[網路]] [[地圖]]\n",
            "專論/網路/網路.md": fm.format("moc", "Index", 1) + "[[網路 定址總覽]] [[流程]] [[網路 收尾總覽]]\n",
            "專論/網路/網路 定址總覽.md": fm.format("moc", "網路", 100),
            "專論/網路/流程.md": fm.format("moc", "網路", 250),
            "專論/網路/網路 收尾總覽.md": fm.format("moc", "網路", -200),
            "專論/網路/詞彙.md": fm.format("concept", "網路", -1),
            "專論/地圖/地圖.md": fm.format("moc", "Index", 2) + "[[跨主題]]\n",
            "專論/地圖/跨主題.md": fm.format("moc", "Index", 3),  # 掛在總入口下的 MOC 不是章入口
        })
        rep = diagnose(root, rules={"layout": "graph", "chapter_step": 100, "chapter_name_pattern": "{topic} .+總覽"})
        assert rules_of(rep, "order-mismatch") == [
            ("專論/網路/網路 收尾總覽.md", "order 不可為負（實際：-200）"),
            ("專論/網路/詞彙.md", "order 不可為負（實際：-1）"),
            ("專論/網路/流程.md", "章入口的 order 須為 100 的倍數（實際：250）"),
        ]
        assert files_of(rep, "chapter-name") == ["專論/網路/流程.md"]
        rep = diagnose(root, rules={"layout": "graph", "chapter_step": 100, "chapter_index": True})
        assert files_of(rep, "order-mismatch").count("專論/網路/流程.md") == 1  # 章入口不再報「缺那一章的入口」


def test_platforms_rules_follow_layer_declared_by_topic_moc():
    """資料夾屬於哪一層由底下主題 MOC 的 layer 推得；設定只寫層名，資料夾改名或重新編號都不必動設定。"""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        note_path = root / "10 專論" / "主題A" / "概念一.md"
        note_path.write_text(note('type: concept\ntopics:\n  - "[[主題A]]"\nplatforms: [macOS]\n', ""), encoding="utf-8")
        rep = diagnose(root, rules={**GRAPH_RULES, "forbid_platforms_layers": ["專論"]})
        assert files_of(rep, "bad-platforms") == ["10 專論/主題A/概念一.md"]
        assert diagnose(root, rules={**GRAPH_RULES, "forbid_platforms_layers": ["別層"]}).of("bad-platforms") == []
        note_path.write_text(note('type: concept\ntopics:\n  - "[[主題A]]"\n', ""), encoding="utf-8")
        rep = diagnose(root, rules={**GRAPH_RULES, "require_platforms_layers": ["專論"]})
        assert ("10 專論/主題A/概念一.md", "缺 platforms") in rules_of(rep, "bad-platforms")


def test_graph_platforms_layer_and_topic_tag_rules():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        (root / "10 專論" / "主題A" / "概念一.md").write_text(
            note('type: concept\ntopics:\n  - "[[主題A]]"\nplatforms: [macOS]\nlayer: 專論\ntags: [主題a, MOC, 跨主題]\n', ""),
            encoding="utf-8",
        )
        rules = {**GRAPH_RULES, "forbid_platforms_folders": ["10 專論"], "forbid_topic_tag": True}
        rep = diagnose(root, rules=rules)
        assert rules_of(rep, "bad-platforms") == [("10 專論/主題A/概念一.md", "10 專論 下的筆記不放 platforms")]
        assert files_of(rep, "stray-layer") == ["10 專論/主題A/概念一.md"]  # 主題A.md 的 layer 不算
        assert rules_of(rep, "topic-tag") == [("10 專論/主題A/概念一.md", "tags 重複主題名或 moc：主題a、MOC")]


def test_graph_nested_category_topic_moc():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        nested = root / "10 專論" / "文件辨識與檢索" / "RAG"
        nested.mkdir(parents=True)
        (root / "Index.md").write_text(note("type: moc\n", "[[主題A]] [[RAG]]\n"), encoding="utf-8")
        (nested / "RAG.md").write_text(
            note('type: moc\ntopics:\n  - "[[Index]]"\nlayer: 專論\norder: 4\n', "[[RAG 第一章總覽]]\n"),
            encoding="utf-8",
        )
        (nested / "RAG 第一章總覽.md").write_text(
            note('type: moc\ntopics:\n  - "[[RAG]]"\norder: 100\n', "[[一之一]]\n"),
            encoding="utf-8",
        )
        (nested / "一之一.md").write_text(
            note('type: concept\ntopics:\n  - "[[RAG 第一章總覽]]"\norder: 101\ntags: [rag]\n', ""),
            encoding="utf-8",
        )
        rules = {
            **GRAPH_RULES,
            "max_depth": 4,
            "allowed_keys": [*GRAPH_RULES["allowed_keys"], "order"],
            "chapter_step": 100,
            "chapter_name_pattern": "{topic} .+總覽",
            "forbid_topic_tag": True,
        }
        rep = diagnose(root, rules=rules)
        assert rep.of("stray-layer") == []
        assert rep.of("missing-layer") == []
        assert rep.of("order-mismatch") == []
        assert rep.of("chapter-name") == []
        assert rules_of(rep, "topic-tag") == [("10 專論/文件辨識與檢索/RAG/一之一.md", "tags 重複主題名或 moc：rag")]


def test_bad_chapter_pattern_is_a_usage_error():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        (root / ".obsidian-audit.json").write_text('{"layout": "graph", "chapter_name_pattern": "{topic} (.+"}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "chapter_name_pattern 不是有效的正規式")
        (root / ".obsidian-audit.json").write_text('{"layout": "graph", "chapter_step": "100"}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "'chapter_step' 須為整數或 null")


def test_chapter_name_pattern_without_step_is_a_usage_error():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        for step in ("", ', "chapter_step": null', ', "chapter_step": 0'):
            (root / ".obsidian-audit.json").write_text(
                f'{{"layout": "graph", "chapter_name_pattern": "x"{step}}}', encoding="utf-8"
            )
            raises_usage(lambda: load_rules(root), "chapter_name_pattern 需要正整數的 chapter_step")
        (root / ".obsidian-audit.json").write_text('{"layout": "graph", "chapter_step": -100}', encoding="utf-8")
        raises_usage(lambda: load_rules(root), "chapter_step 須為正整數")


def test_ignored_dirs_apply_to_chapter_folders():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_vault(root, "")
        (root / "T" / "素材").mkdir()
        (root / "T" / "node_modules").mkdir()
        assert files_of(diagnose(root), "structure") == ["T/素材"]
        assert diagnose(root, rules={"ignored_dirs": ["素材"]}).of("structure") == []


def test_malformed_base_values_are_findings_not_tracebacks():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        base = root / "10 專論" / "清單.base"
        for text, expected in {
            BASE: [],
            BASE + "    sort: 5\n": ["sort 須為清單（實際：5）"],
            BASE + "    groupBy: {property: type, direction: ASC}\n    order: [file.name, note.type]\n": [],
            BASE + "    groupBy: {property: type, direction: desc}\n": ["groupBy.direction 須為 ASC 或 DESC（實際：desc）"],
            "views: []\n": ["缺少 views:"],
            # 以下寫法在 Obsidian 1.15.1 都是整張表空白、沒有錯誤訊息
            "views:\n  - type: table\n": ["views 第 1 個缺 name，或 name 不是文字（實際：None）"],
            "views:\n  - type: table\n    name: 2026\n": ["views 第 1 個缺 name，或 name 不是文字（實際：2026）"],
            BASE + "  - name: B\n": ["views 第 2 個缺 type，或 type 不是文字（實際：None）"],
            BASE + "    name: B\n": ["base YAML 語法錯誤：鍵重複：name"],
            BASE + "    groupBy: type\n": ["views 第 1 個的 groupBy 須同時有 property 與 direction（實際：'type'）"],
            BASE + "    groupBy: {property: type}\n": [
                "views 第 1 個的 groupBy 須同時有 property 與 direction（實際：{'property': 'type'}）"
            ],
            BASE + "    order: file.name\n": ["views 第 1 個的 order 須為屬性名清單（實際：'file.name'）"],
            BASE + "    summaries: {note.a: 1}\n": ["views 第 1 個的 summaries 每一項須為文字（實際：{'note.a': 1}）"],
            BASE + "formulas: {a: 1}\n": ["formulas.a 須為文字（實際：1）"],
            BASE + "filters:\n": [],
            BASE + "filters: {not: ['a == 1']}\n": [],
            BASE + "filters: {and: [a], or: [b]}\n": [
                "filters 須為運算式，或只有 and、or、not 其中一個鍵（實際：{'and': ['a'], 'or': ['b']}）"
            ],
            BASE + "filters:\n  and:\n    - or: a\n": ["filters.and.or 須為清單（實際：'a'）"],
        }.items():
            base.write_text(text, encoding="utf-8")
            assert [f.message for f in diagnose(root, rules=GRAPH_RULES).of("base-error")] == expected, text


def test_plugin_view_types_are_declared_in_config():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        make_graph_vault(root)
        (root / "10 專論" / "行事曆.base").write_text("views:\n  - type: calendar\n    name: A\n", encoding="utf-8")
        found = diagnose(root, rules=GRAPH_RULES).of("base-error")
        assert len(found) == 1 and found[0].message.startswith("views 沒有內建類型")
        assert diagnose(root, rules={**GRAPH_RULES, "base_view_types": ["calendar"]}).of("base-error") == []


def test_rooted_and_relative_wikilinks():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        good = "[[/T/00 總論/甲]] [[./甲]] [[../庫首頁]] [[../../Index]] ![[../圖/a.png]] ![[圖/A.PNG]]\n"
        make_vault(root, "[[甲]]\n")
        (root / "T" / "00 總論" / "甲.md").write_text(FM + good, encoding="utf-8")
        (root / "T" / "圖").mkdir()
        (root / "T" / "圖" / "a.png").write_bytes(b"x")
        assert diagnose(root).of("broken-link") == []
        bad = ["/00 總論/甲", "/甲", "../甲", "./庫首頁", "../../../Index"]
        bad_embeds = ["別處/a.png", "/圖/a.png", "a"]
        body = "".join(f"[[{t}]]\n" for t in bad) + "".join(f"![[{t}]]\n" for t in bad_embeds)
        (root / "T" / "00 總論" / "甲.md").write_text(FM + body, encoding="utf-8")
        assert [f.message for f in diagnose(root).of("broken-link")] == [f"[[{t}]] 找不到目標" for t in bad + bad_embeds]


def test_rules_are_listed_and_documented():
    """程式碼報得出的規則、報告的規則一覽、參考文件三者一致；每個設定鍵都有說明。"""
    here = Path(__file__).parent
    source = "".join(p.read_text(encoding="utf-8") for p in (here / "vault_audit").glob("*.py"))
    reported = set(re.findall(r'\b(?:error|warning)\(\s*"([a-z0-9-]+)"', source))
    assert reported == {r.id for r in RULES} | {"missing-index"}
    documented = (here.parent / "references" / "rules.md").read_text(encoding="utf-8")
    assert [r for r in sorted(reported) if f"`{r}`" not in documented] == []
    documented = (here.parent / "references" / "config.md").read_text(encoding="utf-8")
    assert [k for k in OPTIONS if f"`{k}`" not in documented] == []
    for block in re.findall(r"```json\n(.*?)```", documented, re.S):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".obsidian-audit.json").write_text(block, encoding="utf-8")
            load_rules(Path(d))


def test_chapter_index_lists_every_note():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        fm = '---\ntype: {}\ntopics: ["[[{}]]"]\norder: {}\nupdated: 2026-12-01\n---\n'
        write_all(root, {
            "Index.md": "---\ntype: moc\nupdated: 2026-12-01\n---\n[[網路]]\n",
            "專論/網路/網路.md": fm.format("moc", "Index", 1) + "[[網路定址總覽]] [[地圖]]\n",
            "專論/網路/地圖.md": fm.format("concept", "網路", 1),
            "專論/網路/網路定址總覽.md": fm.format("moc", "網路", 100) + "[[子網路|第一節]]\n",
            "專論/網路/子網路.md": fm.format("concept", "網路定址總覽", 101),
            "專論/網路/路由表.md": fm.format("concept", "網路定址總覽", 102),
            "專論/網路/封包.md": fm.format("concept", "網路", 201),
        })
        rules = {"layout": "graph", "chapter_step": 100}
        assert diagnose(root, rules=rules).findings == []
        assert snapshot(root, {**rules, "chapter_index": True}) == [
            ("order-mismatch", "warning", "專論/網路/封包.md", 0),
            ("unlisted-note", "warning", "專論/網路/封包.md", 0),
            ("unlisted-note", "warning", "專論/網路/路由表.md", 0),
        ]


def write_all(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def snapshot(root: Path, rules: dict) -> list[tuple]:
    return sorted((f.rule, f.level, f.file, f.line or 0) for f in diagnose(root, rules=rules).findings)


def test_template_snapshot():
    """同一個知識庫的完整結果：多一筆或少一筆都要是刻意的改動。"""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        write_all(root, {
            "Index.md": "---\ntype: moc\nupdated: 2026-12-01\ntags: [moc]\n---\n# Index\n[[網路/庫首頁|網路]]\n",
            "網路/庫首頁.md": "---\ntype: moc\nupdated: 2026-12-01\n---\n# 網路\n[[定址]] [[沒寫的筆記]]\n",
            "網路/00 總論/0 章首.md": "---\nupdated: 2026-12-01\n---\n[[定址#子網路]] [[定址#沒有]]\n",
            "網路/01 定址/定址.md": "---\nupdated: 2026-13-01\naliases: [路由]\nports: [80, 443]\n---\n## 子網路\n%% 待補\n",
            "網路/01 定址/路由.md": "---\nupdated: 2026-12-01\nupdated: 2026-12-02\n---\n",
            "scripts/build.py": "",
        })
        assert snapshot(root, {}) == [
            ("alias-conflict", "warning", "網路/01 定址/定址.md", 0),
            ("bad-property", "warning", "網路/01 定址/定址.md", 4),
            ("bad-yaml", "error", "網路/01 定址/路由.md", 2),
            ("broken-anchor", "warning", "網路/00 總論/0 章首.md", 4),
            ("broken-link", "error", "網路/庫首頁.md", 6),
            ("missing-moc", "warning", "網路/庫首頁.md", 0),
            ("missing-updated", "warning", "網路/01 定址/定址.md", 0),
            ("missing-updated", "warning", "網路/01 定址/路由.md", 0),
            ("orphan", "warning", "網路/01 定址/路由.md", 0),
            ("structure", "error", "scripts", 0),
            ("structure", "error", "scripts", 0),
            ("structure", "error", "網路/01 定址", 0),
            ("unclosed-block", "warning", "網路/01 定址/定址.md", 7),
        ]


def test_graph_snapshot():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        fm = "---\ntype: {}\ntopics:\n  - \"[[{}]]\"\norder: {}\nstatus: active\nupdated: 2026-12-01\n{}---\n"
        write_all(root, {
            "Index.md": "---\ntype: moc\nstatus: active\nupdated: 2026-12-01\n---\n# Index\n[[網路]]\n",
            "專論/網路/網路.md": fm.format("moc", "Index", 1, "layer: 專論\n") + "# 網路\n[[Index]] 之下。\n[[網路定址總覽]]\n",
            "專論/網路/網路定址總覽.md": fm.format("moc", "網路", 100, "") + "# 網路定址總覽\n[[網路]] 的第一章。\n",
            "專論/網路/子網路.md": fm.format("concept", "網路定址總覽", 101, "tags: [網路]\n") + "# 子網路\n先看圖。\n",
            "專論/網路/路由表.md": fm.format("concept", "網路定址總覽", 101, "layer: 專論\n") + "# 路由\n[[網路定址總覽]] 的例子。\n",
            "專論/網路/封包.md": fm.format("draft", "子網路", 205, "platforms: [macOS]\n") + "# 封包\n[[子網路]]\n## 參考來源\n## 待確認事項\n",
            "專論/網路/孤立.md": fm.format("moc", "網路", 150, "") + "# 孤立\n[[網路]]\n```base\nviews:\n  - type: table\n```\n",
            "專論/網路/深/一層/封包.md": fm.format("concept", "網路定址總覽", 300, "") + "# 封包\n[[網路定址總覽]]\n",
        })
        rules = {
            "layout": "graph", "types": ["moc", "concept"], "statuses": ["active"], "layers": ["專論"],
            "forbid_platforms_layers": ["專論"], "h1_matches_filename": True, "lead_links_topic": True, "forbid_topic_tag": True,
            "tail_sections": ["待確認事項", "參考來源"], "chapter_step": 100, "chapter_name_pattern": "{topic}.+總覽",
        }
        here = "專論/網路/"
        assert snapshot(root, rules) == [
            ("bad-platforms", "warning", here + "封包.md", 0),
            ("bad-type", "warning", here + "封包.md", 0),
            ("base-error", "error", here + "孤立.md", 11),
            ("chapter-name", "warning", here + "孤立.md", 0),
            ("deep-nesting", "error", here + "深/一層/封包.md", 0),
            ("duplicate-name", "error", here + "封包.md", 0),
            ("h1-mismatch", "warning", here + "路由表.md", 10),
            ("lead-link", "warning", here + "子網路.md", 11),
            ("missing-topics", "warning", here + "封包.md", 0),
            ("missing-topics", "warning", here + "封包.md", 0),
            ("order-mismatch", "warning", here + "孤立.md", 0),
            ("order-mismatch", "warning", here + "深/一層/封包.md", 0),
            ("order-mismatch", "warning", here + "路由表.md", 0),
            ("section-order", "warning", here + "封包.md", 13),
            ("stray-layer", "warning", here + "路由表.md", 0),
            ("topic-tag", "warning", here + "子網路.md", 0),
            ("unreachable-moc", "warning", here + "孤立.md", 0),
        ]


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("ok  ", name)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print("FAIL", name, repr(exc))
    sys.exit(1 if failed else 0)
