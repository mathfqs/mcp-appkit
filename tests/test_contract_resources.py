"""Contract tests for the `ui://` resource (AC3)."""

from __future__ import annotations

import re

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import TextResourceContents

from mcp_appkit.apps.metrics_explorer.server import RESOURCE_URI
from tests.helpers import connect

pytestmark = pytest.mark.anyio

APP_MIME = "text/html;profile=mcp-app"

# Anything that would make the browser fetch from another origin.
EXTERNAL_REFERENCE = re.compile(
    r"""(?:src|href|action|formaction|poster|data)\s*=\s*["']?\s*(?:https?:)?//"""
    r"""|@import|url\(\s*["']?\s*(?:https?:)?//"""
    r"""|<link[^>]+rel=["']?(?:stylesheet|preload|modulepreload|prefetch)""",
    re.IGNORECASE,
)


async def read_html(server: MCPServer, mode: str = "auto") -> TextResourceContents:
    async with connect(server, mode=mode) as client:
        result = await client.read_resource(RESOURCE_URI)
    assert len(result.contents) == 1
    item = result.contents[0]
    assert isinstance(item, TextResourceContents)
    return item


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_ac3_resource_mime_type_and_html5(metrics_server: MCPServer, mode: str) -> None:
    item = await read_html(metrics_server, mode)
    assert str(item.uri) == RESOURCE_URI
    assert item.mime_type == APP_MIME
    assert item.text.lstrip().lower().startswith("<!doctype html>")
    assert "</html>" in item.text


async def test_ac3_no_external_network_references(metrics_server: MCPServer) -> None:
    html = (await read_html(metrics_server)).text
    assert EXTERNAL_REFERENCE.search(html) is None
    assert 'src="http' not in html
    assert 'href="http' not in html
    for pattern in ("https://", "http://"):
        # Only the SVG namespace identifier may contain a URL; it is never fetched.
        assert html.replace("http://www.w3.org/2000/svg", "").count(pattern) == 0


async def test_resource_is_self_contained(metrics_server: MCPServer) -> None:
    html = (await read_html(metrics_server)).text
    assert "<!-- bridge -->" not in html
    assert "<!-- theme -->" not in html
    assert "window.McpAppBridge" in html or "McpAppBridge" in html
    assert '"2026-01-26"' in html
    assert "<script src" not in html.lower()


async def test_resource_listed_with_app_mime_and_ui_meta(metrics_server: MCPServer) -> None:
    async with connect(metrics_server) as client:
        listing = (await client.list_resources()).resources
        read = (await client.read_resource(RESOURCE_URI)).contents[0]
    entry = next(r for r in listing if str(r.uri) == RESOURCE_URI)
    assert entry.mime_type == APP_MIME
    assert entry.meta == {"ui": {"prefersBorder": True}}
    # No csp declared: hosts must apply the spec default.
    assert read.meta is not None
    assert "csp" not in read.meta["ui"]


async def test_every_tool_resource_exists(metrics_server: MCPServer) -> None:
    async with connect(metrics_server) as client:
        tools = (await client.list_tools()).tools
        uris = {str(r.uri) for r in (await client.list_resources()).resources}
    for tool in tools:
        assert tool.meta is not None
        assert tool.meta["ui"]["resourceUri"] in uris
