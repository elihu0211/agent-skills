#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$DIR/lint_mermaid.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 1. --help 與 python3 零依賴執行
python3 "$SCRIPT" --help >/dev/null
python3 "$DIR/hook.py" --help >/dev/null

# 2. 合規圖表（含透明 subgraph 與語意邊框、YAML frontmatter）應通過
cat >"$TMP/good.md" <<'EOF'
# Good

```mermaid
---
config:
  look: neo
---
flowchart LR
    subgraph 現場["現場層"]
        A["API"] --> B[("DB")]
    end
    style 現場 fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style A stroke-dasharray: 5 5
```

```mermaid
---
config:
  look: neo
---
sequenceDiagram
    autonumber
    A->>B: 請求
```
EOF

uv run "$SCRIPT" "$TMP/good.md" >/dev/null

# 3. 寫死 theme: base 與字色、未設透明底 subgraph、舊版 init、時序圖 rect 皆應被攔截
cat >"$TMP/bad.md" <<'EOF'
# Bad

```mermaid
%%{init: {'theme': 'base'}}%%
flowchart LR
    subgraph 現場["沒有透明底"]
        A["節點"]:::card
    end
    classDef card fill:#FFFFFF,color:#1E293B
```

```mermaid
---
config:
  theme: base
---
sequenceDiagram
    rect rgb(248, 250, 252)
        A->>B: 呼叫
    end
```
EOF

if uv run "$SCRIPT" "$TMP/bad.md" >/dev/null; then
  echo "FAIL: bad.md should fail lint" >&2
  exit 1
fi

# 4. --json 輸出可解析且含預期規則
uv run "$SCRIPT" "$TMP/bad.md" --json >"$TMP/report.json" || true
uv run python - "$TMP/report.json" <<'PY'
import json, sys
data = json.loads(open(sys.argv[1], encoding="utf-8").read())
rules = {i["rule"] for i in data["issues"]}
expected = {"legacy-init", "hardcoded-theme", "hardcoded-color", "subgraph-fill", "sequence-rect"}
missing = expected - rules
assert not missing, f"missing rules: {missing}"
assert data["blocks_checked"] == 2
print("JSON check OK:", sorted(rules))
PY

# 5. Quarto {mermaid}、classDef + class 透明底、巢狀圍欄忽略、--require-frontmatter 與 hook.py
cat >"$TMP/quarto_and_class.qmd" <<'EOF'
# Quarto + classDef

````markdown
```mermaid
%%{init: {'theme': 'base'}}%%
flowchart LR
    A --> B
```
````

```{mermaid}
---
config:
  look: neo
---
flowchart LR
    subgraph S1["透明類別"]
        A --> B
    end
    classDef clear fill:transparent,stroke:#2563EB,stroke-width:1.5px
    class S1 clear
```
EOF

python3 "$SCRIPT" "$TMP/quarto_and_class.qmd" --require-frontmatter >/dev/null

cat >"$TMP/no_fm.md" <<'EOF'
```mermaid
flowchart LR
    A --> B
```
EOF
if python3 "$SCRIPT" "$TMP/no_fm.md" --require-frontmatter >/dev/null; then
  echo "FAIL: missing frontmatter should fail under --require-frontmatter" >&2
  exit 1
fi

printf '{"tool_input":{"file_path":"%s"}}' "$TMP/quarto_and_class.qmd" | python3 "$DIR/hook.py" --adapter claude --require-frontmatter | grep -q additionalContext
set +e
printf '{"tool_input":{"file_path":"%s"}}' "$TMP/bad.md" | python3 "$DIR/hook.py" --adapter claude >/dev/null 2>"$TMP/hook.err"
rc=$?
set -e
[ "$rc" -eq 2 ] && grep -q "legacy-init" "$TMP/hook.err" || { echo "FAIL: hook should return 2 on bad mermaid ($rc)" >&2; exit 1; }

echo "draw-mermaid-diagrams tests passed"
