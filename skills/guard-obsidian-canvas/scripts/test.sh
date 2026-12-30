#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$DIR/check.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Git Bash 的 /tmp/… 寫進 stdin 的 JSON 後原生 Python 讀不到，Windows 改用 C:/… 形式
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) TMP="$(cygpath -m "$TMP")" ;; esac
# Windows 的 python3 常是 Microsoft Store 空殼，跑不起來時改用 uv 的直譯器
python3 -c '' >/dev/null 2>&1 || python3() { uv run --quiet --no-project python "$@"; }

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

python3 -X utf8 - "$TMP/bad_geo.json" <<'PY'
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

# 3b. 幾何模型：SKILL.md〈怎麼畫才不會壓疊〉的間距都通過、再近到哪裡會擋下；標籤、選邊與縮放照 Obsidian 的畫法
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 - "$DIR" "$TMP" <<'PY'
import json, re, sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import check

canvas = Path(sys.argv[2], "geo.canvas")


def node(nid, kind, x, y, w=300, h=120):
    extra = {"text": {"text": nid}, "file": {"file": "a.md"}, "link": {"url": "https://example.org"}, "group": {"label": nid}}
    return {"id": nid, "type": kind, "x": x, "y": y, "width": w, "height": h, **extra[kind]}


def run(nodes, *edges, **geometry):
    canvas.write_text(json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False), encoding="utf-8")
    return check.check_canvas_file(canvas, check_files=False, geometry=check.Geometry.at(**geometry))


def rules(nodes, edge=None, **geometry):
    edges = [{"id": "e", "fromNode": nodes[0]["id"], "toNode": nodes[1]["id"], **edge}] if edge is not None else []
    return {f.rule for f in run(nodes, *edges, **geometry).findings}


def stacked(kind, gap, upper="text"):
    return [node("a", upper, 0, 0), node("b", kind, 0, 120 + gap)]


def side_by_side(gap):
    return [node("a", "text", 0, 0), node("b", "text", 300 + gap, 0)]


def in_group(kind, top=80, side=20):
    return [node("g", "group", 0, 0, 340, 400), node("a", kind, side, top)]


# 建議的間距、會擋下的最大間距、規則。標籤那幾列的建議含留白，壓到超過估計誤差（label_slack）才擋
layouts = [
    (60, 59, "node-overlap", lambda gap: (stacked("file", gap),)),
    (60, 59, "node-overlap", lambda gap: (stacked("link", gap),)),
    (20, 19, "node-overlap", lambda gap: (stacked("text", gap),)),
    (20, 19, "node-overlap", lambda gap: (side_by_side(gap),)),
    (80, 67, "group-containment", lambda gap: (in_group("file", top=gap),)),
    (40, 27, "group-containment", lambda gap: (in_group("text", top=gap),)),
    (20, 19, "group-containment", lambda gap: (in_group("text", side=gap),)),
    (80, 78, "group-overlap", lambda gap: (stacked("group", gap, upper="group"),)),
    (180, 153, "label-wider-than-gap", lambda gap: (side_by_side(gap), {"label": "資料流向"})),
    (260, 221, "label-wider-than-gap", lambda gap: (side_by_side(gap), {"label": "每日同步資料"})),
    (180, 142, "label-on-node", lambda gap: (stacked("file", gap), {"label": "補充"})),
    (100, 62, "label-on-node", lambda gap: (stacked("text", gap), {"label": "補充"})),
    (220, 180, "label-on-node", lambda gap: (stacked("group", gap, upper="group"), {"label": "補充"})),
]
for advised, blocked, rule, build in layouts:
    assert rules(*build(advised)) == rules(*build(blocked + 1)) == set(), (advised, rule, rules(*build(blocked + 1)))
    assert rules(*build(blocked)) == {rule}, (blocked, rule, rules(*build(blocked)))
advice = Path(sys.argv[1]).parent.joinpath("SKILL.md").read_text(encoding="utf-8").split("| 位置 | 間距 |")[1].split("\n\n")[0]
assert {int(n) for n in re.findall(r"(\d+) px", advice)} == {row[0] for row in layouts}, "SKILL.md 的間距要和這裡一致"

# 訊息裡的距離就是剛好夠的距離：照著拉開會過，少 1px 就不會
moved = {"左右": "x", "上下": "y"}
for edge, x, y in [
    ({"label": "每日同步資料"}, 420, 0),
    ({"label": "依 user_id 分流寫入"}, 400, 0),  # 上下錯開比較近，仍要建議沿連線的方向
    ({"label": "每日同步資料"}, 0, 190),
    ({"label": "每日同步資料", "fromSide": "right", "toSide": "top"}, 250, 200),
    (None, 100, 125),
]:
    a, b = node("a", "text", 0, 0), node("b", "file", x, y)
    found = run([a, b], *([{"id": "e", "fromNode": "a", "toNode": "b", **edge}] if edge else [])).findings
    assert len(found) == 1, found
    way, need = re.search(r"(左右|上下)至少再拉開 (\d+)px", found[0].message).groups()
    assert y or way == "左右", found[0].message
    for extra, clean in ((int(need), True), (int(need) - 1, False)):
        spread = {**b, moved[way]: b[moved[way]] + extra}
        assert (rules([a, spread], edge) == set()) is clean, (found[0].message, extra)
