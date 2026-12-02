"""讀檔：文字一律 UTF-8、YAML 設定不容許重複的鍵、文件的 frontmatter，以及表示「檢查跑不起來」的兩種例外。

讀不懂的檔案丟 `Blocked`、讀不懂的設定丟 `ConfigError`，執行端都轉成結束碼 2：路徑或設定的錯被報成內容違規，
會把人帶往完全錯的方向。讀檔只經這裡，字元才不會被默默替換。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml


class Blocked(Exception):
    """這道檢查跑不起來（檔案讀不懂、缺檔、缺工具）。由執行端轉成結束碼 2，不是內容違規。"""


class ConfigError(ValueError):
    """`doc-lint` 設定寫得讀不懂。寧可擋下，不猜：猜錯會讓檢查悄悄少跑。"""


def read_text(path: Path) -> str:
    """以 UTF-8 讀檔；讀不懂就丟 Blocked，不默默替換字元。"""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise Blocked(f"{path.name}: 非法 UTF-8 位元組於 byte {e.start}（{e.reason}）") from e


class _UniqueKeyLoader(yaml.SafeLoader):
    """YAML 不容許重複的鍵，PyYAML 預設卻默默取後者；共用的 _metadata.yml 被重複附加時最容易發生。"""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"重複的鍵 {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)


def load_yaml(path: Path) -> dict:
    """讀一份 YAML 設定；空檔是 {}，讀不懂（含重複的鍵）丟 ConfigError。"""
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path} 不是合法的 UTF-8（byte {e.start}）") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"{path} 不是合法的 YAML：{e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} 的最上層要是對照表")
    return data


#: 檔首兩條 `---` 之間；正文裡 yaml 程式碼的 `---` 不算
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def frontmatter(text: str) -> dict:
    """文件開頭的 YAML frontmatter；沒有則回傳 {}，YAML 語法錯誤丟 ConfigError。"""
    m = FRONTMATTER.match(text)
    if not m:
        return {}
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        raise ConfigError(f"YAML frontmatter 語法錯誤：{e}") from e
    return data if isinstance(data, dict) else {}


def body_start(text: str) -> int:
    """正文從第幾個字元開始：frontmatter 之後，沒有 frontmatter 就是 0。"""
    m = FRONTMATTER.match(text)
    return m.end() if m else 0
