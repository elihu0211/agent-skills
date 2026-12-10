#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$DIR/check.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 1. --help 與 python3 零依賴執行
python3 "$SCRIPT" --help >/dev/null
python3 "$DIR/hook.py" --help >/dev/null

# 2. 合規畫布（含群組、file 卡片、text 卡片、充裕間距與邊線標籤）應通過
mkdir -p "$TMP/vault/.obsidian" "$TMP/vault/notes"
printf '# A\n' >"$TMP/vault/notes/a.md"
printf '# B\n' >"$TMP/vault/notes/b.md"

cat >"$TMP/vault/good.canvas" <<'EOF'
{
  "nodes": [
    {"id": "1000000000000001", "type": "group", "x": 0, "y": 80, "width": 980, "height": 340, "color": "6", "label": "核心群組"},
    {"id": "1000000000000002", "type": "file", "file": "notes/a.md", "x": 40, "y": 160, "width": 320, "height": 140},
    {"id": "1000000000000003", "type": "file", "file": "notes/b.md", "x": 600, "y": 160, "width": 320, "height": 140},
    {"id": "1000000000000004", "type": "text", "x": 40, "y": 540, "width": 320, "height": 120, "text": "補充說明"}
  ],
  "edges": [
    {"id": "2000000000000001", "fromNode": "1000000000000002", "fromSide": "right", "toNode": "1000000000000003", "toSide": "left", "label": "資料流"},
    {"id": "2000000000000002", "fromNode": "1000000000000001", "fromSide": "bottom", "toNode": "1000000000000004", "toSide": "top", "label": "補充"}
  ]
}
EOF

uv run "$SCRIPT" "$TMP/vault/good.canvas" | grep -q "^OK："

