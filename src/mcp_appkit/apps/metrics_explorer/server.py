"""Metrics Explorer: the reference MCP App server.

One `ui://` resource, three tools bound to it:

| Tool                    | Visibility         | Purpose                                  |
| ----------------------- | ------------------ | ---------------------------------------- |
| `open_metrics_explorer` | model, app         | The model opens the explorer.            |
| `query_metrics`         | app                | The View re-queries when filters change. |
| `get_metric_detail`     | app                | The View drills down into one group.     |

Every tool returns readable text in `content` (what the model and text-only
hosts see) and typed data in `structuredContent` (what the View renders).

Run it:

    uv run metrics-explorer                                   # stdio
    uv run metrics-explorer --transport streamable-http --port 8000
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Annotated, Any

from mcp.server.apps import Apps, client_supports_apps
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, Field

from mcp_appkit import __version__
from mcp_appkit.apps.metrics_explorer import logic
from mcp_appkit.ui import load_app_html

RESOURCE_URI = "ui://metrics-explorer/app.html"
APP_HTML_PATH = Path(__file__).with_name("app.html")

Dataset = Annotated[str, Field(description="Dataset id: 'sales' or 'support'.")]
GroupBy = Annotated[str, Field(description="Dimension to group by: 'region', 'channel', 'month' or 'weekday'.")]
Metric = Annotated[
    str,
    Field(description="Metric id. sales: 'revenue' or 'orders'. support: 'tickets' or 'escalations'."),
]
Regions = Annotated[
    list[str] | None,
    Field(description="Regions to include (North, South, East, West). Omit for all."),
]
Channels = Annotated[
    list[str] | None,
    Field(
        description="Channels to include. sales: Online, Retail, Partner. support: Email, Chat, Phone. Omit for all."
    ),
]
DateFrom = Annotated[str | None, Field(description="Inclusive start date, YYYY-MM-DD (data covers 2025).")]
DateTo = Annotated[str | None, Field(description="Inclusive end date, YYYY-MM-DD (data covers 2025).")]


def _ok(text: str, payload: BaseModel) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=payload.model_dump(mode="json"),
    )


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)


def build_server(*, legacy_meta: bool = False) -> MCPServer:
    """Create the Metrics Explorer server.

    Args:
        legacy_meta: Also emit the deprecated flat `_meta["ui/resourceUri"]` key on
            each tool, for older hosts. Off by default (the key will be removed
            from the spec before GA).
    """
    apps = Apps()
    extra_meta: dict[str, Any] | None = {"ui/resourceUri": RESOURCE_URI} if legacy_meta else None

    @apps.tool(
        resource_uri=RESOURCE_URI,
        meta=extra_meta,
        title="Open Metrics Explorer",
        description=(
            "Open an interactive explorer for the sample business metrics (sales or support, year 2025). "
            "Shows KPI cards, a grouped bar chart and a sortable table. Returns a text summary as well."
        ),
    )
    def open_metrics_explorer(
        ctx: Context,
        dataset: Dataset = "sales",
        group_by: GroupBy = "region",
        metric: Annotated[
            str | None,
            Field(description="Metric id. Omit to use the dataset's primary metric (revenue or tickets)."),
        ] = None,
    ) -> CallToolResult:
        try:
            filters = logic.build_filters(dataset=dataset, group_by=group_by, metric=metric)
        except logic.InvalidQuery as exc:
            return _error(str(exc))
        state = logic.query(filters)
        # Text-only clients cannot see the UI, so give them the per-group numbers too.
        text = logic.summarize_state(state, include_rows=not client_supports_apps(ctx))
        return _ok(text, state)

    @apps.tool(
        resource_uri=RESOURCE_URI,
        visibility=["app"],
        meta=extra_meta,
        title="Query metrics",
        description="Aggregate a metric by a dimension with optional region, channel and date filters.",
    )
    def query_metrics(
        dataset: Dataset,
        group_by: GroupBy,
        metric: Metric,
        regions: Regions = None,
        channels: Channels = None,
        date_from: DateFrom = None,
        date_to: DateTo = None,
    ) -> CallToolResult:
        try:
            filters = logic.build_filters(
                dataset=dataset,
                group_by=group_by,
                metric=metric,
                regions=regions,
                channels=channels,
                date_from=date_from,
                date_to=date_to,
            )
        except logic.InvalidQuery as exc:
            return _error(str(exc))
        state = logic.query(filters)
        return _ok(logic.summarize_state(state), state)

    @apps.tool(
        resource_uri=RESOURCE_URI,
        visibility=["app"],
        meta=extra_meta,
        title="Get metric detail",
        description="Daily time series of a metric for one group (for example one region), with the same filters.",
    )
    def get_metric_detail(
        dataset: Dataset,
        group_by: GroupBy,
        key: Annotated[str, Field(description="The group key, as returned in the 'rows' of query_metrics.")],
        metric: Metric,
        regions: Regions = None,
        channels: Channels = None,
        date_from: DateFrom = None,
        date_to: DateTo = None,
    ) -> CallToolResult:
        try:
            filters = logic.build_filters(
                dataset=dataset,
                group_by=group_by,
                metric=metric,
                regions=regions,
                channels=channels,
                date_from=date_from,
                date_to=date_to,
            )
            result = logic.detail(filters, key)
        except logic.InvalidQuery as exc:
            return _error(str(exc))
        return _ok(logic.summarize_detail(result), result)

    apps.add_html_resource(
        RESOURCE_URI,
        load_app_html(APP_HTML_PATH),
        name="metrics-explorer",
        title="Metrics Explorer",
        description="Interactive explorer for the sample metrics.",
        prefers_border=True,
    )

    return MCPServer(
        "metrics-explorer",
        title="Metrics Explorer",
        version=__version__,
        instructions="Use open_metrics_explorer to show sample sales or support metrics in an interactive view.",
        extensions=[apps],
    )


mcp = build_server()
"""Module-level server, so `uv run mcp run src/mcp_appkit/apps/metrics_explorer/server.py:mcp` also works."""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="metrics-explorer", description="Run the Metrics Explorer MCP App server.")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address for streamable-http (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Port for streamable-http (default: 8000).")
    parser.add_argument(
        "--legacy-ui-meta",
        action="store_true",
        help='Also emit the deprecated _meta["ui/resourceUri"] key on tools, for older hosts.',
    )
    args = parser.parse_args(argv)
    server = build_server(legacy_meta=True) if args.legacy_ui_meta else mcp
    if args.transport == "stdio":
        server.run()
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
