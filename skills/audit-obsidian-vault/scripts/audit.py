# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Obsidian 技術知識庫結構與健康度診斷（唯讀）。

支援兩種版面模式（由 `.obsidian-audit.json`／`.agents/audit.json` 的 `layout` 或 `--layout` 指定）：
1. `template`（預設）：章節模板（Index + 主題首頁 + 總論／章節目錄）。
2. `graph`：現代平桶圖譜＋本體化 Properties＋原生 Bases（全域唯一檔名、禁止舊殼檔、
   深度限制、Bases 語法檢查、topics 與從 Index 出發的 MOC 圖譜連通性）。

結束碼：0 通過；1 有結構、斷鏈（或 --strict 下的警告）問題；2 用法錯誤。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any

import yaml

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
WIKILINK = re.compile(r"\[\[([^\]\\\|#]+)(?:#[^\]\\\|]+)?(?:\\?\|[^\]]+)?\]\]")
ALWAYS_IGNORED = {".git", ".obsidian", ".serena", ".agents", ".claude", ".cursor", ".gemini", "node_modules"}
ROOT_IGNORED = {"scripts", "evals"}
GRAPH_IGNORED = ALWAYS_IGNORED | ROOT_IGNORED | {"_templates", "_assets"}
NOT_THEMES = ALWAYS_IGNORED | ROOT_IGNORED | {"template"}
DOC_FILES = {"README.md", "AGENTS.md", "CLAUDE.md", "LICENSE"}

RULE_DEFAULTS: dict[str, Any] = {
    "layout": "template",  # template | graph
    "types": [],
    "statuses": [],
    "layers": [],
    "platforms_values": [],
    "require_platforms_folders": [],
    "allowed_keys": [],
    "forbidden_filenames": [],
    "max_depth": None,  # None：graph 模式預設 3、template 模式不限制；顯式設 0 表示不限制
    "min_tag_uses": 0,
    "require_topic_tag": False,
    "home_keys": [],
    "ignored_dirs": [],
    "doc_files": [],
}
CONFIG_CANDIDATES = (".obsidian-audit.json", ".agents/audit.json")
CONFIG_PATH = ".agents/audit.json"

DEFAULTS = {
    "index": "Index.md",
    "theme_home": "庫首頁.md",
    "overview_dir": "00 總論",
    "chapter_home": "0 章首.md",
}
VALID_BASE_VIEWS = {"table", "cards", "list", "map", "kanban"}


def _frontmatter_raw(content: str) -> tuple[str, dict[str, Any]]:
    normalized = content.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return "", {}
    head, sep, _ = normalized[4:].partition("\n---\n")
    if not sep:
        head, sep, _ = normalized[4:].partition("\n---")
        if not sep:
            return "", {}
    try:
        parsed = yaml.safe_load(head)
    except yaml.YAMLError:
        return head, {}
    return (head, parsed) if isinstance(parsed, dict) else (head, {})


def _scalar_str(val: Any) -> str:
    if val is None or isinstance(val, (list, dict)):
        return ""
    if isinstance(val, (dt.date, dt.datetime)):
        return val.isoformat()[:10]
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val).strip()


