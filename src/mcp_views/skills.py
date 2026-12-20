"""Install the bundled mcp-views agent skill into a project.

The skill (`skills/mcp-views/` in the repository) ships inside the wheel as
`mcp_views/_skills/mcp-views/`, so `uvx mcp-views skill install` works without a
clone. In a source checkout (editable install) it is read from the repository.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

SKILL_NAME = "mcp-views"
TARGET_DIRS = {"claude": Path(".claude") / "skills", "agents": Path(".agents") / "skills"}

_PACKAGE_DIR = Path(__file__).resolve().parent


class SkillError(Exception):
    """The skill could not be installed (message is user-facing)."""


def bundled_skill_dir() -> Path:
    """The directory holding the bundled `SKILL.md` (wheel first, then the source tree)."""
    candidates = [
        _PACKAGE_DIR / "_skills" / SKILL_NAME,
        _PACKAGE_DIR.parent.parent / "skills" / SKILL_NAME,
    ]
    for candidate in candidates:
        if (candidate / "SKILL.md").is_file():
            return candidate
    raise SkillError("the bundled mcp-views skill was not found in this installation")


def install_skill(
    target: Literal["claude", "agents"] = "claude",
    directory: str | Path = ".",
    *,
    force: bool = False,
) -> Path:
    """Copy the skill to `<directory>/.claude/skills/mcp-views` (or `.agents/skills/mcp-views`).

    Raises:
        SkillError: If the target exists and `force` is False, or the project directory is missing.
    """
    if target not in TARGET_DIRS:
        raise SkillError(f"unknown target {target!r}; use 'claude' or 'agents'")
    project = Path(directory).resolve()
    if not project.is_dir():
        raise SkillError(f"directory not found: {project}")
    source = bundled_skill_dir()
    destination = project / TARGET_DIRS[target] / SKILL_NAME
    if destination.is_symlink() or destination.is_file():
        raise SkillError(f"{destination} exists and is not a directory; remove it first")
    if destination.exists():
        if not force:
            raise SkillError(f"{destination} already exists; rerun with --force to replace it")
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    return destination
