"""A tiny polling file watcher for `mcp-views preview --watch` (no extra dependency).

It compares (mtime, size) snapshots of the watched files every `interval`
seconds. Directories are walked recursively, skipping caches, virtual
environments and VCS folders, and the number of files is capped so that
watching a large tree by mistake stays cheap.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterable, Sequence
from pathlib import Path

import anyio

SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "node_modules",
    }
)
MAX_FILES = 5000

Snapshot = dict[str, tuple[int, int]]


def _files(paths: Iterable[Path]) -> Iterable[Path]:
    for path in paths:
        if path.is_file():
            yield path
        elif path.is_dir():
            for root, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info"))
                for name in sorted(files):
                    if not name.endswith((".pyc", ".pyo", ".swp", "~")):
                        yield Path(root) / name


def snapshot(paths: Sequence[Path]) -> Snapshot:
    """(mtime_ns, size) of every watched file, keyed by path."""
    result: Snapshot = {}
    for index, file in enumerate(_files(paths)):
        if index >= MAX_FILES:
            break
        try:
            stat = file.stat()
        except OSError:
            continue
        result[str(file)] = (stat.st_mtime_ns, stat.st_size)
    return result


def changed_files(before: Snapshot, after: Snapshot) -> list[str]:
    """Files added, removed or modified between two snapshots (sorted)."""
    keys = before.keys() | after.keys()
    return sorted(key for key in keys if before.get(key) != after.get(key))


class Watcher:
    """Polls `paths` and awaits `on_change(changed_files)` after each settled change."""

    def __init__(self, paths: Sequence[str | Path], *, interval: float = 0.5) -> None:
        self.paths = [Path(path).resolve() for path in paths]
        self.interval = interval

    async def run(self, on_change: Callable[[list[str]], Awaitable[None]]) -> None:
        current = await anyio.to_thread.run_sync(snapshot, self.paths)
        while True:
            await anyio.sleep(self.interval)
            latest = await anyio.to_thread.run_sync(snapshot, self.paths)
            changes = changed_files(current, latest)
            if not changes:
                continue
            # Let a burst of writes (an editor saving several files) settle first.
            while True:
                await anyio.sleep(min(self.interval, 0.3))
                settled = await anyio.to_thread.run_sync(snapshot, self.paths)
                if settled == latest:
                    break
                latest = settled
            changes = changed_files(current, latest) or changes
            current = latest
            await on_change(changes)