def _list_strs(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [s for x in val if (s := _scalar_str(x))]
    s = _scalar_str(val)
    return [s] if s else []


def parse_frontmatter(content: str) -> dict[str, str]:
    _, data = _frontmatter_raw(content)
    return {str(k): _scalar_str(v) for k, v in data.items() if not isinstance(v, (list, dict))}


def parse_list_field(content: str, key: str) -> list[str]:
    """支援 `key: [a, b]`、`key: a` 與多行 `- a` 清單（使用 PyYAML 解析）。"""
    _, data = _frontmatter_raw(content)
    return _list_strs(data.get(key))


def parse_aliases(content: str) -> list[str]:
    return parse_list_field(content, "aliases")


def extract_frontmatter(content: str) -> tuple[str, dict[str, str], dict[str, list[str]], set[str]]:
    head, data = _frontmatter_raw(content)
    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    for raw_k, v in data.items():
        k = str(raw_k)
        if isinstance(v, list):
            lists[k] = _list_strs(v)
        elif not isinstance(v, dict):
            s = _scalar_str(v)
            scalars[k] = s
            lists[k] = [s] if s else []
    return head, scalars, lists, {str(k) for k in data}


def is_ignored(rel: Path, ignored_dirs: set[str] | None = None) -> bool:
    """依相對於 vault 根的路徑判斷是否忽略（含所有 `.` 開頭隱藏目錄），避免 vault 自身位於 `.claude` 下被排除。"""
    dirs = ignored_dirs or ALWAYS_IGNORED
    parts = rel.parts
    if any(part in dirs or part.startswith(".") for part in parts[:-1]):
        return True
    return parts[0] in (dirs | ROOT_IGNORED) or parts[0].startswith(".")


def strip_code(content: str) -> str:
    """移除 fenced code（``` 與 ~~~）與 inline code，避免 `[[ -t 1 ]]` 之類被誤判為 wikilink。"""
    out = []
    fence = None
    for line in content.splitlines():
        m = FENCE_OPEN.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
                continue
            out.append(INLINE_CODE.sub("", line))
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and line.strip() == m.group(1):
            fence = None
    return "\n".join(out)


def extract_base_blocks(content: str) -> list[tuple[int, str, bool]]:
    """回傳 [(起始行號, 區塊內容, 是否已閉合)]。"""
    blocks = []
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        m = FENCE_OPEN.match(lines[i])
        if m and m.group(2).strip().lower() == "base":
            fence = m.group(1)
            start = i + 1
            buf = []
            closed = False
            i += 1
            while i < len(lines):
                cm = FENCE_OPEN.match(lines[i])
                if cm and cm.group(1)[0] == fence[0] and len(cm.group(1)) >= len(fence) and lines[i].strip() == cm.group(1):
                    closed = True
                    break
                buf.append(lines[i])
                i += 1
            blocks.append((start, "\n".join(buf), closed))
        i += 1
    return blocks


def validate_base_block(block: str, closed: bool) -> list[str]:
    errs: list[str] = []
    if not closed:
        errs.append("base 區塊未閉合")
        return errs
    try:
        data = yaml.safe_load(block)
    except yaml.YAMLError as e:
        errs.append(f"base YAML 語法錯誤：{e}")
        return errs
    if not isinstance(data, dict):
        errs.append("base 區塊最上層須為對應表")
        return errs
    views = data.get("views")
    if not isinstance(views, list) or not views:
        errs.append("缺少 views:")
    else:
        has_valid_type = any(isinstance(v, dict) and v.get("type") in VALID_BASE_VIEWS for v in views)
        if not has_valid_type:
            errs.append("views 缺少合法的 type (table/cards/list/map/kanban)")
        for v in views:
            if not isinstance(v, dict):
                continue
            for s in v.get("sort") or []:
                if isinstance(s, dict) and "direction" in s and s["direction"] not in ("ASC", "DESC"):
                    errs.append(f"sort direction 須為 ASC 或 DESC（實際：{s['direction']}）")
    props = data.get("properties")
    if isinstance(props, dict):
        for prop_key in props:
            key_str = str(prop_key)
            if not key_str.startswith(("note.", "file.", "formula.")):
                errs.append(f"properties 欄位 {key_str} 須加 note./file./formula. 前綴")
    return errs


def path_suffixes(rel_stem: str) -> set[str]:
    """`a/b/c` → {`a/b/c`, `b/c`, `c`}：Obsidian 以路徑尾綴解析 wikilink。"""
    parts = rel_stem.split("/")
    return {"/".join(parts[i:]) for i in range(len(parts))}


def find_themes(vault_dir: Path, theme_home: str, not_themes: set[str]) -> tuple[list[Path], list[Path]]:
    """回傳 (分區, 主題)。"""
    areas: list[Path] = []
    themes: list[Path] = []

    def visible(parent: Path) -> list[Path]:
        return sorted(d for d in parent.iterdir() if d.is_dir() and not d.name.startswith("."))

    for d in visible(vault_dir):
        if d.name in not_themes:
            continue
        if not (d / theme_home).is_file() and any((c / theme_home).is_file() for c in visible(d)):
            areas.append(d)
            themes.extend(c for c in visible(d) if c.name not in not_themes)
        else:
            themes.append(d)
    return areas, themes


def find_config(vault_dir: Path) -> Path | None:
    return next((vault_dir / rel for rel in CONFIG_CANDIDATES if (vault_dir / rel).is_file()), None)


def load_rules(vault_dir: Path, config: str | None = None) -> dict:
    """讀 `.obsidian-audit.json`／`.agents/audit.json`（或 --config 指定的檔）；沒有檔案就回傳預設。"""
    path = Path(config) if config else find_config(vault_dir)
    rules = dict(RULE_DEFAULTS)
    if path is not None and path.is_file():
        rules.update({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k in RULE_DEFAULTS})
    return rules


def diagnose_graph(vault_dir: Path, index_name: str, rule: dict) -> dict:
    """現代平桶圖譜＋本體化 Properties＋原生 Bases 稽核。"""
    ignored = GRAPH_IGNORED | set(rule.get("ignored_dirs") or ())
    doc_files = DOC_FILES | set(rule.get("doc_files") or ())
    all_md = sorted(
        p for p in vault_dir.rglob("*.md")
        if not is_ignored(p.relative_to(vault_dir), ignored)
    )
    note_files = [p for p in all_md if p.name not in doc_files]

    attachments: set[str] = set()
    for p in vault_dir.rglob("*"):
        rel = p.relative_to(vault_dir)
        if p.is_file() and p.suffix.lower() != ".md" and not is_ignored(rel, ignored):
            attachments.update({p.name, rel.as_posix()})

    unreadable: list[str] = []
    contents: dict[Path, str] = {}
    stem_owners: dict[str, list[str]] = {}
    all_suffixes: set[str] = set()
    all_stems: set[str] = set()
    all_rel_stems: set[str] = set()

    for p in note_files:
        rel = p.relative_to(vault_dir)
        rel_str = rel.as_posix()
        stem_owners.setdefault(p.stem.casefold(), []).append(rel_str)
        all_rel_stems.add(rel.with_suffix("").as_posix())
        all_suffixes |= path_suffixes(rel.with_suffix("").as_posix())
        all_stems.add(p.stem)
        try:
            contents[p] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            unreadable.append(f"{rel_str}: {exc}")

    forbidden_shells = [
        p.relative_to(vault_dir).as_posix()
        for p in note_files
        if p.name in rule["forbidden_filenames"]
    ]
    duplicate_names = [
        {"stem": stem, "files": sorted(owners)}
        for stem, owners in sorted(stem_owners.items())
        if len(owners) > 1
    ]
    raw_depth = rule.get("max_depth")
    max_depth = 3 if raw_depth is None else int(raw_depth)
    deep_nesting = (
        [
            p.relative_to(vault_dir).as_posix()
            for p in note_files
            if len(p.relative_to(vault_dir).parts) > max_depth
        ]
        if max_depth > 0
        else []
    )

    broken_links: list[dict[str, str]] = []
    base_errors: list[str] = []
    outbound: dict[str, set[str]] = {}
    stem_to_rel = {
        p.stem: p.relative_to(vault_dir).as_posix()
        for p in note_files
        if len(stem_owners[p.stem.casefold()]) == 1
    }
    rel_metas: dict[str, tuple[dict[str, str], dict[str, list[str]], set[str]]] = {}

    for p, content in contents.items():
        rel_str = p.relative_to(vault_dir).as_posix()
        _, scalars, lists, keys = extract_frontmatter(content)
        rel_metas[rel_str] = (scalars, lists, keys)
        outbound[rel_str] = set()

        for m in WIKILINK.finditer(strip_code(content)):
            target = m.group(1).strip()
            if target in all_suffixes or target in all_stems or target.removesuffix(".md") in all_rel_stems:
                tail = Path(target).name
                if tail in stem_to_rel:
                    outbound[rel_str].add(stem_to_rel[tail])
                continue
            if Path(target).suffix and (target in attachments or Path(target).name in attachments):
                continue
            broken_links.append({"file": rel_str, "target": target})

        for line_no, block, closed in extract_base_blocks(content):
            for err in validate_base_block(block, closed):
                base_errors.append(f"{rel_str}:{line_no} {err}")

    missing_updated: list[str] = []
    bad_type: list[str] = []
    bad_status: list[str] = []
    bad_keys: list[str] = []
    bad_platforms: list[str] = []
    missing_layer: list[str] = []
    missing_topics: list[str] = []
    alias_owners: dict[str, list[str]] = {}
    moc_rels = {r for r, (sc, _, _) in rel_metas.items() if sc.get("type") == "moc"}

    for p in contents:
        rel = p.relative_to(vault_dir)
        rel_str = rel.as_posix()
        scalars, lists, keys = rel_metas[rel_str]

        if not ISO_DATE.match(scalars.get("updated", "")):
            missing_updated.append(rel_str)

        ntype = scalars.get("type", "")
        if rule["types"] and ntype not in rule["types"]:
            bad_type.append(f"{rel_str}（type: {ntype or '缺'}）")

        status = scalars.get("status", "")
        if rule["statuses"] and status not in rule["statuses"]:
            bad_status.append(f"{rel_str}（status: {status or '缺'}）")

        if rule["allowed_keys"]:
            extra = sorted(keys - set(rule["allowed_keys"]))
            if extra:
                bad_keys.append(f"{rel_str}（{', '.join(extra)}）")

        if rule["require_platforms_folders"] or rule["platforms_values"]:
            in_req = rel.parts[0] in rule["require_platforms_folders"]
            plats = lists.get("platforms", [])
            if in_req and not plats:
                bad_platforms.append(f"{rel_str}（缺 platforms）")
            elif plats and rule["platforms_values"]:
                invalid_p = [x for x in plats if x not in rule["platforms_values"]]
                if invalid_p:
                    bad_platforms.append(f"{rel_str}（無效 platforms: {', '.join(invalid_p)}）")

        if rule["layers"] and ntype == "moc" and len(rel.parts) == 3 and p.stem == rel.parts[1]:
            layer = scalars.get("layer", "")
            if layer not in rule["layers"]:
                missing_layer.append(f"{rel_str}（layer: {layer or '缺'}）")

        if rel_str != index_name:
            topic_entries = lists.get("topics", [])
            if not topic_entries:
                missing_topics.append(f"{rel_str}（缺 topics）")
            else:
                valid_topic_found = False
                for raw in topic_entries:
                    m = WIKILINK.search(raw)
                    if not m:
                        missing_topics.append(f"{rel_str}（topics 須為 Wikilink：{raw}）")
                        continue
                    tname = m.group(1).strip()
                    trel = stem_to_rel.get(Path(tname).name)
                    if not trel:
                        broken_links.append({"file": rel_str, "target": tname})
                    elif trel not in moc_rels:
                        missing_topics.append(f"{rel_str}（topics 指向非 MOC 筆記：{tname}）")
                    else:
                        valid_topic_found = True
                if not valid_topic_found and not any(b["file"] == rel_str for b in broken_links):
                    missing_topics.append(f"{rel_str}（無有效 MOC topics）")

        for alias in lists.get("aliases", []):
            alias_owners.setdefault(alias.casefold(), []).append(rel_str)

    reachable_mocs: set[str] = set()
    if index_name in outbound:
        q = deque([index_name])
        seen = {index_name}
        while q:
            cur = q.popleft()
            if cur in moc_rels:
                reachable_mocs.add(cur)
            for nxt in outbound.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
    unreachable_mocs = sorted(moc_rels - reachable_mocs)

    alias_conflicts = []
    for alias, owners in sorted(alias_owners.items()):
        clash = sorted(set(owners) | {f for f in stem_owners.get(alias, []) if f not in owners})
        if len(owners) > 1 or any(f not in owners for f in stem_owners.get(alias, [])):
            alias_conflicts.append({"alias": alias, "files": clash})

    return {
        "layout": "graph",
        "vault": str(vault_dir),
        "notes": len(note_files),
        "mocs": len(moc_rels),
        "has_index": (vault_dir / index_name).is_file(),
        "forbidden_shells": sorted(forbidden_shells),
        "duplicate_names": duplicate_names,
        "deep_nesting": sorted(deep_nesting),
        "broken_links": broken_links,
        "base_errors": sorted(base_errors),
        "unreachable_mocs": unreachable_mocs,
        "missing_topics": sorted(missing_topics),
        "missing_updated": sorted(missing_updated),
        "bad_type": sorted(bad_type),
        "bad_status": sorted(bad_status),
        "bad_keys": sorted(bad_keys),
        "bad_platforms": sorted(bad_platforms),
        "missing_layer": sorted(missing_layer),
        "alias_conflicts": alias_conflicts,
        "unreadable": unreadable,
    }


def diagnose(vault_dir: Path, names: dict[str, str] | None = None, rules: dict | None = None) -> dict:
    """掃描 vault，回傳結構化結果；不輸出、不改檔。"""
    n = {**DEFAULTS, **(names or {})}
    rule = {**RULE_DEFAULTS, **(rules or {})}
    vault_dir = vault_dir.resolve()

    if rule.get("layout") == "graph":
        return diagnose_graph(vault_dir, n["index"], rule)

    ignored = ALWAYS_IGNORED | set(rule.get("ignored_dirs") or ())
    doc_files = DOC_FILES | set(rule.get("doc_files") or ())
    not_themes = NOT_THEMES | set(rule.get("ignored_dirs") or ())

    md_files = sorted(p for p in vault_dir.rglob("*.md") if not is_ignored(p.relative_to(vault_dir), ignored))
    attachments: set[str] = set()
    for p in vault_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() != ".md" and not is_ignored(p.relative_to(vault_dir), ignored):
            attachments.update({p.name, p.relative_to(vault_dir).as_posix()})

    unreadable: list[str] = []
    contents: dict[Path, str] = {}
    all_relative_stems: set[str] = set()
    all_suffixes: set[str] = set()
    all_stems: set[str] = set()
    for p in md_files:
        rel = p.relative_to(vault_dir)
        rel_posix = rel.as_posix()
        all_relative_stems.add(rel.with_suffix("").as_posix())
        all_suffixes |= path_suffixes(rel.with_suffix("").as_posix())
        all_stems.add(p.stem)
        try:
            contents[p] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            unreadable.append(f"{rel_posix}: {exc}")

    # 結構模板
    structure_errors: list[str] = []
    area_dirs, theme_dirs = find_themes(vault_dir, n["theme_home"], not_themes)
    for theme in theme_dirs:
        label = theme.relative_to(vault_dir).as_posix()
        if not (theme / n["theme_home"]).is_file():
            structure_errors.append(f"{label}: 缺少 {n['theme_home']}")
        overview = theme / n["overview_dir"]
        if not overview.is_dir() or not (overview / n["chapter_home"]).is_file():
            structure_errors.append(f"{label}: 缺少 {n['overview_dir']}/{n['chapter_home']}")
        for chapter in sorted(c for c in theme.iterdir() if c.is_dir() and not c.name.startswith(".")):
            if not (chapter / n["chapter_home"]).is_file():
                structure_errors.append(f"{label}/{chapter.name}: 缺少 {n['chapter_home']}")

    # 斷鏈與被引用集合
    broken_links: list[dict[str, str]] = []
    referenced: set[str] = set()
    for p, content in contents.items():
        if p.name in doc_files:
            continue
        rel_posix = p.relative_to(vault_dir).as_posix()
        for m in WIKILINK.finditer(strip_code(content)):
            target = m.group(1).strip()
            referenced.update({target, Path(target).name})
            if target in all_suffixes or target in all_stems or target.removesuffix(".md") in all_relative_stems:
                continue
            if Path(target).suffix and (target in attachments or Path(target).name in attachments):
                continue
            broken_links.append({"file": rel_posix, "target": target})

    # 孤兒
    exempt = {Path(n["index"]).stem, Path(n["theme_home"]).stem, Path(n["chapter_home"]).stem, "README", "AGENTS", "CLAUDE"}
    orphans = [
        p.relative_to(vault_dir).as_posix()
        for p in md_files
        if p.stem not in exempt and p.stem not in referenced and p.relative_to(vault_dir).with_suffix("").as_posix() not in referenced
    ]

    # Frontmatter、aliases 與詞彙規則（單次解析）
    missing_updated: list[str] = []
    missing_moc: list[str] = []
    alias_owners: dict[str, list[str]] = {}
    theme_of = {d: d.name for d in theme_dirs}
    bad_type: list[str] = []
    bad_keys: list[str] = []
    missing_topic_tag: list[str] = []
    missing_home_keys: list[str] = []
    tag_users: dict[str, set[str]] = {}

    for p, content in contents.items():
        if p.name in doc_files:
            continue
        rel_posix = p.relative_to(vault_dir).as_posix()
        _, scalars, lists, keys = extract_frontmatter(content)
        tags = lists.get("tags", [])
        if not ISO_DATE.match(scalars.get("updated", "")):
            missing_updated.append(rel_posix)
        if p.name in (n["index"], n["theme_home"]) and ("moc" not in tags or scalars.get("type") != "moc"):
            missing_moc.append(rel_posix)
        for alias in lists.get("aliases", []):
            alias_owners.setdefault(alias.casefold(), []).append(rel_posix)
        for tag in tags:
            tag_users.setdefault(tag, set()).add(rel_posix)
        if rule["types"] and scalars.get("type", "") not in rule["types"]:
            bad_type.append(f"{rel_posix}（type: {scalars.get('type') or '缺'}）")
        if rule["allowed_keys"]:
            extra = sorted(keys - set(rule["allowed_keys"]))
            if extra:
                bad_keys.append(f"{rel_posix}（{', '.join(extra)}）")
        topic = next((theme_of[a] for a in p.parents if a in theme_of), None)
        if rule["require_topic_tag"] and topic and p.name != n["theme_home"] and topic not in tags:
            missing_topic_tag.append(f"{rel_posix}（缺標籤 {topic}）")
        if rule["home_keys"] and p.name == n["theme_home"] and p.parent in theme_of:
            lacking = [k for k in rule["home_keys"] if not scalars.get(k) and not lists.get(k)]
            if lacking:
                missing_home_keys.append(f"{rel_posix}（缺 {', '.join(lacking)}）")

    topic_names = set(theme_of.values()) | {"moc"}
    lone_tags = (
        sorted(f"{t}（{next(iter(u))}）" for t, u in tag_users.items() if len(u) < rule["min_tag_uses"] and t not in topic_names)
        if rule["min_tag_uses"]
        else []
    )

    stem_owners: dict[str, list[str]] = {}
    for p in contents:
        stem_owners.setdefault(p.stem.casefold(), []).append(p.relative_to(vault_dir).as_posix())
    alias_conflicts = []
    for alias, owners in sorted(alias_owners.items()):
        clash = sorted(set(owners) | {f for f in stem_owners.get(alias, []) if f not in owners})
        if len(owners) > 1 or any(f not in owners for f in stem_owners.get(alias, [])):
            alias_conflicts.append({"alias": alias, "files": clash})

    return {
        "vault": str(vault_dir),
        "notes": len(md_files),
        "has_index": (vault_dir / n["index"]).is_file(),
        "themes": len(theme_dirs),
        "areas": len(area_dirs),
        "structure_errors": structure_errors,
        "broken_links": broken_links,
        "orphans": sorted(orphans),
        "missing_updated": sorted(missing_updated),
        "missing_moc": sorted(missing_moc),
        "alias_conflicts": alias_conflicts,
        "rules": {k: v for k, v in rule.items() if v != RULE_DEFAULTS[k]},
        "bad_type": sorted(bad_type),
        "bad_keys": sorted(bad_keys),
        "lone_tags": lone_tags,
        "missing_topic_tag": sorted(missing_topic_tag),
        "missing_home_keys": sorted(missing_home_keys),
        "unreadable": unreadable,
    }


def _section(title: str, rows: list[str], limit: int, level: str) -> None:
    if not rows:
        print(f"[ok]   {title}：0")
        return
    print(f"[{level}] {title}：{len(rows)}")
    shown = rows if limit == 0 else rows[:limit]
    for row in shown:
        print(f"         - {row}")
    if len(shown) < len(rows):
        print(f"         … 還有 {len(rows) - len(shown)} 筆（--limit 0 顯示全部）")


def render_text(r: dict, limit: int, index_name: str) -> None:
    if r.get("layout") == "graph":
        print(f"知識庫：{r['vault']}\n筆記 {r['notes']} 篇、MOC {r['mocs']} 篇")
        print(f"[{'ok' if r['has_index'] else 'FAIL'}] 總入口 {index_name}：{'存在' if r['has_index'] else '缺失'}")
        _section("禁用舊式殼檔", r["forbidden_shells"], limit, "FAIL")
        _section("重複檔名", [f"{d['stem']}：{', '.join(d['files'])}" for d in r["duplicate_names"]], limit, "FAIL")
        _section("超過深度上限的子目錄", r["deep_nesting"], limit, "FAIL")
        _section("斷鏈", [f"{b['file']} → [[{b['target']}]]" for b in r["broken_links"]], limit, "FAIL")
        _section("Bases 語法錯誤", r["base_errors"], limit, "FAIL")
        _section("無法從 Index 到達的 MOC", r["unreachable_mocs"], limit, "warn")
        _section("缺少或無效 topics", r["missing_topics"], limit, "warn")
        _section("缺少 ISO updated", r["missing_updated"], limit, "warn")
        _section("type 不在詞彙內", r["bad_type"], limit, "warn")
        _section("status 不在詞彙內", r["bad_status"], limit, "warn")
        _section("frontmatter 出現未允許欄位", r["bad_keys"], limit, "warn")
        _section("platforms 缺失或無效", r["bad_platforms"], limit, "warn")
        _section("頂層主題 MOC 缺 layer", r["missing_layer"], limit, "warn")
        _section("aliases 撞名", [f"{c['alias']}：{', '.join(c['files'])}" for c in r["alias_conflicts"]], limit, "warn")
        _section("無法讀取的檔案", r["unreadable"], limit, "warn")
        return

    areas = f"、分區 {r['areas']} 個" if r.get("areas") else ""
    print(f"知識庫：{r['vault']}\n筆記 {r['notes']} 篇、主題 {r['themes']} 個{areas}")
    print(f"[{'ok' if r['has_index'] else 'FAIL'}] 總入口 {index_name}：{'存在' if r['has_index'] else '缺失'}")
    _section("結構模板缺漏", r["structure_errors"], limit, "FAIL")
    _section("斷鏈", [f"{b['file']} → [[{b['target']}]]" for b in r["broken_links"]], limit, "FAIL")
    _section("孤兒筆記", r["orphans"], limit, "warn")
    _section("缺少 ISO updated", r["missing_updated"], limit, "warn")
    _section("MOC 缺 type: moc 或 tags: [moc]", r["missing_moc"], limit, "warn")
    _section("aliases 撞名", [f"{c['alias']}：{', '.join(c['files'])}" for c in r["alias_conflicts"]], limit, "warn")
    active = r.get("rules", {})
    if "types" in active:
        _section("type 不在詞彙內", r["bad_type"], limit, "warn")
    if "allowed_keys" in active:
        _section("frontmatter 出現未允許的欄位", r["bad_keys"], limit, "warn")
    if "min_tag_uses" in active:
        _section(f"標籤少於 {active['min_tag_uses']} 篇使用", r["lone_tags"], limit, "warn")
    if "require_topic_tag" in active:
        _section("筆記缺所屬主題標籤", r["missing_topic_tag"], limit, "warn")
    if "home_keys" in active:
        _section("庫首頁缺必備欄位", r["missing_home_keys"], limit, "warn")
    _section("無法讀取的檔案", r["unreadable"], limit, "warn")


def failed(r: dict, strict: bool) -> bool:
    if r.get("layout") == "graph":
        hard = bool(
            not r["has_index"]
            or r["forbidden_shells"]
            or r["duplicate_names"]
            or r["deep_nesting"]
            or r["broken_links"]
            or r["base_errors"]
            or r["unreadable"]
        )
        soft = bool(
            r["unreachable_mocs"]
            or r["missing_topics"]
            or r["missing_updated"]
            or r["bad_type"]
            or r["bad_status"]
            or r["bad_keys"]
            or r["bad_platforms"]
            or r["missing_layer"]
            or r["alias_conflicts"]
        )
        return hard or (strict and soft)

    hard = bool(not r["has_index"] or r["structure_errors"] or r["broken_links"] or r["unreadable"])
    soft = bool(
        r["orphans"] or r["missing_updated"] or r["missing_moc"] or r["alias_conflicts"]
        or r["bad_type"] or r["bad_keys"] or r["lone_tags"] or r["missing_topic_tag"] or r["missing_home_keys"]
    )
    return hard or (strict and soft)


def run_audit(
    vault_dir: Path,
    names: dict[str, str] | None = None,
    *,
    limit: int = 20,
    as_json: bool = False,
    strict: bool = False,
    config: str | None = None,
    layout: str | None = None,
) -> int:
    rules = load_rules(vault_dir, config)
    if layout:
        rules["layout"] = layout
    report = diagnose(vault_dir, names, rules)
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        render_text(report, limit, (names or {}).get("index", DEFAULTS["index"]))
        print("結果：" + ("需要修復" if failed(report, strict) else "通過"))
    return 1 if failed(report, strict) else 0


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vault", nargs="?", default=".", help="知識庫根目錄（預設當前目錄）")
    for key, default in DEFAULTS.items():
        parser.add_argument(f"--{key.replace('_', '-')}", default=default, help=f"預設 {default}")
    parser.add_argument("--layout", choices=["template", "graph"], help="版面模式（預設讀設定檔或 template）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON（不受 --limit 影響，列出全部）")
    parser.add_argument("--limit", type=int, default=20, help="每類最多列出幾筆（預設 20；0 為全部）")
    parser.add_argument("--strict", action="store_true", help="孤兒／圖譜連通、Frontmatter 缺漏與 aliases 撞名也視為失敗")
    parser.add_argument("--config", help=f"詞彙規則檔（預設 vault 內的 {' 或 '.join(CONFIG_CANDIDATES)}，沒有就不檢查）")
    args = parser.parse_args()
    root = Path(args.vault)
    if not root.is_dir():
        print(f"找不到目錄：{root}", file=sys.stderr)
        sys.exit(2)
    names = {k: getattr(args, k) for k in DEFAULTS}
    sys.exit(run_audit(root, names, limit=args.limit, as_json=args.json, strict=args.strict, config=args.config, layout=args.layout))


if __name__ == "__main__":
    main()
