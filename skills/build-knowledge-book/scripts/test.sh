#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$DIR/scaffold_book.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 1. --help 與零依賴執行
python3 "$SCRIPT" --help >/dev/null
python3 "$SCRIPT" init-templates --help >/dev/null
python3 "$SCRIPT" scaffold-book --help >/dev/null
python3 "$SCRIPT" check-orders --help >/dev/null

# 2. init-templates：複製 7 套模板且預設不覆蓋既有檔案
TPL_DIR="$TMP/_templates"
uv run "$SCRIPT" init-templates "$TPL_DIR" | grep -q "新增 7 份"
printf 'custom\n' >"$TPL_DIR/concept.md"
python3 "$SCRIPT" init-templates "$TPL_DIR" | grep -q "略過 7 份"
grep -q '^custom$' "$TPL_DIR/concept.md"
python3 "$SCRIPT" init-templates "$TPL_DIR" --force | grep -q "覆寫 7 份"
grep -q '^type: concept' "$TPL_DIR/concept.md"

# 3. scaffold-book：dry-run 與實體建置（含術語章）
BOOK_DIR="$TMP/10 專論/系統設計"
python3 "$SCRIPT" scaffold-book "$BOOK_DIR" --chapters "基礎原理,實作部署" --with-glossary --dry-run | grep -q "系統設計.md"
[ ! -e "$BOOK_DIR/系統設計.md" ]

python3 "$SCRIPT" scaffold-book "$BOOK_DIR" --chapters "基礎原理,實作部署" --with-glossary >/dev/null
[ -f "$BOOK_DIR/系統設計.md" ]
[ -f "$BOOK_DIR/系統設計 基礎原理總覽.md" ]
[ -f "$BOOK_DIR/系統設計 實作部署總覽.md" ]
[ -f "$BOOK_DIR/系統設計 術語.md" ]
grep -q 'file.ext == "md"' "$BOOK_DIR/系統設計.md"
grep -q '系統設計 基礎原理總覽\\|第 1 章' "$BOOK_DIR/系統設計.md"
if grep -q '<主題名> 第一章總覽' "$BOOK_DIR/系統設計.md"; then
  echo "FAIL: moc.md 仍殘留第一章佔位列" >&2
  exit 1
fi

# 4. check-orders 與 check-notes 基本檢查
cat >"$BOOK_DIR/系統設計 基礎原理總覽.md" <<'EOF'
---
type: moc
topics:
  - "[[系統設計]]"
order: 100
status: active
updated: 2026-12-10
---
# 系統設計 基礎原理總覽

回到 [[系統設計]]。

## 筆記索引

- [[核心概念]]
EOF

cat >"$BOOK_DIR/核心概念.md" <<'EOF'
---
type: concept
topics:
  - "[[系統設計 基礎原理總覽]]"
order: 101
status: active
updated: 2026-12-10
---
# 核心概念

回到 [[系統設計 基礎原理總覽]]。
EOF

python3 "$SCRIPT" check-orders "$BOOK_DIR" | grep -q "^OK："

# 重號＋漏章索引＋缺章入口應被抓出並符合 JSON 合約
cat >"$BOOK_DIR/漏索引筆記.md" <<'EOF'
---
type: concept
topics:
  - "[[系統設計 基礎原理總覽]]"
order: 101
---
# 漏索引筆記
EOF

cat >"$BOOK_DIR/缺章入口.md" <<'EOF'
---
type: concept
topics:
  - "[[系統設計]]"
order: 901
---
# 缺章入口
EOF

set +e
python3 "$SCRIPT" check-orders "$BOOK_DIR" --json >"$TMP/orders.json"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: check-orders should exit 1 ($rc)" >&2; exit 1; }

python3 - "$TMP/orders.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
rules = {f["rule"] for f in data["findings"]}
expected = {"duplicate-order", "missing-chapter-index-link", "missing-chapter-opener"}
missing = expected - rules
assert not missing, f"missing rules: {missing}; got: {sorted(rules)}"
assert data["ok"] is False and data["count"] == len(data["findings"])
assert all(set(f) == {"rule", "file", "line", "message"} for f in data["findings"])
print("check-orders JSON OK:", sorted(rules))
PY

# 5. 不存在目錄回結束碼 2
set +e
python3 "$SCRIPT" check-orders "$TMP/not_exist" >/dev/null 2>"$TMP/missing.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "找不到主題目錄" "$TMP/missing.err"

# 6. lint_notes.py 與 check-notes：零誤報正向測試 + 全 12 條規則偵測
LINT="$DIR/lint_notes.py"
HOOK="$DIR/hook.py"
python3 "$LINT" --help >/dev/null
python3 "$HOOK" --help | grep -q -- "--adapter"
python3 "$SCRIPT" check-notes --help >/dev/null

GOOD_DIR="$TMP/good_notes"
mkdir -p "$GOOD_DIR"
cat >"$GOOD_DIR/正常筆記.md" <<'EOF'
---
type: concept
topics:
  - "[[系統設計]]"
order: 101
---
# 正常筆記

回到 [[系統設計]]。正確寫法如**子塊**（child chunk）小、**父塊**（parent chunk）大，公式 $1-\alpha$ 與 ` ```base `、`**不可被誤報**` 與 `A12******89` 都安全。

## 第一節

| 項目 | 說明 |
| :--- | :--- |
| **`stdio`** | [[正常筆記\|別名]] |

```mermaid
---
config:
  look: neo
---
flowchart LR
  A["一"] --> B["二<br/>換行"]
