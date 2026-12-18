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
import fnmatch
import json
import os
import re
import sys
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INTEGER = re.compile(r"^-?\d+$")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt ]\d")
DATE_OR_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?$")
FRONTMATTER = re.compile(r"\A---\n(.*?)^---[ \t]*$", re.M | re.S)
# 帶 `#` 的 wikilink：(目標，空字串是本篇；標題鏈或 `^區塊`)
ANCHOR_LINK = re.compile(r"\[\[([^\]\[\\|#]*)#([^\]\[\\|]+)(?:\\?\|[^\]]*)?\]\]")
# Obsidian 比對標題前先把這些字元換成空白（app 的 stripHeading，桌面版 1.15.1，2026-12-18 核對）
HEADING_NOISE = re.compile(r'[!"#$%&()*+,.:;<=>?@^`{|}~/\[\]\\\r\n]')
ATX_HEADING = re.compile(r"^[ \t>]*(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
SETEXT_UNDERLINE = re.compile(r"^[ \t]{0,3}(=+|-+)[ \t]*$")
BLOCK_ID = re.compile(r"(?:^|\s)\^([A-Za-z0-9-]+)[ \t]*$")
WIKILINK = re.compile(r"\[\[([^\]\\\|#]+)(?:#[^\]\\\|]+)?(?:\\?\|[^\]]+)?\]\]")
CLOSED_WIKILINK = re.compile(r"\[\[[^\[\]]*\]\]")
# Markdown 連結與嵌入的目的地：`<含空格的路徑>`，或不含空白（可含一層括號）的路徑，後面可接標題文字
MD_LINK = re.compile(
    r"""\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(?:<([^<>]*)>|((?:[^\s()]|\([^\s()]*\))+))(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)"""
)
URL = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]+:|//)")  # http:、mailto:、obsidian: 等
INLINE_MATH = re.compile(r"\$\$?[^$]+\$\$?")  # `$E[X](t)$` 不是連結
FILE_SUFFIX = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,9}$")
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
    "require_platforms_layers": "list[str]",
    "forbid_platforms_layers": "list[str]",
    "allowed_keys": "list[str]",
    "required_keys": "list[str]",
    "integer_keys": "list[str]",
    "required_keys_by_glob": "dict[str,list[str]]",
    "enum_keys": "dict[str,list[str]]",
    "forbidden_filenames": "list[str]",
    "max_depth": "int|null",
    "min_tag_uses": "int",
    "require_topic_tag": "bool",
    "home_keys": "list[str]",
    "ignored_dirs": "list[str]",
    "doc_files": "list[str]",
    "h1_matches_filename": "bool",
    "required_sections": "list[str]",
    "required_sections_types": "list[str]",
    "tail_sections": "list[str]",
    "lead_links_topic": "bool",
    "forbid_platforms_folders": "list[str]",
    "forbid_topic_tag": "bool",
    "order_key": "str",
    "chapter_step": "int|null",
    "chapter_name_pattern": "str",
}
RULE_DEFAULTS: dict[str, Any] = {
    "layout": "template",
    "types": [],
    "statuses": [],
    "layers": [],
    "platforms_values": [],
    "require_platforms_folders": [],
    "require_platforms_layers": [],  # 底下主題 MOC 的 layer 屬於這些層的頂層資料夾，筆記必填 platforms
    "forbid_platforms_layers": [],  # 同上，但筆記不放 platforms
    "allowed_keys": [],
    "required_keys": [],  # 每篇筆記必填的鍵；總入口不檢查
    "integer_keys": [],  # 出現時值須為整數的鍵（如排序用的 order）
    "required_keys_by_glob": {},  # 相對路徑符合 glob（fnmatch）的筆記另須有的鍵，如 {"技能/*/*.md": ["upstream"]}
    "enum_keys": {},  # 受控詞彙：出現時每個值（純量或清單元素）都須在詞彙內，如 {"trigger": ["自動", "斜線"]}
    "forbidden_filenames": [],
    "max_depth": None,  # None：graph 模式 3、template 模式不限；0 表示不限
    "min_tag_uses": 0,
    "require_topic_tag": False,
    "home_keys": [],
    "ignored_dirs": [],
    "doc_files": [],
    # 正文骨架（兩種模式共用；總入口不檢查）
    "h1_matches_filename": False,  # H1 須與檔名相同
    "required_sections": [],  # 必有的 H2（前綴比對，`查證補記` 對得到 `查證補記（2026-12-01）`）
    "required_sections_types": [],  # required_sections 只套用這些 type；空＝全部
    "tail_sections": [],  # 結尾 H2 的固定順序；第一個出現後，後面只能接清單裡排在它之後的章節
    # graph 模式
    "lead_links_topic": False,  # H1 後第一段的第一個 Wikilink 指向 topics 第一項
    "forbid_platforms_folders": [],  # 不放 platforms 的頂層資料夾
    "forbid_topic_tag": False,  # tags 不重複所屬主題資料夾名或 moc
    "order_key": "order",  # 閱讀順序欄位
    "chapter_step": None,  # 章號步長（如 100）：章入口為其倍數、章內筆記落在章號區間；None 不檢查
    "chapter_name_pattern": "",  # 章入口檔名的正規式（完整比對），`{topic}` 代入主題資料夾名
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
    h1: tuple[int, str] | None = None  # 正文第一個 H1（行號, 標題）
    h2: list[tuple[int, str]] = field(default_factory=list)  # 正文的 H2（行號, 標題）
    lead: tuple[int, str] | None = None  # H1 後第一段的第一行；緊接標題或程式碼區塊時為 None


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
    if isinstance(val, bool):
        return "true" if val else "false"
    text = str(val).strip()
    return text[:10] if TIMESTAMP.match(text) else text  # 日期時間只取日期


# ---- frontmatter：照 Obsidian 讀 ----


class _PropertyLoader(yaml.SafeLoader):
    """Obsidian 以 YAML 1.2 讀屬性：`yes`、`on`、日期、`1:30` 都是字串（PyYAML 預設是 1.1），鍵重複是錯誤。"""

    yaml_implicit_resolvers: dict = {}

    def construct_mapping(self, node, deep=False):
        keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
        if repeated := [k for i, k in enumerate(keys) if k in keys[:i]]:
            raise yaml.constructor.ConstructorError(None, None, f"鍵重複：{repeated[0]}", node.start_mark)
        return super().construct_mapping(node, deep)


def _construct_int(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int:
    text = loader.construct_scalar(node)  # 1.2 的 012 是十進位 12
    base = {"0x": 16, "0o": 8}.get(text[:2])
    return int(text[2:], base) if base else int(text)


# YAML 1.2 core schema（https://yaml.org/spec/1.2.2/#103-core-schema）；int 要排在 float 前
for _tag, _pattern, _first in (
    ("null", r"^(?:~|null|Null|NULL|)$", ["~", "n", "N", ""]),
    ("bool", r"^(?:true|True|TRUE|false|False|FALSE)$", list("tTfF")),
    ("int", r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$", list("-+0123456789")),
    (
        "float",
        r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$",
        list("-+.0123456789"),
    ),
):
    _PropertyLoader.add_implicit_resolver(f"tag:yaml.org,2002:{_tag}", re.compile(_pattern), _first)
_PropertyLoader.add_constructor("tag:yaml.org,2002:int", _construct_int)


def load_frontmatter(content: str) -> tuple[dict[Any, Any], str | None, int | None]:
    """(屬性, 讀不出來的原因, 行號)；沒有 frontmatter 時是空屬性、沒有原因。"""
    match = FRONTMATTER.match(content.replace("\r\n", "\n"))
    if not match:
        return {}, None, None
    try:
        data = yaml.load(match.group(1), Loader=_PropertyLoader)
    except (yaml.YAMLError, ValueError) as exc:
        mark = getattr(exc, "problem_mark", None)
        return {}, str(getattr(exc, "problem", None) or exc), mark.line + 2 if mark else None
    if data is not None and not isinstance(data, dict):
        return {}, "須是「鍵: 值」", 2
    return data or {}, None, None


def parse_frontmatter(content: str) -> tuple[dict[str, str], dict[str, list[str]], set[str]]:
    """(純量欄位, 清單欄位, 全部鍵)；純量也放進清單欄位，`aliases: a` 與 `aliases: [a]` 同樣處理。

    巢狀值不進這兩份索引，由 `property_findings` 回報，不會默默消失。
    """
    data, _, _ = load_frontmatter(content)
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


# ---- 屬性型別 ----


def _is_text_list(value: Any) -> bool:
    return isinstance(value, list) and all(x is None or isinstance(x, str) for x in value)


def _is_list_property(value: Any) -> bool:
    return isinstance(value, str) or _is_text_list(value)


def _is_date(value: Any) -> bool:
    if value == "":
        return True
    if not isinstance(value, str) or not DATE_OR_DATETIME.match(value):
        return False
    try:
        dt.datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


# Obsidian 的型別與判定，對照 app 的型別推斷與各型別的 validate（桌面版 1.15.1，2026-12-18 核對）。
# 型別名稱就是 `.obsidian/types.json` 的值；下面三個屬性由 app 固定指定，蓋過檔案內容。
BUILTIN_PROPERTY_TYPES = {"aliases": "aliases", "cssclasses": "multitext", "tags": "tags"}
PROPERTY_TYPES: dict[str, tuple[str, Callable[[Any], bool]]] = {
    "text": ("文字", lambda v: isinstance(v, str)),
    "multitext": ("文字清單", _is_list_property),
    "aliases": ("文字清單", _is_list_property),
    "tags": ("文字清單", _is_list_property),
    "number": ("數字", lambda v: type(v) in (int, float)),
    "checkbox": ("核取方塊（true／false）", lambda v: isinstance(v, bool)),
    "date": ("日期（YYYY-MM-DD）", _is_date),
    "datetime": ("日期與時間", _is_date),
}


def assigned_types(root: Path) -> tuple[dict[str, str], str | None]:
    """屬性名（小寫）→ 指定型別；`.obsidian/types.json` 讀不出來時另回傳原因。"""
    path = root / ".obsidian" / "types.json"
    declared: dict[str, str] = {}
    error = None
    if path.is_file():
        try:
            types = json.loads(path.read_text(encoding="utf-8")).get("types", {})
            declared = {k.lower(): v for k, v in types.items() if isinstance(v, str)}
        except (OSError, ValueError, AttributeError) as exc:
            error = str(exc)
    return {**declared, **BUILTIN_PROPERTY_TYPES}, error


def path_suffixes(rel_stem: str) -> set[str]:
    """`a/b/c` → {`a/b/c`, `b/c`, `c`}：Obsidian 以路徑尾綴解析 wikilink。"""
    parts = rel_stem.split("/")
    return {"/".join(parts[i:]) for i in range(len(parts))}


HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def outline(text: str) -> tuple[tuple[int, str] | None, list[tuple[int, str]], tuple[int, str] | None]:
    """(H1, H2 清單, 首段第一行)：只看 frontmatter 之後、程式碼區塊之外的行，行號 1-based。"""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].rstrip() == "---":
        start = next((i + 1 for i in range(1, len(lines)) if lines[i].rstrip() == "---"), 0)
    prose = {ln: s for ln, s in dc.prose_lines(text) if ln > start}
    h1: tuple[int, str] | None = None
    h2: list[tuple[int, str]] = []
    for ln, s in sorted(prose.items()):
        m = HEADING.match(s)
        if not m:
            continue
        if len(m.group(1)) == 1 and h1 is None:
            h1 = (ln, m.group(2))
        elif len(m.group(1)) == 2:
            h2.append((ln, m.group(2)))
    after = h1[0] if h1 else start
    first = next((i + 1 for i in range(after, len(lines)) if lines[i].strip()), None)
    lead = None
    if first is not None and first in prose and not HEADING.match(prose[first]):
        lead = (first, prose[first])
    return h1, h2, lead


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
        h1, h2, lead = outline(text)
        vault.notes.append(Note(rel_str, path, text, scalars, lists, fm_keys, links, h1, h2, lead))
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
    if not any(isinstance(v, dict) and str(v.get("type")) in VALID_BASE_VIEWS for v in views):
        errs.append((None, f"views 沒有內建類型（{'/'.join(sorted(VALID_BASE_VIEWS))}）"))
    for v in views:
        if not isinstance(v, dict):
            continue
        group = v.get("groupBy")
        if isinstance(group, dict) and "direction" in group and group["direction"] not in DIRECTIONS:
            errs.append((None, f"groupBy.direction 須為 ASC 或 DESC（實際：{group['direction']}）"))
        sort = v.get("sort")
        if sort is not None and not isinstance(sort, list):
            errs.append((None, f"sort 須為清單（實際：{sort}）"))
            continue
        for s in sort or []:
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


def _body_lines(text: str) -> list[tuple[int, str]]:
    """frontmatter 與程式碼區塊以外的原始行（1-based）；行內程式碼保留，標題文字才完整。"""
    lines = text.splitlines()
    match = FRONTMATTER.match("\n".join(lines))
    skip = set(range(match.group(0).count("\n") + 1)) if match else set()
    for f in dc.fences(lines):
        skip.update(range(f.start, f.end + 1))
    return [(i + 1, line) for i, line in enumerate(lines) if i not in skip]


def unclosed_findings(note: Note, graph: bool) -> list[AuditFinding]:
    """沒收尾的區塊不是語法錯誤，Obsidian 只會默默把後面的內容當程式碼或藏起來。"""
    out = [
        AuditFinding("unclosed-block", note.rel, f.start + 1, "程式碼區塊沒收尾，之後的內容都變成程式碼", "warning")
        for f in dc.fences(note.text.splitlines())
        if not f.closed and not (graph and f.info.lower() == "base")  # base 區塊另由 base-error 回報
    ]
    out.extend(
        AuditFinding("unclosed-block", note.rel, n, "[[ 沒收尾，會照字面顯示而不是連結", "warning")
        for n, line in dc.prose_lines(note.text)
        if "[[" in CLOSED_WIKILINK.sub("", line)
    )
    marks = [n for n, line in _body_lines(note.text) for _ in range(dc.INLINE_CODE.sub("", line).count("%%"))]
    if len(marks) % 2:
        out.append(AuditFinding("unclosed-block", note.rel, marks[-1], "%% 註解沒收尾，閱讀檢視會藏掉之後的內容", "warning"))
    return out


def _file_target(destination: str) -> str | None:
    """連結目的地指到的檔案路徑；網址、頁內錨點與看不出是檔案的字串回傳 None。"""
    if URL.match(destination):
        return None
    path = unquote(destination.split("#", 1)[0])
    return path if "/" in path or FILE_SUFFIX.search(path) else None


def md_link_findings(vault: Vault, note: Note) -> list[AuditFinding]:
    """相對路徑的 Markdown 連結與嵌入：Obsidian 當內部連結解析（筆記旁、vault 根、路徑尾綴）。"""
    out = []
    for n, line in dc.prose_lines(note.text):
        for m in MD_LINK.finditer(CLOSED_WIKILINK.sub("", INLINE_MATH.sub("", line))):
            destination = m.group(1) if m.group(1) is not None else m.group(2)
            path = _file_target(destination)
            if path is None or vault.resolve(path) is not None:
                continue
            bases = (vault.root,) if path.startswith("/") else (note.path.parent, vault.root)
            if not any(os.path.exists(base / path.lstrip("/")) for base in bases):
                out.append(AuditFinding("broken-link", note.rel, n, f"]({destination}) 找不到目標", "warning"))
    return out


def _strip_heading(heading: str) -> str:
    return " ".join(HEADING_NOISE.sub(" ", heading).split()).lower()


def anchors_of(text: str) -> tuple[list[tuple[int, str]], set[str]]:
    """(標題：層級與比對用文字, 區塊 ID)。寧可多認（引言裡的標題也算），才不會誤報斷鏈。"""
    body = _body_lines(text)
    headings: list[tuple[int, str]] = []
    for (n, line), (after_n, after) in zip(body, [*body[1:], (0, "")]):
        if m := ATX_HEADING.match(line):
            headings.append((len(m.group(1)), _strip_heading(m.group(2))))
        elif line.strip() and after_n == n + 1 and (u := SETEXT_UNDERLINE.match(after)):
            headings.append((1 if u.group(1)[0] == "=" else 2, _strip_heading(line)))
    return headings, {m.group(1).lower() for _, line in body if (m := BLOCK_ID.search(line))}


def has_anchor(anchor: str, headings: list[tuple[int, str]], blocks: set[str]) -> bool:
    """照 app 的 resolveSubpath：單一 `^id` 找區塊；`A#B` 依序找層級越來越深的標題。"""
    parts = [p for p in anchor.split("#") if p]
    if not parts:
        return True
    if len(parts) == 1 and parts[0].startswith("^"):
        return parts[0][1:].lower() in blocks
    wanted = [_strip_heading(p) for p in parts]
    depth = level = 0
    for current, title in headings:
        if current > level and title == wanted[depth]:
            depth, level = depth + 1, current
            if depth == len(wanted):
                return True
    return False


def anchor_findings(vault: Vault) -> list[AuditFinding]:
    """連到筆記裡不存在的標題或區塊：Obsidian 照樣開檔、停在開頭，不會提示。"""
    by_rel = {note.rel: note for note in vault.notes}
    cache: dict[str, tuple[list[tuple[int, str]], set[str]]] = {}
    out: list[AuditFinding] = []
    for note in vault.notes:
        lines = note.text.splitlines()
        for n, _ in dc.prose_lines(note.text):
            code = [m.span() for m in dc.INLINE_CODE.finditer(lines[n - 1])]
            for m in ANCHOR_LINK.finditer(lines[n - 1]):
                if any(start <= m.start() < end for start, end in code):
                    continue
                target, anchor = m.group(1).strip(), m.group(2).strip()
                hits = vault.resolve(target) if target else [note.rel]
                if not hits or len(hits) != 1:  # 斷鏈、撞名另有規則；非筆記的目標（PDF 頁碼等）不查
                    continue
                rel = hits[0]
                if rel not in cache:
                    cache[rel] = anchors_of(by_rel[rel].text)
                if not has_anchor(anchor, *cache[rel]):
                    kind = "區塊" if anchor.startswith("^") else "標題"
                    out.append(AuditFinding("broken-anchor", note.rel, n, f"[[{target}#{anchor}]] 目標裡沒有這個{kind}", "warning"))
    return out


def property_findings(rel: str, text: str, assigned: dict[str, str]) -> list[AuditFinding]:
    """Obsidian 讀不出或會標警告的屬性：YAML 壞掉、型別與指定不符、用了屬性不支援的巢狀值。"""
    data, error, line = load_frontmatter(text)
    if error:
        return [AuditFinding("bad-yaml", rel, line, f"frontmatter 讀不出來，Obsidian 不會顯示屬性：{error}")]
    out: list[AuditFinding] = []
    for key, value in data.items():
        if value is None:
            continue
        kind = assigned.get(str(key).lower())
        if kind in PROPERTY_TYPES and not PROPERTY_TYPES[kind][1](value):
            message = f"{key} 須為{PROPERTY_TYPES[kind][0]}（實際：{value!r}）"
        elif not (isinstance(value, (str, int, float)) or _is_text_list(value)):
            message = f"{key} 用了 Obsidian 屬性不支援的值（實際：{value!r}）"
        else:
            continue
        if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(x, (dict, list)) for x in value)):
            message += "；含「: 」或以 [ 開頭的文字要整串加引號"
        at = next((n for n, s in enumerate(text.splitlines(), 1) if s.startswith(f"{key}:")), None)
        out.append(AuditFinding("bad-property", rel, at, message, "warning"))
    return out


