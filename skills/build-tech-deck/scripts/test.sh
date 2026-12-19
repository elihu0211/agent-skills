#!/usr/bin/env bash
# build-tech-deck 測試：範本引擎的 pytest（建置、零折行、白話命名、字數上限表、schema、命令列），
# 加上 scripts/lint.py 入口的正反向煙霧測試。
set -euo pipefail
cd "$(dirname "$0")/.."
skill=$(pwd)
cmp -s "$skill/scripts/host-hooks.json" "$skill/../../host-hooks.json" \
  || { echo "scripts/host-hooks.json 與倉庫根目錄 host-hooks.json 不一致。改根目錄那份後複製過來。" >&2; exit 1; }
TEMPLATE=assets/deck-template
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# 靜態檢查：lint、格式與型別，引擎程式碼不退化；技能的入口腳本（hook、lint）也跑 ruff
(cd "$TEMPLATE" && uvx ruff check . && uvx ruff format --check . && uv run --isolated --with pyright pyright deckstyle)
uvx ruff check --isolated scripts  # 只用 ruff 預設規則，不受本機設定影響

(cd "$TEMPLATE" && uv run --isolated --with pytest --with jsonschema pytest -q)

# 裝進別的專案：宿主專案根的 _quarto.yml 沒有作者、語言也不同，範本的測試只讀範本自帶的設定，照樣要過
installed="$tmp/host/.agents/skills/build-tech-deck/assets"
mkdir -p "$tmp/host/.git" "$installed"
printf 'project:\n  type: book\n  output-dir: _site\nlang: en\n' > "$tmp/host/_quarto.yml"
tar -C assets --exclude=.venv --exclude=__pycache__ --exclude=.pytest_cache --exclude=_output -cf - deck-template \
  | tar -C "$installed" -xf -
(cd "$installed/deck-template" && uv run --isolated --with pytest --with jsonschema pytest -q)

# 假專案：.git 標出專案根，帶範本附的品牌與作者設定
mkdir -p "$tmp/.git" "$tmp/deck"
cp "$TEMPLATE/_brand.yml" "$TEMPLATE/_quarto.yml" "$tmp/"
cp -R "$TEMPLATE/deckstyle/templates/default/." "$tmp/deck/"
uv run --isolated --project "$TEMPLATE" deckstyle build "$tmp/deck" -o "$tmp/ok.pptx"
uv run scripts/lint.py "$tmp/ok.pptx"
uv run scripts/lint.py --help > /dev/null

# 反向：投影片出現程式識別字，lint 入口要以結束碼 1 失敗
uv run --no-project python - "$tmp/deck/deck.yml" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
assert "規則僅存雲端一份" in s, "範本沒有要替換的句子"
p.write_text(s.replace("規則僅存雲端一份", "呼叫 load_data 取得規則"), encoding="utf-8")
PY
uv run --isolated --project "$TEMPLATE" deckstyle build "$tmp/deck" -o "$tmp/bad.pptx" --no-lint
if uv run scripts/lint.py "$tmp/bad.pptx" > /dev/null 2>&1; then
  echo "scripts/lint.py 沒有抓到程式識別字" >&2
  exit 1
fi
echo "ok   scripts/lint.py"

