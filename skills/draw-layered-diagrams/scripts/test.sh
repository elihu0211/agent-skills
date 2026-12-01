#!/usr/bin/env bash
# draw-layered-diagrams 測試：--help、每個範例 --check 通過、目錄與多檔的規格探索與結束碼、PNG 內容指紋、溢字與規格錯誤以結束碼 1 擋下並回報規則、
# 畫布寬自動放寬、版面由引擎算的鍵與 @ 寫了就擋下、節點圖的自動版面（中段、回路、接點、標籤、留白、長標題斷行）放得乾淨、
# 版面守門逐條擋得下、交叉畫跳線弧、--json 可解析、--svg 是合法 XML；有 Chrome 時另驗 PNG 尺寸為畫布兩倍，沒有就略過這一段；
# 品牌的搜尋、備用品牌、色族換算與缺色票擋下、改品牌讓 PNG 過期；瀏覽器搜尋（含模擬的 Windows）、字型掃描與 --doctor。
set -euo pipefail
cd "$(dirname "$0")/.."
DRAW=scripts/draw.py
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

uvx ruff check scripts
uv run "$DRAW" --help > /dev/null

# 1. 範例規格都要通過
for spec in assets/examples/*.yml; do
  uv run "$DRAW" "$spec" --check > /dev/null
done

# 2. 溢字：四個方塊平分一欄，標題長到畫布放到最寬也放不下，要以 overflow 擋下
cat > "$tmp/overflow.yml" <<'EOF'
title: 溢字測試
bands:
  - color: blue
    name: 一層
    boxes:
      - [這個方塊的標題故意寫得非常非常非常非常非常非常長，長到畫布放到最寬也一定放不下]
      - [短]
      - [短]
      - [短]
EOF
if uv run "$DRAW" "$tmp/overflow.yml" --check --json > "$tmp/overflow.json"; then
  echo "FAIL: overflow.yml 應被擋下" >&2
  exit 1
fi

# 畫布寬：放寬到放得下為止；規格寫了 width 就以 schema 擋下，舊規格不會照寫死的寬度畫
sed 's/這個方塊.*放不下/這個方塊的標題比預設寬度能放的長一些/' "$tmp/overflow.yml" > "$tmp/wide.yml"
uv run "$DRAW" "$tmp/wide.yml" --check --json > "$tmp/wide.json" || { echo "FAIL: wide.yml 應自動放寬後通過" >&2; exit 1; }
printf 'width: 2000\n' | cat - "$tmp/wide.yml" > "$tmp/narrow.yml"
if uv run "$DRAW" "$tmp/narrow.yml" --check --json > "$tmp/narrow.json"; then
  echo "FAIL: 寫了 width 應被擋下" >&2
  exit 1
fi
python3 - "$tmp/wide.json" "$tmp/narrow.json" <<'PY'
import json, sys
w, _ = json.load(open(sys.argv[1], encoding="utf-8"))["size"]
assert 2000 < w <= 3000 and w % 100 == 0, w
issues = json.load(open(sys.argv[2], encoding="utf-8"))["issues"]
assert [(i["rule"], i["where"], i["message"]) for i in issues] == [("schema", "width", "畫布寬由引擎算，刪掉 width")], issues
print("auto width OK:", w)
PY

# 3. 規格錯誤：不認得的色票、cells 格數不符、最後一層放說明框、方塊超過三行
cat > "$tmp/schema.yml" <<'EOF'
title: 規格錯誤測試
columns:
  - {title: 甲}
  - {title: 乙}
bands:
  - color: pink
    name: 一層
    cells:
      - - [甲一]
  - color: gray
    name: 二層
    cells:
      - - [一, 二, 三, 四]
      - - [乙二]
    bridge: 最後一層不能有說明框
EOF
if uv run "$DRAW" "$tmp/schema.yml" --check --json > "$tmp/schema.json"; then
  echo "FAIL: schema.yml 應被擋下" >&2
  exit 1
fi

python3 - "$tmp/overflow.json" "$tmp/schema.json" <<'PY'
import json, sys
overflow = json.load(open(sys.argv[1], encoding="utf-8"))
schema = json.load(open(sys.argv[2], encoding="utf-8"))
assert not overflow["ok"] and {i["rule"] for i in overflow["issues"]} == {"overflow"}, overflow
wheres = {i["where"] for i in schema["issues"]}
assert not schema["ok"] and {i["rule"] for i in schema["issues"]} == {"schema"}, schema
for expected in ("bands[1].color", "bands[1].cells", "bands[2].cells[1][1]", "bands[2].bridge"):
    assert expected in wheres, (expected, sorted(wheres))
print("JSON check OK:", len(schema["issues"]), "schema issues")
PY

# 4. 節點圖模式的規格錯誤與版面守門：每個案例只壞一件事，回報的規則與訊息要對得上
python3 - "$tmp" <<'PY'
"""寫出故意弄壞的節點圖規格；cases.tsv 記每個檔案應回報的規則與訊息片段。"""
import json, sys
from pathlib import Path

tmp = Path(sys.argv[1])
def spec(nodes, edges=(), **band):
    return {"title": "守門測試", "bands": [{"color": "blue", "name": "一層", "rows": nodes, **band}], "edges": list(edges)}
def node(i, col, span=6, **extra):
    return {"id": i, "at": [col, span], "text": [i], **extra}

row = [node("a", 1), node("b", 16), node("c", 31)]
two_rows = [[node("a", 1)], [node("b", 31)]]
def two_bands(**edge):
    bands = [{"color": c, "name": n, "rows": [[node(i, 1)]]} for c, n, i in (("blue", "一層", "a"), ("teal", "二層", "b"))]
    return {"title": "守門測試", "bands": bands, "edges": [{"from": "a", "to": "b", "label": "跨層", **edge}]}
def with_rail(body, *edges):
    """層名寫在層內上方、左側一條只跨第一層的側欄。"""
    rail = {"id": "r", "side": "left", "bands": [1, 1], "text": ["欄"]}
    return {**body, "labels": "top", "rails": [rail], "edges": list(edges)}
# 版面由引擎算的鍵：每個都以 schema 擋下，訊息點名那個鍵
computed = {
    "width": {**spec([row]), "width": 2200},
    "pad": spec([row], pad=[24, 24]),
    "row_gap": spec(two_rows, row_gap=90),
    "gap": spec([row], gap=20),
    "title_lines": spec([[node("a", 1, title_lines=1)]]),
    "channel": spec(two_rows, [{"from": "a.bottom@0.3", "to": "b.top@0.3", "channel": 0.5}]),
    "depth": spec([row], [{"from": "a.top", "to": "c.top", "depth": 120}]),
    "label_at": two_bands(label_at=0.5),
    "shift": two_bands(shift=[0, 22]),
}
cases = {
    # 版面：引擎改不了的內容
    "through-node": (spec([row], [{"from": "a", "to": "c"}]), "layout", "穿過或貼到節點 b"),
    "node-overlap": (spec([[node("a", 1, 8), node("b", 8)]]), "layout", "重疊"),
    # 標籤寬到畫布放到最寬也塞不進兩個節點之間
    "label-on-node": (spec([row], [{"from": "a", "to": "b", "label": "這個標籤比兩個節點之間的空隙寬很多很多，放寬畫布也塞不下"}]),
                      "layout", "壓到節點"),
    "short-arrow": (spec([[node("a", 1), node("b", 7.3)]], [{"from": "a", "to": "b"}]), "layout", "線段太短"),
    "twin-edges": (spec(two_rows, [{"from": "a.bottom", "to": "b.top"}, {"from": "b.top", "to": "a.bottom"}]),
                   "layout", "整條疊成一條線"),
    # 第一欄的節點往左繞，最淺的回路也比層名面板與內容區之間的空隙深
    "into-panel": (spec([row], [{"from": "a.left", "to": "c.left"}]), "layout", "左側層名面板"),
    **{f"computed-{key}": (body, "schema", f"由引擎算，刪掉 {key}") for key, body in computed.items()},
    # @ 只決定線從方框的哪一段出發；L 形線的接點、側欄對齊同高的層或節點由引擎算
    "computed-corner-at": (spec(two_rows, [{"from": "a.right@0.3", "to": "b.top"}]), "schema",
                           "L 形線的接點位置由引擎算，刪掉 @0.3"),
    "computed-rail-at": (with_rail(spec([row]), {"from": "r.right@0.4", "to": "a.left"}), "schema",
                         "側欄對齊同高的層或節點由引擎算，刪掉 @0.4"),
    # 規格
    "unknown-node": (spec([row], [{"from": "a", "to": "zz"}]), "schema", "沒有這個節點"),
    "bad-side": (spec([row], [{"from": "a.middle", "to": "b"}]), "schema", "邊只有"),
    "off-grid": (spec([[node("a", 46)]]), "schema", "超出格線"),
    "duplicate-id": (spec([[node("a", 1), node("a", 16)]]), "schema", "id 重複"),
    "bad-accent": (spec([[node("a", 1, accent=3)]]), "schema", "行號"),
    "bad-divider": (spec([[node("a", 1, divider=1)]]), "schema", "分隔線"),
    "bad-fill": (spec([[node("a", 1, fill="blue")]]), "schema", "white, tint"),
    "bad-band-en": (spec([row], en=["一", "二", "三"]), "schema", "2 行清單"),
    # 側欄、層內標題版型、條列面板與大型箭頭
    "bad-labels": ({**spec([row]), "labels": "bottom"}, "schema", "層名面板"),
    "align-without-top": (spec([row], title_align="center"), "schema", "只在 labels: top"),
    "rail-span": ({**spec([row]), "rails": [{"id": "r", "side": "left", "bands": [1, 2], "text": ["欄"]}]},
                  "schema", "起始層, 結束層"),
    "rail-duplicate-id": ({**spec([row]), "rails": [{"id": "a", "side": "left", "bands": [1, 1], "text": ["欄"]}]},
                          "schema", "id 重複"),
    "bad-bullets": (spec([[node("a", 1, bullets=[["重點", "說明", "pink"]])]]), "schema", "1–6 個條目"),
    "block-with-text": (spec([[node("a", 1, block="down")]]), "schema", "不放文字"),
    "bridge-in-graph": (spec([row], bridge="節點圖模式沒有層間說明框"), "schema", "不認得的鍵"),
}
# 對照組：引擎自己走線、放標籤、加大間距與畫布就要通過，守門才不是一律擋下；決定出發段的 @ 照常接受
passes = {
    "pass-between-bands": two_bands(),
    "pass-auto-channels": spec(two_rows, [{"from": "a.bottom@0.3", "to": "b.top@0.3"},
                                          {"from": "a.bottom@0.7", "to": "b.top@0.7"}]),
    "pass-auto-pad": spec([row], [{"from": "a.top", "to": "c.top", "label": "回頭調整"}]),
    "pass-auto-header": {**spec([row]), "labels": "top"},
    "pass-auto-widen": spec([row], [{"from": "a", "to": "b", "label": "這個標籤比兩個節點之間的空隙寬很多很多"}]),
    "pass-auto-corner": spec(two_rows, [{"from": "a.right", "to": "b.top", "label": "轉角"}]),
    "pass-rail-aligned": with_rail(spec([row]), {"from": "r.right", "to": "a.left"}),
    # 側欄接到不同高的節點：沒有同高的對象可對齊，@ 決定從側欄哪一段出發
    "pass-rail-at-elsewhere": with_rail(two_bands(), {"from": "r.right@0.8", "to": "b.left"}),
}
for name, body in passes.items():
    (tmp / f"{name}.yml").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
with open(tmp / "cases.tsv", "w", encoding="utf-8") as index:
    for name, (body, rule, needle) in cases.items():
        (tmp / f"{name}.yml").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        index.write(f"{name}\t{rule}\t{needle}\n")
PY
while IFS=$'\t' read -r name rule needle; do
  if uv run "$DRAW" "$tmp/$name.yml" --check --json > "$tmp/$name.json"; then
    echo "FAIL: $name 應被擋下" >&2
    exit 1
  fi
  python3 - "$tmp/$name.json" "$name" "$rule" "$needle" <<'PY'
import json, sys
path, name, rule, needle = sys.argv[1:]
issues = json.load(open(path, encoding="utf-8"))["issues"]
assert issues and {i["rule"] for i in issues} == {rule}, (name, issues)
assert any(needle in i["message"] for i in issues), (name, needle, issues)
PY
done < "$tmp/cases.tsv"
echo "graph guard cases OK: $(wc -l < "$tmp/cases.tsv" | tr -d ' ')"
for spec in "$tmp"/pass-*.yml; do
  uv run "$DRAW" "$spec" --check > /dev/null || { echo "FAIL: $(basename "$spec") 應通過" >&2; exit 1; }
done

# 引擎走線、放標籤、加大留白時會避開的情形，規格寫不出來；改用引擎擺好的節點，加上刻意放壞的線與標籤，直接驗守門
uv run --with 'pyyaml>=6' python3 - <<'PY'
import sys
sys.path.insert(0, "scripts")
import graph
from graph import Box

def node(i, col):
    return {"id": i, "at": [col, 6], "text": [i]}

def layout(bands, edges=(), **top):
    """照規格擺節點，留白與間距停在預設值、不替放不下的東西加大；回傳模型、版面與每條線的起點走法。"""
    raw = [{"color": c, "name": f"第{k}層", "rows": rows} for k, (c, rows) in enumerate(zip(("blue", "teal"), bands), 1)]
    m, issues = graph.validate({"title": "守門", "bands": raw, "edges": list(edges), **top})
    assert not issues, issues
    m = graph.prepare(m, graph.WIDTH)
    lay = graph.arrange(m, graph.initial_slots(m))
    return m, lay, [graph.route(e, {**lay.boxes, **lay.ports}) for e in m["edges"]]

def guard(m, lay, paths, pills=None):
    pills = pills or [None] * len(paths)
    return [i.message for i in graph.lint(m, lay.boxes, lay.members, paths, pills, lay.panel_right, lay.area, lay.band_frames)]

def expect(name, messages, needle):
    assert any(needle in s for s in messages), (name, needle, messages)

def moved(pill, dx=0, dy=0):
    return Box(pill.x + dx, pill.y + dy, pill.w, pill.h)

# 兩條折線的中段都在兩端正中：橫段疊在一起
m, lay, paths = layout([[[node("a", 1)], [node("b", 31)]]],
                       [{"from": "a.bottom@0.3", "to": "b.top@0.3"}, {"from": "a.bottom@0.7", "to": "b.top@0.7"}])
expect("stacked-lines", guard(m, lay, paths), "疊在一起")

# ㄩ字回路比上留白深：跑出層帶區域
m, lay, paths = layout([[[node("a", 1), node("b", 16), node("c", 31)]]], [{"from": "a.top", "to": "c.top"}])
kind, start, end, info = graph.plan(m["edges"][0], lay.boxes)
expect("leaves-bands", guard(m, lay, [graph.shape(kind, start, end, info, 120)]), "跑出層帶區域")

# 層名寫在層內上方，第一列沒往下讓：層名和節點重疊
m, lay, paths = layout([[[node("a", 1), node("b", 16)]]], labels="top")
expect("header-on-node", guard(m, lay, paths), "重疊")

# 層間標籤往下移到壓住下一層的框線
m, lay, paths = layout([[[node("a", 1)]], [[node("b", 1)]]], [{"from": "a", "to": "b", "label": "跨層"}])
pill = graph.pill_box(m["edges"][0], paths[0])
assert guard(m, lay, paths, [pill]) == [], "放在層間正中的標籤應通過"
expect("label-on-frame", guard(m, lay, paths, [moved(pill, dy=22)]), "層框邊線")

# 相鄰兩節點之間的標籤：離箭尖 40 像素蓋住箭頭，60 像素就讓得開
m, lay, paths = layout([[[node("a", 1), node("b", 10)]]], [{"from": "a", "to": "b", "label": "到達"}])
tip = paths[0][-1]
w, h = graph.pill_size(m["edges"][0])
at_tip = Box(tip[0] - w / 2, tip[1] - h / 2, w, h)
expect("label-on-arrowhead", guard(m, lay, paths, [moved(at_tip, dx=-40)]), "蓋住自己的箭頭")
assert guard(m, lay, paths, [moved(at_tip, dx=-60)]) == [], "讓開箭頭的標籤應通過"
print("graph guard geometry OK")
PY

# 群組框內距要容得下最長的箭頭：從外面接到成員時，箭頭和框線之間還看得到線身
uv run --with 'pyyaml>=6' python3 -c '
import sys
sys.path.insert(0, "scripts")
import graph
longest = max(head for _, head, _ in graph.WEIGHTS.values())
assert graph.GROUP_PAD >= longest + 8, (graph.GROUP_PAD, longest)
'

# 自動版面回歸：多條帶標籤的跨層折線搶同一個層間距、首層上方與末層下方的ㄩ字回路、群組、層內置中標題、
# 長標題與長說明（要斷行、要放寬畫布），全部不寫版面數字也要通過，而且畫布寬與標題斷行照預期
cat > "$tmp/auto.yml" <<'EOF'
title: 自動版面回歸
labels: top
bands:
  - color: blue
    name: 計畫層（層名置中）
    title_align: center
    rows:
      - - {id: a, at: [1, 8], text: [主生產排程, 依訂單與預測排出最終產品的數量、交期與優先順序]}
        - {id: b, at: [13, 6], text: [物料需求規劃、淨需求計算與計畫訂單發放, 展開用量算淨需求]}
        - {id: c, at: [25, 8], text: [產能檢查, 檢核關鍵資源負荷]}
        - {id: d, at: [37, 8], text: [發布, 下達指令]}
  - color: yellow
    name: 指令層
    rows:
      - - {id: p, at: [2, 8], text: [採購單, 對外]}
        - {id: q, at: [13, 8], text: [出貨單, 揀貨]}
        - {id: r, at: [25, 8], text: [製令, 對內]}
    groups: [{id: g, title: 對外與出貨, wraps: [p, q]}]
  - color: green
    name: 現場層
    rows:
      - - {id: x, at: [1, 20], text: [倉儲, 收料與庫存]}
        - {id: y, at: [25, 20], text: [製造執行, 派工與追蹤]}
edges:
  - {from: a.top, to: c.top, label: 確定訂單直接進排程}
  - {from: b.bottom, to: p.top, label: 計畫訂單發放（外購）}
  - {from: p.top@0.8, to: b.bottom@0.2, style: dashed, label: 預定接收量}
  - {from: c.bottom, to: r.top, label: [製令下達, 連同途程]}
  - {from: d.left, to: c.right}
  - {from: r.bottom, to: y.top, weight: thick, label: 工單}
  - {from: q.bottom, to: x.top, label: 揀貨指示}
  - {from: y.bottom, to: x.bottom, label: 完工入庫}
EOF
uv run "$DRAW" "$tmp/auto.yml" --check --json --svg "$tmp/auto.svg" > "$tmp/auto.json" \
  || { cat "$tmp/auto.json" >&2; echo "FAIL: 自動版面回歸規格應通過" >&2; exit 1; }
python3 - "$tmp/auto.json" "$tmp/auto.svg" <<'PY'
import json, sys
w, _ = json.load(open(sys.argv[1], encoding="utf-8"))["size"]
svg = open(sys.argv[2], encoding="utf-8").read()
assert w > 2200, ("長說明要讓畫布放寬", w)
assert ">物料需求規劃、</text>" in svg and ">淨需求計算與計畫訂單發放</text>" in svg, "長標題要斷在標點後"
print("auto layout OK:", w)
PY

# 5. 交叉的線畫跳線弧；從同一點分岔的線不算交叉
uv run "$DRAW" assets/examples/order-fulfilment-graph.yml --check --svg "$tmp/graph.svg" > /dev/null
grep -q "A9,9 0 0" "$tmp/graph.svg" || { echo "FAIL: 範例裡的交叉沒有畫跳線弧" >&2; exit 1; }
python3 -c "import sys, xml.etree.ElementTree as ET; ET.parse(sys.argv[1])" "$tmp/graph.svg"

# 6. --svg 是合法 XML
uv run "$DRAW" assets/examples/three-tier-web.yml --check --svg "$tmp/web.svg" > /dev/null
python3 -c "import sys, xml.etree.ElementTree as ET; ET.parse(sys.argv[1])" "$tmp/web.svg"

# 7. 目錄與多檔：遞迴找出規格（含寫壞的），略過別的 YAML、隱藏目錄與 node_modules；結束碼取最大
repo="$tmp/repo"
mkdir -p "$repo/docs/sub" "$repo/.agents" "$repo/node_modules"
cp assets/examples/three-tier-web.yml "$repo/docs/ok.yml"
cp assets/examples/osi-bms-iiot.yml "$repo/docs/sub/ok-too.yaml"
printf 'title: 壞色票\nbands:\n  - {color: pink, name: 一層, boxes: [[甲]]}\n' > "$repo/docs/sub/bad.yml"
printf 'title: 語法錯誤\nbands:\n  - {color: blue\n' > "$repo/docs/broken.yml"
printf 'slides:\n  - title: 簡報規格不是分層圖\n' > "$repo/docs/deck.yml"
printf 'name: {{ 樣板 }}: x\n' > "$repo/docs/template.yml"
cp "$repo/docs/sub/bad.yml" "$repo/.agents/hidden.yml"
cp "$repo/docs/sub/bad.yml" "$repo/node_modules/vendored.yml"
set +e
uv run "$DRAW" --check --json "$repo" > "$tmp/dir.jsonl"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: 目錄裡有壞規格應以 1 結束，實得 $rc" >&2; exit 1; }
python3 - "$tmp/dir.jsonl" "$repo" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[2])
got = {str(Path(r["spec"]).relative_to(root)): r["ok"]
       for r in map(json.loads, open(sys.argv[1], encoding="utf-8"))}
want = {"docs/ok.yml": True, "docs/sub/ok-too.yaml": True, "docs/sub/bad.yml": False, "docs/broken.yml": False}
assert got == want, got
print("directory check OK:", len(got), "specs")
PY
rm "$repo/docs/sub/bad.yml" "$repo/docs/broken.yml"
uv run "$DRAW" --check "$repo" > /dev/null || { echo "FAIL: 只剩好規格的目錄應通過" >&2; exit 1; }
mkdir "$tmp/empty"
uv run "$DRAW" --check "$tmp/empty" 2> "$tmp/empty.err" || { echo "FAIL: 沒有規格的目錄應以 0 結束" >&2; exit 1; }
grep -q "沒有找到分層圖規格" "$tmp/empty.err" || { echo "FAIL: 沒有規格時要提示" >&2; exit 1; }
for case in "-o $tmp/x.png $repo" "--check $repo/docs/ok.yml $tmp/nope.yml"; do
  set +e
  # shellcheck disable=SC2086
  uv run "$DRAW" $case > /dev/null 2>&1
  rc=$?
  set -e
  [ "$rc" -eq 2 ] || { echo "FAIL: draw.py $case 應以 2 結束，實得 $rc" >&2; exit 1; }
done

# 8. PNG 內容指紋：用假的 Chrome 走完整個流程，沒有 Chrome 的機器也驗得到
cat > "$tmp/fake-chrome" <<'PY'
#!/usr/bin/env python3
# 把一張 1×1 PNG 寫到 --screenshot 指定的位置
import struct, sys, zlib
def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
out = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--screenshot="))
head = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
body = chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"\0\xff\xff\xff")) + chunk(b"IEND", b"")
open(out, "wb").write(b"\x89PNG\r\n\x1a\n" + body)
PY
chmod +x "$tmp/fake-chrome"
fresh="$tmp/fresh"
mkdir "$fresh"
cp assets/examples/three-tier-web.yml "$fresh/d.yml"

expect_stale() {  # $1：訊息要含的字
  set +e
  uv run "$DRAW" --check --verify-png --json "$fresh" > "$tmp/stale.json"
  rc=$?
  set -e
  [ "$rc" -eq 1 ] || { echo "FAIL: 應以 PNG 過期擋下（$1），實得結束碼 $rc" >&2; exit 1; }
  python3 - "$tmp/stale.json" "$1" <<'PY'
import json, sys
issues = json.load(open(sys.argv[1], encoding="utf-8"))["issues"]
assert [i["rule"] for i in issues] == ["png"] and sys.argv[2] in issues[0]["message"], (sys.argv[2], issues)
PY
}

expect_stale "沒有這張 PNG"
# 指紋要跨行程重現：畫的時候與比對的時候用不同的雜湊種子
PYTHONHASHSEED=1 CHROME_PATH="$tmp/fake-chrome" uv run "$DRAW" "$fresh" > /dev/null
PYTHONHASHSEED=2 uv run "$DRAW" --check --verify-png "$fresh" > /dev/null || { echo "FAIL: 剛畫好的 PNG 應是最新" >&2; exit 1; }
cp "$fresh/d.png" "$tmp/good.png"

# Chrome 回 0 卻沒寫出圖：要失敗，舊 PNG 原封不動（不能蓋上新指紋）
sed 's/^title: .*/title: 改過的標題/' assets/examples/three-tier-web.yml > "$fresh/d.yml"
set +e
CHROME_PATH=true uv run "$DRAW" "$fresh/d.yml" > /dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 2 ] || { echo "FAIL: 沒截到圖應以 2 結束，實得 $rc" >&2; exit 1; }
cmp -s "$fresh/d.png" "$tmp/good.png" || { echo "FAIL: 沒截到圖時舊 PNG 被改寫" >&2; exit 1; }

