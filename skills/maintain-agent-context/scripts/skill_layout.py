"""技能與設定檔放在專案根的哪裡；guard.py、update_skills.py 與 skill_locks.py 共用。"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

#: skills CLI 的專案鎖定檔（https://github.com/vercel-labs/skills，2026-12-22 以 1.12.1 核對）
LOCK_FILE = "skills-lock.json"
SKILLS_DIR = PurePosixPath(".agents/skills")
CLAUDE_SKILLS_DIR = PurePosixPath(".claude/skills")
CONFIG_FILE = ".agents/maintain-agent-context.json"


def locked_skills(lock: Any) -> dict[str, Any]:
    """鎖定檔內容 → {技能名: 項目}；沒有 `skills` 物件時是空的。"""
    skills = lock.get("skills") if isinstance(lock, dict) else None
    return skills if isinstance(skills, dict) else {}
