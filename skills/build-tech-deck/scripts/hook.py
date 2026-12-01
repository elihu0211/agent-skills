#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Claude Code hook：簡報規格一改就建置到暫存檔，跑規格驗證、版面溢出、零折行與白話命名檢查。

兩種事件，同一套檢查：
- PostToolUse（預設）：從 stdin 讀 hook 的 JSON，只檢查 `tool_input.file_path` 那一份。
- Stop（`--stop`）：依 git 列出工作樹裡還沒提交的規格逐份檢查，連 sed、腳本或其他工具改的檔也不漏；
  同一份內容檢查通過過就不重跑。

規格看內容判定、不看路徑：最上層有 `slides:` 的 YAML。建置在規格所屬的 Python 專案環境跑（由規格往上找
第一個依賴 deckstyle 的 pyproject.toml，`uv run --project` 執行 `deckstyle build`），規格裡 `facts` 指的
供值模組才匯入得到；找不到這種專案就用本技能附的引擎。

輸出依 Claude Code hooks 合約：
- 通過，或改的不是簡報規格：結束碼 0；PostToolUse 通過時以 additionalContext 寫出建置頁數。
- 規格有誤、版面溢出或 lint 違規：問題寫到 stderr，結束碼 2（PostToolUse 回饋給 agent；Stop 讓 agent 繼續修）。
- 執行環境問題（找不到 uv、逾時）：stdout 印 {"systemMessage": …}，結束碼 0，不擋工作。

用法（設定見 ../references/integration.md）：
  uv run hook.py            PostToolUse
  uv run hook.py --stop     Stop
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SPEC = re.compile(r"(?m)^slides:")
ENGINE = Path(__file__).resolve().parent.parent / "assets" / "deck-template"
LIMIT = 40  # 回饋給 agent 的問題行數上限


def is_deck(path: Path) -> bool:
    if path.suffix not in (".yml", ".yaml") or not path.is_file():
        return False
    try:
        return bool(SPEC.search(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return False


def project_of(spec: Path, root: Path) -> Path:
    """規格所屬、依賴 deckstyle 的 Python 專案；往上找到 root 為止，找不到就用本技能附的引擎。"""
    for d in [spec.parent, *spec.parent.parents]:
        py = d / "pyproject.toml"
        if py.is_file() and "deckstyle" in py.read_text(encoding="utf-8"):
            return d
        if d == root:
            break
    return ENGINE


def check(spec: Path, root: Path, timeout: float) -> tuple[str, str]:
    """建置一份規格。回傳（狀態, 訊息）：ok／fail／env。"""
    proj = project_of(spec, root)
    with tempfile.TemporaryDirectory(prefix="deck-hook-") as tmp:
        out = Path(tmp) / "hook.pptx"
        cmd = [
            "uv",
            "run",
            "--quiet",
            "--project",
            str(proj),
            "deckstyle",
            "build",
            str(spec),
            "-o",
            str(out),
        ]
        try:
            r = subprocess.run(
                cmd,
                check=False,
                cwd=proj,
                capture_output=True,
                encoding="utf-8",  # deckstyle 一律輸出 UTF-8；不用地區編碼，Windows 上才不會解碼失敗
                errors="replace",
                timeout=timeout,
            )
        except FileNotFoundError:
            return "env", "找不到 uv，簡報 hook 沒有檢查"
        except subprocess.TimeoutExpired:
            return "env", f"簡報建置超過 {timeout:.0f} 秒，hook 沒有檢查完：{spec.name}"
    text = "\n".join(
        line for line in (r.stdout + r.stderr).splitlines() if line.strip()
    )
    if r.returncode == 0:
        pages = re.search(r"（(\d+) 頁）", text)
        return "ok", f"{pages.group(1)} 頁" if pages else "通過"
    lines = text.splitlines()
    more = f"\n…另有 {len(lines) - LIMIT} 行" if len(lines) > LIMIT else ""
    return "fail", "\n".join(lines[:LIMIT]) + more


def changed_files(root: Path) -> list[Path]:
    """工作樹裡相對 HEAD 改過或新增、還沒提交的檔案。"""
    try:
        r = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return []
    out, tokens = [], iter(r.stdout.split("\0"))
    for entry in tokens:
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if status[0] in "RC":
            next(tokens, None)  # 改名與複製多帶一筆原路徑
        if "D" not in status:
            out.append(root / path)
    return out


def _cache(root: Path) -> Path:
    key = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / "deck-hook" / f"{key}.json"


def _digest(spec: Path) -> str:
    engine = ENGINE / "deckstyle"
    stamp = max((p.stat().st_mtime_ns for p in engine.rglob("*.py")), default=0)
    return hashlib.sha256(spec.read_bytes() + str(stamp).encode()).hexdigest()


def emit_env(message: str) -> int:
    print(json.dumps({"systemMessage": message}, ensure_ascii=False))
    return 0


def post_tool_use(data: dict, root: Path, timeout: float) -> int:
    raw = (data.get("tool_input") or {}).get("file_path")
    if not raw:
        return 0
    spec = Path(raw) if Path(raw).is_absolute() else root / raw
    if not is_deck(spec):
        return 0
    status, msg = check(spec, root, timeout)
    if status == "env":
        return emit_env(msg)
    if status == "fail":
        print(f"簡報規格 {spec} 建置或版面檢查沒過：\n{msg}", file=sys.stderr)
        return 2
    context = f"簡報規格 {spec.name} 已建置（{msg}），規格驗證、版面溢出、零折行與白話命名檢查都通過。"
    out = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": context,
        }
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


def stop(root: Path, timeout: float) -> int:
    specs = [p for p in changed_files(root) if is_deck(p)]
    if not specs:
        return 0
    cache_file = _cache(root)
    try:
        passed = set(json.loads(cache_file.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        passed = set()
    failures, warnings = [], []
    for spec in specs:
        digest = _digest(spec)
        if digest in passed:
            continue
        status, msg = check(spec, root, timeout)
        if status == "ok":
            passed.add(digest)
        elif status == "env":
            warnings.append(msg)
        else:
            failures.append(f"■ {spec.relative_to(root)}\n{msg}")
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(sorted(passed)), encoding="utf-8")
    if failures:
        print(
            "改過的簡報規格建置或版面檢查沒過，修好再結束：\n" + "\n\n".join(failures),
            file=sys.stderr,
        )
        return 2
    return emit_env("；".join(warnings)) if warnings else 0


def _utf8_stdio() -> None:
    """hook 的 JSON 與訊息一律 UTF-8：Windows 的管線預設用地區編碼（如 cp950），中文路徑與訊息會亂碼。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--stop",
        action="store_true",
        help="Stop 事件：檢查工作樹裡改過、還沒提交的規格",
    )
    ap.add_argument(
        "--timeout",
        type=float,
        default=240,
        help="每份規格建置的上限秒數（要小於 hook 設定的 timeout）",
    )
    args = ap.parse_args(argv)
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return emit_env("簡報 hook 讀不到 hook 的 JSON 輸入，沒有檢查")
    root = Path(
        os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or Path.cwd()
    ).resolve()
    return (
        stop(root, args.timeout)
        if args.stop
        else post_tool_use(data, root, args.timeout)
    )


if __name__ == "__main__":
    raise SystemExit(main())