# 改了規格沒重畫：守門擋下；單純的 --check 照樣通過（改規格途中要能用）
expect_stale "不是由目前的規格與引擎畫出"
uv run "$DRAW" --check "$fresh" > /dev/null || { echo "FAIL: 不加 --verify-png 時不該看 PNG" >&2; exit 1; }

"$tmp/fake-chrome" "--screenshot=$fresh/d.png"
expect_stale "沒有內容指紋"
echo "not a png" > "$fresh/d.png"
expect_stale "不是 PNG"

set +e
uv run "$DRAW" --verify-png "$fresh" > /dev/null 2>&1
rc=$?
set -e
[ "$rc" -eq 2 ] || { echo "FAIL: --verify-png 沒配 --check 應以 2 結束，實得 $rc" >&2; exit 1; }
echo "PNG fingerprint check OK"

# 9. 有 Chrome 才驗 PNG：尺寸要是畫布的兩倍
uv run "$DRAW" assets/examples/three-tier-web.yml --check --json > "$tmp/size.json"
set +e
uv run "$DRAW" assets/examples/three-tier-web.yml -o "$tmp/web.png" > /dev/null 2> "$tmp/png.err"
rc=$?
set -e
if [ "$rc" -eq 2 ] && grep -q "找不到 Chrome" "$tmp/png.err"; then
  echo "略過 PNG 檢查：這台機器沒有 Chrome"
