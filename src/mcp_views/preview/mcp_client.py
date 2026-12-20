"""MCP client side of the preview host.

Wraps the official `mcp.Client` and adds what an MCP Apps host needs:

- advertises the `io.modelcontextprotocol/ui` extension with the app MIME type;
- negotiates either protocol era: with `mode="auto"` (the default) the client
  probes `server/discover` and adopts MCP `2026-07-28` when the server speaks it,
  and falls back to the legacy `initialize` handshake otherwise;
- extracts the UI metadata hosts care about (resource URI, visibility, CSP).
"""

from __future__ import annotations

import base64
import os
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import anyio
from anyio.abc import TaskGroup, TaskStatus
from mcp import Client
from mcp.client import advertise
from mcp.client.stdio import StdioServerParameters
from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID
from mcp.server.mcpserver import MCPServer
from mcp.types import (
    BlobResourceContents,
    CallToolResult,
    Implementation,
    Resource,
    TextResourceContents,
    Tool,
)
from mcp.types.version import HANDSHAKE_PROTOCOL_VERSIONS

from mcp_views import __version__

UI_EXTENSION_SETTINGS: dict[str, Any] = {"mimeTypes": [APP_MIME_TYPE]}
"""What the preview host advertises under `capabilities.extensions["io.modelcontextprotocol/ui"]`."""

DEFAULT_VISIBILITY: tuple[str, ...] = ("model", "app")
LEGACY_RESOURCE_URI_KEY = "ui/resourceUri"

ConnectMode = Literal["auto", "legacy"] | str


@dataclass(frozen=True)
class StdioTarget:
    command: str
    args: tuple[str, ...]
    cwd: str | None = None

    def describe(self) -> str:
        return shlex.join([self.command, *self.args])


@dataclass(frozen=True)
class HttpTarget:
    url: str

    def describe(self) -> str:
        return self.url


ServerTarget = StdioTarget | HttpTarget | MCPServer


def parse_stdio_command(command_line: str) -> StdioTarget:
    """Split a command line such as `"uv run metrics-explorer"` into a stdio target."""
    parts = shlex.split(command_line, posix=os.name != "nt")
    if os.name == "nt":
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    if not parts:
        raise ValueError('--stdio needs a command, for example: --stdio "uv run metrics-explorer"')
    return StdioTarget(command=parts[0], args=tuple(parts[1:]))


def parse_http_url(url: str) -> HttpTarget:
    if not url.startswith(("http://", "https://")):
        raise ValueError("--http needs an http:// or https:// URL, for example http://127.0.0.1:8000/mcp")
    return HttpTarget(url=url)


@dataclass(frozen=True)
class ToolUi:
    """UI metadata of a tool, as a host reads it."""

    resource_uri: str | None
    resource_uri_source: Literal["ui.resourceUri", "ui/resourceUri"] | None
    visibility: tuple[str, ...]

    def visible_to(self, audience: Literal["model", "app"]) -> bool:
        return audience in self.visibility


def tool_ui(tool: Tool) -> ToolUi:
    """Read `_meta.ui.resourceUri` (preferred) or the deprecated flat `_meta["ui/resourceUri"]`.

    Visibility defaults to `["model", "app"]` when absent. A malformed value
    (not a list of strings) is treated as an empty list, so it grants nothing.
    """
    meta: Mapping[str, Any] = tool.meta or {}
    ui = meta.get("ui")
    ui = ui if isinstance(ui, Mapping) else {}
    resource_uri: str | None = None
    source: Literal["ui.resourceUri", "ui/resourceUri"] | None = None
    if isinstance(ui.get("resourceUri"), str):
        resource_uri, source = ui["resourceUri"], "ui.resourceUri"
    elif isinstance(meta.get(LEGACY_RESOURCE_URI_KEY), str):
        resource_uri, source = meta[LEGACY_RESOURCE_URI_KEY], "ui/resourceUri"
    if resource_uri is not None and not resource_uri.startswith("ui://"):
        resource_uri, source = None, None

    raw_visibility = ui.get("visibility", None)
    if raw_visibility is None:
        visibility = DEFAULT_VISIBILITY
    elif isinstance(raw_visibility, list) and all(isinstance(v, str) for v in raw_visibility):
        visibility = tuple(v for v in raw_visibility if v in ("model", "app"))
    else:
        visibility = ()
    return ToolUi(resource_uri=resource_uri, resource_uri_source=source, visibility=visibility)


