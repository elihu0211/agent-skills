# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：收尾或 pre-commit 時對 Obsidian 知識庫執行唯讀稽核（`audit.py`）。

只在專案根存在 `.obsidian/`、`.obsidian-audit.json` 或 `.agents/audit.json` 時動作，
且若屬 `--stop` 事件，僅當工作樹有改動 `.md`／`.base` 或稽核設定檔時才執行。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

AUDIT = Path(__file__).resolve().parent / "audit.py"
MARKERS = (".obsidian", ".obsidian-audit.json", ".agents/audit.json")


def _is_vault(root: Path) -> bool:
    return any((root / m).exists() for m in MARKERS)


def _relevant_change(p: Path) -> bool:
    return p.suffix.lower() in (".md", ".base") or p.name in ("audit.json", ".obsidian-audit.json")


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主 Obsidian 知識庫稽核 Hook（Stop / pre-commit）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：僅在工作樹改過 .md/.base 時檢查知識庫")
    ap.add_argument("--strict", action="store_true", help="以 --strict 模式執行 audit.py")
    ap.add_argument("--adapter", choices=hr.ADAPTERS, default="auto", help="宿主協議（預設 auto）")
    ap.add_argument("--files", nargs="*", help="純 CLI／pre-commit 模式：指定改動檔案（非空即驗整個知識庫）")
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    root = ctx.project_root
    if not _is_vault(root):
        return hr.emit_pass(ctx)

    if args.stop:
        changed = hr.git_changed_files(root)
        if changed is None:
            return hr.emit_env(ctx, "audit-obsidian-vault hook 無法執行 git status，略過檢查")
        if not any(_relevant_change(p) for p in changed):
            return hr.emit_pass(ctx)

    cmd = ["uv", "run", "--quiet", str(AUDIT), str(root), "--limit", "10"]
    if args.strict:
        cmd.append("--strict")
    try:
        done = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except FileNotFoundError:
        return hr.emit_env(ctx, "找不到 uv，Obsidian 知識庫 hook 沒有檢查")
    except subprocess.TimeoutExpired:
        return hr.emit_env(ctx, "Obsidian 知識庫稽核逾時（60 秒）")

    if done.returncode == 0:
        return hr.emit_pass(ctx, "Obsidian 知識庫健康檢查通過。")
    if done.returncode == 1:
        detail = (done.stdout or done.stderr).strip()
        return hr.emit_fail(ctx, f"Obsidian 知識庫結構或連結檢查未通過：\n{detail}")
    return hr.emit_env(ctx, (done.stderr or done.stdout).strip() or "audit.py 無法執行")


if __name__ == "__main__":
    raise SystemExit(main())
