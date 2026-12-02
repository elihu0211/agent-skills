"""audit.py 回歸測試：uv run --with 'pyyaml>=6' python3 test_audit.py（或 bash test.sh）"""

import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _doc_checker import UsageError  # noqa: E402
from audit import diagnose, load_rules, run_audit  # noqa: E402

FM = "---\ntype: moc\nupdated: 2026-01-01\ntags: [moc]\n---\n"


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
        assert quiet(root, names) == 0
        assert quiet(root) == 1  # 預設名稱找不到 → 結構異常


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
        (root / "10 專論" / "清單.base").write_text("views:\n  - type: table\n", encoding="utf-8")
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
