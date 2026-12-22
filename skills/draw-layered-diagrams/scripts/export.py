"""SVG → PNG：以 headless Chrome（或 Chromium、Edge）截圖，並在 PNG 蓋上內容指紋，--verify-png 靠它判斷 PNG 是不是最新的。

瀏覽器依環境變數 → PATH → 各作業系統的標準安裝位置找；位置寫在 ../assets/platforms.yml，找法是各技能共用的 `_machine`。
"""

from __future__ import annotations

import hashlib
import os
import platform
import struct
import subprocess
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import _machine
import yaml

PLATFORMS = Path(__file__).resolve().parent.parent / "assets" / "platforms.yml"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# 指紋放在 PNG 的 tEXt 區塊，開頭是關鍵字與分隔用的 NUL
FINGERPRINT_KEY = b"draw-layered-diagrams\0"


def page_html(svg: str) -> str:
    """送進瀏覽器的整頁：SVG 自己鋪滿底色，頁面只去掉留白。"""
    return f'<html><body style="margin:0">{svg}</body></html>'


def fingerprint(svg: str) -> str:
    """圖的內容指紋：送進瀏覽器的整頁。只由規格、品牌與引擎決定，和哪台機器、哪個瀏覽器、哪個倍率截圖無關。"""
    return hashlib.sha256(page_html(svg).encode("utf-8")).hexdigest()


def is_complete(png: bytes, size: tuple[int, int]) -> bool:
    """整張 PNG 都寫完了，而且尺寸正是要的。"""
    return (png.startswith(PNG_SIGNATURE) and png[-8:-4] == b"IEND"
            and struct.unpack(">II", png[16:24]) == size)


def stamp(png: bytes, digest: str) -> bytes:
    """在 IHDR 之後插入帶指紋的 tEXt 區塊。"""
    data = FINGERPRINT_KEY + digest.encode("ascii")
    chunk = struct.pack(">I", len(data)) + b"tEXt" + data + struct.pack(">I", zlib.crc32(b"tEXt" + data))
    after_ihdr = len(PNG_SIGNATURE) + 25  # 長度 4＋型別 4＋資料 13＋CRC 4
    return png[:after_ihdr] + chunk + png[after_ihdr:]


def read_fingerprint(png: bytes) -> str | None:
    at = len(PNG_SIGNATURE)
    while at + 12 <= len(png):
        (length,) = struct.unpack(">I", png[at : at + 4])
        kind, data = png[at + 4 : at + 8], png[at + 8 : at + 8 + length]
        if kind == b"tEXt" and data.startswith(FINGERPRINT_KEY):
            return data[len(FINGERPRINT_KEY) :].decode("ascii", "replace")
        at += 12 + length
    return None


def stale_reason(out: Path, digest: str) -> str | None:
    """out 不是由這份指紋畫出來的原因；是最新的回傳 None。"""
    if not out.is_file():
        return "沒有這張 PNG"
    png = out.read_bytes()
    if not png.startswith(PNG_SIGNATURE):
        return "不是 PNG"
    found = read_fingerprint(png)
    if found is None:
        return "沒有內容指紋（不是這個引擎畫的，或被其他工具改寫過）"
    return None if found == digest else "不是由目前的規格與引擎畫出"


# ---------- 瀏覽器 ----------


@dataclass
class Browser:
    path: str | None
    how: str  # 怎麼找到的；找不到時是「找不到」
    searched: list[str]  # 找不到時找過的地方


def _browser_table() -> dict:
    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))["browser"]


def find_browser() -> Browser:
    """環境變數（資料檔的 browser.env）指定的執行檔 → PATH 上的名稱 → 這個作業系統標準安裝位置的目錄。"""
    table = _browser_table()
    var, names = table["env"], table["names"]
    if env := os.environ.get(var):
        return Browser(env, f"環境變數 {var}", [])
    if found := _machine.find_tool(names, []):
        return Browser(found, f"PATH 上的 {Path(found).name}", [])
    homes = table["homes"].get(_machine.system(), [])
    if found := _machine.find_tool(names, homes):
        return Browser(found, "標準安裝位置", [])
    searched = [f"環境變數 {var}", f"PATH：{', '.join(names)}"]
    searched += [_machine.expand(home) or f"{home}（環境變數沒有設定）" for home in homes]
    return Browser(None, "找不到", searched)


def browser_error(found: Browser) -> str:
    lines = "\n".join(f"  - {where}" for where in found.searched)
    return (
        f"找不到 Chrome、Chromium 或 Edge；找過：\n{lines}\n"
        f"安裝其中一個後重跑，或以環境變數 {_browser_table()['env']} 指定執行檔"
    )


# ---------- 輸出 ----------


def to_png(svg: str, size: tuple[int, int], scale: int, out: Path) -> None:
    browser = find_browser()
    if not browser.path:
        raise RuntimeError(browser_error(browser))
    w, h = size
    # Windows 上瀏覽器的子行程可能還握著設定檔，暫存目錄刪不乾淨不該讓已截好的圖失敗
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(page_html(svg), encoding="utf-8")
        # 先截到暫存檔：瀏覽器沒寫出圖卻回 0 時，舊 PNG 不能蓋上新指紋被當成最新
        shot = Path(tmp) / "shot.png"
        # Chrome 132 起舊版 headless 已移出瀏覽器，--headless 與 --headless=new 都是新版；更舊的版本只寫 --headless
        # 可能跑到舊版，寫明 =new 兩邊都得到新版（developer.chrome.com/blog/removing-headless-old-from-chrome，
        # 2026-12-02 核對）
        cmd = [
            browser.path,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--user-data-dir={Path(tmp) / 'profile'}",
            f"--force-device-scale-factor={scale}",
            f"--screenshot={shot}",
            f"--window-size={w},{h}",
        ]
        # Linux 上 Chrome 以 root 執行（容器、CI）時沒有 --no-sandbox 就拒絕啟動；Ubuntu 23.10 起 AppArmor 限制非特權的
        # user namespace，沒有 AppArmor 設定檔的 Chromium 也起不了沙箱（chromium.googlesource.com 的
        # docs/security/apparmor-userns-restrictions.md，2026-12-02 核對）。這裡只開本機產生的 SVG、不連網，
        # 關掉沙箱不會放進外來內容
        if platform.system() == "Linux":
            cmd.append("--no-sandbox")
        result = subprocess.run(
            [*cmd, page.as_uri()], check=False, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        png = shot.read_bytes() if shot.is_file() else b""
        # Chrome 偶爾在圖寫完後才於收尾逾時（stderr：Teardown watchdog expired）而回非 0：圖完整、尺寸對就照用
        if not png or (result.returncode != 0 and not is_complete(png, (w * scale, h * scale))):
            name = Path(browser.path).name
            raise RuntimeError(f"{name} 截圖失敗（結束碼 {result.returncode}）：{result.stderr.strip()[-500:]}")
        out.write_bytes(stamp(png, fingerprint(svg)))

