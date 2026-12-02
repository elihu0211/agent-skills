# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Obsidian 技術知識庫結構與健康度稽核（唯讀）。

兩種版面模式（設定檔的 `layout` 或 `--layout`）：
1. `template`（預設）：章節模板（Index + 主題首頁 + 總論／章節目錄）。
2. `graph`：平桶圖譜＋Properties＋原生 Bases（全域唯一檔名、禁止舊殼檔、深度限制、Bases 語法、
   topics 與從 Index 出發的 MOC 連通性）。

流程是一次掃描（`scan`）加上兩種模式共用與各自的規則；輸出合約在 `_doc_checker.py`。
結束碼：0 通過；1 有錯誤（加 --strict 時含警告）；2 用法或環境錯誤（目錄不存在、設定檔格式錯誤）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INTEGER = re.compile(r"^-?\d+$")
WIKILINK = re.compile(r"\[\[([^\]\\\|#]+)(?:#[^\]\\\|]+)?(?:\\?\|[^\]]+)?\]\]")
# 不是知識庫內容的目錄（另加所有 `.` 開頭目錄，如 .git、.obsidian）：連附件都不收
SKIP_DIRS = frozenset({"node_modules"})
DOC_FILES = frozenset({"README.md", "AGENTS.md", "CLAUDE.md"})
# 各模式預設不當筆記檢查的目錄；設定檔的 ignored_dirs 再往上加
LAYOUT_IGNORED = {"template": frozenset(), "graph": frozenset({"_templates", "_assets"})}
NAMES = {"index": "Index.md", "theme_home": "庫首頁.md", "overview_dir": "00 總論", "chapter_home": "0 章首.md"}
CONFIG_CANDIDATES = (".obsidian-audit.json", ".agents/audit.json")
CONFIG_SCHEMA: dict[str, str | tuple[str, ...]] = {
    "layout": ("template", "graph"),
    "types": "list[str]",
    "statuses": "list[str]",
    "layers": "list[str]",
    "platforms_values": "list[str]",
    "require_platforms_folders": "list[str]",
    "allowed_keys": "list[str]",
    "required_keys": "list[str]",
    "integer_keys": "list[str]",
    "forbidden_filenames": "list[str]",
    "max_depth": "int|null",
    "min_tag_uses": "int",
    "require_topic_tag": "bool",
    "home_keys": "list[str]",
    "ignored_dirs": "list[str]",
    "doc_files": "list[str]",
}
RULE_DEFAULTS: dict[str, Any] = {
    "layout": "template",
    "types": [],
    "statuses": [],
    "layers": [],
    "platforms_values": [],
    "require_platforms_folders": [],
    "allowed_keys": [],
    "required_keys": [],  # 每篇筆記必填的鍵；總入口不檢查
    "integer_keys": [],  # 出現時值須為整數的鍵（如排序用的 order）
    "forbidden_filenames": [],
    "max_depth": None,  # None：graph 模式 3、template 模式不限；0 表示不限
    "min_tag_uses": 0,
    "require_topic_tag": False,
    "home_keys": [],
    "ignored_dirs": [],
    "doc_files": [],
}
# Bases 內建的 view 類型與 groupBy 方向（https://obsidian.md/help/bases/views 與 /bases/syntax，
# 2026-12-02 核對；外掛可另加類型，語法頁的方向範例只有 ASC／DESC）
VALID_BASE_VIEWS = {"table", "cards", "list", "map", "kanban"}
DIRECTIONS = ("ASC", "DESC")


@dataclass(frozen=True)
class AuditFinding(dc.Finding):
    level: str = "error"  # error 一律失敗；warning 只在 --strict 時失敗


@dataclass
class Note:
    rel: str
    path: Path
    text: str
    scalars: dict[str, str]
    lists: dict[str, list[str]]
    keys: set[str]
    links: list[tuple[int, str]]  # (行號, [[目標]])