through = [node("a", "text", 0, 0), node("b", "text", 900, 0), node("c", "text", 450, 20)]
message = run(through, {"id": "e", "fromNode": "a", "toNode": "b"}).findings[0].message
way, need = re.search(r"往(上|下|左|右)移 (\d+)px", message).groups()
through[2]["y"] += int(need) * {"上": -1, "下": 1}[way]
assert not run(through, {"id": "e", "fromNode": "a", "toNode": "b"}).findings, message

# 連線從框外接到群組：標籤蓋住框線就算；連到框內的卡片時，框裡放標籤是正常的
beside = lambda gap, kind="group": [node("甲", kind, 0, 0, 400, 400), node("乙", "group", 400 + gap, 0, 400, 400)]
for kind in ("group", "text"):
    found = run(beside(60, kind), {"id": "e", "fromNode": "甲", "toNode": "乙", "label": "每日同步資料"}).findings
    assert [f.rule for f in found] == ["label-wider-than-gap"] and "「甲」、「乙」" in found[0].message, found
    need = int(re.search(r"左右至少再拉開 (\d+)px", found[0].message)[1])
    assert not rules(beside(60 + need, kind), {"label": "每日同步資料"}) and rules(beside(59 + need, kind), {"label": "每日同步資料"})
inner = [node("甲", "group", 0, 0, 900, 400), node("乙", "text", 580, 140)]
assert not rules(inner, {"label": "每日同步資料", "fromSide": "left", "toSide": "left"})
outer = [node("甲", "group", 0, 0, 1000, 400), node("乙", "group", 60, 100, 300, 200)]
assert not rules(outer, {"label": "每日同步資料", "fromSide": "right", "toSide": "right"})

# 重疊在估計誤差（1px）以內不算，超過才算
wide = check.Geometry.at().label_size("每日同步資料")[0]
for gap, clean in ((wide - 2, True), (wide - 2.1, False)):
    assert (rules(side_by_side(gap), {"label": "每日同步資料"}) == set()) is clean, gap

# 標籤遠離兩端時，水平距離再短也不算
far = [node("a", "text", 0, 0), node("b", "text", 200, 800)]
assert not rules(far, {"label": "補充說明", "fromSide": "right", "toSide": "left"})

# 兩端左右交疊、上下錯開：中間沒有走廊可比，算壓到端點，並建議較省的方向
crossed = [node("a", "text", 0, 0), node("b", "text", 300 - round(wide), 140)]
found = run(crossed, {"id": "e", "fromNode": "a", "toNode": "b", "label": "每日同步資料", "fromSide": "right", "toSide": "left"}).findings
assert [f.rule for f in found] == ["label-on-node"] and "上下至少再拉開" in found[0].message, found
crossed[1]["y"] += int(re.search(r"再拉開 (\d+)px", found[0].message)[1])
assert not rules(crossed, {"label": "每日同步資料", "fromSide": "right", "toSide": "left"})

# 一對二的分岔：標籤高 64px，兩個中點差不到這個高度就重疊
def fork(step, extra=0):
    nodes = [node("a", "text", 0, 0), node("b", "text", 700, -step, h=60), node("c", "text", 700, step + extra, h=60)]
    return run(nodes, *({"id": f"e{n}", "fromNode": "a", "toNode": n, "label": "同步資料", "fromSide": "right", "toSide": "left"} for n in "bc"))


assert not fork(70).findings and [f.rule for f in fork(60).findings] == ["label-on-label"]
need = int(re.search(r"只移一端的節點要移 (\d+)px", fork(60).findings[0].message)[1])
assert not fork(60, need).findings and fork(60, need - 2).findings

# 大畫布：預設比例下通過，全覽時群組標題才壓到的，另外提示、不算錯誤
wide = [node("甲", "group", 0, 0, 340, 200), node("乙", "group", 0, 280, 340, 200), node("遠", "text", 7700, 0)]
report = run(wide)
assert not report.findings and "另有 1 處" in report.note and "--zoom 0.16" in report.note, report
assert [f.rule for f in run(wide, zoom=0.16).findings] == ["group-overlap"] and run(wide, zoom=0.16).note is None
assert run(wide[:2]).note is None