elif [ "$rc" -ne 0 ]; then
  cat "$tmp/png.err" >&2
  exit 1
else
  python3 - "$tmp/size.json" "$tmp/web.png" <<'PY'
import json, struct, sys
w, h = json.load(open(sys.argv[1], encoding="utf-8"))["size"]
data = open(sys.argv[2], "rb").read(24)
assert data[:8] == b"\x89PNG\r\n\x1a\n", "不是 PNG"
pw, ph = struct.unpack(">II", data[16:24])
assert (pw, ph) == (w * 2, h * 2), ((pw, ph), (w, h))
print(f"PNG check OK: {pw}x{ph}")
PY
  uv run "$DRAW" assets/examples/three-tier-web.yml --check --verify-png -o "$tmp/web.png" > /dev/null \
    || { echo "FAIL: 真的 Chrome 畫出的 PNG 應帶有效指紋" >&2; exit 1; }
fi


# 9. hook：PostToolUse 重畫 PNG 並回 additionalContext、壞規格以 2 結束、不是分層圖規格就不動；
#    Stop 依 git 找工作樹裡改過的規格，PNG 過期以 2 結束，重畫後通過
HOOK=scripts/hook.py
hp="$tmp/hookproj"
mkdir -p "$hp"
git -C "$hp" init -q
cp assets/examples/three-tier-web.yml "$hp/d.yml"
payload() { printf '{"tool_input": {"file_path": "%s"}}' "$1"; }
hook() {
  set +e
  CLAUDE_PROJECT_DIR="$hp" CHROME_PATH="$tmp/fake-chrome" uv run "$HOOK" $1 > "$tmp/hook.out" 2> "$tmp/hook.err"
  rc=$?
  set -e
}
hook --stop <<<"{}"
[ "$rc" -eq 2 ] && grep -q "PNG" "$tmp/hook.err" || { echo "FAIL: 沒有 PNG 時 Stop 應以 2 結束（$rc）" >&2; exit 1; }
hook "" <<<"$(payload "$hp/d.yml")"
[ "$rc" -eq 0 ] && grep -q additionalContext "$tmp/hook.out" || { echo "FAIL: 預設 PostToolUse 應檢查通過並回 additionalContext（$rc）" >&2; exit 1; }
hook "--render-on-edit" <<<"$(payload "$hp/d.yml")"
[ "$rc" -eq 0 ] && grep -q additionalContext "$tmp/hook.out" && [ -f "$hp/d.png" ] || { echo "FAIL: --render-on-edit 應重畫 PNG 並回 additionalContext（$rc）" >&2; exit 1; }
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: 重畫後 Stop 應通過（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
uv run "$HOOK" --help > /dev/null
hook "--adapter plain --files $hp/d.yml" <<<""
[ "$rc" -eq 0 ] || { echo "FAIL: plain adapter 應通過（$rc）" >&2; exit 1; }
printf 'title: 壞\nbands:\n  - color: nope\n' > "$hp/bad.yml"
hook "" <<<"$(payload "$hp/bad.yml")"
[ "$rc" -eq 2 ] && grep -q "bands\[1\].color" "$tmp/hook.err" || { echo "FAIL: 壞規格 hook 應以 2 結束並寫出位置（$rc）" >&2; exit 1; }
hook "" <<<"$(payload "$hp/.git/config")"
[ "$rc" -eq 0 ] && [ ! -s "$tmp/hook.out" ] || { echo "FAIL: 不是分層圖規格時 hook 不該有輸出" >&2; exit 1; }
echo "ok   scripts/hook.py"