# 3. 構造全部結構與幾何違規，確認每條規則都被抓到
cat >"$TMP/vault/bad_json.canvas" <<'EOF'
{ "nodes": [
EOF
set +e
python3 "$SCRIPT" "$TMP/vault/bad_json.canvas" >"$TMP/bad_json.out"
rc=$?
set -e
[ "$rc" -eq 1 ] && grep -q "\[invalid-json\]" "$TMP/bad_json.out" || { echo "FAIL: invalid-json ($rc)" >&2; exit 1; }

cat >"$TMP/vault/bad_geo.canvas" <<'EOF'
{
  "nodes": [
    {"id": "aaaa000000000001", "type": "group", "x": 0, "y": 100, "width": 800, "height": 400, "label": "群組一"},
    {"id": "aaaa000000000002", "type": "group", "x": 790, "y": 100, "width": 300, "height": 300, "label": "群組二"},
    {"id": "aaaa000000000003", "type": "text", "x": 20, "y": 120, "width": 220, "height": 100, "text": "高卡"},
    {"id": "aaaa000000000004", "type": "file", "file": "notes/missing.md", "x": 20, "y": 230, "width": 220, "height": 100},
    {"id": "aaaa000000000005", "type": "text", "x": 300, "y": 180, "width": 180, "height": 100, "text": "中間阻擋"},
    {"id": "aaaa000000000006", "type": "text", "x": 540, "y": 180, "width": 220, "height": 100, "text": "終點"},
    {"id": "aaaa000000000007", "type": "text", "x": 540, "y": 310, "width": 220, "height": 100, "text": "並列近卡"},
    {"id": "aaaa000000000008", "type": "text", "x": 20, "y": 120, "width": 0, "height": 50, "text": "壞寬度"}
  ],
  "edges": [
    {"id": "bbbb000000000001", "fromNode": "aaaa000000000003", "fromSide": "right", "toNode": "aaaa000000000006", "toSide": "left", "label": "穿越標籤"},
    {"id": "bbbb000000000002", "fromNode": "aaaa000000000006", "fromSide": "bottom", "toNode": "aaaa000000000007", "toSide": "top", "label": "太近標籤一"},
    {"id": "bbbb000000000003", "fromNode": "aaaa000000000006", "fromSide": "bottom", "toNode": "aaaa000000000007", "toSide": "top", "label": "太近標籤二"},
    {"id": "bbbb000000000004", "fromNode": "aaaa000000000006", "fromSide": "right", "toNode": "nonexistent000001", "toSide": "left"}
  ]
}
EOF

set +e
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --json >"$TMP/bad_geo.json"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: bad_geo should exit 1 ($rc)" >&2; exit 1; }

python3 - "$TMP/bad_geo.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
rules = {f["rule"] for f in data["findings"]}
expected = {
    "schema-error",
    "broken-edge",
    "missing-file",
    "node-overlap",
    "group-overlap",
    "group-containment",
    "edge-through-node",
    "label-on-node",
    "label-on-label",
}
missing = expected - rules
assert not missing, f"missing rules: {missing}; got: {sorted(rules)}"
assert data["ok"] is False and data["count"] == len(data["findings"])
assert all(set(f) == {"rule", "file", "line", "message"} for f in data["findings"])
assert data["files_checked"] == 1 and data["nodes_checked"] == 7 and data["edges_checked"] == 3
print("All 9 non-json rules verified:", sorted(rules))
PY

# 3b. label-wider-than-gap：標籤比兩端節點間走廊寬時應被抓到，拉寬走廊後通過
cat >"$TMP/vault/narrow_label.canvas" <<'EOF'
{
  "nodes": [
    {"id": "cccc000000000001", "type": "text", "x": 0, "y": 0, "width": 200, "height": 100, "text": "左"},
    {"id": "cccc000000000002", "type": "text", "x": 300, "y": 0, "width": 200, "height": 100, "text": "右"}
  ],
  "edges": [
    {"id": "dddd000000000001", "fromNode": "cccc000000000001", "fromSide": "right", "toNode": "cccc000000000002", "toSide": "left", "label": "輸出帶座標文字與信心分數"}
  ]
}
EOF
set +e
python3 "$SCRIPT" "$TMP/vault/narrow_label.canvas" --json >"$TMP/narrow.json"
rc=$?
set -e
[ "$rc" -eq 1 ] && grep -q "label-wider-than-gap" "$TMP/narrow.json" || { echo "FAIL: label-wider-than-gap ($rc)" >&2; exit 1; }
sed 's/"x": 300/"x": 700/' "$TMP/vault/narrow_label.canvas" >"$TMP/vault/wide_label.canvas"
python3 "$SCRIPT" "$TMP/vault/wide_label.canvas" | grep -q "^OK："

# --no-file-check 應略過 missing-file
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --no-file-check --json >"$TMP/nofc.json" || true
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert "missing-file" not in {f["rule"] for f in d["findings"]}' "$TMP/nofc.json"

# --limit 截斷文字輸出，--limit 0 顯示全部
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --limit 1 >"$TMP/limit.out" || true
[ "$(grep -c "bad_geo.canvas" "$TMP/limit.out")" -eq 1 ] && grep -q "另有 .* 筆（--limit 0 顯示全部）" "$TMP/limit.out"
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --limit 0 >"$TMP/all.out" || true
[ "$(grep -c "bad_geo.canvas" "$TMP/all.out")" -gt 1 ]

# 4. 不存在路徑為用法錯誤（結束碼 2）；目錄跳過 .obsidian
set +e
python3 "$SCRIPT" "$TMP/nope.canvas" >/dev/null 2>"$TMP/missing.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "找不到路徑" "$TMP/missing.err"

cp "$TMP/vault/bad_geo.canvas" "$TMP/vault/.obsidian/ignored.canvas"
python3 "$SCRIPT" "$TMP/vault" --limit 0 >"$TMP/walk.out" || true
! grep -q "ignored.canvas" "$TMP/walk.out"

# 5. 跨宿主 hook.py（Claude / plain）
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/good.canvas" | python3 "$DIR/hook.py" --adapter claude | grep -q additionalContext
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/notes/a.md" | python3 "$DIR/hook.py" --adapter claude >"$TMP/hook_md.out" && [ ! -s "$TMP/hook_md.out" ]
set +e
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/bad_geo.canvas" | python3 "$DIR/hook.py" --adapter claude >/dev/null 2>"$TMP/hook.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "node-overlap" "$TMP/hook.err"

echo "guard-obsidian-canvas tests passed"
