#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查文件目錄（預設 docs/）的機械規則：索引登記、相對連結與已採用 ADR 唯增性。"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
_STATUS_LINE_RE = re.compile(
    r"(?im)^(?:\s*(?:[-*]\s*)?(?:\*\*)?(?:狀態|status)(?:\*\*)?\s*[:：]\s*)(.+?)\s*$"
)
_ACCEPTED_WORDS = {"已採用", "accepted"}
_SUPERSEDED_WORDS = {"已取代", "superseded"}


def _utf8_stdio() -> None:
    for s in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def load_config(root: Path) -> dict[str, Any]:
    cfg_path = root / ".agents" / "structure-docs.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _strip_fences_and_inline_code(text: str) -> list[tuple[int, str]]:
    """回傳 (1-based line_no, text) 列表，已略過 fenced code blocks 與行內反引號。"""
    out: list[tuple[int, str]] = []
    fence_char = ""
    fence_len = 0
    for idx, line in enumerate(text.splitlines(), 1):
        m = _FENCE_RE.match(line)
        if m:
            tok = m.group(1)
            if not fence_char:
                fence_char = tok[0]
                fence_len = len(tok)
                continue
            if tok[0] == fence_char and len(tok) >= fence_len and not line[m.end() :].strip():
                fence_char = ""
                fence_len = 0
                continue
        if fence_char:
            continue
        cleaned = re.sub(r"`+[^`]*`+", "", line)
        out.append((idx, cleaned))
    return out


def _normalize_status(val: str) -> str:
    # 去掉連結與粗體等裝飾符號後比對狀態關鍵字
    plain = re.sub(r"[\[\]`*（）()]", " ", val).strip().lower()
    for word in ("已採用", "accepted", "已取代", "superseded", "規劃中", "proposed", "接受的缺口", "accepted gap"):
        if word in plain:
            return word
    return plain.split()[0] if plain.split() else ""