# 10. 品牌：往上找到專案根為止（_brand.yml 或 _brand/_brand.yml），沒有就用技能附的備用品牌；
#     色族由基準色換算、字色對面板至少 4.5:1；缺色族或缺必要色票以 brand 擋下；改品牌讓 PNG 過期，Stop hook 會驗整個專案
bp="$tmp/brandproj"
mkdir -p "$bp/outer/proj/docs/figs"
git -C "$bp/outer/proj" init -q
cp assets/examples/three-tier-web.yml "$bp/outer/proj/docs/figs/d.yml"
# 專案根之外的品牌不算數
printf 'color:\n  palette: {ink: "#000000"}\n' > "$bp/outer/_brand.yml"
uv run "$DRAW" "$bp/outer/proj/docs/figs/d.yml" --check --svg "$tmp/fallback.svg" > /dev/null \
  || { echo "FAIL: 沒有專案品牌時應用備用品牌" >&2; exit 1; }
grep -q "#1D5FC4" "$tmp/fallback.svg" && grep -q "'Source Sans 3','Noto Sans CJK TC',sans-serif" "$tmp/fallback.svg" \
  || { echo "FAIL: 備用品牌的顏色或字型沒用上" >&2; exit 1; }
cat > "$bp/outer/proj/_brand.yml" <<'YML'
color:
  palette:
    ink: "#101010"
    slate: "#505A66"
    slate-mute: "#6A7380"
    white: "#FFFFFF"
    blue: "#123456"
    blue-text: "#0B2440"
    green: "#00AA55"
    yellow: "#FFD400"
