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

# 3b. 幾何模型：SKILL.md〈怎麼畫才不會壓疊〉的間距剛好通過、少一格格線就擋下；標籤、選邊與縮放照 Obsidian 的畫法
PYTHONDONTWRITEBYTECODE=1 python3 - "$DIR" "$TMP" <<'PY'
import json, re, sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import check

canvas = Path(sys.argv[2], "geo.canvas")


def node(nid, kind, x, y, w=300, h=120):
    extra = {"text": {"text": nid}, "file": {"file": "a.md"}, "link": {"url": "https://example.org"}, "group": {"label": nid}}
    return {"id": nid, "type": kind, "x": x, "y": y, "width": w, "height": h, **extra[kind]}


def rules(nodes, edge=None, **geometry):
    edges = [{"id": "e", "fromNode": nodes[0]["id"], "toNode": nodes[1]["id"], **edge}] if edge is not None else []
    canvas.write_text(json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False), encoding="utf-8")
    return {f.rule for f in check.check_canvas_file(canvas, check_files=False, geometry=check.Geometry.at(**geometry))[0]}


def stacked(kind, gap, upper="text"):
    return [node("a", upper, 0, 0), node("b", kind, 0, 120 + gap)]


def side_by_side(gap):
    return [node("a", "text", 0, 0), node("b", "text", 300 + gap, 0)]


def in_group(kind, top=80, side=20):
    return [node("g", "group", 0, 0, 340, 400), node("a", kind, side, top)]


grid = 20
recommended = [
    (60, "node-overlap", lambda gap: (stacked("file", gap),)),
    (60, "node-overlap", lambda gap: (stacked("link", gap),)),
    (20, "node-overlap", lambda gap: (stacked("text", gap),)),
    (80, "group-containment", lambda gap: (in_group("file", top=gap),)),
    (40, "group-containment", lambda gap: (in_group("text", top=gap),)),
    (20, "group-containment", lambda gap: (in_group("text", side=gap),)),
    (80, "group-overlap", lambda gap: (stacked("group", gap, upper="group"),)),
    (180, "label-wider-than-gap", lambda gap: (side_by_side(gap), {"label": "資料流向"})),
    (260, "label-wider-than-gap", lambda gap: (side_by_side(gap), {"label": "每日同步資料"})),
    (180, "label-on-node", lambda gap: (stacked("file", gap), {"label": "補充"})),
    (100, "label-on-node", lambda gap: (stacked("text", gap), {"label": "補充"})),
    (220, "label-on-node", lambda gap: (stacked("group", gap, upper="group"), {"label": "補充"})),
]
for gap, rule, build in recommended:
    assert rules(*build(gap)) == set(), (gap, rule, rules(*build(gap)))
    assert rules(*build(gap - grid)) == {rule}, (gap - grid, rule, rules(*build(gap - grid)))
advice = Path(sys.argv[1]).parent.joinpath("SKILL.md").read_text(encoding="utf-8").split("| 位置 | 間距 |")[1].split("\n\n")[0]
assert {int(n) for n in re.findall(r"(\d+) px", advice)} == {gap for gap, _, _ in recommended}, "SKILL.md 的間距要和這裡一致"

# 放大到 100% 時標題與標籤占的畫布較少；直接指定的高度蓋過換算值
assert rules(stacked("file", 45)) and not rules(stacked("file", 45), zoom=1)
assert not rules(stacked("file", 40), file_title=20)

# 標籤長過上限才換行；字串裡的換行照算
actual = check.Geometry.at(1)
short, long = actual.label_size("字" * 16), actual.label_size("字" * 17)
assert short[1] < long[1] and long[0] == check.OBSIDIAN["label_max_width"]
assert actual.label_size("一\n二")[1] == long[1]

# 沒寫 side 時看方位與自己的長寬比：寬卡片右下方的節點從下緣接出，不是從右側
wide = node("a", "text", 0, 0, 800, 100)
assert check._auto_side(wide, node("b", "text", 700, 300, 100, 100)) == "bottom"
assert check._auto_side(wide, node("b", "text", 1200, 0, 100, 100)) == "right"
# 遠距離的連線彎度有上限
curve = check._curve((0, 0), "right", (3000, 0), "right")
assert max(x for x, _ in curve) < 3000 + check.OBSIDIAN["edge_offset"] + check.OBSIDIAN["edge_handle"][1]
print("geometry OK")
PY

# 型別不對的欄位是 schema-error，不是當掉
printf '{"nodes":[{"id":"a","type":["text"],"x":0,"y":0,"width":9,"height":9},{"id":"b","type":"text","text":"","x":0,"y":0,"width":9,"height":9}],"edges":[{"id":"e","fromNode":"b","toNode":"b","toSide":["top"]}]}' >"$TMP/types.canvas"
python3 "$SCRIPT" "$TMP/types.canvas" >"$TMP/types.out" || true
[ "$(grep -c "\[schema-error\]" "$TMP/types.out")" -eq 2 ] || { echo "FAIL: wrong field types should be schema errors" >&2; cat "$TMP/types.out" >&2; exit 1; }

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
# hook 收同樣的幾何覆寫
cat >"$TMP/vault/tight.canvas" <<'EOF'
{"nodes": [
  {"id": "a", "type": "text", "text": "上", "x": 0, "y": 0, "width": 300, "height": 120},
  {"id": "b", "type": "file", "file": "notes/a.md", "x": 0, "y": 165, "width": 300, "height": 120}
], "edges": []}
EOF
hook_tight() { printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/tight.canvas" | python3 "$DIR/hook.py" --adapter claude "$@" >/dev/null 2>&1; }
if hook_tight; then echo "FAIL: hook should block at the default zoom" >&2; exit 1; fi
hook_tight --zoom 1 || { echo "FAIL: hook should accept --zoom" >&2; exit 1; }

echo "guard-obsidian-canvas tests passed"