@dataclass
class Vault:
    root: Path
    notes: list[Note] = field(default_factory=list)
    unreadable: list[tuple[str, str]] = field(default_factory=list)
    bases: list[tuple[str, str]] = field(default_factory=list)  # 獨立 .base 檔
    note_keys: dict[str, list[str]] = field(default_factory=dict)  # 連結尾綴（casefold）→ 筆記
    other_keys: set[str] = field(default_factory=set)  # 說明檔、忽略目錄等非筆記 .md 的連結尾綴
    attachments: set[str] = field(default_factory=set)  # 附件檔名與相對路徑（casefold）

    def resolve(self, target: str) -> list[str] | None:
        """`[[target]]` 對到的筆記；對到其他既有檔案時回傳空串列，找不到回傳 None。

        Obsidian 以路徑尾綴解析 wikilink；大小寫一律不分，與重複檔名的判定一致
        （help.obsidian.md 沒有寫明連結是否分大小寫，2026-12-02 核對）。
        """
        key = target.casefold()
        stem_key = key.removesuffix(".md")
        if stem_key in self.note_keys:
            return self.note_keys[stem_key]
        if stem_key in self.other_keys:
            return []
        if Path(key).suffix and (key in self.attachments or Path(key).name in self.attachments):
            return []
        return None


def _scalar_str(val: Any) -> str:
    if val is None or isinstance(val, (list, dict)):
        return ""
    if isinstance(val, (dt.date, dt.datetime)):
        return val.isoformat()[:10]
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val).strip()


def parse_frontmatter(content: str) -> tuple[dict[str, str], dict[str, list[str]], set[str]]:
    """(純量欄位, 清單欄位, 全部鍵)；純量也放進清單欄位，`aliases: a` 與 `aliases: [a]` 同樣處理。"""
    normalized = content.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, {}, set()
    head, sep, _ = normalized[4:].partition("\n---\n")
    if not sep:
        head, sep, _ = normalized[4:].partition("\n---")
        if not sep:
            return {}, {}, set()
    try:
        data = yaml.safe_load(head)
    except yaml.YAMLError:
        return {}, {}, set()
    if not isinstance(data, dict):
        return {}, {}, set()
    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    for raw_k, v in data.items():
        k = str(raw_k)
        if isinstance(v, list):
            lists[k] = [s for x in v if (s := _scalar_str(x))]
        elif not isinstance(v, dict):
            scalars[k] = _scalar_str(v)
            lists[k] = [scalars[k]] if scalars[k] else []
    return scalars, lists, {str(k) for k in data}


def path_suffixes(rel_stem: str) -> set[str]:
    """`a/b/c` → {`a/b/c`, `b/c`, `c`}：Obsidian 以路徑尾綴解析 wikilink。"""
    parts = rel_stem.split("/")
    return {"/".join(parts[i:]) for i in range(len(parts))}


def _walk(root: Path):
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        yield from (Path(cur) / f for f in sorted(files) if not f.startswith("."))


def scan(root: Path, rule: dict[str, Any]) -> Vault:
    """讀一次整個知識庫：筆記、附件、獨立 .base 與連結索引。忽略目錄相對 vault 根比對。"""
    ignored = LAYOUT_IGNORED[rule["layout"]] | set(rule["ignored_dirs"])
    doc_files = DOC_FILES | set(rule["doc_files"])
    vault = Vault(root)
    for path in _walk(root):
        rel = path.relative_to(root)
        rel_str = rel.as_posix()
        in_scope = not any(part in ignored for part in rel.parts[:-1])
        if path.suffix.lower() != ".md":
            # 附件不套筆記的忽略清單：_assets/ 裡的圖片照樣是有效的嵌入目標
            vault.attachments.update({path.name.casefold(), rel_str.casefold()})
            if in_scope and path.suffix.lower() == ".base":
                try:
                    vault.bases.append((rel_str, path.read_text(encoding="utf-8")))
                except (OSError, UnicodeDecodeError) as exc:
                    vault.unreadable.append((rel_str, str(exc)))
            continue
        keys = path_suffixes(rel.with_suffix("").as_posix().casefold())
        if not in_scope or path.name in doc_files:
            vault.other_keys |= keys
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            vault.unreadable.append((rel_str, str(exc)))
            vault.other_keys |= keys
            continue
        for k in keys:
            vault.note_keys.setdefault(k, []).append(rel_str)
        scalars, lists, fm_keys = parse_frontmatter(text)
        links = [(ln, m.group(1).strip()) for ln, line in dc.prose_lines(text) for m in WIKILINK.finditer(line)]
        vault.notes.append(Note(rel_str, path, text, scalars, lists, fm_keys, links))
    return vault