@dataclass(frozen=True)
class AppResource:
    """A `ui://` resource as read from the server, with metadata from both locations."""

    uri: str
    mime_type: str | None
    html: str
    content_meta: Mapping[str, Any] | None
    listing_meta: Mapping[str, Any] | None

    def ui_meta(self) -> dict[str, Any]:
        """`_meta.ui` with the content item winning over the listing entry, key by key."""
        merged: dict[str, Any] = {}
        for meta in (self.listing_meta, self.content_meta):
            ui = (meta or {}).get("ui")
            if isinstance(ui, Mapping):
                merged.update(ui)
        return merged

    def csp_meta(self) -> tuple[Any, str]:
        """The `csp` object and where it came from: content item first, then listing entry."""
        for location, meta in (("content", self.content_meta), ("listing", self.listing_meta)):
            ui = (meta or {}).get("ui")
            if isinstance(ui, Mapping) and "csp" in ui:
                return ui["csp"], location
        return None, "default"


class ResourceNotFound(LookupError):
    pass


class NotConnected(RuntimeError):
    """The MCP session is down (for example while the server restarts after a file change)."""


class PreviewClient:
    """An MCP client session shared by the preview host routes.

    Use as an async context manager. All methods must run on the event loop that
    entered it.

    The session lives in a background task, so `reconnect()` can restart it from
    any task (for a stdio target this restarts the server process, which is how
    `--watch` picks up code changes). If a restart fails, the error is kept in
    `last_error`, calls raise `NotConnected`, and the next `reconnect()` tries again.
    """

    def __init__(self, target: ServerTarget, *, mode: ConnectMode = "auto") -> None:
        self.target = target
        self.mode = mode
        self.last_error: str | None = None
        self.generation = 0
        self._client: Client | None = None
        self._tools: dict[str, Tool] = {}
        self._task_group: TaskGroup | None = None
        self._restart = anyio.Event()
        self._settled = anyio.Event()
        self._closing = False
        self._lock = anyio.Lock()

    @property
    def client(self) -> Client:
        if self._client is None:
            raise NotConnected(self.last_error or "the MCP server is not connected")
        return self._client

    @property
    def connected(self) -> bool:
        return self._client is not None

    def _server_arg(self) -> MCPServer | StdioServerParameters | str:
        target = self.target
        if isinstance(target, StdioTarget):
            return StdioServerParameters(command=target.command, args=list(target.args), cwd=target.cwd)
        if isinstance(target, HttpTarget):
            return target.url
        return target

    def _new_client(self) -> Client:
        return Client(
            self._server_arg(),
            mode=self.mode,
            client_info=Implementation(name="mcp-views-preview", version=__version__),
            extensions=[advertise(EXTENSION_ID, UI_EXTENSION_SETTINGS)],
            # The host proxies tools for a View; it should not drop results over schema drift.
            validate_tool_results=False,
            # Always show the server's current state while developing.
            cache=None,
        )

    async def _session_loop(self, *, task_status: TaskStatus[None] = anyio.TASK_STATUS_IGNORED) -> None:
        first = True
        while not self._closing:
            self._restart = anyio.Event()
            try:
                async with self._new_client() as client:
                    self._client = client
                    await self.refresh_tools()
                    self.last_error = None
                    self.generation += 1
                    if first:
                        first = False
                        task_status.started()
                    self._settled.set()
                    await self._restart.wait()
            except Exception as exc:
                if first:
                    raise
                self._client = None
                if self._restart.is_set():
                    continue  # the old session failed while shutting down for a restart: connect again now
                self.last_error = describe_exception(exc)
                self._settled.set()
                self._client = None
                await self._restart.wait()
            finally:
                self._client = None

    async def __aenter__(self) -> PreviewClient:
        task_group = anyio.create_task_group()
        await task_group.__aenter__()
        try:
            await task_group.start(self._session_loop)
        except BaseException as exc:
            await task_group.__aexit__(type(exc), exc, exc.__traceback__)
            raise
        self._task_group = task_group
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        task_group, self._task_group = self._task_group, None
        self._closing = True
        self._restart.set()
        if task_group is not None:
            await task_group.__aexit__(None, None, None)

    async def reconnect(self) -> bool:
        """Restart the session (and a stdio server process). Returns True if it is connected again."""
        async with self._lock:
            self._settled = anyio.Event()
            self._restart.set()
            await self._settled.wait()
            return self.connected

    # ------------------------------------------------------------------ info

    def describe_target(self) -> str:
        if isinstance(self.target, StdioTarget | HttpTarget):
            return self.target.describe()
        return "in-process server"

    @property
    def transport(self) -> Literal["stdio", "http", "in-process"]:
        if isinstance(self.target, StdioTarget):
            return "stdio"
        return "http" if isinstance(self.target, HttpTarget) else "in-process"

    def info(self) -> dict[str, Any]:
        client = self.client
        server_info = client.server_info
        version = client.protocol_version
        caps = client.server_capabilities
        return {
            "target": self.describe_target(),
            "transport": self.transport,
            "mode": self.mode,
            "protocolVersion": version,
            "era": "legacy initialize handshake" if version in HANDSHAKE_PROTOCOL_VERSIONS else "server/discover",
            "server": server_info.model_dump(by_alias=True, exclude_none=True) if server_info else None,
            "serverExtensions": caps.extensions or {},
            "serverSupportsApps": EXTENSION_ID in (caps.extensions or {}),
            "clientExtensions": {EXTENSION_ID: UI_EXTENSION_SETTINGS},
        }

    # ------------------------------------------------------------------ tools

    async def refresh_tools(self) -> list[Tool]:
        tools: list[Tool] = []
        cursor: str | None = None
        for _ in range(50):  # pagination guard
            result = await self.client.list_tools(cursor=cursor)
            tools.extend(result.tools)
            cursor = result.next_cursor
            if not cursor:
                break
        self._tools = {tool.name: tool for tool in tools}
        return tools

    async def get_tool(self, name: str) -> Tool | None:
        if name not in self._tools:
            await self.refresh_tools()
        return self._tools.get(name)

    async def call_tool(self, name: str, arguments: dict[str, Any] | None) -> CallToolResult:
        return await self.client.call_tool(name, arguments or {})

    # ------------------------------------------------------------------ resources

    async def list_resources(self) -> list[Resource]:
        resources: list[Resource] = []
        cursor: str | None = None
        for _ in range(50):
            result = await self.client.list_resources(cursor=cursor)
            resources.extend(result.resources)
            cursor = result.next_cursor
            if not cursor:
                break
        return resources

    async def read_app_resource(self, uri: str) -> AppResource:
        """Read a `ui://` resource and its listing metadata."""
        if not uri.startswith("ui://"):
            raise ResourceNotFound("only ui:// resources can be previewed")
        result = await self.client.read_resource(uri)
        contents: Sequence[TextResourceContents | BlobResourceContents] = result.contents
        item = next((c for c in contents if str(c.uri) == uri), contents[0] if contents else None)
        if item is None:
            raise ResourceNotFound(f"resource {uri} has no contents")
        html = item.text if isinstance(item, TextResourceContents) else base64.b64decode(item.blob).decode("utf-8")
        listing_meta: Mapping[str, Any] | None = None
        for resource in await self.list_resources():
            if str(resource.uri) == uri:
                listing_meta = resource.meta
                break
        return AppResource(
            uri=uri,
            mime_type=item.mime_type,
            html=html,
            content_meta=item.meta,
            listing_meta=listing_meta,
        )


def describe_exception(exc: BaseException) -> str:
    """A one-line description of the innermost error, unwrapping task-group exception groups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def default_python_command(module: str) -> StdioTarget:
    """A stdio target that runs `python -m <module>` with the current interpreter."""
    return StdioTarget(command=sys.executable, args=("-m", module))
