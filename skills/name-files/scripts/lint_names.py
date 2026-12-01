#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""可攜式檔名與目錄命名檢查器（小寫 ASCII kebab-case + 工具規定名稱白名單）。"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".quarto",
    "_site",
    "_output",
    "dist",
    "build",
    "target",
    ".next",
    ".cache",
}

TOOL_ALLOWLIST = {
    "README",
    "README.md",
    "README.txt",
    "AGENTS.md",
    "CLAUDE.md",
    "CLAUDE.local.md",
    "GEMINI.md",
    "SKILL.md",
    "SKILL.template.md",
    "REFERENCE.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "CODEOWNERS",
    "LICENSE",
    "LICENSE.md",
    "LICENSE.txt",
    "NOTICE",
    "Dockerfile",
    "Containerfile",
    "Makefile",
    "GNUmakefile",
    "Justfile",
    "Procfile",
    "Gemfile",
    "Rakefile",
    "CMakeLists.txt",
    "Cargo.toml",
    "Cargo.lock",
    "Package.swift",
    "Pipfile",
    "Brewfile",
    "_quarto.yml",
    "_quarto.yaml",
    "_brand.yml",
    "_brand.yaml",
    "_metadata.yml",
    "_metadata.yaml",
    "_variables.yml",
    "_variables.yaml",
    "index.qmd",
    "index.md",
    "pyproject.toml",
    "package.json",
    "tsconfig.json",
    "skills-lock.json",
    "uv.lock",
}

SOURCE_EXTS = {
    ".py",
    ".pyi",
    ".go",
    ".java",
    ".kt",
    ".kts",
    ".swift",
    ".cs",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".rs",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cc",
    ".lua",
    ".rb",
    ".php",
    ".scala",
    ".ex",
    ".exs",
    ".tex",
    ".sty",
    ".cls",
    ".bib",
    ".csl",
    ".sh",
    ".bash",
    ".zsh",
    ".ps1",
}

_VERSION_RE = re.compile(r"(?i)(?:^|[-_.])(final|copy|bak|old|v\d+)(?:$|[-_.])")
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _utf8_stdio() -> None:
    for s in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def load_config(root: Path) -> dict[str, Any]:
    cfg_path = root / ".agents" / "name-files.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _check_segment(
    seg: str,
    *,
    is_file: bool,
    allow_names: set[str],
) -> list[tuple[str, str]]:
    """檢查單一路徑節點，回傳 [(code, reason), ...]。"""
    if not seg or seg.startswith("."):
        return []
    if seg in TOOL_ALLOWLIST or seg in allow_names:
        return []

    errs: list[tuple[str, str]] = []
    if any(ch.isspace() for ch in seg):
        errs.append(("whitespace", f"'{seg}' 含空白字元"))
    if not seg.isascii():
        errs.append(("non-ascii", f"'{seg}' 含非 ASCII 字元"))

    if is_file:
        p = Path(seg)
        ext = p.suffix
        stem = p.stem
        # 程式原始碼檔案遵循各自語言慣例（如 snake_case / PascalCase），僅要求無空白與純 ASCII
        if ext.lower() in SOURCE_EXTS:
            return errs
        # Quarto 片段檔以 _ 開頭，檢查後續名稱（允許標準 kebab-case）
        if stem.startswith("_") and ext.lower() in {".qmd", ".md", ".yml", ".yaml", ".scss", ".css"}:
            stem = stem[1:]
        if _VERSION_RE.search(stem):
            errs.append(("version-word", f"'{seg}' 含版本／複本字樣（應改交給 git 管理）"))
        if not errs and (not _KEBAB_RE.match(stem) or (ext and ext != ext.lower())):
            errs.append(("not-kebab-case", f"'{seg}' 應改用小寫 ASCII kebab-case（a-z、0-9、-）"))
    else:
        if _VERSION_RE.search(seg):
            errs.append(("version-word", f"目錄 '{seg}' 含版本字樣"))
        if not errs and not _KEBAB_RE.match(seg):
            errs.append(("not-kebab-case", f"目錄 '{seg}' 應改用小寫 ASCII kebab-case"))

    return errs


def check_path(
    target: Path,
    root: Path,
    *,
    cfg: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    cfg = cfg if cfg is not None else load_config(root)
    allow_names = set(cfg.get("allow_names") or [])
    ignore_dirs = DEFAULT_IGNORE_DIRS | set(cfg.get("ignore_dirs") or [])
    ignore_globs = [str(g) for g in (cfg.get("ignore_globs") or [])]

    root_res = root.resolve()
    try:
        rel = target.resolve().relative_to(root_res)
    except ValueError:
        try:
            rel = target.relative_to(root)
        except ValueError:
            rel = Path(target.name)

    rel_posix = rel.as_posix()
    for pat in ignore_globs:
        if fnmatch.fnmatch(rel_posix, pat) or fnmatch.fnmatch(target.name, pat):
            return []

    parts = rel.parts
    for d in parts[:-1]:
        if d in ignore_dirs:
            return []

    # 資料夾名稱檢查（略過頂層技能/工具常見 dotdir 與受保護祖先）
    findings: list[dict[str, str]] = []
    for i, part in enumerate(parts):
        is_file = i == len(parts) - 1
        # 若最後一段為既有目錄（例如傳入目錄路徑），視為目錄
        if is_file and target.exists() and target.is_dir():
            is_file = False
        for code, reason in _check_segment(part, is_file=is_file, allow_names=allow_names):
            findings.append({"code": code, "path": rel_posix, "segment": part, "message": reason})
            break
    return findings


def scan_paths(
    paths: list[Path],
    root: Path,
    *,
    limit: int = 50,
) -> tuple[list[dict[str, str]], int]:
    cfg = load_config(root)
    ignore_dirs = DEFAULT_IGNORE_DIRS | set(cfg.get("ignore_dirs") or [])
    all_findings: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    targets: list[Path] = []
    for p in paths:
        if p.is_dir():
            for cur, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in ignore_dirs and not d.startswith("."))
                for f in sorted(files):
                    targets.append(Path(cur) / f)
        else:
            targets.append(p)

    for t in targets:
        for item in check_path(t, root, cfg=cfg):
            key = (item["path"], item["code"])
            if key not in seen:
                seen.add(key)
                all_findings.append(item)

    total = len(all_findings)
    if limit > 0 and total > limit:
        return all_findings[:limit], total - limit
    return all_findings, 0


def main() -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查檔案與目錄路徑是否符合可攜小寫 ASCII kebab-case 規範")
    parser.add_argument("paths", nargs="*", default=["."], help="待檢查的檔案或目錄（預設掃描當前目錄）")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）")
    parser.add_argument("--limit", type=int, default=50, help="最多顯示幾筆違規（預設 50，0 為不限）")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式輸出")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    resolved = [(Path(p) if Path(p).is_absolute() else (root / p)) for p in args.paths]
    findings, truncated = scan_paths(resolved, root, limit=args.limit)

    if args.json:
        print(
            json.dumps(
                {
                    "ok": len(findings) == 0 and truncated == 0,
                    "count": len(findings) + truncated,
                    "truncated": truncated,
                    "findings": findings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif findings:
        for f in findings:
            print(f"[{f['code']}] {f['path']}: {f['message']}", file=sys.stderr)
        if truncated:
            print(f"... 另有 {truncated} 筆未顯示（可用 --limit 調整）", file=sys.stderr)

    return 1 if (findings or truncated) else 0


if __name__ == "__main__":
    raise SystemExit(main())
