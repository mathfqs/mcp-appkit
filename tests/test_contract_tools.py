"""Contract tests for the Metrics Explorer tools (AC1, AC2, AC4, AC5, AC7)."""

from __future__ import annotations

from typing import Any

import pytest
from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from mcp_appkit.apps.metrics_explorer.models import ExplorerState, MetricDetail
from mcp_appkit.apps.metrics_explorer.server import RESOURCE_URI, build_server
from tests.helpers import connect

pytestmark = pytest.mark.anyio

MODES = ["auto", "legacy"]


def text_of(result: CallToolResult) -> str:
    assert result.content, "content must not be empty"
    texts = [item.text for item in result.content if isinstance(item, TextContent)]
    assert texts, "content must include a text item"
    return "\n".join(texts)


@pytest.mark.parametrize("mode", MODES)
async def test_ac1_open_tool_is_bound_to_ui_resource(metrics_server: MCPServer, mode: str) -> None:
    async with connect(metrics_server, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    tool = tools["open_metrics_explorer"]
    assert tool.meta is not None
    assert tool.meta["ui"]["resourceUri"] == "ui://metrics-explorer/app.html"
    # Default visibility (["model", "app"]) is expressed by omitting the key.
    assert tool.meta["ui"].get("visibility", ["model", "app"]) == ["model", "app"]
    # The deprecated flat key is opt-in only.
    assert "ui/resourceUri" not in tool.meta


@pytest.mark.parametrize("mode", MODES)
async def test_ac2_app_only_tools(metrics_server: MCPServer, mode: str) -> None:
    async with connect(metrics_server, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    for name in ("query_metrics", "get_metric_detail"):
        meta = tools[name].meta
        assert meta is not None
        assert meta["ui"]["visibility"] == ["app"]
        assert meta["ui"]["resourceUri"] == RESOURCE_URI


async def test_server_advertises_apps_extension(metrics_server: MCPServer) -> None:
    async with connect(metrics_server) as client:
        assert "io.modelcontextprotocol/ui" in (client.server_capabilities.extensions or {})


async def test_legacy_flat_key_is_opt_in() -> None:
    async with connect(build_server(legacy_meta=True)) as client:
        tools = (await client.list_tools()).tools
    for tool in tools:
        assert tool.meta is not None
        assert tool.meta["ui/resourceUri"] == RESOURCE_URI
        assert tool.meta["ui"]["resourceUri"] == RESOURCE_URI


QUERY = {"dataset": "sales", "group_by": "region", "metric": "revenue"}

CALLS: list[tuple[str, dict[str, Any], type[ExplorerState] | type[MetricDetail]]] = [
    ("open_metrics_explorer", {}, ExplorerState),
    ("open_metrics_explorer", {"dataset": "support", "group_by": "channel"}, ExplorerState),
    ("query_metrics", QUERY, ExplorerState),
    (
        "query_metrics",
        {
            **QUERY,
            "group_by": "month",
            "regions": ["North", "East"],
            "date_from": "2025-03-01",
            "date_to": "2025-05-31",
        },
        ExplorerState,
    ),
    ("get_metric_detail", {**QUERY, "key": "North"}, MetricDetail),
    (
        "get_metric_detail",
        {"dataset": "support", "group_by": "weekday", "metric": "tickets", "key": "Mon"},
        MetricDetail,
    ),
]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("name", "arguments", "model"), CALLS)
async def test_ac4_text_and_structured_content(
    metrics_server: MCPServer,
    mode: str,
    name: str,
    arguments: dict[str, Any],
    model: type[ExplorerState] | type[MetricDetail],
) -> None:
    async with connect(metrics_server, mode=mode) as client:
        result = await client.call_tool(name, arguments)
    assert not result.is_error
    text = text_of(result)
    assert len(text) > 40, "content must be a readable sentence"
    assert not text.lstrip().startswith("{"), "content must be a readable sentence, not JSON"
    assert result.structured_content is not None
    parsed = model.model_validate(result.structured_content)
    assert parsed.model_dump(mode="json") == result.structured_content


async def test_text_only_client_gets_per_group_lines(metrics_server: MCPServer) -> None:
    async with connect(metrics_server, apps=False) as client:
        plain = text_of(await client.call_tool("open_metrics_explorer", {}))
    async with connect(metrics_server, apps=True) as client:
        with_ui = text_of(await client.call_tool("open_metrics_explorer", {}))
    assert "- North:" in plain
    assert "- North:" not in with_ui


INVALID: list[tuple[dict[str, Any], str]] = [
    ({**QUERY, "dataset": "inventory"}, "Unknown dataset 'inventory'. Valid values: sales, support."),
    ({**QUERY, "group_by": "color"}, "Unknown group_by 'color'"),
    ({**QUERY, "metric": "tickets"}, "Unknown metric 'tickets'. Valid values: revenue, orders."),
    ({**QUERY, "regions": ["Atlantis"]}, "Unknown region 'Atlantis'"),
    ({**QUERY, "channels": ["Email"]}, "Unknown channel 'Email'"),
    ({**QUERY, "date_from": "03/01/2025"}, "'date_from' must be a date in YYYY-MM-DD format."),
    ({**QUERY, "date_to": "2025-02-30"}, "'date_to' is not a valid calendar date"),
    ({**QUERY, "date_from": "2024-12-31"}, "'date_from' must be between 2025-01-01 and 2025-12-31"),
    ({**QUERY, "date_from": "2025-06-01", "date_to": "2025-05-01"}, "must not be after 'date_to'"),
    ({**QUERY, "regions": ["North"] * 21}, "accepts at most 20 values"),
]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("arguments", "message"), INVALID)
async def test_ac5_invalid_query_returns_clear_error(
    metrics_server: MCPServer, mode: str, arguments: dict[str, Any], message: str
) -> None:
    async with connect(metrics_server, mode=mode) as client:
        result = await client.call_tool("query_metrics", arguments)
    assert result.is_error is True
    text = text_of(result)
    assert message in text
    assert "Traceback" not in text
    assert 'File "' not in text
    assert result.structured_content is None