def common_findings(vault: Vault, index: str, rule: dict[str, Any]) -> list[AuditFinding]:
    out = [AuditFinding("unreadable", rel, None, f"無法以 UTF-8 讀取：{exc}") for rel, exc in vault.unreadable]
    if not (vault.root / index).is_file():
        out.append(AuditFinding("missing-index", index, None, "找不到總入口"))
    assigned, types_error = assigned_types(vault.root)
    if types_error:
        out.append(AuditFinding("bad-property", ".obsidian/types.json", None, f"讀不出屬性型別：{types_error}", "warning"))
    alias_owners: dict[str, list[str]] = {}
    stem_owners: dict[str, list[str]] = {}
    for note in vault.notes:
        stem_owners.setdefault(note.path.stem.casefold(), []).append(note.rel)
        out.extend(property_findings(note.rel, note.text, assigned))
        out.extend(unclosed_findings(note, rule["layout"] == "graph"))
        out.extend(
            AuditFinding("broken-link", note.rel, line, f"[[{target}]] 找不到目標")
            for line, target in note.links
            if vault.resolve(target) is None
        )
        out.extend(md_link_findings(vault, note))
        updated = note.scalars.get("updated", "")
        if not ISO_DATE.match(updated) or not _is_date(updated):
            out.append(AuditFinding("missing-updated", note.rel, None, f"updated 須為 ISO 日期（實際：{updated or '缺'}）", "warning"))
        ntype = note.scalars.get("type", "")
        if rule["types"] and ntype not in rule["types"]:
            out.append(AuditFinding("bad-type", note.rel, None, f"type: {ntype or '缺'} 不在詞彙內", "warning"))
        extra = sorted(note.keys - set(rule["allowed_keys"])) if rule["allowed_keys"] else []
        if extra:
            out.append(AuditFinding("bad-keys", note.rel, None, f"未允許的欄位：{', '.join(extra)}", "warning"))
        missing = [k for k in rule["required_keys"] if not note.lists.get(k)] if note.rel != index else []
        for pattern, keys in rule["required_keys_by_glob"].items():
            if note.rel != index and fnmatch.fnmatchcase(note.rel, pattern):
                missing += [k for k in keys if not note.lists.get(k) and k not in missing]
        if missing:
            out.append(AuditFinding("missing-keys", note.rel, None, f"缺必填欄位：{', '.join(missing)}", "warning"))
        for key in rule["integer_keys"]:
            value = note.scalars.get(key, "")
            if key in note.keys and not INTEGER.match(value):
                shown = value or "、".join(note.lists.get(key, [])) or "空"
                out.append(AuditFinding("non-integer", note.rel, None, f"{key} 須為整數（實際：{shown}）", "warning"))
        for key, vocab in rule["enum_keys"].items():
            if bad := [v for v in note.lists.get(key, []) if v not in vocab]:
                out.append(AuditFinding("bad-enum", note.rel, None, f"{key} 的值不在詞彙內：{'、'.join(bad)}（可用：{'、'.join(vocab)}）", "warning"))
        for alias in {a.casefold() for a in note.lists.get("aliases", [])}:
            alias_owners.setdefault(alias, []).append(note.rel)
        if note.rel != index:
            out.extend(_skeleton_findings(note, rule))
    out.extend(anchor_findings(vault))
    for alias, owners in sorted(alias_owners.items()):
        others = [f for f in stem_owners.get(alias, []) if f not in owners]
        if len(owners) > 1 or others:
            clash = sorted(set(owners) | set(others))
            out.append(AuditFinding("alias-conflict", clash[0], None, f"別名 {alias} 撞名：{', '.join(clash)}", "warning"))
    return out