typography:
  base: {family: "Body Sans, Body CJK"}
  headings: "Head Serif"
YML
uv run "$DRAW" "$bp/outer/proj/docs/figs/d.yml" --check --svg "$tmp/proj.svg" > /dev/null \
  || { echo "FAIL: 專案品牌應通過" >&2; exit 1; }
uv run --with 'pyyaml>=6' python3 - "$tmp/proj.svg" <<'PY'
import sys
sys.path.insert(0, "scripts")
import brand
svg = open(sys.argv[1], encoding="utf-8").read()
assert "font-family=\"'Body Sans','Body CJK',sans-serif\"" in svg, "內文字型組"
assert "font-family=\"'Head Serif',sans-serif\"" in svg, "標題字型組"
assert "#0B2440" in svg and "#1B2433" not in svg, "要用專案的 blue-text，不能混到備用品牌"
pal = {"white": "#FFFFFF", "ink": "#101010", "yellow": "#FFD400", "blue": "#123456", "blue-lite": "#E0E8F0"}
y = brand.derive(pal, "yellow")
assert y.panel == brand.mix("#FFD400", "#FFFFFF", brand.PANEL) and y.fill == brand.mix(y.panel, "#FFFFFF", brand.FILL)
assert y.border == brand.mix("#FFD400", "#FFFFFF", brand.BORDER) and y.line == brand.mix("#FFD400", "#FFFFFF", brand.LINE)
assert y.text != "#FFD400" and brand.contrast(y.text, y.panel) >= brand.TEXT_CONTRAST, "淺色基準色的字要往 ink 加深"
b = brand.derive(pal, "blue")
assert b.panel == "#E0E8F0" and b.text == "#123456", "有 -lite 就當面板；夠深的基準色直接當字色"
print("brand derivation OK")
PY
# 缺色族：點名要補的色票；缺必要色票：點名名稱與用途
printf 'title: 缺色族\nbands:\n  - {color: purple, name: 一層, boxes: [[甲]]}\n  - {color: gray, name: 二層, boxes: [[乙]]}\n' > "$bp/outer/proj/docs/figs/purple.yml"
if uv run "$DRAW" "$bp/outer/proj/docs/figs/purple.yml" --check --json > "$tmp/purple.json"; then
  echo "FAIL: 品牌沒有 purple 應被擋下" >&2; exit 1
