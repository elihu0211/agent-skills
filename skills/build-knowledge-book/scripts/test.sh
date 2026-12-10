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

# 4. check-orders：為第一章補上一節並於章入口索引引用，應通過；再測異常情境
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

echo "build-knowledge-book tests passed"
