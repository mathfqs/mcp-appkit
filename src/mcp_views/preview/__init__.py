"""Local preview host for MCP Apps, written in Python (no Node.js).

Run `mcp-views preview --stdio "uv run metrics-explorer"` and open the printed URL.
"""

from mcp_views.preview.host import PreviewConfig, ReloadState, create_host_app, create_sandbox_app, serve
from mcp_views.preview.mcp_client import (
    UI_EXTENSION_SETTINGS,
    HttpTarget,
    NotConnected,
    PreviewClient,
    StdioTarget,
    parse_http_url,
    parse_stdio_command,
    tool_ui,
)

__all__ = [
    "UI_EXTENSION_SETTINGS",
    "HttpTarget",
    "NotConnected",
    "PreviewClient",
    "PreviewConfig",
    "ReloadState",
    "StdioTarget",
    "create_host_app",
    "create_sandbox_app",
    "parse_http_url",
    "parse_stdio_command",
    "serve",
    "tool_ui",
]