fi
python3 - "$tmp/purple.json" <<'PY'
import json, sys
issues = json.load(open(sys.argv[1], encoding="utf-8"))["issues"]
assert [(i["rule"], i["where"]) for i in issues] == [("brand", "bands[1].color")], issues
assert "補上 purple" in issues[0]["message"], issues
PY
mkdir -p "$bp/alt/_brand" "$bp/alt/x"
git -C "$bp/alt" init -q
printf 'color:\n  palette: {slate: "#505A66", white: "#FFFFFF"}\n' > "$bp/alt/_brand/_brand.yml"
cp assets/examples/three-tier-web.yml "$bp/alt/x/d.yml"
if uv run "$DRAW" "$bp/alt/x/d.yml" --check --json > "$tmp/bad-brand.json"; then
  echo "FAIL: _brand/_brand.yml 缺 ink 應被擋下" >&2; exit 1
fi
grep -q '"rule": "brand"' "$tmp/bad-brand.json" && grep -q "ink（" "$tmp/bad-brand.json" \
  || { echo "FAIL: 缺必要色票要點名" >&2; cat "$tmp/bad-brand.json" >&2; exit 1; }
# 改品牌：舊 PNG 過期；Stop hook 看到品牌改了就驗整個專案
rm "$bp/outer/proj/docs/figs/purple.yml"
CHROME_PATH="$tmp/fake-chrome" uv run "$DRAW" "$bp/outer/proj/docs/figs/d.yml" > /dev/null
uv run "$DRAW" --check --verify-png "$bp/outer/proj" > /dev/null || { echo "FAIL: 剛畫好的 PNG 應是最新" >&2; exit 1; }
git -C "$bp/outer/proj" add -A && git -C "$bp/outer/proj" -c user.name=t -c user.email=t@t commit -qm init
sed -i.bak 's/#00AA55/#008844/' "$bp/outer/proj/_brand.yml" && rm "$bp/outer/proj/_brand.yml.bak"
sed -i.bak 's/#123456/#224466/' "$bp/outer/proj/_brand.yml" && rm "$bp/outer/proj/_brand.yml.bak"
if uv run "$DRAW" --check --verify-png "$bp/outer/proj" > /dev/null 2>&1; then
  echo "FAIL: 改了品牌，舊 PNG 應過期" >&2; exit 1