# 放大到 100% 時標題與標籤占的畫布較少；直接指定的高度蓋過換算值
assert rules(stacked("file", 45)) and not rules(stacked("file", 45), zoom=1)
assert not rules(stacked("file", 40), file_title=20)
# 縮到 Obsidian 不畫檔名的比例，檔名就不占位置
assert check.Geometry.at(0.3).file_title == 0 < check.Geometry.at(0.31).file_title

# 標籤長過上限才換行；字串裡的換行照算
actual = check.Geometry.at(1)
short, long = actual.label_size("字" * 16), actual.label_size("字" * 17)
assert short[1] < long[1] and long[0] == check.OBSIDIAN["label_max_width"]
assert actual.label_size("一\n二")[1] == long[1]
# 英數寬度：app.css 與 macOS 系統字型在瀏覽器量到的值，差在一成以內
for text, measured in {"REST API 呼叫": 139, "依 user_id 分流": 146, "publish event": 129, "illicit filter": 95, "mm ww mm": 118}.items():
    assert abs(actual.label_size(text)[0] - measured) <= measured * 0.1, (text, actual.label_size(text))

# 沒寫 side 時看方位與自己的長寬比：寬卡片右下方的節點從下緣接出，不是從右側
wide = node("a", "text", 0, 0, 800, 100)
assert check._auto_side(wide, node("b", "text", 700, 300, 100, 100)) == "bottom"
assert check._auto_side(wide, node("b", "text", 1200, 0, 100, 100)) == "right"
# 遠距離的連線彎度有上限
sides, controls = {"fromSide": "right", "toSide": "right"}, None
*_, controls = check._route(sides, node("a", "text", 0, 0), node("b", "text", 3000, 0))
assert max(x for x, _ in controls) == 3300 + check.OBSIDIAN["edge_offset"] + check.OBSIDIAN["edge_handle"][1]
print("geometry OK")
PY

# 型別不對的欄位是 schema-error，不是當掉
printf '{"nodes":[{"id":"a","type":["text"],"x":0,"y":0,"width":9,"height":9},{"id":"b","type":"text","text":"","x":0,"y":0,"width":9,"height":9}],"edges":[{"id":"e","fromNode":"b","toNode":"b","toSide":["top"]}]}' >"$TMP/types.canvas"
python3 "$SCRIPT" "$TMP/types.canvas" >"$TMP/types.out" || true
[ "$(grep -c "\[schema-error\]" "$TMP/types.out")" -eq 2 ] || { echo "FAIL: wrong field types should be schema errors" >&2; cat "$TMP/types.out" >&2; exit 1; }

# --no-file-check 應略過 missing-file
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --no-file-check --json >"$TMP/nofc.json" || true
python3 -X utf8 -c 'import json, sys; d = json.load(open(sys.argv[1], encoding="utf-8")); assert "missing-file" not in {f["rule"] for f in d["findings"]}' "$TMP/nofc.json"

# --limit 截斷文字輸出，--limit 0 顯示全部
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --limit 1 >"$TMP/limit.out" || true
[ "$(grep -c "bad_geo.canvas" "$TMP/limit.out")" -eq 1 ]
grep -q "另有 .* 筆（--limit 0 顯示全部）" "$TMP/limit.out"
python3 "$SCRIPT" "$TMP/vault/bad_geo.canvas" --limit 0 >"$TMP/all.out" || true
[ "$(grep -c "bad_geo.canvas" "$TMP/all.out")" -gt 1 ]

# 4. 不存在路徑為用法錯誤（結束碼 2）；目錄跳過 .obsidian
set +e
python3 "$SCRIPT" "$TMP/nope.canvas" >/dev/null 2>"$TMP/missing.err"
rc=$?
set -e
[ "$rc" -eq 2 ]
grep -q "找不到路徑" "$TMP/missing.err"

cp "$TMP/vault/bad_geo.canvas" "$TMP/vault/.obsidian/ignored.canvas"
python3 "$SCRIPT" "$TMP/vault" --limit 0 >"$TMP/walk.out" || true
if grep -q "ignored.canvas" "$TMP/walk.out"; then exit 1; fi

# 5. 跨宿主 hook.py（Claude / plain）
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/good.canvas" | python3 "$DIR/hook.py" --adapter claude | grep -q additionalContext
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/notes/a.md" | python3 "$DIR/hook.py" --adapter claude >"$TMP/hook_md.out" && [ ! -s "$TMP/hook_md.out" ]
set +e
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/vault/bad_geo.canvas" | python3 "$DIR/hook.py" --adapter claude >/dev/null 2>"$TMP/hook.err"
rc=$?
set -e
[ "$rc" -eq 2 ]
grep -q "node-overlap" "$TMP/hook.err"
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
