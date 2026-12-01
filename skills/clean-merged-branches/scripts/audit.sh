#!/usr/bin/env bash
# 分支清理稽核（唯讀）。不刪除任何東西。GitLab／GitHub 共用同一份判定，
# forge 差異只在 forge-*.sh adapter。
#
# 用法：audit.sh [OPTIONS] [REPO_PATH] [OUTDIR]
#   -h, --help          顯示說明並結束
#   --repo PATH         目標 git repo 路徑（預設：目前目錄）
#   --outdir DIR        稽核輸出目錄（預設：暫存目錄）
#   --json              僅輸出 JSON 報告到 stdout（仍會寫入 $OUTDIR/plan.sh）
#   --limit N           最多稽核前 N 支候選分支（預設不限）
#
# 環境變數：
#   ACTIVE_WINDOW_SECS     worktree reflog 多新算「最近有人在動」（預設 1800）
#   FORGE                  gitlab|github（預設從 origin URL 自動認）
#   DEFAULT_BRANCH         覆寫預設主幹名稱（預設從 origin/HEAD 偵測）
#   PROTECTED_BRANCHES_RE  覆寫保護分支正則
#
# 輸出：
#   stdout          逐分支判定 + 每棵 worktree 的佔用訊號（或 --json）
#   $OUTDIR/plan.sh 通過驗證者的刪除指令，需人工檢視後自行執行
#
# 用 bash 執行、不依賴呼叫端互動 shell，是刻意的：本腳本的結論曾被 zsh 的 echo
# 展開跳脫序列、以及使用者把 diff 別名成 delta 這兩件事悄悄污染。內部一律
# printf / cmp / comm，JSON 一律寫檔再解析。
set -uo pipefail

REPO_ARG=""
OUTDIR_ARG=""
JSON_OUT=0
LIMIT=0

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      sed -n '2,/^set -uo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'
      exit 0 ;;
    --repo)
      REPO_ARG="${2:-}"; shift 2 ;;
    --outdir)
      OUTDIR_ARG="${2:-}"; shift 2 ;;
    --json)
      JSON_OUT=1; shift ;;
    --limit)
      LIMIT="${2:-0}"; shift 2 ;;
    --)
      shift; break ;;
    -*)
      printf '未知選項: %s\n' "$1" >&2; exit 2 ;;
    *)
      if [ -z "$REPO_ARG" ]; then REPO_ARG="$1"
      elif [ -z "$OUTDIR_ARG" ]; then OUTDIR_ARG="$1"
      else printf '多餘參數: %s\n' "$1" >&2; exit 2; fi
      shift ;;
  esac
done

LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=occupancy.sh
. "$LIB_DIR/occupancy.sh"
urlenc() { python3 -c 'import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1], safe=""))' "$1"; }
safe_key() {
  python3 -c 'import hashlib,re,sys; b=sys.argv[1]; print(re.sub(r"[^A-Za-z0-9._-]+","_",b)[:40]+"_"+hashlib.sha1(b.encode()).hexdigest()[:10])' "$1"
}
emit() { [ "$JSON_OUT" -eq 0 ] && printf "$@"; }

REPO="$(git -C "${REPO_ARG:-$PWD}" rev-parse --show-toplevel 2>/dev/null)" || {
  printf '不是 git repo: %s\n' "${REPO_ARG:-$PWD}" >&2; exit 1; }
CANON_REPO="$(cd "$REPO" && pwd -P)"
OUTDIR="${OUTDIR_ARG:-$(mktemp -d)}"
ACTIVE_WINDOW_SECS="${ACTIVE_WINDOW_SECS:-1800}"
mkdir -p "$OUTDIR/mr"
NOW=$(date +%s)
PROTECTED_RE="${PROTECTED_BRANCHES_RE:-^(main|master|develop|staging|release(/.*|-.*)?)$}"

# forge 差異只有「怎麼查 MR/PR」這一處，收在 adapter 裡；判定邏輯兩邊共用同一份。
# FORGE 未指定就從 origin URL 認；無法辨識時不盲猜 gitlab，避免打錯 API。
ORIGIN_URL="$(git -C "$REPO" remote get-url origin 2>/dev/null || true)"
if [ -z "${FORGE:-}" ]; then
  case "$ORIGIN_URL" in
    *github.com*) FORGE=github ;;
    *gitlab*)     FORGE=gitlab ;;
    *)
      if [ -n "${MR_QUERY:-}" ]; then
        FORGE=custom
      else
        printf '無法從 origin URL (%s) 判斷 forge，請設定 FORGE=github 或 FORGE=gitlab\n' "${ORIGIN_URL:-無}" >&2
        exit 1
      fi
      ;;
  esac
