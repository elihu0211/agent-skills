#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""可攜式檔名與目錄命名檢查器：小寫 ASCII kebab-case、Windows 命名限制與工具規定名稱。

規則資料（工具規定名稱、依語言慣例命名的副檔名、略過的目錄、路徑長度上限）在
`assets/naming-rules.json`；專案的 `.agents/name-files.json` 可再追加。輸出合約在 `_doc_checker.py`。
結束碼：0 無問題；1 有問題；2 用法或環境錯誤（路徑不存在、設定檔格式錯誤）。
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr

RULES_FILE = Path(__file__).resolve().parent.parent / "assets" / "naming-rules.json"
CONFIG_NAME = ".agents/name-files.json"
CONFIG_SCHEMA = {
    "allow_names": "list[str]",
    "language_exts": "list[str]",
    "ignore_dirs": "list[str]",
    "ignore_globs": "list[str]",
    "max_path_length": "int",
}

# Microsoft Learn〈Naming Files, Paths, and Namespaces〉（ms.date 2025-04-11，2026-12-22 核對）：
# 保留裝置名稱加副檔名也等同裝置（NUL.txt）；名稱不可以空白或句點結尾；保留字元與控制字元不可用；
# 不要假設區分大小寫（OSCAR、Oscar、oscar 視為同名）。
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{d}" for p in ("COM", "LPT") for d in "123456789¹²³"}
_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_KEBAB = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
# 放原始碼的目錄可用：Python 套件的 my_package、Jest 的 __tests__（名稱含連字號的套件不能 import）
_SNAKE_DIR = re.compile(r"^_{0,2}[a-z0-9]+(?:_[a-z0-9]+)*(?:__)?$")
# 只看結尾的版本／複本字樣：copy-editing-guide、old-growth-forest、期末報告的 final/ 都不是版本
_VERSION_MARK = re.compile(r"^(?:final|copy|old|bak|v\d+)$")


@dataclass(frozen=True)
class Rules:
    allow_names: frozenset[str]
    language_exts: frozenset[str]
    ignore_dirs: frozenset[str]
    ignore_globs: tuple[str, ...]
    max_path_length: int


def load_rules(root: Path) -> Rules:
    """技能內建的規則資料，加上專案 `.agents/name-files.json` 追加的部分。"""
    base = json.loads(RULES_FILE.read_text(encoding="utf-8"))
    cfg = dc.load_json_config(root / CONFIG_NAME, CONFIG_SCHEMA)
    if bad := [ext for ext in cfg.get("language_exts", ()) if not ext.startswith(".")]:
        raise dc.UsageError(f"{CONFIG_NAME} 的 language_exts 要以 . 開頭：{'、'.join(bad)}")
    return Rules(
        allow_names=frozenset(base["tool_names"]) | frozenset(cfg.get("allow_names", ())),
        language_exts=frozenset(ext.lower() for ext in (*base["language_exts"], *cfg.get("language_exts", ()))),
        ignore_dirs=frozenset(base["ignore_dirs"]) | frozenset(cfg.get("ignore_dirs", ())),
        ignore_globs=tuple(cfg.get("ignore_globs", ())),
        max_path_length=cfg.get("max_path_length", base["max_path_length"]),
    )


def segment_issues(seg: str, *, is_file: bool, rules: Rules, source_dir: bool = False) -> list[tuple[str, str]]:
    """單一路徑節點的問題：[(規則, 說明)]。`.` 開頭的名稱與工具規定名稱不檢查。"""
    if not seg or seg.startswith(".") or seg in rules.allow_names:
        return []
    out: list[tuple[str, str]] = []
    if seg.split(".")[0].upper() in _WIN_RESERVED:
        out.append(("windows-reserved", f"'{seg}' 是 Windows 保留裝置名稱（加副檔名也一樣）"))
    if seg[-1] in " .":
        out.append(("windows-trailing", f"'{seg}' 以空白或句點結尾，Windows 殼層與介面不支援"))
    if _WIN_CHARS.search(seg):
        out.append(("windows-char", f"'{seg}' 含 Windows 保留字元（< > : \" / \\ | ? *）或控制字元"))
    if any(ch.isspace() for ch in seg):
        out.append(("whitespace", f"'{seg}' 含空白字元"))
    if not seg.isascii():
        out.append(("non-ascii", f"'{seg}' 含非 ASCII 字元"))
    # 程式原始碼依語言慣例（snake_case 模組、PascalCase 元件），只套用上面的可攜規則
    if is_file and Path(seg).suffix.lower() in rules.language_exts:
        return out

    # 開頭的 `_` 是工具標記（Quarto 片段、_extensions、Jekyll 的 _posts），其後照常檢查
    parts = (seg[1:] if seg.startswith("_") else seg).split(".")
    tokens = re.split(r"[-_ ]+", parts[0].lower())
    named = [p for p in parts if p in rules.allow_names]
    marked = len(tokens) > 1 and _VERSION_MARK.match(tokens[-1])
    # README.old.md、Dockerfile.final：工具規定的名稱可以當其中一段，但不是用來留舊版
    if marked or (named and any(_VERSION_MARK.match(p.lower()) for p in parts if p not in named)):
        out.append(("version-word", f"'{seg}' 結尾帶版本／複本字樣（版本交給 git）"))
    # 多段副檔名（archive.tar.gz、site.min.css）逐段檢查；工具規定的名稱可以是其中一段（README.rst、Dockerfile.dev）
    if not out and not all(_KEBAB.match(p) or p in named for p in parts) and not (source_dir and _SNAKE_DIR.match(seg)):
        kind = "檔名" if is_file else "目錄"
        out.append(("not-kebab-case", f"{kind} '{seg}' 應改用小寫 ASCII kebab-case（a-z、0-9、-，副檔名用 .）"))
    return out