fi
set +e
CLAUDE_PROJECT_DIR="$bp/outer/proj" uv run "$HOOK" --stop <<<"{}" > /dev/null 2> "$tmp/brand-hook.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "d.yml" "$tmp/brand-hook.err" || { echo "FAIL: 品牌改了 Stop 應驗整個專案（$rc）" >&2; exit 1; }
echo "brand OK"

# 11. 執行環境：瀏覽器依 CHROME_PATH → PATH → 各作業系統的標準位置（以假的 Windows 環境模擬）；--doctor 回報品牌、瀏覽器與字型
mkdir -p "$tmp/host/bin" "$tmp/host/Local/Microsoft/Edge/Application" "$tmp/host/fonts"
cp "$tmp/fake-chrome" "$tmp/host/bin/msedge"
touch "$tmp/host/Local/Microsoft/Edge/Application/msedge.exe"
uv run --with 'pyyaml>=6' --with 'fonttools>=4.50' python3 - "$tmp/host" <<'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, "scripts")
import host
root = Path(sys.argv[1])
os.environ.pop("CHROME_PATH", None)
os.environ["PATH"] = str(root / "bin")
found = host.find_browser()
assert found.path == str(root / "bin" / "msedge") and "PATH" in found.how, found
os.environ["CHROME_PATH"] = "/custom/chrome"
assert host.find_browser().path == "/custom/chrome"
del os.environ["CHROME_PATH"]
os.environ["PATH"] = str(root / "nothing")
host.system = lambda: "windows"
os.environ["LOCALAPPDATA"] = str(root / "Local")
for var in ("ProgramFiles", "ProgramFiles(x86)"):
    os.environ.pop(var, None)