def _git_head_text(root: Path, rel_posix: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "show", f"HEAD:{rel_posix}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _is_adr(path: Path, docs_root: Path, adr_root: Path | None, text: str) -> bool:
    if adr_root is not None:
        try:
            path.resolve().relative_to(adr_root.resolve())
            return True
        except ValueError:
            pass
    lower = path.name.lower()
    if "adr" in lower or "decision" in lower:
        return True
    if path.parent.name.lower() in {"adr", "adrs", "decisions"}:
        return True
    return bool(_STATUS_LINE_RE.search(text))


def _check_adr_append_only(root: Path, doc_path: Path, cur_text: str) -> list[dict[str, Any]]:
    try:
        rel_posix = doc_path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return []
    old_text = _git_head_text(root, rel_posix)
    if old_text is None:
        return []

    old_statuses = [_normalize_status(m.group(1)) for m in _STATUS_LINE_RE.finditer(old_text)]
    if not any(s in _ACCEPTED_WORDS for s in old_statuses):
        return []

    def strip_status(txt: str) -> list[str]:
        return [
            ln
            for ln in txt.splitlines()
            if not _STATUS_LINE_RE.match(ln)
        ]

    cur_statuses = [_normalize_status(m.group(1)) for m in _STATUS_LINE_RE.finditer(cur_text)]
    old_body = strip_status(old_text)
    cur_body = strip_status(cur_text)

    issues: list[dict[str, Any]] = []
    if old_body != cur_body:
        issues.append(
            {
                "code": "accepted-adr-modified",
                "file": rel_posix,
                "message": "已採用（Accepted）的決策紀錄不可修改既有本文；要變更請新增一筆 ADR 並將舊檔狀態改為「已取代／Superseded」。",
            }
        )
    elif not any(s in (_ACCEPTED_WORDS | _SUPERSEDED_WORDS) for s in cur_statuses):
        issues.append(
            {
                "code": "accepted-adr-status-invalid",
                "file": rel_posix,
                "message": "已採用（Accepted）的決策紀錄狀態只能保留「已採用／Accepted」或轉為「已取代／Superseded」。",
            }
        )
    return issues


def check_docs(
    root: Path,
    *,
    docs_dir_arg: str | None = None,
    index_arg: str | None = None,
    limit: int = 50,
) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
    cfg = load_config(root)
    docs_rel = docs_dir_arg or str(cfg.get("docs_dir") or "docs")
    docs_root = (root / docs_rel).resolve()
    index_rel = index_arg or str(cfg.get("index_file") or f"{docs_rel.rstrip('/')}/README.md")
    index_path = (root / index_rel).resolve()
    adr_rel = cfg.get("adr_dir")
    adr_root = (root / str(adr_rel)).resolve() if adr_rel else None
    ignore_files = {str(x) for x in (cfg.get("ignore_files") or [])}

    findings: list[dict[str, Any]] = []
    if not docs_root.is_dir():
        return findings, 0, {"docs_dir": docs_rel, "index_file": index_rel, "doc_count": 0}

    md_files: list[Path] = []
    for cur, dirs, files in os.walk(docs_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fname in sorted(files):
            if fname.endswith(".md"):
                md_files.append(Path(cur) / fname)

    if not index_path.is_file():
        findings.append(
            {
                "code": "missing-index",
                "file": index_rel,
                "message": f"找不到文件索引 `{index_rel}`：每份文件必須登記於單一索引。",
            }
        )
        index_targets: set[Path] = set()
        index_raw = ""
    else:
        index_raw = index_path.read_text(encoding="utf-8", errors="replace")
        index_targets = set()
        for _, ln in _strip_fences_and_inline_code(index_raw):
            for m in _LINK_RE.finditer(ln):
                target = m.group(1).strip().split()[0].split("#")[0].split("?")[0]
                if not target or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                    continue
                index_targets.add((index_path.parent / target).resolve())

    for doc in md_files:
        doc_res = doc.resolve()
        rel_doc = doc_res.relative_to(root.resolve()).as_posix()
        rel_in_docs = doc_res.relative_to(docs_root).as_posix()
        text = doc_res.read_text(encoding="utf-8", errors="replace")

        # 1. 檢查是否在索引登記
        if doc_res != index_path and rel_in_docs not in ignore_files and rel_doc not in ignore_files:
            if index_path.is_file():
                referenced = doc_res in index_targets or rel_in_docs in index_raw or doc.name in index_raw
                if not referenced:
                    findings.append(
                        {
                            "code": "unindexed-doc",
                            "file": rel_doc,
                            "message": f"`{rel_doc}` 未登記在 `{index_rel}`，請補上類型與連結。",
                        }
                    )

        # 2. 相對連結有效性檢查
        for lno, ln in _strip_fences_and_inline_code(text):
            for m in _LINK_RE.finditer(ln):
                raw_t = m.group(1).strip().strip("<>")
                if not raw_t:
                    continue
                target = raw_t.split()[0].split("#")[0].split("?")[0]
                if not target or target.startswith("#") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                    continue
                resolved = (doc_res.parent / target).resolve()
                if not resolved.exists():
                    findings.append(
                        {
                            "code": "broken-link",
                            "file": rel_doc,
                            "line": lno,
                            "message": f"`{rel_doc}` 第 {lno} 行連結目標不存在：`{raw_t}`",
                        }
                    )

        # 3. 已採用 ADR 唯增性檢查
        if _is_adr(doc_res, docs_root, adr_root, text):
            findings.extend(_check_adr_append_only(root, doc_res, text))

    total = len(findings)
    truncated = max(0, total - limit) if limit > 0 else 0
    shown = findings[:limit] if limit > 0 else findings
    meta = {"docs_dir": docs_rel, "index_file": index_rel, "doc_count": len(md_files)}
    return shown, truncated, meta


def main() -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查 Diátaxis 文件索引登記、相對連結與已採用 ADR 唯增性")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）")
    parser.add_argument("--docs-dir", default=None, help="文件根目錄（預設讀設定檔或 docs）")
    parser.add_argument("--index", default=None, help="索引檔路徑（預設 docs/README.md）")
    parser.add_argument("--limit", type=int, default=50, help="最多顯示幾筆違規（預設 50，0 為不限）")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式輸出")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    findings, truncated, meta = check_docs(
        root,
        docs_dir_arg=args.docs_dir,
        index_arg=args.index,
        limit=args.limit,
    )
    ok = len(findings) == 0 and truncated == 0
    if args.json:
        print(
            json.dumps(
                {
                    "ok": ok,
                    **meta,
                    "count": len(findings) + truncated,
                    "truncated": truncated,
                    "findings": findings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif not ok:
        for f in findings:
            print(f"[{f['code']}] {f['message']}", file=sys.stderr)
        if truncated:
            print(f"... 另有 {truncated} 筆未顯示（可用 --limit 調整）", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