fi
if [ "$FORGE" != custom ]; then
  [ -f "$LIB_DIR/forge-$FORGE.sh" ] || { printf '未知的 forge: %s\n' "$FORGE" >&2; exit 1; }
  # shellcheck source=/dev/null
  . "$LIB_DIR/forge-$FORGE.sh"
fi
# MR_QUERY 可覆寫成 stub 供離線測試（test.sh 用）。
MR_QUERY="${MR_QUERY:-forge_mr_query}"
PR_PREFIX="#"; [ "$FORGE" = gitlab ] && PR_PREFIX="!"

# ---- 1. 同步遠端與偵測預設主幹 -------------------------------------------
# 用裸 git：不經任何會改寫輸出或附加行為的 wrapper（曾有 wrapper 對 fetch 靜默 rebase + force-push）。
git -C "$REPO" fetch --prune origin >/dev/null 2>&1 || { printf 'fetch 失敗，中止\n' >&2; exit 1; }

detect_default_ref() {
  if [ -n "${DEFAULT_BRANCH:-}" ]; then
    case "$DEFAULT_BRANCH" in
      */*) printf '%s' "$DEFAULT_BRANCH" ;;
      *)   printf 'origin/%s' "$DEFAULT_BRANCH" ;;
    esac
    return 0
  fi
  local REF
  REF=$(git -C "$REPO" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null || true)
  if [ -n "$REF" ] && git -C "$REPO" rev-parse --verify --quiet "$REF" >/dev/null 2>&1; then
    printf '%s' "$REF"; return 0
  fi
  for CAND in origin/main origin/master origin/trunk origin/develop; do
    if git -C "$REPO" rev-parse --verify --quiet "$CAND" >/dev/null 2>&1; then
      printf '%s' "$CAND"; return 0
    fi
  done
  return 1
}

DEFAULT_REF=$(detect_default_ref) || {
  printf '找不到預設遠端主幹（已查 origin/HEAD 與 main/master/trunk/develop），請設定 DEFAULT_BRANCH\n' >&2
  exit 1
}
DEFAULT_SHORT="${DEFAULT_REF#origin/}"

emit '== repo: %s\n== forge: %s\n== default: %s\n== outdir: %s\n\n' "$REPO" "$FORGE" "$DEFAULT_REF" "$OUTDIR"

# ---- 2. 候選分支：本機還在、upstream 已 gone -----------------------------
# 以 plumbing `for-each-ref` 與 LC_ALL=C 枚舉，不受語系與 `*`/`+` 欄寬影響。
LC_ALL=C git -C "$REPO" for-each-ref --format='%(refname:short)%09%(upstream:track)' refs/heads \
  | awk -F'\t' '$2 ~ /(^|[\[, ])gone\]$/ {print $1}' \
  | grep -Ev "$PROTECTED_RE" \
  | awk -v d="$DEFAULT_SHORT" '$0 != d' \
  > "$OUTDIR/candidates.all"

ALL_TOTAL=$(awk 'NF{n++} END{print n+0}' "$OUTDIR/candidates.all")
if [ "$LIMIT" -gt 0 ] 2>/dev/null && [ "$ALL_TOTAL" -gt "$LIMIT" ]; then
  head -n "$LIMIT" "$OUTDIR/candidates.all" > "$OUTDIR/candidates.txt"
  TRUNCATED=$(( ALL_TOTAL - LIMIT ))
else
  cp "$OUTDIR/candidates.all" "$OUTDIR/candidates.txt"
  TRUNCATED=0
fi

TOTAL=$(awk 'NF{n++} END{print n+0}' "$OUTDIR/candidates.txt")
emit '候選分支（upstream gone，已排除保護分支）：%s 支' "$TOTAL"
[ "$TRUNCATED" -gt 0 ] && emit '（另有 %s 支因 --limit=%s 略過）' "$TRUNCATED" "$LIMIT"
emit '\n\n'

: > "$OUTDIR/verdict.tsv"
: > "$OUTDIR/worktrees.tsv"

# 分支自己 touch 的檔案。--no-renames 是關鍵：預設 rename 偵測讓 --name-only
# 只吐新路徑，舊路徑被排除在後續 pathspec 外，限定範圍的 diff 因此失去 rename
# 配對，整個檔案變成「純新增」而誤判為內容不符。
branch_files() { git -C "$REPO" diff -z --name-only --no-renames "$1" "$2"; }

# 把 diff 正規化成增刪行集合。不用 patch-id：它連 context 行一起雜湊，分支基準
# 與 squash 基準不同（別的 MR 先進主幹）就必然不同——對 squash 工作流是系統性
# 假警報，而非真的內容落差。
normdiff() { grep -E '^[+-]' | grep -Ev '^(\+\+\+|---)' | LC_ALL=C sort; }

while IFS= read -r B; do
  [ -z "$B" ] && continue
  SAFE="$(safe_key "$B")"
  # MR 查詢抽成可注入的一層，唯一目的是讓判定邏輯能離線回歸測試（test.sh 用
  # stub 餵固定 JSON）。沒有這層，rename／子集比對那幾條修好的判準沒有任何東西
  # 證明它們不會再壞。
  "$MR_QUERY" "$REPO" "$B" > "$OUTDIR/mr/$SAFE.json" 2>"$OUTDIR/mr/$SAFE.err"
  # 用 source_branch 直查，不用 `glab mr list --merged`：後者受 --per-page 上限
  # 影響，打滿時會漏掉更早的 MR，拿它做交集比對會漏刪也會誤判。
  read -r IID STATE SHA <<<"$(python3 - "$OUTDIR/mr/$SAFE.json" <<'PY'
import json,sys
try: mrs = json.load(open(sys.argv[1]))
except Exception: print("- PARSE_FAIL -"); raise SystemExit
if not isinstance(mrs, list) or not mrs: print("- NO_MR -"); raise SystemExit
merged = [m for m in mrs if m.get("state") == "merged" and m.get("merge_commit_sha")]
m = max(merged or mrs, key=lambda x: x["iid"])
print("%s %s %s" % (m["iid"], m["state"], m.get("merge_commit_sha") or "-"))
PY
)"

  TIP=$(git -C "$REPO" rev-parse --verify --quiet "refs/heads/$B")
  # 分支 tip 落在預設主幹的 first-parent 主線上＝這支分支本身就是主幹演化路徑
  # 上的一個狀態。不能只用 merge-base --is-ancestor（見 TRAPS.md）。
  # 用 grep -c 而非 grep -q，避免 git rev-list 收到 SIGPIPE 回非 0。
  ON_MAINLINE=0
  [ -n "$TIP" ] && ON_MAINLINE=$(git -C "$REPO" rev-list --first-parent "$DEFAULT_REF" 2>/dev/null \
                                 | grep -cFx "$TIP" || true)
  if [ "${ON_MAINLINE:-0}" -gt 0 ]; then
    V=SAFE; NOTE="分支 tip 落在 ${DEFAULT_REF} 的 first-parent 主線上"
  elif [ "$STATE" != merged ] || [ "$SHA" = - ]; then
    V=NEEDS_HUMAN; NOTE="MR 狀態=${STATE}，無 merge_commit_sha"
  elif ! git -C "$REPO" merge-base --is-ancestor "$SHA" "$DEFAULT_REF" 2>/dev/null; then
    V=NEEDS_HUMAN; NOTE="merge commit 不在 ${DEFAULT_REF} 歷史內"
  else
    MB=$(git -C "$REPO" merge-base "$B" "$SHA^1" 2>/dev/null)
    if [ -z "$MB" ]; then
      V=NEEDS_HUMAN; NOTE="算不出 merge-base"
    else
      MISSING=""
      while IFS= read -r -d '' F; do
        git -C "$REPO" diff --no-renames "$MB"   "$B"   -- "$F" | normdiff > "$OUTDIR/.a"
        git -C "$REPO" diff --no-renames "$SHA^1" "$SHA" -- "$F" | normdiff > "$OUTDIR/.b"
        if [ -s "$OUTDIR/.a" ] && [ -n "$(comm -23 "$OUTDIR/.a" "$OUTDIR/.b")" ]; then
          if ! git -C "$REPO" diff --quiet "$DEFAULT_REF" "$B" -- "$F" 2>/dev/null; then
            git -C "$REPO" diff --quiet "$B" "$SHA" -- "$F" 2>/dev/null || MISSING="$MISSING $F"
          fi
        fi
      done < <(branch_files "$MB" "$B")
      if [ -n "$MISSING" ]; then V=NEEDS_HUMAN; NOTE="變更未完整出現在 ${DEFAULT_REF}：$MISSING"
      else V=SAFE; NOTE="貢獻已完整進 ${DEFAULT_REF}"; fi
    fi
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$B" "$IID" "$V" "$SHA" "$NOTE" "$TIP" >> "$OUTDIR/verdict.tsv"
done < "$OUTDIR/candidates.txt"

# ---- 3. worktree 佔用訊號 -----------------------------------------------
: > "$OUTDIR/markers.tsv"
if command -v wt >/dev/null 2>&1 && wt list -C "$REPO" --format json > "$OUTDIR/wtlist.json" 2>/dev/null; then
  python3 - "$OUTDIR/wtlist.json" > "$OUTDIR/markers.tsv" <<'PY'
import json,sys
for it in json.load(open(sys.argv[1])).get("items", []):
    wt = it.get("worktree") or {}
    p = wt.get("path")
    if not p: continue
    sym = ((it.get("display") or {}).get("symbols") or "")
    print("%s\t%s" % (p, "🤖" if "🤖" in sym else ("💬" if "💬" in sym else "-")))
PY
fi

git -C "$REPO" worktree list --porcelain \
  | awk '
      /^worktree /{ sub(/^worktree /, ""); wt=$0; next }
      /^branch /{ sub(/^branch /, ""); sub(/^refs\/heads\//, ""); print wt "\t" $0; next }
      /^detached$/{ print wt "\tDETACHED"; next }
    ' > "$OUTDIR/wtmap.tsv"
while IFS=$'\t' read -r WT BR; do
  [ -z "$WT" ] && continue
  CANON_WT="$WT"
  [ -d "$WT" ] && CANON_WT="$(cd "$WT" && pwd -P)"
  [ "$CANON_WT" = "$CANON_REPO" ] && continue
  DIRTY=$(git -C "$WT" status --porcelain=v1 2>/dev/null | awk 'NF{n++} END{print n+0}')
  HOLD=$(lsof +D "$WT" 2>/dev/null | awk 'NR>1{print $1"/"$2}' | sort -u | paste -sd, -)
  MARK=$(awk -F'\t' -v p="$WT" '$1==p{print $2}' "$OUTDIR/markers.tsv" 2>/dev/null); MARK="${MARK:--}"
  RL=$(git -C "$WT" rev-parse --git-path logs/HEAD 2>/dev/null)
  case "$RL" in /*) ;; *) RL="$WT/$RL";; esac
  AGE=$(( NOW - $(mtime "$RL") ))
  INSIDE=no; case "$PWD/" in "$WT"/*) INSIDE=yes;; esac
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$WT" "$BR" "$DIRTY" "${HOLD:--}" "$MARK" "$AGE" "$INSIDE" \
    >> "$OUTDIR/worktrees.tsv"
done < "$OUTDIR/wtmap.tsv"

# ---- 4. 報表與計畫 ---------------------------------------------------------
if [ "$TOTAL" -eq 0 ]; then
  emit '無事可做。\n'
else
  emit '%-52s %-6s %-12s %s\n' 分支 MR 判定 說明
  while IFS=$'\t' read -r B IID V SHA NOTE TIP; do
    emit '%-52s %-6s %-12s %s\n' "$B" "$IID" "$V" "$NOTE"
  done < "$OUTDIR/verdict.tsv"

  emit '\n%-52s %-6s %-5s %-5s %-8s %s\n' worktree 髒檔 標記 樹內 reflog 佔用行程
  while IFS=$'\t' read -r WT BR DIRTY HOLD MARK AGE INSIDE; do
    emit '%-52s %-6s %-5s %-5s %-8s %s\n' "${WT##*/}" "$DIRTY" "$MARK" "$INSIDE" "${AGE}s" "$HOLD"
  done < "$OUTDIR/worktrees.tsv"