def _section_is(heading: str, name: str) -> bool:
    return heading == name or heading.startswith(name)


def _skeleton_findings(note: Note, rule: dict[str, Any]) -> list[AuditFinding]:
    """正文骨架：H1 與檔名、必有章節、結尾章節順序。"""
    out: list[AuditFinding] = []
    if rule["h1_matches_filename"] and (note.h1 is None or note.h1[1] != note.path.stem):
        line, shown = note.h1 or (None, "缺")
        out.append(AuditFinding("h1-mismatch", note.rel, line, f"H1 須與檔名相同（實際：{shown}）", "warning"))
    types = rule["required_sections_types"]
    if rule["required_sections"] and (not types or note.scalars.get("type", "") in types):
        missing = [s for s in rule["required_sections"] if not any(_section_is(h, s) for _, h in note.h2)]
        if missing:
            out.append(AuditFinding("missing-section", note.rel, None, f"缺章節：{'、'.join('## ' + s for s in missing)}", "warning"))
    tail = rule["tail_sections"]
    if tail:
        order = " → ".join(tail)
        reached: int | None = None
        for line, heading in note.h2:
            pos = next((i for i, s in enumerate(tail) if _section_is(heading, s)), None)
            if pos is None and reached is not None:
                out.append(AuditFinding("section-order", note.rel, line, f"「{heading}」排在結尾章節「{tail[reached]}」之後（結尾順序：{order}）", "warning"))
            elif pos is not None and reached is not None and pos < reached:
                out.append(AuditFinding("section-order", note.rel, line, f"「{heading}」須在「{tail[reached]}」之前（結尾順序：{order}）", "warning"))
            elif pos is not None:
                reached = pos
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
    skipped = SKIP_DIRS | set(rule["ignored_dirs"])
    areas, themes = find_themes(root, n["theme_home"], skipped)
    for theme in themes:
        label = theme.relative_to(root).as_posix()
        if not (theme / n["theme_home"]).is_file():
            out.append(AuditFinding("structure", label, None, f"缺少 {n['theme_home']}"))
        overview = theme / n["overview_dir"]
        if not overview.is_dir() or not (overview / n["chapter_home"]).is_file():
            out.append(AuditFinding("structure", label, None, f"缺少 {n['overview_dir']}/{n['chapter_home']}"))
        for chapter in sorted(c for c in theme.iterdir() if c.is_dir() and not c.name.startswith(".") and c.name not in skipped):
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

    # 頂層資料夾屬於哪一層，由底下主題 MOC 自己宣告的 layer 推得，設定檔不必列資料夾名
    folder_layers: dict[str, set[str]] = {}
    for note in vault.notes:
        if _is_topic_moc(note.rel, mocs) and note.scalars.get("layer"):
            folder_layers.setdefault(Path(note.rel).parts[0], set()).add(note.scalars["layer"])

    for note in vault.notes:
        rel = Path(note.rel)
        out.extend(_topic_findings(vault, note, mocs) if note.rel != index else [])
        status = note.scalars.get("status", "")
        if rule["statuses"] and status not in rule["statuses"]:
            out.append(AuditFinding("bad-status", note.rel, None, f"status: {status or '缺'} 不在詞彙內", "warning"))
        plats = note.lists.get("platforms", [])
        top = rel.parts[0]
        layers_here = folder_layers.get(top, set())
        forbidden = layers_here & set(rule["forbid_platforms_layers"])
        if (top in rule["forbid_platforms_folders"] or forbidden) and "platforms" in note.keys:
            what = f"{top}（{'、'.join(sorted(forbidden))}層）" if forbidden else top
            out.append(AuditFinding("bad-platforms", note.rel, None, f"{what} 下的筆記不放 platforms", "warning"))
        elif (top in rule["require_platforms_folders"] or layers_here & set(rule["require_platforms_layers"])) and not plats:
            out.append(AuditFinding("bad-platforms", note.rel, None, "缺 platforms", "warning"))
        elif plats and rule["platforms_values"]:
            invalid = [x for x in plats if x not in rule["platforms_values"]]
            if invalid:
                out.append(AuditFinding("bad-platforms", note.rel, None, f"無效 platforms：{', '.join(invalid)}", "warning"))
        is_topic_moc = _is_topic_moc(note.rel, mocs)
        if rule["layers"] and is_topic_moc and note.scalars.get("layer", "") not in rule["layers"]:
            out.append(AuditFinding("missing-layer", note.rel, None, f"layer: {note.scalars.get('layer') or '缺'} 不在詞彙內", "warning"))
        elif rule["layers"] and not is_topic_moc and "layer" in note.keys and note.rel != index:
            out.append(AuditFinding("stray-layer", note.rel, None, "layer 只給頂層主題 MOC", "warning"))
        if note.rel != index and rule["lead_links_topic"]:
            out.extend(_lead_findings(vault, note))
        if rule["forbid_topic_tag"] and len(rel.parts) >= 3:
            banned = {rel.parts[-2].casefold(), "moc"}
            dup = [t for t in note.lists.get("tags", []) if t.casefold() in banned]
            if dup:
                out.append(AuditFinding("topic-tag", note.rel, None, f"tags 重複主題名或 moc：{'、'.join(dup)}", "warning"))
    out.extend(_order_findings(vault, index, mocs, rule))
    return out, {"mocs": len(mocs)}


