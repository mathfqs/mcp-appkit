"""Local preview host for MCP Apps, written in Python (no Node.js).

Run `mcp-appkit-preview --stdio "uv run metrics-explorer"` and open the printed URL.
"""

from mcp_appkit.preview.host import PreviewConfig, create_host_app, create_sandbox_app, serve
from mcp_appkit.preview.mcp_client import (
    UI_EXTENSION_SETTINGS,
    HttpTarget,
    PreviewClient,
    StdioTarget,
    parse_http_url,
    parse_stdio_command,
    tool_ui,
)

__all__ = [
    "UI_EXTENSION_SETTINGS",
    "HttpTarget",
    "PreviewClient",
    "PreviewConfig",
    "StdioTarget",
    "create_host_app",
    "create_sandbox_app",
    "parse_http_url",
    "parse_stdio_command",
    "serve",
    "tool_ui",
]
