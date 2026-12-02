"""PNG 內容指紋：用假的瀏覽器走完整個流程（沒有 Chrome 的機器也驗得到）；有真的瀏覽器時另驗 PNG 尺寸是畫布的兩倍。"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys

import machine
import pytest
from conftest import EXAMPLES, SCRIPTS, run_draw, tiny_png


def _stale(capsys, folder) -> str:
    rc, (record,), _ = run_draw(capsys, "--check", "--verify-png", "--json", folder)
    assert rc == 1 and [i["rule"] for i in record["issues"]] == ["png"]
    return record["issues"][0]["message"]


def test_fingerprint_lifecycle(capsys, monkeypatch, tmp_path, fake_chrome):
    spec = tmp_path / "d.yml"
    shutil.copy(EXAMPLES / "three-tier-web.yml", spec)
    assert "沒有這張 PNG" in _stale(capsys, tmp_path)
    # 指紋要跨行程重現：畫的時候與比對的時候用不同的雜湊種子
    draw_py = SCRIPTS / "draw.py"
    env = {**os.environ, "CHROME_PATH": str(fake_chrome)}
    for seed, args in (("1", [str(tmp_path)]), ("2", ["--check", "--verify-png", str(tmp_path)])):
        done = subprocess.run([sys.executable, str(draw_py), *args], env={**env, "PYTHONHASHSEED": seed},
                              capture_output=True, text=True, encoding="utf-8", check=False)
        assert done.returncode == 0, done.stderr
    good = (tmp_path / "d.png").read_bytes()

    # 瀏覽器回 0 卻沒寫出圖：要失敗，舊 PNG 原封不動（不能蓋上新指紋）
    spec.write_text(spec.read_text(encoding="utf-8").replace("title: ", "title: 改過的", 1), encoding="utf-8")
    monkeypatch.setenv("CHROME_PATH", shutil.which("true"))
    assert run_draw(capsys, spec)[0] == 2
    assert (tmp_path / "d.png").read_bytes() == good

    # 改了規格沒重畫：守門擋下；單純的 --check 照樣通過（改規格途中要能用）
    assert "不是由目前的規格與引擎畫出" in _stale(capsys, tmp_path)
    assert run_draw(capsys, "--check", tmp_path)[0] == 0
    (tmp_path / "d.png").write_bytes(tiny_png())
    assert "沒有內容指紋" in _stale(capsys, tmp_path)
    (tmp_path / "d.png").write_text("not a png", encoding="utf-8")
    assert "不是 PNG" in _stale(capsys, tmp_path)


@pytest.mark.skipif(machine.find_browser().path is None, reason="這台機器沒有 Chrome、Chromium 或 Edge")
def test_real_browser_png_is_twice_the_canvas(capsys, tmp_path):
    _, (record,), _ = run_draw(capsys, EXAMPLES / "three-tier-web.yml", "--check", "--json")
    out = tmp_path / "web.png"
    assert run_draw(capsys, EXAMPLES / "three-tier-web.yml", "-o", out)[0] == 0
    data = out.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == tuple(2 * n for n in record["size"])
    assert run_draw(capsys, EXAMPLES / "three-tier-web.yml", "--check", "--verify-png", "-o", out)[0] == 0
