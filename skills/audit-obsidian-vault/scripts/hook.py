# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：收尾或 pre-commit 時對 Obsidian 知識庫執行唯讀稽核（`audit.py`）。

只在專案根存在 `.obsidian/`、`.obsidian-audit.json` 或 `.agents/audit.json` 時動作，
且若屬 `--stop` 事件，僅當工作樹有改動 `.md`／`.base` 或稽核設定檔時才執行
（獨立 `.base` 檔只有 graph 模式會檢查）。給了 `--files` 時改看這份清單：裡面沒有知識庫內的這類檔案就放行，
有的話仍稽核整個知識庫（斷鏈與孤兒筆記要看全部）。`audit.py` 的結束碼 1 交給 agent 修，2（設定檔錯誤等）只提醒；
沒有設定檔時不知道是哪種版面，也只提醒。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr
from vault_audit.config import CONFIG_CANDIDATES, find_config

AUDIT = Path(__file__).resolve().parent / "audit.py"
MARKERS = (".obsidian", *CONFIG_CANDIDATES)
TIMEOUT = 60  # 秒；直接執行時的上限，由派發器執行時照宣告的時限
CONFIG_NAMES = {Path(c).name for c in CONFIG_CANDIDATES}


def _is_vault(root: Path) -> bool:
    return any((root / m).exists() for m in MARKERS)


def _relevant_change(p: Path) -> bool:
    if p.name == "types.json" and p.parent.name == ".obsidian":
        return True
    return p.suffix.lower() in (".md", ".base") or p.name in CONFIG_NAMES


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="跨宿主 Obsidian 知識庫稽核 Hook（收尾／pre-commit）")
    ap.add_argument("--stop", action="store_true", help="收尾事件：僅在工作樹改過 .md/.base 時檢查知識庫")
    ap.add_argument("--strict", action="store_true", help="以 --strict 模式執行 audit.py")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    root = ctx.project_root
    if not _is_vault(root):
        return hr.emit_pass(ctx)

    if args.files is not None:
        if not any(p.resolve().is_relative_to(root) and _relevant_change(p) for p in ctx.files):
            return hr.emit_pass(ctx)
    elif args.stop:
        changed = hr.git_changed_files(root, include_deleted=True)
        if changed is None:
            return hr.emit_env(ctx, "audit-obsidian-vault hook 無法執行 git status，略過檢查")
        if not any(_relevant_change(p) for p in changed):
            return hr.emit_pass(ctx)

    if find_config(root) is None:
        return hr.emit_env(ctx, "這次沒有稽核，斷鏈與 frontmatter 都沒查：Obsidian 知識庫沒有稽核設定檔，在 .obsidian-audit.json 寫 layout（template 或 graph）後才會檢查")

    strict = ["--strict"] if args.strict else []
    done = hr.run_uv([AUDIT, root, "--limit", "10", *strict], timeout=hr.budget(default=TIMEOUT))
    if done.problem:
        return hr.emit_env(ctx, f"Obsidian 知識庫稽核沒有執行：{done.problem}")

    if done.returncode == 0:
        return hr.emit_pass(ctx, "Obsidian 知識庫健康檢查通過。")
    if done.returncode == 1:
        detail = (done.stdout or done.stderr).strip()
        return hr.emit_fail(ctx, f"Obsidian 知識庫結構或連結檢查未通過：\n{detail}")
    return hr.emit_env(ctx, (done.stderr or done.stdout).strip() or "audit.py 無法執行")


if __name__ == "__main__":
    raise SystemExit(main())
