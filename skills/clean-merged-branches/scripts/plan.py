"""把稽核結論寫成 plan.sh：人工檢視後自行執行，執行當下再確認一次佔用、HEAD 與 tip。"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from landed import SAFE
from occupancy import THRESHOLDS, WORKTRUNK_NAMES, threshold

#: `audit.py --busy` 的結束碼。FREE 不用 1：Python 崩潰的結束碼就是 1，不能被當成「沒有佔用」
BUSY, FREE = 0, 3
_IGNORED_SHOWN = 5

_FUNCTIONS = r"""
run() { if "$@"; then printf 'OK   %s\n' "$*"; else printf 'FAIL %s\n' "$*"; fi; }

# git worktree remove 靠 git status 認未提交的檔案：使用者若設 status.showUntrackedFiles=no，未追蹤檔會
# 跟著整棵樹刪掉。用環境變數蓋過，wt 再呼叫的 git 也吃得到。
CFG_N=${GIT_CONFIG_COUNT:-0}
export "GIT_CONFIG_KEY_$CFG_N=status.showUntrackedFiles" "GIT_CONFIG_VALUE_$CFG_N=normal" "GIT_CONFIG_COUNT=$((CFG_N + 1))"

# 只有判定程式明確回報沒有佔用才成立；其餘（佔用、判定本身失敗）都不成立，理由放在 WHY。
WHY=
is_free() {
  local RC
  WHY=$("${AUDIT[@]}" --busy "$1" 2>&1); RC=$?
  [ "$RC" -eq "$FREE" ] && return 0
  # 變數一律加大括號：bash 3.2（macOS 內建）會把緊接在後的全形標點併進變數名
  [ "$RC" -eq "$BUSY" ] || WHY="佔用判定失敗（結束碼 ${RC}）：${WHY}"
  return 1
}

# Windows Terminal 也叫 wt（在 WindowsApps 底下），不能當成 worktrunk
worktrunk() {
  local NAME FOUND
  for NAME in "${WT_NAMES[@]}"; do
    FOUND=$(command -v "$NAME") || continue
    case "$FOUND" in */WindowsApps/*) continue ;; esac
    printf '%s' "$NAME"; return
  done
}

remove_wt() {
  local WT="$1" EXPECT="$2" HEAD BIN
  is_free "$WT" || { printf 'SKIP worktree %s：%s\n' "$WT" "$WHY"; return; }
  HEAD=$(git -C "$WT" rev-parse --verify --quiet HEAD)
  [ "$HEAD" = "$EXPECT" ] \
    || { printf 'SKIP worktree %s：HEAD 已從 %s 移到 %s，稽核結論失效\n' "$WT" "${EXPECT:0:9}" "${HEAD:0:9}"; return; }
  # 有 wt 就經 wt remove，它的 post-remove hook 才會跑；不加 --force，未提交變更擋下是最後一道防線
  BIN=$(worktrunk)
  if [ -n "$BIN" ]; then run "$BIN" remove -y --foreground --no-delete-branch -C "$REPO" "$WT"
  else run git -C "$REPO" worktree remove "$WT"; fi
}

del_branch() {
  local B="$1" EXPECT="$2" NOW WT
  NOW=$(git -C "$REPO" rev-parse --verify --quiet "refs/heads/$B") \
    || { printf 'SKIP %s：本機分支已不存在\n' "$B"; return; }
  [ "$NOW" = "$EXPECT" ] \
    || { printf 'SKIP %s：tip 已從 %s 移到 %s，稽核結論失效\n' "$B" "${EXPECT:0:9}" "${NOW:0:9}"; return; }
  while IFS= read -r WT; do
    [ -z "$WT" ] && continue
    is_free "$WT" || { printf 'SKIP %s：worktree %s（%s）\n' "$B" "$WT" "$WHY"; return; }
  done < <(git -C "$REPO" worktree list --porcelain \
           | awk -v b="branch refs/heads/$B" '/^worktree /{ sub(/^worktree /, ""); w=$0 } $0==b{ print w }')
  run git -C "$REPO" branch -D "$B"
}
"""


def summarize_ignored(paths: list[str]) -> str:
    more = f" 等 {len(paths)} 項" if len(paths) > _IGNORED_SHOWN else ""
    return "、".join(paths[:_IGNORED_SHOWN]) + more


def write_plan(outdir: Path, repo: Path, audit: Path, verdicts: list[dict], trees: list[dict], prune: bool) -> Path:
    """`verdicts` 與 `trees` 是 audit.py 報表的同一份資料；`prune`：有目錄已經不在的 worktree 註冊。"""
    q = shlex.quote
    # plan.sh 可能在很窄的 PATH 下執行：沿用跑稽核的直譯器（腳本只用標準函式庫）
    # Windows 上由 Git Bash 執行，路徑一律寫正斜線
    audit_cmd = " ".join(q(Path(x).as_posix()) for x in (os.path.realpath(sys.executable), audit))
    safe = {v["branch"] for v in verdicts if v["verdict"] == SAFE}
    lines = [
        "#!/usr/bin/env bash",
        "# 由 audit.py 產生。人工檢視後自行執行；它是稽核當下的快照，不是授權。",
        "# 不用 set -e：worktree remove 被未提交變更擋下是預期結果之一，不該中斷整批。",
        "set -uo pipefail",
        f"REPO={q(repo.as_posix())}",
        f"AUDIT=({audit_cmd})",
        f"BUSY={BUSY} FREE={FREE}",
        f"WT_NAMES=({' '.join(WORKTRUNK_NAMES)})",
        "export " + " ".join(f"{name}={threshold(name)}" for name in THRESHOLDS),
        _FUNCTIONS,
    ]
    if prune:
        # 目錄被直接 rm -rf 的殘留註冊；--expire 讓正在 worktree move 的樹不被誤收
        lines.append('run git -C "$REPO" worktree prune --expire "$ACTIVE_WINDOW_SECS seconds ago"\n')
    for t in trees:
        if t["branch"] not in safe:
            continue
        if t["busy"]:
            lines.append(_comment(f"稽核時已被擋：{t['path']}（{t['busy']}）"))
            continue
        if t["ignored"]:
            lines.append(_comment(f"會一併刪掉被 git 忽略的檔案：{summarize_ignored(t['ignored'])}"))
        lines.append(f"remove_wt {q(t['path'])} {q(t['head'])}")
    lines.append("")
    for v in verdicts:
        if v["verdict"] == SAFE:
            ref = f"#{v['number']}" if v["number"] != "-" else "從未推上遠端"
            lines.append(f"del_branch {q(v['branch'])} {q(v['tip'])}   # {ref}")
        else:
            lines.append(_comment(f"跳過分支 {v['branch']}：{v['note']}"))
    plan = outdir / "plan.sh"
    plan.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="surrogateescape", newline="\n")  # CRLF 的腳本 bash 跑不了
    plan.chmod(0o755)
    return plan


def _comment(text: str) -> str:
    """路徑、檔名與 git 的錯誤訊息可能含換行：折成一行，才不會有半行跑出註解變成指令。"""
    return "# " + " ".join(text.split())