def _is_topic_moc(rel: str, mocs: set[str]) -> bool:
    """頂層主題 MOC：<分區>/[分類/]<主題>/<主題>.md。"""
    parts = Path(rel).parts
    return rel in mocs and len(parts) >= 3 and Path(rel).stem == parts[-2]


def _first_topic(vault: Vault, note: Note) -> tuple[str, list[str] | None] | None:
    """topics 第一項的 (連結目標, 解析結果)；沒有 topics 或第一項不是 Wikilink 時為 None。"""
    entries = note.lists.get("topics", [])
    m = WIKILINK.search(entries[0]) if entries else None
    return (m.group(1).strip(), vault.resolve(m.group(1).strip())) if m else None


def _lead_findings(vault: Vault, note: Note) -> list[AuditFinding]:
    """H1 後第一段的第一個 Wikilink 要指向 topics 第一項（缺 topics、斷鏈另有規則報）。"""
    first = _first_topic(vault, note)
    if not first or not first[1]:
        return []
    target, hits = first
    link = WIKILINK.search(note.lead[1]) if note.lead else None
    if link and vault.resolve(link.group(1).strip()) == hits:
        return []
    line = note.lead[0] if note.lead else (note.h1[0] if note.h1 else None)
    got = f"連到 [[{link.group(1).strip()}]]" if link else "沒有連結"
    return [AuditFinding("lead-link", note.rel, line, f"首段{got}，應先連回 topics 第一項 [[{target}]]", "warning")]


