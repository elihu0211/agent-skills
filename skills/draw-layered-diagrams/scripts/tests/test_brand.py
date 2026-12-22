"""品牌：往上找到專案根為止（_brand.yml 或 _brand/_brand.yml），沒有就用技能附的備用品牌；色族由基準色換算、
字色對面板至少 4.5:1；缺色族或缺必要色票以 brand 擋下；改品牌讓 PNG 過期，Stop hook 會驗整個專案。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import _brand_common as bc
import brand
from conftest import EXAMPLES, SCRIPTS, run_draw, write_spec
from design import DESIGN

MIX = DESIGN.color

PROJECT_BRAND = """\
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
    orange: "#CC4400"
typography:
  base: {family: "Body Sans, Body CJK"}
  headings: "Head Serif"
"""


def _project(tmp_path):
    proj = tmp_path / "outer" / "proj"
    (proj / "docs" / "figs").mkdir(parents=True)
    subprocess.run(["git", "-C", str(proj), "init", "-q"], check=True)
    shutil.copy(EXAMPLES / "lakehouse-bands.yml", proj / "docs" / "figs" / "d.yml")
    # 專案根之外的品牌不算數
    (tmp_path / "outer" / "_brand.yml").write_text('color:\n  palette: {ink: "#000000"}\n', encoding="utf-8")
    return proj


def test_fallback_then_project_brand(capsys, tmp_path):
    proj = _project(tmp_path)
    spec = proj / "docs" / "figs" / "d.yml"
    assert run_draw(capsys, spec, "--check", "--svg", tmp_path / "fallback.svg")[0] == 0
    svg = (tmp_path / "fallback.svg").read_text(encoding="utf-8")
    assert "#1D5FC4" in svg and "'Source Sans 3','Noto Sans CJK TC',sans-serif" in svg
    (proj / "_brand.yml").write_text(PROJECT_BRAND, encoding="utf-8")
    assert run_draw(capsys, spec, "--check", "--svg", tmp_path / "proj.svg")[0] == 0
    svg = (tmp_path / "proj.svg").read_text(encoding="utf-8")
    assert "font-family=\"'Body Sans','Body CJK',sans-serif\"" in svg, "內文字型組"
    assert "font-family=\"'Head Serif',sans-serif\"" in svg, "標題字型組"
    assert "#0B2440" in svg and "#1B2433" not in svg, "要用專案的 blue-text，不能混到備用品牌"


def test_family_derivation():
    pal = {"white": "#FFFFFF", "ink": "#101010", "yellow": "#FFD400", "blue": "#123456", "blue-lite": "#E0E8F0"}
    y = brand.derive(pal, "yellow")
    assert y.panel == bc.mix_srgb("#FFD400", "#FFFFFF", MIX.panel) and y.fill == bc.mix_srgb(y.panel, "#FFFFFF", MIX.fill)
    assert y.border == bc.mix_srgb("#FFD400", "#FFFFFF", MIX.border) and y.line == bc.mix_srgb("#FFD400", "#FFFFFF", MIX.line)
    assert y.text != "#FFD400" and bc.contrast_ratio(y.text, y.panel) >= MIX.text_contrast, "淺色基準色的字要往 ink 加深"
    b = brand.derive(pal, "blue")
    assert b.panel == "#E0E8F0" and b.text == "#123456", "有 -lite 就當面板；夠深的基準色直接當字色"


def test_missing_family_and_required_swatches(capsys, tmp_path):
    proj = _project(tmp_path)
    (proj / "_brand.yml").write_text(PROJECT_BRAND, encoding="utf-8")
    purple = proj / "docs" / "figs" / "purple.yml"
    purple.write_text("title: 缺色族\nbands:\n  - {color: purple, name: 一層, boxes: [[甲]]}\n"
                      "  - {color: gray, name: 二層, boxes: [[乙]]}\n", encoding="utf-8")
    rc, (record,), _ = run_draw(capsys, purple, "--check", "--json")
    assert rc == 1 and [(i["rule"], i["where"]) for i in record["issues"]] == [("brand", "bands[1].color")]
    assert "補上 purple" in record["issues"][0]["message"]
    alt = tmp_path / "alt"
    (alt / "_brand").mkdir(parents=True)
    (alt / "x").mkdir()
    subprocess.run(["git", "-C", str(alt), "init", "-q"], check=True)
    (alt / "_brand" / "_brand.yml").write_text('color:\n  palette: {slate: "#505A66", white: "#FFFFFF"}\n', encoding="utf-8")
    shutil.copy(EXAMPLES / "lakehouse-bands.yml", alt / "x" / "d.yml")
    rc, (record,), _ = run_draw(capsys, alt / "x" / "d.yml", "--check", "--json")
    assert rc == 1 and record["issues"][0]["rule"] == "brand" and "ink（" in record["issues"][0]["message"]


def test_brand_change_makes_png_stale(capsys, monkeypatch, tmp_path, fake_chrome):
    proj = _project(tmp_path)
    (proj / "_brand.yml").write_text(PROJECT_BRAND, encoding="utf-8")
    monkeypatch.setenv("CHROME_PATH", str(fake_chrome))
    assert run_draw(capsys, proj / "docs" / "figs" / "d.yml")[0] == 0
    assert run_draw(capsys, "--check", "--verify-png", proj)[0] == 0
    subprocess.run(["git", "-C", str(proj), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(proj), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
                   check=True)
    (proj / "_brand.yml").write_text(PROJECT_BRAND.replace("#00AA55", "#008844").replace("#123456", "#224466"),
                                     encoding="utf-8")
    assert run_draw(capsys, "--check", "--verify-png", proj)[0] == 1
    done = subprocess.run([sys.executable, str(SCRIPTS / "hook.py"), "--stop"], input="{}", capture_output=True,
                          text=True, encoding="utf-8", env={**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}, check=False)
    assert done.returncode == 2 and "d.yml" in done.stderr


def test_slate_mute_is_derived_when_missing(tmp_path):
    theme = brand.parse({"color": {"palette": {"ink": "#101010", "slate": "#505A66", "white": "#FFFFFF"}}}, tmp_path)
    assert theme.mute == bc.mix_srgb("#505A66", "#FFFFFF", MIX.mute)


AMBER_ONLY = """\
color:
  palette: {ink: "#101010", slate: "#505A66", white: "#FFFFFF", blue: "#123456", amber: "#D97706"}
"""


def test_adjacent_bands_must_differ(capsys, tmp_path):
    """相鄰層同色分不出層界：品牌只有 amber 時 yellow 與 orange 同色，以 brand 擋下並點名要補的色票；同色族以 layout 擋下。"""
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    (tmp_path / "_brand.yml").write_text(AMBER_ONLY, encoding="utf-8")
    spec = "title: 撞色\nbands:\n  - {color: yellow, name: 一層, boxes: [[甲]]}\n  - {color: %s, name: 二層, boxes: [[乙]]}\n"
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "a.yml", spec % "orange"), "--check", "--json")
    (issue,) = record["issues"]
    assert rc == 1 and (issue["rule"], issue["where"]) == ("brand", "bands[2].color")
    assert 'yellow: "#RRGGBB"' in issue["message"] and 'orange: "#RRGGBB"' in issue["message"]
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "b.yml", spec % "yellow"), "--check", "--json")
    assert rc == 1 and [(i["rule"], i["where"]) for i in record["issues"]] == [("layout", "bands[2].color")]
    assert run_draw(capsys, write_spec(tmp_path / "c.yml", spec % "blue"), "--check")[0] == 0