fi

# ---- 5. 產生刪除計畫（不執行）-------------------------------------------
{
  cat <<'PLANHDR'
#!/usr/bin/env bash
# 由 audit.sh 產生。人工檢視後自行執行。
# 不用 set -e：worktree remove 被未提交變更擋下是預期結果之一，不該中斷整批。
set -uo pipefail

run() { if "$@"; then printf 'OK   %s\n' "$*"; else printf 'FAIL %s\n' "$*"; fi; }

remove_wt() {
  local R
  if R=$(wt_busy "$1"); then printf 'SKIP worktree %s：%s\n' "$1" "$R"
  elif command -v wt >/dev/null 2>&1; then run wt remove -y --foreground --no-delete-branch -C "$REPO" "$1"
  else run git -C "$REPO" worktree remove "$1"; fi
}

del_branch() {
  local B="$1" EXPECT="$2" NOW R WT
  NOW=$(git -C "$REPO" rev-parse --verify --quiet "refs/heads/$B") \
    || { printf 'SKIP %s：本機分支已不存在\n' "$B"; return; }
  [ "$NOW" = "$EXPECT" ] \
    || { printf 'SKIP %s：tip 已從 %s 移到 %s，稽核結論失效\n' "$B" "${EXPECT:0:9}" "${NOW:0:9}"; return; }
  while IFS= read -r WT; do
    [ -z "$WT" ] && continue
    if R=$(wt_busy "$WT"); then printf 'SKIP %s：worktree %s（%s）\n' "$B" "$WT" "$R"; return; fi
  done < <(git -C "$REPO" worktree list --porcelain \
           | awk -v b="branch refs/heads/$B" '/^worktree /{ sub(/^worktree /, ""); w=$0 } $0==b{ print w }')
  run git -C "$REPO" branch -D "$B"
}
PLANHDR
  printf 'REPO=%q\nACTIVE_WINDOW_SECS=%q\n. %q\n\n' "$REPO" "$ACTIVE_WINDOW_SECS" "$LIB_DIR/occupancy.sh"
  if awk -F'\t' '{print $1}' "$OUTDIR/worktrees.tsv" | while IFS= read -r w; do
       [ -n "$w" ] && [ ! -d "$w" ] && { echo missing; break; }
     done | grep -q missing; then
    printf 'run git -C "$REPO" worktree prune --expire "%s seconds ago"\n\n' "$ACTIVE_WINDOW_SECS"
  fi
  while IFS=$'\t' read -r WT BR DIRTY HOLD MARK AGE INSIDE; do
    awk -F'\t' -v b="$BR" '$1==b && $3=="SAFE"{f=1} END{exit !f}' "$OUTDIR/verdict.tsv" || continue
    if R=$(wt_busy "$WT"); then
      printf '# 稽核時已被擋：%s（%s）\n' "$WT" "$R"
    else
      printf 'remove_wt %q\n' "$WT"
    fi
  done < "$OUTDIR/worktrees.tsv"
  printf '\n'
  while IFS=$'\t' read -r B IID V SHA NOTE TIP; do
    [ "$V" = SAFE ] || { printf '# 跳過分支 %s：%s\n' "$B" "$NOTE"; continue; }
    printf 'del_branch %q %q   # %s%s\n' "$B" "$TIP" "$PR_PREFIX" "$IID"
  done < "$OUTDIR/verdict.tsv"
} > "$OUTDIR/plan.sh"
chmod +x "$OUTDIR/plan.sh"