def _order_findings(vault: Vault, index: str, mocs: set[str], rule: dict[str, Any]) -> list[AuditFinding]:
    """閱讀順序：章入口為步長的倍數、章內筆記落在章號區間、同一入口下不重號（總入口底下不比）。"""
    step, key = rule["chapter_step"], rule["order_key"]
    if not step or step <= 0:
        return []
    pattern = rule["chapter_name_pattern"]
    by_rel = {n.rel: n for n in vault.notes}

    def order_of(rel: str) -> int | None:
        value = by_rel[rel].scalars.get(key, "")
        return int(value) if INTEGER.match(value) else None

    children: dict[str, list[str]] = {}
    for note in vault.notes:
        first = _first_topic(vault, note) if note.rel != index else None
        if first and first[1] and len(first[1]) == 1 and first[1][0] in mocs:
            children.setdefault(first[1][0], []).append(note.rel)
    out: list[AuditFinding] = []
    for parent, kids in sorted(children.items()):
        if parent == index:
            continue
        name = Path(parent).stem
        if not _is_topic_moc(parent, mocs):
            base = order_of(parent)
            if base is not None and base % step:
                out.append(AuditFinding("order-mismatch", parent, None, f"章入口的 {key} 須為 {step} 的倍數（實際：{base}）", "warning"))
            elif base is not None:
                lo, hi = base + 1, base + step - 1
                for kid in sorted(kids):
                    value = order_of(kid)
                    if value is not None and not lo <= value <= hi:
                        out.append(AuditFinding("order-mismatch", kid, None, f"{key}: {value} 不在章入口 {name}（{base}）的區間 {lo}–{hi}", "warning"))
            parts = Path(parent).parts
            if pattern and len(parts) >= 3 and not re.fullmatch(pattern.replace("{topic}", re.escape(parts[-2])), name):
                out.append(AuditFinding("chapter-name", parent, None, f"章入口檔名不符 {pattern}（{{topic}}＝{parts[-2]}）", "warning"))
        seen: dict[int, str] = {}
        for kid in sorted(kids):
            value = order_of(kid)
            if value is None:
                continue
            if value in seen:
                out.append(AuditFinding("order-mismatch", kid, None, f"{key}: {value} 與 {seen[value]} 重複（同屬 {name}）", "warning"))
            else:
                seen[value] = Path(kid).stem
    return out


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
    rule = {**RULE_DEFAULTS, **data}
    try:
        re.compile(rule["chapter_name_pattern"].replace("{topic}", "x"))
    except re.error as e:
        raise dc.UsageError(f"chapter_name_pattern 不是有效的正規式：{e}") from None
    step = rule["chapter_step"]
    if step is not None and step < 0:
        raise dc.UsageError(f"chapter_step 須為正整數（null 或 0 表示不查），實際：{step}")
    if rule["chapter_name_pattern"] and not step:
        raise dc.UsageError("chapter_name_pattern 需要正整數的 chapter_step，否則章入口檔名不會被檢查")
    return rule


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
    ("bad-yaml", "frontmatter 讀不出來", None),
    ("bad-property", "屬性值不符 Obsidian 型別", None),
    ("broken-link", "斷鏈", None),
    ("broken-anchor", "連到不存在的標題或區塊", None),
    ("unclosed-block", "沒收尾的區塊、註解或連結", None),
    ("orphan", "孤兒筆記", None),
    ("missing-updated", "缺少 ISO updated", None),
    ("missing-moc", "MOC 缺 type: moc 或 tags: [moc]", None),
    ("alias-conflict", "aliases 撞名", None),
    ("bad-type", "type 不在詞彙內", "types"),
    ("bad-keys", "frontmatter 出現未允許的欄位", "allowed_keys"),
    ("missing-keys", "缺少必填欄位", "required_keys"),
    ("non-integer", "欄位值不是整數", "integer_keys"),
    ("bad-enum", "欄位值不在詞彙內", "enum_keys"),
    ("lone-tag", "標籤使用篇數不足", "min_tag_uses"),
    ("missing-topic-tag", "筆記缺所屬主題標籤", "require_topic_tag"),
    ("missing-home-keys", "庫首頁缺必備欄位", "home_keys"),
    ("h1-mismatch", "H1 與檔名不同", "h1_matches_filename"),
    ("missing-section", "缺必有章節", "required_sections"),
    ("section-order", "結尾章節順序不符", "tail_sections"),
    ("unreadable", "無法讀取的檔案", None),
)
GRAPH_SECTIONS = (
    ("forbidden-shell", "禁用舊式殼檔", None),
    ("duplicate-name", "重複檔名", None),
    ("deep-nesting", "超過深度上限的子目錄", None),
    ("bad-yaml", "frontmatter 讀不出來", None),
    ("bad-property", "屬性值不符 Obsidian 型別", None),
    ("broken-link", "斷鏈", None),
    ("broken-anchor", "連到不存在的標題或區塊", None),
    ("unclosed-block", "沒收尾的區塊、註解或連結", None),
    ("base-error", "Bases 語法錯誤", None),
    ("unreachable-moc", "無法從 Index 到達的 MOC", None),
    ("missing-topics", "缺少或無效 topics", None),
    ("missing-updated", "缺少 ISO updated", None),
    ("bad-type", "type 不在詞彙內", None),
    ("bad-status", "status 不在詞彙內", None),
    ("bad-keys", "frontmatter 出現未允許欄位", None),
    ("missing-keys", "缺少必填欄位", "required_keys"),
    ("non-integer", "欄位值不是整數", "integer_keys"),
    ("bad-enum", "欄位值不在詞彙內", "enum_keys"),
    ("bad-platforms", "platforms 缺失或無效", None),
    ("missing-layer", "頂層主題 MOC 缺 layer", None),
    ("stray-layer", "非頂層筆記帶 layer", "layers"),
    ("alias-conflict", "aliases 撞名", None),
    ("topic-tag", "tags 重複主題名", "forbid_topic_tag"),
    ("h1-mismatch", "H1 與檔名不同", "h1_matches_filename"),
    ("lead-link", "首段未連回 topics 第一項", "lead_links_topic"),
    ("missing-section", "缺必有章節", "required_sections"),
    ("section-order", "結尾章節順序不符", "tail_sections"),
    ("order-mismatch", "閱讀順序與章入口不符", "chapter_step"),
    ("chapter-name", "章入口檔名不符", "chapter_name_pattern"),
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