# hook：PostToolUse 通過回 additionalContext、版面違規以 2 結束、不是簡報規格就不動；
# Stop 依 git 找工作樹裡改過的規格，沒過以 2 結束，修好後通過
hp="$tmp/hookproj"
mkdir -p "$hp/deck"
git -C "$hp" init -q
cp "$TEMPLATE/_brand.yml" "$TEMPLATE/_quarto.yml" "$hp/"
cp -R "$TEMPLATE/deckstyle/templates/default/." "$hp/deck/"
payload() { printf '{"tool_input": {"file_path": "%s"}}' "$1"; }
hook() {  # $1：hook 參數；stdin：hook JSON；回傳結束碼存在 rc
  set +e
  CLAUDE_PROJECT_DIR="$hp" uv run "$skill/scripts/hook.py" $1 > "$tmp/hook.out" 2> "$tmp/hook.err"
  rc=$?
  set -e
}
hook "" <<<"$(payload "$hp/deck/deck.yml")"
[ "$rc" -eq 0 ] && grep -q additionalContext "$tmp/hook.out" || { echo "FAIL: hook 應通過並回 additionalContext（$rc）" >&2; exit 1; }
hook "" <<<"$(payload "$hp/_brand.yml")"
[ "$rc" -eq 0 ] && [ ! -s "$tmp/hook.out" ] || { echo "FAIL: 不是簡報規格時 hook 不該有輸出" >&2; exit 1; }
cp "$hp/deck/deck.yml" "$tmp/good-deck.yml"
uv run --no-project python - "$hp/deck/deck.yml" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")
i = s.index("  title:", s.index("slides:")); j = s.index("\n", i)
p.write_text(s[:i] + "  title: " + "一定會折行的超長投影片標題" * 8 + s[j:], encoding="utf-8")
PY
hook "" <<<"$(payload "$hp/deck/deck.yml")"
[ "$rc" -eq 2 ] && grep -q "折行" "$tmp/hook.err" || { echo "FAIL: 標題折行時 hook 應以 2 結束（$rc）" >&2; exit 1; }
hook --stop <<<"{}"
[ "$rc" -eq 2 ] || { echo "FAIL: Stop 應擋下工作樹裡沒過的規格（$rc）" >&2; exit 1; }
cp "$tmp/good-deck.yml" "$hp/deck/deck.yml"
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: 規格修好後 Stop 應通過（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
uv run scripts/hook.py --help > /dev/null
# hook 印的違規清單取自引擎的 `issues`（折行、白話命名、文字互壓一視同仁），不自己逐項格式化而漏掉新檢查
uv run --isolated --project "$TEMPLATE" python - "$skill" <<'PY'
import json, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pptx import Presentation
from pptx.util import Inches

from deckstyle import lint, pipeline

sys.path.insert(0, str(Path(sys.argv[1]) / "scripts"))
import hook

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "o.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for top, text in ((1.0, "第一張卡片的說明文字"), (1.2, "第二張卡片壓上來")):
        slide.shapes.add_textbox(Inches(1), Inches(top), Inches(4), Inches(0.5)).text_frame.text = text
    prs.save(out)
    result = pipeline.Result(out, 1, overlap=lint.lint_overlap(out))
    assert result.overlap, "測試用的簡報要真的有文字互壓"
    fake = SimpleNamespace(returncode=1, stdout=json.dumps(result.as_dict()), stderr="")
    spec = Path(tmp) / "deck.yml"
    spec.write_text("slides: []\n", encoding="utf-8")
    proj = Path(tmp) / "proj"
    proj.mkdir()
    with mock.patch.object(hook.subprocess, "run", return_value=fake):
        status, msg = hook.check(spec, proj, 30)
    assert status == "fail" and "文字互壓" in msg, (status, msg)
print("ok   hook 轉述引擎的違規清單")
PY
hook "--adapter plain --files $hp/deck/deck.yml" <<<""
[ "$rc" -eq 0 ] || { echo "FAIL: plain adapter 應通過（$rc）" >&2; exit 1; }