found = host.find_browser()
assert found.path and found.path.endswith("Microsoft/Edge/Application/msedge.exe"), found
os.environ["LOCALAPPDATA"] = str(root / "empty")
missing = host.find_browser()
message = host.browser_error(missing)
assert missing.path is None and "環境變數 CHROME_PATH" in message and "msedge" in message, message
assert "${ProgramFiles}/Google/Chrome/Application/chrome.exe（環境變數沒有設定）" in message, message
# 字型：做一個只有 name 表的假字型，--doctor 的掃描要讀得到它的家族名稱
from fontTools.fontBuilder import FontBuilder
fb = FontBuilder(1000, isTTF=True)
fb.setupGlyphOrder([".notdef"])
fb.setupCharacterMap({})
fb.setupGlyf({".notdef": __import__("fontTools.pens.ttGlyphPen", fromlist=["TTGlyphPen"]).TTGlyphPen(None).glyph()})
fb.setupHorizontalMetrics({".notdef": (500, 0)})
fb.setupHorizontalHeader()
fb.setupNameTable({"familyName": "Doctor Test Sans", "styleName": "Regular"})
fb.setupOS2()
fb.setupPost()
fb.save(root / "fonts" / "DoctorTest.ttf")
host.font_dirs = lambda: [root / "fonts"]
assert host.installed(["Doctor Test Sans", "No Such Font"]) == {"Doctor Test Sans": True, "No Such Font": False}
print("host discovery OK")
PY
mkdir -p "$tmp/doc"
git -C "$tmp/doc" init -q
printf 'color:\n  palette: {ink: "#111111", slate: "#555555", slate-mute: "#666666", white: "#FFFFFF"}\ntypography:\n  base: "No Such Font 9F3A, sans-serif"\n' > "$tmp/doc/_brand.yml"
set +e
CHROME_PATH="$tmp/fake-chrome" uv run "$DRAW" --doctor --json "$tmp/doc" > "$tmp/doctor.json"
rc=$?
set -e
[ "$rc" -eq 1 ] || { echo "FAIL: 字型沒裝時 --doctor 應以 1 結束（$rc）" >&2; exit 1; }
python3 - "$tmp/doctor.json" "$tmp/doc/_brand.yml" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert os.path.samefile(d["brand"], sys.argv[2]) and d["fallback"] is False, d
assert d["fonts"] == {"No Such Font 9F3A": False} and d["browser"], d
assert set(d["absent_families"]) == {"rose", "blue", "purple", "teal", "yellow", "orange", "green"}, d
PY
printf 'color:\n  palette: {ink: "#111111", slate: "#555555", slate-mute: "#666666", white: "#FFFFFF"}\n' > "$tmp/doc/_brand.yml"
CHROME_PATH="$tmp/fake-chrome" uv run "$DRAW" --doctor "$tmp/doc" > /dev/null || { echo "FAIL: 有瀏覽器、品牌沒指名字型時 --doctor 應通過" >&2; exit 1; }
echo "ok   --doctor"
echo "draw-layered-diagrams tests passed"
