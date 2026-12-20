"""mcp-views: declarative, secure-by-default views for MCP Apps in Python.

Contents:

- `mcp_views.cards`: typed Pydantic cards, compositions and actions, rendered by a
  self-contained HTML view, with an automatic text fallback (`MCPViews`, `Card`, ...).
- `mcp_views.ui`: load a hand-written View HTML file and inline the shared bridge and theme.
- `mcp_views.preview`: a local preview host (no Node.js) for any MCP App server.
- `mcp_views.cli`: the `mcp-views` command (preview, gallery, new, skill install).
- `mcp_views.apps`: example servers (Metrics Explorer, Catalog, Gallery).
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mcp-views")
except PackageNotFoundError:  # pragma: no cover - only when running from a source tree that is not installed
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