# pre-commit 的接法（references/integration.md）：檔名接在 --files 後面，一次多份；壞的那份點名、結束碼 1
cp -R "$hp/deck" "$hp/other"
mv "$hp/other/deck.yml" "$hp/other/talk.yml"
uv run --no-project python - "$hp/other/talk.yml" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")
assert "規則僅存雲端一份" in s, "範本沒有要替換的句子"
p.write_text(s.replace("規則僅存雲端一份", "呼叫 load_data 取得規則"), encoding="utf-8")
PY
cd "$hp"  # pre-commit 在 repo 根執行，給相對路徑
hook "--adapter plain --files deck/deck.yml other/talk.yml _brand.yml" <<<""
cd "$skill"
[ "$rc" -eq 1 ] && grep -q "talk.yml 建置" "$tmp/hook.err" && ! grep -q "deck.yml 建置" "$tmp/hook.err" \
  || { echo "FAIL: 多份規格應逐份檢查、只點名沒過的那份（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/other"

# 不是專案的簡報不檢查：技能更新會改到技能自己的範例規格，點開頭的目錄（如 .agents/skills/）裡的也略過；
# 用一份一建置就會失敗的規格證明它沒被建置（略過時 plain 不印任何東西）
mkdir -p "$hp/.agents/skills/demo"
printf 'slides:\n- title: 範例\n  blocks:\n  - block: no-such-block\n' > "$hp/.agents/skills/demo/deck.yml"
hook "--adapter plain --files $hp/.agents/skills/demo/deck.yml $skill/$TEMPLATE/deckstyle/templates/default/deck.yml" <<<""
[ "$rc" -eq 0 ] && [ ! -s "$tmp/hook.out" ] && [ ! -s "$tmp/hook.err" ] \
  || { echo "FAIL: 技能目錄與 .agents/ 裡的規格不該檢查（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: Stop 不該檢查 .agents/ 裡的規格（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/.agents"

# 依賴 deckstyle 的專案沒有 uv.lock：--frozen 會讓 uv 以結束碼 1 報錯，hook 要先擋下、回報環境問題（結束碼 2）
mkdir -p "$hp/talks"
printf '[project]\nname = "talks"\nversion = "0"\nrequires-python = ">=3.11"\ndependencies = ["deckstyle"]\n\n[tool.uv.sources]\ndeckstyle = { path = "%s" }\n' \
  "$skill/$TEMPLATE" > "$hp/talks/pyproject.toml"
cp "$tmp/good-deck.yml" "$hp/talks/deck.yml"
hook "--adapter plain --files $hp/talks/deck.yml" <<<""
[ "$rc" -eq 2 ] && grep -q "uv.lock" "$tmp/hook.err" \
  || { echo "FAIL: 專案沒有 uv.lock 應回報環境問題（$rc）：$(cat "$tmp/hook.out" "$tmp/hook.err")" >&2; exit 1; }
rm -r "$hp/talks"

# 宣告 facts 的規格不快取：供值函式在簡報目錄之外改了，Stop 也要重建
mkdir -p "$hp/scripts"
printf 'def values():\n    return {}\n' > "$hp/scripts/values.py"
printf 'facts: ../scripts/values.py:values\n' | cat - "$tmp/good-deck.yml" > "$hp/deck/deck.yml"
hook --stop <<<"{}"
[ "$rc" -eq 0 ] || { echo "FAIL: facts 規格應通過（$rc）：$(cat "$tmp/hook.err")" >&2; exit 1; }
printf 'def values():\n    return {"unused": "1"}\n' > "$hp/scripts/values.py"
hook --stop <<<"{}"
[ "$rc" -eq 2 ] && grep -q "unused" "$tmp/hook.err" \
  || { echo "FAIL: facts 的供值函式改壞了，Stop 應重建並擋下（$rc）" >&2; exit 1; }
uv run --no-project python - "$skill" "$tmp" <<'PY'
import json, os, shlex, shutil, subprocess, sys
from pathlib import Path

skill, tmp = Path(sys.argv[1]), Path(sys.argv[2])
hook = skill / "scripts" / "hook.py"


def run(root: Path, *, home: Path | None = None, cwd: Path | None = None, args: list[str] | None = None):
    env = os.environ.copy()
    if home is not None:
        env["HOME"] = str(home)
    cmd = [sys.executable, str(hook if home is None else home / ".agents/skills/build-tech-deck/scripts/hook.py")]
    cmd += args if args is not None else ["--install", "--root", str(root)]
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)


def fail(msg: str) -> None:
    sys.stderr.write(msg + "\n")
    raise SystemExit(1)


fresh = tmp / "install-fresh"
fresh.mkdir()
first = run(fresh)
if first.returncode != 0:
    fail(first.stderr)
want = {".claude/settings.json", ".grok/hooks/build-tech-deck.json", ".gemini/settings.json", ".pre-commit-config.yaml"}
if set(first.stdout.split()) != want:
    fail(f"第一次應寫入四份，實際 {first.stdout!r} {first.stderr!r}")
before = {p.relative_to(fresh).as_posix(): p.read_bytes() for p in fresh.rglob("*") if p.is_file()}
second = run(fresh)
if second.returncode != 0 or second.stdout.strip():
    fail(f"第二次應安靜成功：{second.returncode} {second.stdout!r} {second.stderr!r}")
after = {p.relative_to(fresh).as_posix(): p.read_bytes() for p in fresh.rglob("*") if p.is_file()}
if before != after:
    fail("第二次不該改檔")

claude = json.loads((fresh / ".claude/settings.json").read_text())
post = claude["hooks"]["PostToolUse"][0]["hooks"][0]
stop = claude["hooks"]["Stop"][0]["hooks"][0]["command"]
rules = [h["if"] for h in claude["hooks"]["PostToolUse"][0]["hooks"]]
want_rules = [f"{t}(//**/*.{x})" for x in ("yml", "yaml") for t in ("Edit", "Write")]
if rules != want_rules or "--stop" in post["command"].split() or "CLAUDE_PROJECT_DIR" not in post["command"]:
    fail(f"Claude 編輯 hook 不對：{post}")
if "--adapter claude --stop" not in stop:
    fail(f"Claude 收尾 hook 不對：{stop}")
grok = json.loads((fresh / ".grok/hooks/build-tech-deck.json").read_text())
grok_post = grok["hooks"]["PostToolUse"][0]["hooks"][0]
grok_stop = grok["hooks"]["Stop"][0]["hooks"][0]["command"]
if "CLAUDE_PROJECT_DIR" not in grok_post["command"] or "--adapter claude" not in grok_post["command"]:
    fail(f"Grok Build 編輯 hook 不對：{grok_post}")
if "--adapter claude --stop" not in grok_stop:
    fail(f"Grok Build 收尾 hook 不對：{grok_stop}")
gemini = json.loads((fresh / ".gemini/settings.json").read_text())
if gemini["hooks"]["AfterTool"][0]["matcher"] != "write_file|replace":
    fail(f"Gemini hook 不對：{gemini}")
pre = (fresh / ".pre-commit-config.yaml").read_text()
if "id: deckstyle" not in pre or "--adapter plain --files" not in pre or not pre.startswith("repos:\n"):
    fail(f"pre-commit 不對：{pre}")

oldif = tmp / "install-edit-only"
(oldif / ".claude").mkdir(parents=True)
old_hook = {"type": "command", "command": 'uv run --quiet "$CLAUDE_PROJECT_DIR"/.agents/skills/build-tech-deck/scripts/hook.py --adapter claude', "if": "Edit(**/*.yml)", "timeout": 42}
(oldif / ".claude/settings.json").write_text(json.dumps({"hooks": {"PostToolUse": [{"matcher": "Edit|Write|MultiEdit", "hooks": [old_hook]}]}}), encoding="utf-8")
upgraded = run(oldif)
if upgraded.returncode != 0:
    fail(upgraded.stderr)
fixed = json.loads((oldif / ".claude/settings.json").read_text())["hooks"]["PostToolUse"][0]["hooks"]
if [h["if"] for h in fixed] != want_rules or {(h["timeout"], h["command"]) for h in fixed} != {(42, old_hook["command"])}:
    fail(f"舊的 Edit 單一規則沒有補齊：{fixed}")

merge = tmp / "install-merge"
(merge / ".claude").mkdir(parents=True)
kept = {
    "$schema": "https://example.com/s.json",
    "hooks": {
        "PostToolUse": [
            {
                "matcher": "Edit|Write|MultiEdit",
                "hooks": [{"type": "command", "command": "echo keep-me", "statusMessage": "留著"}],
            }
        ],
        "Stop": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": 'uv run --quiet "$CLAUDE_PROJECT_DIR"/.agents/skills/build-tech-deck/scripts/hook.py --adapter claude --stop',
                        "timeout": 600,
                        "statusMessage": "留著",
                    }
                ]
            }
        ],
    },
}
(merge / ".claude/settings.json").write_text(json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
(merge / ".pre-commit-config.yaml").write_text("# 註解\nrepos:\n  - repo: local\n    hooks:\n      - id: ruff\n        entry: ruff\n", encoding="utf-8")
merged = run(merge)
if merged.returncode != 0:
    fail(merged.stderr)
if ".claude/settings.json" not in merged.stdout.split() or ".pre-commit-config.yaml" not in merged.stdout.split():
    fail(f"合併應寫入既有檔：{merged.stdout!r}")
data = json.loads((merge / ".claude/settings.json").read_text())
hooks = data["hooks"]["PostToolUse"][0]["hooks"]
if data["$schema"] != kept["$schema"] or hooks[0]["command"] != "echo keep-me" or hooks[0]["statusMessage"] != "留著":
    fail(f"既有 Claude hook 被改掉：{data}")
if len(hooks) != 5 or any("build-tech-deck/scripts/hook.py" not in h["command"] for h in hooks[1:]) or [h["if"] for h in hooks[1:]] != want_rules:
    fail(f"沒有補上編輯 hook：{hooks}")
stopped = data["hooks"]["Stop"][0]["hooks"]
if len(stopped) != 1 or stopped[0].get("statusMessage") != "留著":
    fail(f"已接上的收尾 hook 被改掉：{stopped}")
pre = (merge / ".pre-commit-config.yaml").read_text()
if not pre.startswith("# 註解\nrepos:\n") or "id: ruff" not in pre or pre.index("id: deckstyle") > pre.index("id: ruff"):
    fail(f"pre-commit 既有內容沒留住：{pre}")

bad = tmp / "install-bad"
(bad / ".claude").mkdir(parents=True)
(bad / ".claude/settings.json").write_text("{", encoding="utf-8")
failed = run(bad)
if failed.returncode != 2 or (bad / ".grok/hooks/build-tech-deck.json").exists() or (bad / ".claude/settings.json").read_text() != "{":
    fail(f"壞 JSON 不該寫任何檔：{failed.returncode} {failed.stderr!r}")

weird = tmp / "install-weird"
weird.mkdir()
(weird / ".pre-commit-config.yaml").write_text("repos: [{repo: local}]\n", encoding="utf-8")
refused = run(weird)
if refused.returncode != 2 or (weird / ".claude/settings.json").exists():
    fail(f"repos 不是區塊清單時不該寫其他檔：{refused.returncode} {refused.stderr!r}")

nowhere = tmp / "install-nowhere"
nowhere.mkdir()
missing = run(nowhere, cwd=nowhere, args=["--install"])
if missing.returncode != 2:
    fail(f"沒有 git、沒有 --root 應結束碼 2：{missing.returncode} {missing.stderr!r}")

home = tmp / "install-home"
dest = home / ".agents/skills/build-tech-deck/scripts"
dest.mkdir(parents=True)
shutil.copy(hook, dest / "hook.py")
shutil.copy(skill / "scripts" / "_hook_runtime.py", dest / "_hook_runtime.py")
shutil.copy(skill / "scripts" / "host-hooks.json", dest / "host-hooks.json")
shutil.copy(skill / "host-hook.json", dest.parent / "host-hook.json")
global_root = tmp / "install-global"
global_root.mkdir()
globally = run(global_root, home=home)
if globally.returncode != 0:
    fail(globally.stderr)
home_cmd = json.loads((global_root / ".claude/settings.json").read_text())["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
if '"$HOME"/.agents/skills/build-tech-deck/scripts/hook.py' not in home_cmd or "CLAUDE_PROJECT_DIR" in home_cmd:
    fail(f"家目錄安裝應寫 $HOME：{home_cmd}")


# pre-commit（language: system）以 shlex 拆 entry 後直接執行、不經過 shell，`$HOME` 不會展開：照它的方式實際跑一次
def entry_of(config: Path) -> str:
    line = next(x for x in config.read_text(encoding="utf-8").splitlines() if "build-tech-deck/scripts/hook.py" in x)
    value = line.split("entry:", 1)[1].strip()
    return value[1:-1].replace("''", "'") if value.startswith("'") else value


uv_env = os.environ.copy()
for key, sub in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python")):  # 換 HOME 後沿用本機的 uv 目錄
    uv_env[key] = subprocess.run(["uv", sub, "dir"], capture_output=True, text=True, check=True).stdout.strip()
uv_env["HOME"] = uv_env["USERPROFILE"] = str(home)


def run_entry(config: Path):
    argv = [*shlex.split(entry_of(config)), "--help"]
    return subprocess.run(argv, cwd=config.parent, env=uv_env, capture_output=True, text=True)


ran = run_entry(global_root / ".pre-commit-config.yaml")
if ran.returncode != 0 or "--install" not in ran.stdout:
    fail(f"家目錄安裝的 pre-commit 跑不起來：{ran.returncode} {ran.stderr!r}")
if str(home) in (global_root / ".pre-commit-config.yaml").read_text(encoding="utf-8"):
    fail("pre-commit 設定會進版控，不寫死家目錄路徑")

# 舊版寫出的壞 entry，重跑 --install 換成能跑的；其他行不動
stale = tmp / "install-stale"
stale.mkdir()
old_entry = 'uv run --quiet "$HOME"/.agents/skills/build-tech-deck/scripts/hook.py --adapter plain --files'
(stale / ".pre-commit-config.yaml").write_text(
    f"# 註解\nrepos:\n  - repo: local\n    hooks:\n      - id: deckstyle\n        entry: '{old_entry}'\n", encoding="utf-8"
)
repaired = run(stale, home=home)
if repaired.returncode != 0 or ".pre-commit-config.yaml" not in repaired.stdout.split():
    fail(f"舊的 pre-commit entry 應改寫：{repaired.returncode} {repaired.stdout!r} {repaired.stderr!r}")
text = (stale / ".pre-commit-config.yaml").read_text(encoding="utf-8")
if old_entry in text or not text.startswith("# 註解\n") or text.count("id: deckstyle") != 1:
    fail(f"舊的 pre-commit entry 改寫結果不對：{text}")
if run_entry(stale / ".pre-commit-config.yaml").returncode != 0:
    fail("改寫後的 pre-commit entry 仍跑不起來")
again = run(stale, home=home)
if ".pre-commit-config.yaml" in again.stdout.split():
    fail("改寫後再跑不該再改")
print("ok   hook --install")
PY

echo "ok   scripts/hook.py"
