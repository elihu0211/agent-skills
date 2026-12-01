#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Claude Code hook：分層圖規格一改就重畫旁邊的 PNG，版面守門沒過就把問題交回給 agent。

兩種事件：
- PostToolUse（預設）：從 stdin 讀 hook 的 JSON，`tool_input.file_path` 是分層圖規格就重畫那一張
  （`draw.py <規格>`：驗規格、文字寬度與版面，通過才輸出兩倍解析度 PNG）。圖與規格永遠同步，不必另記得重跑。
- Stop（`--stop`）：依 git 列出工作樹裡還沒提交的規格，以 `draw.py --check --verify-png` 驗版面與 PNG 是否最新
  （不需要瀏覽器），連 sed、腳本或其他工具改的規格也不漏。品牌檔（`_brand.yml`）改了就驗整個專案的規格：
  顏色與字型都從它來，每張 PNG 都可能因此過期。

規格看內容判定、不看路徑：最上層有 `bands:` 的 YAML（與 draw.py 掃目錄的判定相同）。

輸出依 Claude Code hooks 合約：
- 通過，或改的不是分層圖規格：結束碼 0；PostToolUse 重畫後以 additionalContext 寫出 PNG 路徑與尺寸，方便目視。
- 規格有誤、文字溢出、版面不乾淨或 PNG 過期：問題寫到 stderr，結束碼 2（PostToolUse 回饋給 agent；Stop 讓 agent 繼續修）。
- 執行環境問題（找不到 uv 或瀏覽器、逾時）：stdout 印 {"systemMessage": …}，結束碼 0，不擋工作。

用法（設定見 ../references/integration.md）：
  uv run hook.py            PostToolUse
  uv run hook.py --stop     Stop
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SPEC = re.compile(r"(?m)^bands:")
BRAND = "_brand.yml"  # Quarto 的品牌檔：放在某層目錄，或該目錄的 _brand/ 下
DRAW = Path(__file__).resolve().parent / "draw.py"
LIMIT = 30  # 回饋給 agent 的問題行數上限


def is_diagram(path: Path) -> bool:
    if path.suffix not in (".yml", ".yaml") or not path.is_file():
        return False
    try:
        return bool(SPEC.search(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return False


def draw(args: list[str], timeout: float) -> tuple[int, list[dict], str]:
    """跑 draw.py --json；回傳（結束碼, 每份規格的結果, 其餘輸出）。找不到 uv 或逾時以結束碼 2 表示環境問題。"""
    try:
        r = subprocess.run(
            ["uv", "run", "--quiet", str(DRAW), *args, "--json"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",  # draw.py 一律以 UTF-8 輸出；Windows 的預設字碼頁讀不了中文訊息
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        return 2, [], "找不到 uv，分層圖 hook 沒有檢查"
    except subprocess.TimeoutExpired:
        return 2, [], f"分層圖重畫超過 {timeout:.0f} 秒，hook 沒有檢查完"
    results, rest = [], []
    for line in r.stdout.splitlines():
        try:
            results.append(json.loads(line))
        except ValueError:
            rest.append(line)
    return r.returncode, results, "\n".join([*rest, r.stderr.strip()]).strip()


def _issues(results: list[dict], root: Path) -> str:
    lines = []
    for res in results:
        if res.get("ok"):
            continue
        spec = Path(res.get("spec", ""))
        name = (
            spec.relative_to(root)
            if spec.is_absolute() and spec.is_relative_to(root)
            else spec
        )
        lines.append(f"■ {name}")
        for issue in res.get("issues", []):
            if isinstance(issue, dict):
                lines.append(
                    f"  - [{issue.get('rule', '?')}] {issue.get('where', '')}：{issue.get('message', '')}"
                )
            else:
                lines.append(f"  - {issue}")
    if len(lines) > LIMIT:
        lines = [*lines[:LIMIT], f"…另有 {len(lines) - LIMIT} 行"]
    return "\n".join(lines)


def emit_env(message: str) -> int:
    print(json.dumps({"systemMessage": message}, ensure_ascii=False))
    return 0


def changed_files(root: Path) -> list[Path]:
    """工作樹裡相對 HEAD 改過或新增、還沒提交的檔案。"""
    try:
        r = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd=root,
            capture_output=True,
            text=True,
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


def post_tool_use(data: dict, root: Path, timeout: float) -> int:
    raw = (data.get("tool_input") or {}).get("file_path")
    if not raw:
        return 0
    spec = Path(raw) if Path(raw).is_absolute() else root / raw
    if not is_diagram(spec):
        return 0
    code, results, rest = draw([str(spec)], timeout)
    if code == 2:
        return emit_env(rest or f"分層圖 hook 的執行環境有問題，沒有重畫 {spec.name}")
    if code != 0:
        print(
            f"分層圖規格 {spec} 沒過版面守門，PNG 沒有更新：\n{_issues(results, root) or rest}",
            file=sys.stderr,
        )
        return 2
    res = results[0] if results else {}
    size = res.get("size")
    shown = (
        f"（{size[0]}×{size[1]}）" if isinstance(size, list) and len(size) == 2 else ""
    )
    context = f"分層圖 {spec.name} 已重畫成 {res.get('output') or spec.with_suffix('.png')}{shown}，規格、文字寬度與版面守門都通過。"
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": context,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


def stop(root: Path, timeout: float) -> int:
    changed = changed_files(root)
    # 品牌改了，專案裡每張圖的顏色或字型都可能變：交給 draw.py 掃整個專案
    targets = [root] if any(p.name == BRAND for p in changed) else [p for p in changed if is_diagram(p)]
    if not targets:
        return 0
    code, results, rest = draw(["--check", "--verify-png", *map(str, targets)], timeout)
    if code == 2:
        return emit_env(rest or "分層圖 hook 的執行環境有問題，收尾前沒有檢查")
    if code != 0:
        msg = _issues(results, root) or rest
        print(
            f"改過的分層圖規格（或品牌）沒過版面守門或 PNG 不是最新，重畫（draw.py <規格或目錄>）修好再結束：\n{msg}",
            file=sys.stderr,
        )
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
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
        help="draw.py 的上限秒數（要小於 hook 設定的 timeout）",
    )
    args = ap.parse_args(argv)
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return emit_env("分層圖 hook 讀不到 hook 的 JSON 輸入，沒有檢查")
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