if [ "$JSON_OUT" -eq 1 ]; then
  python3 - "$REPO" "$FORGE" "$DEFAULT_REF" "$OUTDIR" "$TOTAL" "$TRUNCATED" <<'PY'
import json, os, sys
repo, forge, default_ref, outdir, total, truncated = sys.argv[1:]
verdicts = []
with open(os.path.join(outdir, "verdict.tsv"), encoding="utf-8") as f:
    for line in f:
        line = line.rstrip("\n")
        if not line:
            continue
        b, iid, v, sha, note, tip = line.split("\t")
        verdicts.append({"branch": b, "iid": iid, "verdict": v, "merge_commit_sha": sha, "note": note, "tip": tip})
worktrees = []
with open(os.path.join(outdir, "worktrees.tsv"), encoding="utf-8") as f:
    for line in f:
        line = line.rstrip("\n")
        if not line:
            continue
        wt, br, dirty, hold, mark, age, inside = line.split("\t")
        worktrees.append({"path": wt, "branch": br, "dirty": int(dirty), "hold": hold, "marker": mark, "age_secs": int(age), "inside": inside == "yes"})
print(json.dumps({
    "repo": repo,
    "forge": forge,
    "default_branch": default_ref,
    "outdir": outdir,
    "plan_sh": os.path.join(outdir, "plan.sh"),
    "total_candidates": int(total),
    "truncated": int(truncated),
    "verdicts": verdicts,
    "worktrees": worktrees,
}, ensure_ascii=False, indent=2))
PY
else
  printf '\n刪除計畫（未執行）：%s\n' "$OUTDIR/plan.sh"
fi