```

圖後緊接這一句文字重述關鍵結論。查證於 2026-12。

### 子小節

（內容完整。）

## 待確認事項

（目前無。）
EOF

python3 "$LINT" "$GOOD_DIR" --all | grep -q "^OK："
python3 "$SCRIPT" check-notes "$GOOD_DIR" --all | grep -q "^OK："
python3 "$HOOK" --adapter plain --check-architecture --check-content --files "$GOOD_DIR/正常筆記.md" | grep -q "通過"

BAD_DIR="$TMP/bad_notes"
mkdir -p "$BAD_DIR"
cat >"$BAD_DIR/破版筆記.md" <<'EOF'
---
type: concept
topics:
  - "[[系統設計]]"
order: 102
---
# 破版筆記

回到 [[<所屬 MOC>]]。這行有**子塊（child chunk）**小跟 A12******89 以及**漏掉結尾星號

### 直接跳到 H3

## **標題不應加粗**

第一行<br/>第二行；本日已修正這段文字。
說明緊貼表格沒有空行：
| 欄位 | 連結 |
| :--- | :--- |
| A | [[目標|未跳脫別名]] |

# 第二個 H1

```mermaid
flowchart LR
  A --> B
```

## 圖後沒寫結論就開新標題
EOF

set +e
python3 "$LINT" "$BAD_DIR" --all --json >"$TMP/lint.json"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: lint_notes should exit 1 ($rc)" >&2; exit 1; }

python3 - "$TMP/lint.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
rules = {f["rule"] for f in data["findings"]}
expected = {
    "leftover-placeholder",
    "cjk-emphasis-delimiter",
    "unbalanced-emphasis",
    "heading-level-skip",
    "bold-in-heading",
    "raw-html-in-prose",
    "changelog-prose",
    "missing-blank-before-table",
    "table-unescaped-pipe",
    "multiple-h1",
    "mermaid-missing-look-neo",
    "mermaid-missing-conclusion",
}
missing = expected - rules
assert not missing, f"missing lint rules: {missing}; got: {sorted(rules)}"
assert data["ok"] is False and data["count"] == len(data["findings"])
assert all(set(f) == {"rule", "file", "line", "message"} for f in data["findings"])
print("lint_notes 12 rules OK:", sorted(rules))
PY

set +e
python3 "$HOOK" --adapter plain --files "$BAD_DIR/破版筆記.md" >"$TMP/hook.out" 2>&1
rc=$?
set -e
[ "$rc" -ne 0 ] || { echo "FAIL: hook should block broken note ($rc)" >&2; exit 1; }
grep -q "cjk-emphasis-delimiter" "$TMP/hook.out"

# 7. shell-block-comment：指令區塊整塊可貼
CMD_DIR="$TMP/cmd_notes"
mkdir -p "$CMD_DIR"
cat >"$CMD_DIR/乾淨.md" <<'EOF'
---
type: guide
topics:
  - "[[系統設計]]"
order: 103
---
# 乾淨

回到 [[系統設計]]。

```bash
brew install ripgrep
echo "a # b" | cat
echo foo#bar
open "https://example.com/#frag"
```

```bash
#!/usr/bin/env bash
# 存成檔案的腳本可以有註解
echo ok
```

```bash
cat <<'X'
# heredoc 內容不算註解
X
```
EOF
cat >"$CMD_DIR/只給Windows.md" <<'EOF'
---
type: guide
topics:
  - "[[系統設計]]"
platforms: [Windows]
order: 104
---
# 只給Windows

回到 [[系統設計]]。

```bash
# 只給 Windows 的筆記不受 zsh 規則約束
echo ok
```
EOF
python3 "$LINT" "$CMD_DIR" --check-commands | grep -q "^OK："

cat >"$CMD_DIR/有註解.md" <<'EOF'
---
type: guide
topics:
  - "[[系統設計]]"
order: 105
---
# 有註解

回到 [[系統設計]]。

```bash
# 先更新
brew update
brew upgrade # 再升級
```
EOF
set +e
python3 "$LINT" "$CMD_DIR" --check-commands --json >"$TMP/cmd.json"
rc=$?
python3 "$LINT" "$CMD_DIR" >"$TMP/cmd_off.out"
rc_off=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: shell-block-comment should exit 1 ($rc)" >&2; exit 1; }
[ "$rc_off" -eq 0 ] || { echo "FAIL: rule must be opt-in ($rc_off)" >&2; exit 1; }
python3 - "$TMP/cmd.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
hits = [(f["file"], f["line"]) for f in data["findings"] if f["rule"] == "shell-block-comment"]
assert hits == [("有註解.md", 12), ("有註解.md", 14)], hits
print("shell-block-comment OK:", hits)
PY

# 8. check-templates：庫內模板只由技能同步，漂移要擋下
DRIFT_DIR="$TMP/drift/_templates"
python3 "$SCRIPT" init-templates "$DRIFT_DIR" >/dev/null
python3 "$SCRIPT" check-templates "$DRIFT_DIR" | grep -q "發現 0 份漂移"
printf '\n多寫一行\n' >>"$DRIFT_DIR/guide.md"
rm "$DRIFT_DIR/postmortem.md"
set +e
python3 "$SCRIPT" check-templates "$DRIFT_DIR" --json >"$TMP/drift.json"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: check-templates should exit 1 ($rc)" >&2; exit 1; }
python3 - "$TMP/drift.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
rules = sorted(f["rule"] for f in data["findings"])
assert rules == ["template-drift", "template-missing"], rules
print("check-templates OK:", rules)
PY

echo "build-knowledge-book tests passed"