async def test_invalid_detail_key_and_open_args(metrics_server: MCPServer) -> None:
    async with connect(metrics_server) as client:
        detail = await client.call_tool("get_metric_detail", {**QUERY, "key": "Nowhere"})
        opened = await client.call_tool("open_metrics_explorer", {"dataset": "nope"})
    assert detail.is_error
    assert "Unknown key 'Nowhere'" in text_of(detail)
    assert "Valid keys: North, South, East, West" in text_of(detail)
    assert opened.is_error
    assert "Unknown dataset 'nope'" in text_of(opened)


async def test_wrong_argument_type_is_an_error_not_a_crash(metrics_server: MCPServer) -> None:
    async with connect(metrics_server) as client:
        result = await client.call_tool("query_metrics", {**QUERY, "regions": "North"})
    assert result.is_error
    assert "Traceback" not in text_of(result)


def test_ac7_unknown_ui_uri_fails_at_startup() -> None:
    apps = Apps()

    @apps.tool(resource_uri="ui://metrics-explorer/missing.html")
    def broken() -> str:  # pragma: no cover - never called
        return "unreachable"

    apps.add_html_resource("ui://metrics-explorer/app.html", "<!doctype html><title>x</title>")
    with pytest.raises(ValueError, match="no such resource"):
        MCPServer("broken", extensions=[apps])


def test_ac7_non_ui_scheme_is_rejected() -> None:
    apps = Apps()
    with pytest.raises(ValueError, match="ui://"):
        apps.tool(resource_uri="https://example.com/app.html")
    with pytest.raises(ValueError, match="ui://"):
        apps.add_html_resource("file:///app.html", "<!doctype html>")