def _relative(target: Path, root: Path) -> tuple[Path, Path]:
    """(基準目錄, 相對路徑)；`root` 之外的檔案只看檔名。"""
    for candidate in (target.resolve(), target):
        try:
            return root, candidate.relative_to(root)
        except ValueError:
            continue
    return target.parent, Path(target.name)


def _holds_source(directory: Path, rules: Rules) -> bool:
    """目錄（含子目錄）裡有沒有依語言慣例命名的原始碼；找到第一個就停。"""
    for _, dirs, files in os.walk(directory):
        if any(Path(f).suffix.lower() in rules.language_exts for f in files):
            return True
        dirs[:] = [d for d in dirs if d not in rules.ignore_dirs and not d.startswith(".")]
    return False


def _case_twins(parent: Path, name: str, siblings: list[str]) -> list[str]:
    """同目錄裡只差大小寫的其他名稱；不分大小寫的檔案系統上，指向同一個檔案的寫法不算。"""
    twins = []
    for s in siblings:
        if s == name or s.casefold() != name.casefold():
            continue
        try:
            if os.path.samefile(parent / s, parent / name):
                continue
        except OSError:
            pass
        twins.append(s)
    return sorted(twins)


def check_path(target: Path, root: Path, rules: Rules, listings: dict[Path, list[str]] | None = None) -> list[dc.Finding]:
    """檢查 `target` 相對 `root` 的每一段；目錄的問題報在目錄路徑上，掃整個目錄時只算一次。"""
    listings = {} if listings is None else listings
    base, rel = _relative(target, root)
    rel_posix = rel.as_posix()
    if any(fnmatch.fnmatchcase(rel_posix, g) or fnmatch.fnmatchcase(target.name, g) for g in rules.ignore_globs):
        return []
    parts = rel.parts
    # `.` 開頭目錄裡是工具設定（.github/ISSUE_TEMPLATE），與目錄掃描的剪枝一致
    if any(p.startswith(".") or p in rules.ignore_dirs for p in parts[:-1]):
        return []
    if parts and parts[-1] in rules.ignore_dirs and target.is_dir():
        return []

    findings: list[dc.Finding] = []
    for i, part in enumerate(parts):
        where = "/".join(parts[: i + 1])
        is_file = i == len(parts) - 1 and not target.is_dir()
        parent = base.joinpath(*parts[:i])
        # 新建檔案時目錄可能還不存在，所以也看 target 本身是不是原始碼
        source_dir = (
            not is_file
            and _SNAKE_DIR.match(part) is not None
            and not _KEBAB.match(part)
            and ((i < len(parts) - 1 and target.suffix.lower() in rules.language_exts) or _holds_source(parent / part, rules))
        )
        issues = segment_issues(part, is_file=is_file, rules=rules, source_dir=source_dir)
        findings.extend(dc.Finding(rule, where, None, msg) for rule, msg in issues)
        if parent not in listings:
            listings[parent] = os.listdir(parent) if parent.is_dir() else []
        twins = _case_twins(parent, part, listings[parent])
        if twins and not part.startswith("."):
            findings.append(
                dc.Finding("case-collision", where, None, f"與 {', '.join(twins)} 只差大小寫；Windows 不分大小寫，會視為同名")
            )
    if len(rel_posix) > rules.max_path_length:
        findings.append(
            dc.Finding(
                "path-too-long",
                rel_posix,
                None,
                f"相對路徑 {len(rel_posix)} 字元，超過上限 {rules.max_path_length}（Windows MAX_PATH 260 還要算進 clone 位置）",
            )
        )
    return findings


def scan_paths(paths: list[Path], root: Path, rules: Rules) -> tuple[list[dc.Finding], int]:
    """回傳 (去重後的問題, 檢查的檔案數)。目錄只往下展開，不檢查 `.` 開頭與 ignore_dirs 的子目錄。"""
    targets: list[Path] = []
    for p in paths:
        if p.is_dir():
            _, rel = _relative(p, root)
            if p.resolve() != root and any(part.startswith(".") or part in rules.ignore_dirs for part in rel.parts):
                continue
            for cur, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in rules.ignore_dirs and not d.startswith("."))
                targets.extend(Path(cur) / f for f in sorted(files))
        else:
            targets.append(p)

    listings: dict[Path, list[str]] = {}
    seen: set[tuple[str, str]] = set()
    findings: list[dc.Finding] = []
    for t in targets:
        for f in check_path(t, root, rules, listings):
            if (f.rule, f.file) not in seen:
                seen.add((f.rule, f.file))
                findings.append(f)
    return findings, len(targets)


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查檔案與目錄路徑是否符合可攜小寫 ASCII kebab-case 與 Windows 命名限制")
    parser.add_argument("paths", nargs="*", default=["."], help="待檢查的檔案或目錄（預設 .；相對路徑以 --root 為基準）")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）：讀它的 .agents/name-files.json，回報路徑也相對於它")
    parser.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    parser.add_argument("--json", action="store_true", help=dc.JSON_HELP)
    args = parser.parse_args()

    root = dc.require_path(Path(args.root), "專案根目錄").resolve()
    rules = load_rules(root)
    paths = [dc.require_path(p if p.is_absolute() else root / p) for p in map(Path, args.paths)]
    findings, checked = scan_paths(paths, root, rules)
    return dc.emit_report(
        findings,
        as_json=args.json,
        limit=args.limit,
        summary=f"檢查 {checked} 個檔案，發現 {len(findings)} 個命名問題",
    )


if __name__ == "__main__":
    raise SystemExit(dc.run(main))
