from __future__ import annotations

from collections.abc import Iterator

import pytest
from mcp.server.mcpserver import MCPServer

from mcp_appkit.apps.metrics_explorer.server import build_server
from tests.helpers import free_port, running


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def metrics_server() -> MCPServer:
    return build_server()


@pytest.fixture(scope="session")
def http_metrics_server() -> Iterator[str]:
    """The Metrics Explorer over Streamable HTTP in a subprocess; yields the /mcp URL."""
    port = free_port()
    args = ["-m", "mcp_appkit.apps.metrics_explorer", "--transport", "streamable-http", "--port", str(port)]
    with running(args, port):
        yield f"http://127.0.0.1:{port}/mcp"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Run browser tests last: Playwright's sync API keeps an event loop running for the
    rest of the session, which would break the anyio-based tests that follow it."""
    items.sort(key=lambda item: item.get_closest_marker("e2e") is not None)
