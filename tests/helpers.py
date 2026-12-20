"""Shared test helpers (imported by tests; fixtures live in conftest.py)."""

from __future__ import annotations

import os
import shlex
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from mcp import Client
from mcp.client import advertise
from mcp.server.apps import EXTENSION_ID
from mcp.server.mcpserver import MCPServer

from mcp_appkit.preview.mcp_client import UI_EXTENSION_SETTINGS


@asynccontextmanager
async def connect(server: MCPServer, *, mode: str = "auto", apps: bool = True) -> AsyncIterator[Client]:
    """In-memory client; advertises the MCP Apps extension like a real UI host unless `apps=False`."""
    extensions = [advertise(EXTENSION_ID, UI_EXTENSION_SETTINGS)] if apps else None
    async with Client(server, mode=mode, extensions=extensions) as client:
        yield client


def free_port(count: int = 1) -> int:
    """A port P such that P..P+count-1 are all free on 127.0.0.1."""
    for _ in range(200):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            base = probe.getsockname()[1]
        if base + count > 65535:
            continue
        ok = True
        for port in range(base, base + count):
            with socket.socket() as sock:
                try:
                    sock.bind(("127.0.0.1", port))
                except OSError:
                    ok = False
                    break
        if ok:
            return base
    raise RuntimeError("no free port range found")


def wait_for_port(port: int, process: subprocess.Popen[bytes] | None = None, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"process exited early with code {process.returncode}")
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"port {port} did not open within {timeout}s")


@contextmanager
def running(args: list[str], port: int, log_path: Path | None = None) -> Iterator[subprocess.Popen[bytes]]:
    """Run `python <args>` until the port opens; terminate on exit. Output goes to `log_path` if given."""
    log = log_path.open("wb") if log_path is not None else None
    sink = log if log is not None else subprocess.DEVNULL
    process = subprocess.Popen([sys.executable, *args], stdout=sink, stderr=subprocess.STDOUT)
    try:
        wait_for_port(port, process)
        yield process
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        if log is not None:
            log.close()


def command_line(parts: list[str]) -> str:
    """Quote a command for `mcp-appkit-preview --stdio` on the current platform."""
    return subprocess.list2cmdline(parts) if os.name == "nt" else shlex.join(parts)
