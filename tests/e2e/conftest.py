"""E2E fixtures: run the preview host (with the Metrics Explorer over stdio) on free ports."""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest
from playwright.sync_api import ConsoleMessage, Error, Page

from tests.helpers import command_line, free_port, running, wait_for_port


@pytest.fixture(scope="session")
def preview_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    port = free_port(count=2)  # host page on port, sandbox on port + 1
    server_command = command_line([sys.executable, "-m", "mcp_appkit.apps.metrics_explorer"])
    args = ["-m", "mcp_appkit.preview", "--stdio", server_command, "--port", str(port)]
    log_path = tmp_path_factory.mktemp("preview") / "preview.log"
    with running(args, port, log_path):
        wait_for_port(port + 1)
        yield f"http://127.0.0.1:{port}/"


@pytest.fixture
def console_errors(page: Page) -> list[str]:
    """Collect console errors and uncaught exceptions from the page and its frames (AC19).

    Every E2E test that uses `host` fails at teardown if any were recorded.
    """
    errors: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            errors.append(f"console.error: {message.text} @ {message.location}")

    def on_page_error(error: Error) -> None:
        errors.append(f"pageerror: {error}")

    page.on("console", on_console)
    page.on("pageerror", on_page_error)
    return errors


@pytest.fixture
def host(page: Page, preview_url: str, console_errors: list[str]) -> Iterator[Page]:
    page.goto(preview_url)
    yield page
    assert console_errors == [], "browser console errors:\n" + "\n".join(console_errors)