# ---- Bases ----


def validate_base(text: str) -> list[tuple[int | None, str]]:
    """Bases YAML 的問題：[(區塊內 0-based 行號或 None, 說明)]。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        return [(mark.line if mark else None, f"base YAML 語法錯誤：{getattr(e, 'problem', None) or e}")]
    if not isinstance(data, dict):
        return [(None, "base 最上層須為對應表")]
    views = data.get("views")
    if not isinstance(views, list) or not views:
        return [(None, "缺少 views:")]
    errs: list[tuple[int | None, str]] = []
    if not any(isinstance(v, dict) and v.get("type") in VALID_BASE_VIEWS for v in views):
        errs.append((None, f"views 沒有內建類型（{'/'.join(sorted(VALID_BASE_VIEWS))}）"))
    for v in views:
        if not isinstance(v, dict):
            continue
        group = v.get("groupBy")
        if isinstance(group, dict) and "direction" in group and group["direction"] not in DIRECTIONS:
            errs.append((None, f"groupBy.direction 須為 ASC 或 DESC（實際：{group['direction']}）"))
        for s in v.get("sort") or []:
            if isinstance(s, dict) and "direction" in s and s["direction"] not in DIRECTIONS:
                errs.append((None, f"sort direction 須為 ASC 或 DESC（實際：{s['direction']}）"))
    return errs


def base_findings(vault: Vault) -> list[AuditFinding]:
    out: list[AuditFinding] = []
    for note in vault.notes:
        lines = note.text.splitlines()
        for f in dc.fences(lines):
            if f.info.lower() != "base":
                continue
            fence_line = f.start + 1
            if not f.closed:
                out.append(AuditFinding("base-error", note.rel, fence_line, "base 區塊未閉合"))
                continue
            for offset, msg in validate_base("\n".join(f.body(lines))):
                line = fence_line if offset is None else fence_line + 1 + offset
                out.append(AuditFinding("base-error", note.rel, line, msg))
    for rel, text in vault.bases:
        out.extend(
            AuditFinding("base-error", rel, None if off is None else off + 1, msg) for off, msg in validate_base(text)
        )
    return out


# ---- 兩種模式共用的規則 ----


def common_findings(vault: Vault, index: str, rule: dict[str, Any]) -> list[AuditFinding]:
    out = [AuditFinding("unreadable", rel, None, f"無法以 UTF-8 讀取：{exc}") for rel, exc in vault.unreadable]
    if not (vault.root / index).is_file():
        out.append(AuditFinding("missing-index", index, None, "找不到總入口"))
    alias_owners: dict[str, list[str]] = {}
    stem_owners: dict[str, list[str]] = {}
    for note in vault.notes:
        stem_owners.setdefault(note.path.stem.casefold(), []).append(note.rel)
        out.extend(
            AuditFinding("broken-link", note.rel, line, f"[[{target}]] 找不到目標")
            for line, target in note.links
            if vault.resolve(target) is None
        )
        updated = note.scalars.get("updated", "")
        if not ISO_DATE.match(updated):
            out.append(AuditFinding("missing-updated", note.rel, None, f"updated 須為 ISO 日期（實際：{updated or '缺'}）", "warning"))
        ntype = note.scalars.get("type", "")
        if rule["types"] and ntype not in rule["types"]:
            out.append(AuditFinding("bad-type", note.rel, None, f"type: {ntype or '缺'} 不在詞彙內", "warning"))
        extra = sorted(note.keys - set(rule["allowed_keys"])) if rule["allowed_keys"] else []
        if extra:
            out.append(AuditFinding("bad-keys", note.rel, None, f"未允許的欄位：{', '.join(extra)}", "warning"))
        missing = [k for k in rule["required_keys"] if not note.lists.get(k)] if note.rel != index else []
        if missing:
            out.append(AuditFinding("missing-keys", note.rel, None, f"缺必填欄位：{', '.join(missing)}", "warning"))
        for key in rule["integer_keys"]:
            value = note.scalars.get(key, "")
            if key in note.keys and not INTEGER.match(value):
                shown = value or "、".join(note.lists.get(key, [])) or "空"
                out.append(AuditFinding("non-integer", note.rel, None, f"{key} 須為整數（實際：{shown}）", "warning"))
        for alias in {a.casefold() for a in note.lists.get("aliases", [])}:
            alias_owners.setdefault(alias, []).append(note.rel)
    for alias, owners in sorted(alias_owners.items()):
        others = [f for f in stem_owners.get(alias, []) if f not in owners]
        if len(owners) > 1 or others:
            clash = sorted(set(owners) | set(others))
            out.append(AuditFinding("alias-conflict", clash[0], None, f"別名 {alias} 撞名：{', '.join(clash)}", "warning"))
    return out


# ---- template 模式 ----


def find_themes(vault_dir: Path, theme_home: str, not_themes: set[str]) -> tuple[list[Path], list[Path]]:
    """回傳 (分區, 主題)：根目錄子資料夾沒有主題首頁、但它的子資料夾有，就是分區。"""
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


def template_findings(vault: Vault, n: dict[str, str], rule: dict[str, Any]) -> tuple[list[AuditFinding], dict[str, int]]:
    root = vault.root
    out: list[AuditFinding] = []
    areas, themes = find_themes(root, n["theme_home"], set(SKIP_DIRS) | set(rule["ignored_dirs"]))
    for theme in themes:
        label = theme.relative_to(root).as_posix()
        if not (theme / n["theme_home"]).is_file():
            out.append(AuditFinding("structure", label, None, f"缺少 {n['theme_home']}"))
        overview = theme / n["overview_dir"]
        if not overview.is_dir() or not (overview / n["chapter_home"]).is_file():
            out.append(AuditFinding("structure", label, None, f"缺少 {n['overview_dir']}/{n['chapter_home']}"))
        for chapter in sorted(c for c in theme.iterdir() if c.is_dir() and not c.name.startswith(".")):
            if not (chapter / n["chapter_home"]).is_file():
                out.append(AuditFinding("structure", f"{label}/{chapter.name}", None, f"缺少 {n['chapter_home']}"))

    referenced = {rel for note in vault.notes for _, t in note.links for rel in (vault.resolve(t) or [])}
    exempt = {Path(n[k]).stem for k in ("index", "theme_home", "chapter_home")}
    out.extend(
        AuditFinding("orphan", note.rel, None, "沒有任何筆記連到這裡", "warning")
        for note in vault.notes
        if note.rel not in referenced and note.path.stem not in exempt
    )

    theme_of = {d: d.name for d in themes}
    tag_users: dict[str, list[str]] = {}
    for note in vault.notes:
        tags = note.lists.get("tags", [])
        if note.path.name in (n["index"], n["theme_home"]) and ("moc" not in tags or note.scalars.get("type") != "moc"):
            out.append(AuditFinding("missing-moc", note.rel, None, "缺 type: moc 或 tags: [moc]", "warning"))
        for tag in tags:
            users = tag_users.setdefault(tag, [])
            if note.rel not in users:
                users.append(note.rel)
        topic = next((theme_of[a] for a in note.path.parents if a in theme_of), None)
        if rule["require_topic_tag"] and topic and note.path.name != n["theme_home"] and topic not in tags:
            out.append(AuditFinding("missing-topic-tag", note.rel, None, f"缺所屬主題標籤 {topic}", "warning"))
        if rule["home_keys"] and note.path.name == n["theme_home"] and note.path.parent in theme_of:
            lacking = [k for k in rule["home_keys"] if not note.scalars.get(k) and not note.lists.get(k)]
            if lacking:
                out.append(AuditFinding("missing-home-keys", note.rel, None, f"缺 {', '.join(lacking)}", "warning"))

    if rule["min_tag_uses"]:
        topic_names = set(theme_of.values()) | {"moc"}
        out.extend(
            AuditFinding("lone-tag", users[0], None, f"標籤 {tag} 只有 {len(users)} 篇使用（下限 {rule['min_tag_uses']}）", "warning")
            for tag, users in sorted(tag_users.items())
            if len(users) < rule["min_tag_uses"] and tag not in topic_names
        )
    return out, {"themes": len(themes), "areas": len(areas)}


# ---- graph 模式 ----


def graph_findings(vault: Vault, index: str, rule: dict[str, Any]) -> tuple[list[AuditFinding], dict[str, int]]:
    out: list[AuditFinding] = []
    forbidden = set(rule["forbidden_filenames"])
    max_depth = 3 if rule["max_depth"] is None else rule["max_depth"]
    stem_owners: dict[str, list[str]] = {}
    for note in vault.notes:
        stem_owners.setdefault(note.path.stem.casefold(), []).append(note.rel)
        if note.path.name in forbidden:
            out.append(AuditFinding("forbidden-shell", note.rel, None, "禁用的舊式殼檔名"))
        depth = len(Path(note.rel).parts)
        if max_depth > 0 and depth > max_depth:
            out.append(AuditFinding("deep-nesting", note.rel, None, f"路徑 {depth} 段，超過上限 {max_depth}"))
    for owners in stem_owners.values():
        if len(owners) > 1:
            out.append(AuditFinding("duplicate-name", owners[0], None, f"檔名重複：{', '.join(owners)}"))
    out.extend(base_findings(vault))

    mocs = {note.rel for note in vault.notes if note.scalars.get("type") == "moc"}
    outbound: dict[str, set[str]] = {}
    for note in vault.notes:
        edges = outbound.setdefault(note.rel, set())
        for _, target in note.links:
            hits = vault.resolve(target)
            if hits and len(hits) == 1:
                edges.add(hits[0])
    reachable: set[str] = set()
    if index in outbound:
        queue, seen = deque([index]), {index}
        while queue:
            cur = queue.popleft()
            for nxt in outbound.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        reachable = seen & mocs
    out.extend(AuditFinding("unreachable-moc", rel, None, "無法從 Index 經連結到達", "warning") for rel in sorted(mocs - reachable))

    for note in vault.notes:
        rel = Path(note.rel)
        out.extend(_topic_findings(vault, note, mocs) if note.rel != index else [])
        status = note.scalars.get("status", "")
        if rule["statuses"] and status not in rule["statuses"]:
            out.append(AuditFinding("bad-status", note.rel, None, f"status: {status or '缺'} 不在詞彙內", "warning"))
        plats = note.lists.get("platforms", [])
        if rel.parts[0] in rule["require_platforms_folders"] and not plats:
            out.append(AuditFinding("bad-platforms", note.rel, None, "缺 platforms", "warning"))
        elif plats and rule["platforms_values"]:
            invalid = [x for x in plats if x not in rule["platforms_values"]]
            if invalid:
                out.append(AuditFinding("bad-platforms", note.rel, None, f"無效 platforms：{', '.join(invalid)}", "warning"))
        # 頂層主題 MOC：<分區>/<主題>/<主題>.md
        is_topic_moc = note.rel in mocs and len(rel.parts) == 3 and rel.stem == rel.parts[1]
        if rule["layers"] and is_topic_moc and note.scalars.get("layer", "") not in rule["layers"]:
            out.append(AuditFinding("missing-layer", note.rel, None, f"layer: {note.scalars.get('layer') or '缺'} 不在詞彙內", "warning"))
    return out, {"mocs": len(mocs)}


def _topic_findings(vault: Vault, note: Note, mocs: set[str]) -> list[AuditFinding]:
    """topics 要有一個 Wikilink 指向 MOC；找不到目標的 topics 已在正文掃描報成斷鏈，這裡不重複。"""
    entries = note.lists.get("topics", [])
    if not entries:
        return [AuditFinding("missing-topics", note.rel, None, "缺 topics", "warning")]
    out: list[AuditFinding] = []
    valid = unresolved = False
    for raw in entries:
        m = WIKILINK.search(raw)
        if not m:
            out.append(AuditFinding("missing-topics", note.rel, None, f"topics 須為 Wikilink：{raw}", "warning"))
            continue
        hits = vault.resolve(m.group(1).strip())
        if hits is None:
            unresolved = True
        elif len(hits) == 1 and hits[0] in mocs:
            valid = True
        else:
            out.append(AuditFinding("missing-topics", note.rel, None, f"topics 指向非 MOC 筆記：{m.group(1).strip()}", "warning"))
    if not valid and not unresolved:
        out.append(AuditFinding("missing-topics", note.rel, None, "無有效 MOC topics", "warning"))
    return out


# ---- 設定、彙整與輸出 ----


@dataclass
class Report:
    layout: str
    vault: str
    notes: int
    findings: list[AuditFinding]
    counts: dict[str, int]

    def of(self, rule: str) -> list[AuditFinding]:
        return [f for f in self.findings if f.rule == rule]

    def failed(self, strict: bool) -> bool:
        return any(strict or f.level == "error" for f in self.findings)


def find_config(vault_dir: Path) -> Path | None:
    """`.obsidian-audit.json` 優先；兩個都在時只讀它。"""
    return next((vault_dir / rel for rel in CONFIG_CANDIDATES if (vault_dir / rel).is_file()), None)


def load_rules(vault_dir: Path, config: str | None = None) -> dict[str, Any]:
    """讀 `--config` 指定的檔，或 vault 內的 `.obsidian-audit.json`／`.agents/audit.json`；都沒有就用預設。"""
    if config:
        data = dc.load_json_config(Path(config), CONFIG_SCHEMA, required=True)
    else:
        path = find_config(vault_dir)
        data = dc.load_json_config(path, CONFIG_SCHEMA) if path else {}
    return {**RULE_DEFAULTS, **data}


def diagnose(vault_dir: Path, names: dict[str, str] | None = None, rules: dict[str, Any] | None = None) -> Report:
    """掃描 vault，回傳結構化結果；不輸出、不改檔。"""
    n = {**NAMES, **(names or {})}
    rule = {**RULE_DEFAULTS, **(rules or {})}
    root = vault_dir.resolve()
    vault = scan(root, rule)
    findings = common_findings(vault, n["index"], rule)
    if rule["layout"] == "graph":
        extra, counts = graph_findings(vault, n["index"], rule)
    else:
        extra, counts = template_findings(vault, n, rule)
    return Report(rule["layout"], str(root), len(vault.notes), findings + extra, counts)


TEMPLATE_SECTIONS = (
    ("structure", "結構模板缺漏", None),
    ("broken-link", "斷鏈", None),
    ("orphan", "孤兒筆記", None),
    ("missing-updated", "缺少 ISO updated", None),
    ("missing-moc", "MOC 缺 type: moc 或 tags: [moc]", None),
    ("alias-conflict", "aliases 撞名", None),
    ("bad-type", "type 不在詞彙內", "types"),
    ("bad-keys", "frontmatter 出現未允許的欄位", "allowed_keys"),
    ("missing-keys", "缺少必填欄位", "required_keys"),
    ("non-integer", "欄位值不是整數", "integer_keys"),
    ("lone-tag", "標籤使用篇數不足", "min_tag_uses"),
    ("missing-topic-tag", "筆記缺所屬主題標籤", "require_topic_tag"),
    ("missing-home-keys", "庫首頁缺必備欄位", "home_keys"),
    ("unreadable", "無法讀取的檔案", None),
)
GRAPH_SECTIONS = (
    ("forbidden-shell", "禁用舊式殼檔", None),
    ("duplicate-name", "重複檔名", None),
    ("deep-nesting", "超過深度上限的子目錄", None),
    ("broken-link", "斷鏈", None),
    ("base-error", "Bases 語法錯誤", None),
    ("unreachable-moc", "無法從 Index 到達的 MOC", None),
    ("missing-topics", "缺少或無效 topics", None),
    ("missing-updated", "缺少 ISO updated", None),
    ("bad-type", "type 不在詞彙內", None),
    ("bad-status", "status 不在詞彙內", None),
    ("bad-keys", "frontmatter 出現未允許欄位", None),
    ("missing-keys", "缺少必填欄位", "required_keys"),
    ("non-integer", "欄位值不是整數", "integer_keys"),
    ("bad-platforms", "platforms 缺失或無效", None),
    ("missing-layer", "頂層主題 MOC 缺 layer", None),
    ("alias-conflict", "aliases 撞名", None),
    ("unreadable", "無法讀取的檔案", None),
)


def render_text(r: Report, rule: dict[str, Any], limit: int, index: str) -> None:
    if r.layout == "graph":
        print(f"知識庫：{r.vault}\n筆記 {r.notes} 篇、MOC {r.counts['mocs']} 篇")
        sections = GRAPH_SECTIONS
    else:
        areas = f"、分區 {r.counts['areas']} 個" if r.counts["areas"] else ""
        print(f"知識庫：{r.vault}\n筆記 {r.notes} 篇、主題 {r.counts['themes']} 個{areas}")
        sections = TEMPLATE_SECTIONS
    has_index = not r.of("missing-index")
    print(f"[{'ok' if has_index else 'FAIL'}] 總入口 {index}：{'存在' if has_index else '缺失'}")
    for key, title, option in sections:
        rows = r.of(key)
        if option and not rule[option] and not rows:
            continue
        if not rows:
            print(f"[ok]   {title}：0")
            continue
        print(f"[{'FAIL' if rows[0].level == 'error' else 'warn'}] {title}：{len(rows)}")
        shown = rows if limit <= 0 else rows[:limit]
        for f in shown:
            print(f"         - {f.file}{f':{f.line}' if f.line else ''}：{f.message}")
        if len(shown) < len(rows):
            print(f"         … 還有 {len(rows) - len(shown)} 筆（--limit 0 顯示全部）")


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
    rule = load_rules(vault_dir, config)
    if layout:
        rule["layout"] = layout
    report = diagnose(vault_dir, names, rule)
    failed = report.failed(strict)
    if as_json:
        meta = {"layout": report.layout, "vault": report.vault, "notes": report.notes, **report.counts, "strict": strict}
        dc.print_json(report.findings, ok=not failed, extra=meta)
    else:
        render_text(report, rule, limit, (names or {}).get("index", NAMES["index"]))
        print("結果：" + ("需要修復" if failed else "通過"))
    return 1 if failed else 0


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vault", nargs="?", default=".", help="知識庫根目錄（預設當前目錄）")
    parser.add_argument("--index", default=NAMES["index"], help=f"總入口檔名（預設 {NAMES['index']}）")
    for key in ("theme_home", "overview_dir", "chapter_home"):
        parser.add_argument(f"--{key.replace('_', '-')}", default=NAMES[key], help=f"template 模式用（預設 {NAMES[key]}）")
    parser.add_argument("--layout", choices=["template", "graph"], help="版面模式（預設讀設定檔，沒有就是 template）")
    parser.add_argument("--json", action="store_true", help=dc.JSON_HELP + "；每筆另有 level（error／warning）")
    parser.add_argument("--limit", type=int, default=20, help="文字輸出每類最多列幾筆（預設 20；0 為全部）")
    parser.add_argument("--strict", action="store_true", help="警告（孤兒、圖譜連通、Frontmatter、aliases 撞名等）也算失敗")
    parser.add_argument("--config", help=f"設定檔路徑（預設 vault 內的 {' 或 '.join(CONFIG_CANDIDATES)}，依序取第一個存在的）")
    args = parser.parse_args()
    root = Path(args.vault)
    if not root.is_dir():
        raise dc.UsageError(f"找不到知識庫目錄：{root}")
    names = {k: getattr(args, k) for k in NAMES}
    return run_audit(root, names, limit=args.limit, as_json=args.json, strict=args.strict, config=args.config, layout=args.layout)


if __name__ == "__main__":
    sys.exit(dc.run(main))
