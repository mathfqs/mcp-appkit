"""The local preview host: two Starlette apps on two loopback origins.

- Host origin, `http://127.0.0.1:<port>`: the host page (`static/host.html` and
  `host.js`) and a small JSON API backed by the MCP client.
- Sandbox origin, `http://localhost:<port + 1>`: serves the View HTML from
  `resources/read` with a `Content-Security-Policy` header built from
  `_meta.ui.csp`. A different host name is a different origin, which is what
  the spec requires for web hosts. The host page embeds it in an iframe with
  `sandbox="allow-scripts allow-same-origin allow-forms"` and talks to it with
  `postMessage` (single cross-origin iframe design).

Hardening:

- Both servers bind to loopback only (127.0.0.1, plus [::1] for the sandbox
  because browsers may resolve `localhost` there) and accept only their own
  `Host` header (blocks DNS rebinding).
- Mutating `/api/*` endpoints require `Origin` equal to the host origin and a
  JSON body (blocks cross-site request forgery from other local pages).
- The View is also served with `frame-ancestors <host origin>` (a second CSP
  header), so only the host page can embed it.
- `tools/call` coming from a View goes through `/api/app/tools/call`, which
  rejects tools whose `_meta.ui.visibility` excludes `"app"`. Calls made as the
  model go through `/api/tools/call`, which requires `"model"`.

Hot reload (v0.2): `POST /api/reload` (same CSRF rules) restarts the MCP session
(and a stdio server process) and bumps a generation counter; with `--watch`, a
file watcher does the same on every change. The host page polls
`GET /api/reload-state` and remounts the View when the generation changes.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import socket
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import anyio
import uvicorn
from mcp.server.apps import APP_MIME_TYPE
from mcp.shared.exceptions import MCPError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from mcp_views import __version__
from mcp_views.csp import build_csp, iframe_allow
from mcp_views.preview.mcp_client import AppResource, NotConnected, PreviewClient, ResourceNotFound, tool_ui
from mcp_views.preview.watch import Watcher

logger = logging.getLogger("mcp_views.preview")

STATIC_DIR = Path(__file__).parent / "static"
LOOPBACK = "127.0.0.1"
LOOPBACK_V6 = "::1"
_IPV6_UNAVAILABLE = {errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT, getattr(errno, "WSAEADDRNOTAVAIL", -1)}
MAX_BODY_BYTES = 1_000_000
LISTEN_BACKLOG = 2048  # uvicorn's default backlog

_STATIC_FILES = {
    "host.js": "text/javascript; charset=utf-8",
    "host.css": "text/css; charset=utf-8",
}


@dataclass(frozen=True)
class PreviewConfig:
    host_port: int
    sandbox_port: int

    def __post_init__(self) -> None:
        # The origins below go into HTTP headers (CSP frame-src / frame-ancestors),
        # so the ports must be plain integers in range: nothing else can reach a header.
        for port in (self.host_port, self.sandbox_port):
            if type(port) is not int or not 0 < port <= 65535:
                raise ValueError(f"invalid port: {port!r}")

    @classmethod
    def from_port(cls, port: int) -> PreviewConfig:
        return cls(host_port=port, sandbox_port=port + 1)

    @property
    def host_origin(self) -> str:
        return f"http://{LOOPBACK}:{self.host_port}"

    @property
    def sandbox_origin(self) -> str:
        return f"http://localhost:{self.sandbox_port}"


@dataclass
class ReloadState:
    """Hot reload bookkeeping shared by the host API and the file watcher."""

    watching: tuple[str, ...] = ()
    generation: int = 0
    reason: str | None = None
    changed: tuple[str, ...] = ()
    error: str | None = None
    at: float | None = None
    _lock: anyio.Lock = field(default_factory=anyio.Lock, repr=False)

    def as_json(self) -> dict[str, Any]:
        return {
            "generation": self.generation,
            "watching": list(self.watching),
            "reason": self.reason,
            "changed": list(self.changed)[:20],
            "error": self.error,
            "at": self.at,
        }

    async def trigger(self, client: PreviewClient, reason: str, changed: Sequence[str] = ()) -> None:
        """Restart the MCP session (picking up server code changes) and bump the generation."""
        async with self._lock:
            ok = await client.reconnect()
            self.error = None if ok else (client.last_error or "the MCP server did not restart")
            self.generation += 1
            self.reason = reason
            self.changed = tuple(changed)
            self.at = time.time()
            if ok:
                logger.info("Reloaded (%s)", reason)
            else:
                logger.warning("Reload failed (%s): %s", reason, self.error)


def host_page_csp(config: PreviewConfig) -> str:
    return (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        f"connect-src 'self'; frame-src {config.sandbox_origin}; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none';"
    )


def view_frame_ancestors_csp(config: PreviewConfig) -> str:
    """The extra CSP sent with every View: only the host page origin may embed it."""
    return f"frame-ancestors {config.host_origin};"


_COMMON_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _error(status: int, code: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=_COMMON_HEADERS)


def _json(payload: Any) -> JSONResponse:
    return JSONResponse(payload, headers=_COMMON_HEADERS)


# --------------------------------------------------------------------------- request guards


async def _read_json_body(request: Request, config: PreviewConfig) -> dict[str, Any] | JSONResponse:
    """Enforce same-origin JSON POSTs and return the parsed object (or an error response)."""
    origin = request.headers.get("origin")
    if origin != config.host_origin:
        return _error(403, -32600, "Cross-origin request rejected: Origin must be the preview host origin.")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return _error(415, -32600, "Content-Type must be application/json.")
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        return _error(413, -32600, "Request body too large.")
    try:
        payload = json.loads(body or b"null")
    except ValueError:
        return _error(400, -32700, "Request body is not valid JSON.")
    if not isinstance(payload, dict):
        return _error(400, -32600, "Request body must be a JSON object.")
    return payload


# --------------------------------------------------------------------------- host app


def _resource_summary(resource: AppResource, config: PreviewConfig) -> dict[str, Any]:
    csp_value, csp_location = resource.csp_meta()
    csp = build_csp(csp_value, csp_location)
    ui = resource.ui_meta()
    return {
        "uri": resource.uri,
        "mimeType": resource.mime_type,
        "isAppMimeType": resource.mime_type == APP_MIME_TYPE,
        "ui": ui,
        "csp": {"header": csp.header, "source": csp.source, "domains": csp.domains, "rejected": csp.rejected},
        "allow": iframe_allow(ui.get("permissions")),
        "prefersBorder": ui.get("prefersBorder") is True,
        "bytes": len(resource.html.encode("utf-8")),
    }


def _not_connected(exc: NotConnected) -> JSONResponse:
    return _error(503, -32000, f"The MCP server is not connected: {exc}")


def create_host_app(client: PreviewClient, config: PreviewConfig, reload: ReloadState | None = None) -> Starlette:
    reload_state = reload if reload is not None else ReloadState()
    page_headers = {
        **_COMMON_HEADERS,
        "Content-Security-Policy": host_page_csp(config),
        "X-Frame-Options": "DENY",
    }

    async def index(request: Request) -> Response:
        html = (STATIC_DIR / "host.html").read_text(encoding="utf-8")
        return Response(html, media_type="text/html; charset=utf-8", headers=page_headers)

    async def static(request: Request) -> Response:
        name = request.path_params["name"]
        if name not in _STATIC_FILES:
            return PlainTextResponse("Not found", status_code=404, headers=_COMMON_HEADERS)
        body = (STATIC_DIR / name).read_bytes()
        return Response(body, media_type=_STATIC_FILES[name], headers=page_headers)

    async def info(request: Request) -> Response:
        try:
            details = client.info()
        except NotConnected as exc:
            return _not_connected(exc)
        return _json(
            {
                **details,
                "hostOrigin": config.host_origin,
                "sandboxOrigin": config.sandbox_origin,
                "hostVersion": __version__,
                "reload": reload_state.as_json(),
            }
        )

    async def tools(request: Request) -> Response:
        items: list[dict[str, Any]] = []
        try:
            listed = await client.refresh_tools()
        except NotConnected as exc:
            return _not_connected(exc)
        for tool in listed:
            ui = tool_ui(tool)
            items.append(
                {
                    "name": tool.name,
                    "title": tool.title,
                    "description": tool.description,
                    "inputSchema": tool.input_schema,
                    "resourceUri": ui.resource_uri,
                    "resourceUriSource": ui.resource_uri_source,
                    "visibility": list(ui.visibility),
                }
            )
        return _json({"tools": items})

    async def resource(request: Request) -> Response:
        uri = request.query_params.get("uri", "")
        try:
            app_resource = await client.read_app_resource(uri)
        except ResourceNotFound as exc:
            return _error(404, -32002, str(exc))
        except NotConnected as exc:
            return _not_connected(exc)
        except MCPError as exc:
            return _error(502, exc.error.code, exc.error.message)
        return _json(_resource_summary(app_resource, config))

    def call_endpoint(audience: Literal["model", "app"]) -> Callable[[Request], Awaitable[Response]]:
        async def endpoint(request: Request) -> Response:
            payload = await _read_json_body(request, config)
            if isinstance(payload, JSONResponse):
                return payload
            name = payload.get("name")
            arguments = payload.get("arguments")
            if not isinstance(name, str) or not name:
                return _error(400, -32602, "'name' must be a non-empty string.")
            if arguments is not None and not isinstance(arguments, dict):
                return _error(400, -32602, "'arguments' must be an object.")
            try:
                tool = await client.get_tool(name)
            except NotConnected as exc:
                return _not_connected(exc)
            if tool is None:
                return _error(404, -32602, f"Unknown tool: {name}")
            ui = tool_ui(tool)
            if not ui.visible_to(audience):
                who = "the app (View)" if audience == "app" else "the model"
                return _error(
                    403,
                    -32600,
                    f"Tool '{name}' is not callable by {who}: its visibility is {list(ui.visibility)}.",
                )
            try:
                result = await client.call_tool(name, arguments)
            except NotConnected as exc:
                return _not_connected(exc)
            except MCPError as exc:
                return _error(502, exc.error.code, exc.error.message)
            return _json({"result": result.model_dump(mode="json", by_alias=True, exclude_none=True)})

        return endpoint

    async def reload_info(request: Request) -> Response:
        return _json(reload_state.as_json())

    async def reload_now(request: Request) -> Response:
        payload = await _read_json_body(request, config)
        if isinstance(payload, JSONResponse):
            return payload
        await reload_state.trigger(client, "manual")
        return _json(reload_state.as_json())

    routes = [
        Route("/", index),
        Route("/static/{name}", static),
        Route("/api/info", info),
        Route("/api/reload-state", reload_info),
        Route("/api/reload", reload_now, methods=["POST"]),
        Route("/api/tools", tools),
        Route("/api/resource", resource),
        Route("/api/tools/call", call_endpoint("model"), methods=["POST"]),
        Route("/api/app/tools/call", call_endpoint("app"), methods=["POST"]),
    ]
    return Starlette(routes=routes, middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=[LOOPBACK])])


# --------------------------------------------------------------------------- sandbox app


def create_sandbox_app(client: PreviewClient, config: PreviewConfig) -> Starlette:
    async def view(request: Request) -> Response:
        uri = request.query_params.get("uri", "")
        try:
            resource = await client.read_app_resource(uri)
        except ResourceNotFound as exc:
            return PlainTextResponse(str(exc), status_code=404, headers=_COMMON_HEADERS)
        except NotConnected as exc:
            return PlainTextResponse(f"MCP server not connected: {exc}", 503, headers=_COMMON_HEADERS)
        except MCPError as exc:
            return PlainTextResponse(f"resources/read failed: {exc.error.message}", 502, headers=_COMMON_HEADERS)
        if resource.mime_type != APP_MIME_TYPE:
            return PlainTextResponse(
                f"Refusing to render {uri}: mimeType is {resource.mime_type!r}, expected {APP_MIME_TYPE!r}.",
                status_code=415,
                headers=_COMMON_HEADERS,
            )
        csp_value, csp_location = resource.csp_meta()
        csp = build_csp(csp_value, csp_location)
        if csp.rejected:
            logger.warning("Ignored invalid CSP entries for %s: %s", uri, "; ".join(csp.rejected))
        headers = {**_COMMON_HEADERS, "Content-Security-Policy": csp.header}
        response = Response(resource.html, media_type="text/html; charset=utf-8", headers=headers)
        # A second policy, enforced together with the View CSP above (browsers apply every
        # CSP header, so the effective policy is their intersection): only the host page may
        # frame the View. Another page or tab cannot embed it and race the host to
        # `ui/initialize`, where the View pins its parent origin.
        response.headers.append("Content-Security-Policy", view_frame_ancestors_csp(config))
        return response

    async def root(request: Request) -> Response:
        return PlainTextResponse("mcp-views preview sandbox origin", headers=_COMMON_HEADERS)

    routes = [Route("/", root), Route("/view", view)]
    return Starlette(routes=routes, middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["localhost"])])


# --------------------------------------------------------------------------- serving


def _listen_socket(family: socket.AddressFamily, address: str, port: int) -> socket.socket:
    """Return a socket bound to `address:port` and already listening.

    Listening right away matters on POSIX: with SO_REUSEADDR (needed to restart
    quickly over TIME_WAIT connections), Linux lets two sockets bind the same
    address while neither listens, so a second preview on the same port would
    go unnoticed. Once a socket listens, any other bind fails with EADDRINUSE.
    uvicorn's `create_server(sock=...)` calls `listen()` again; that is harmless.
    """
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if os.name != "nt":  # On Windows SO_REUSEADDR would allow another process to take the port.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind((address, port))
        sock.listen(LISTEN_BACKLOG)
    except BaseException:
        sock.close()
        raise
    return sock


def bind_sockets(config: PreviewConfig) -> tuple[list[socket.socket], list[socket.socket]]:
    """Bind the host and sandbox listening sockets, loopback only.

    The host page uses 127.0.0.1. The sandbox URL uses the name `localhost`, which
    browsers may resolve to ::1 first, so the sandbox also binds [::1] when IPv6
    is available: no other local process can answer for the sandbox origin.

    Raises:
        OSError: If a port is already in use.
    """
    host_sockets: list[socket.socket] = []
    sandbox_sockets: list[socket.socket] = []
    try:
        host_sockets.append(_listen_socket(socket.AF_INET, LOOPBACK, config.host_port))
        sandbox_sockets.append(_listen_socket(socket.AF_INET, LOOPBACK, config.sandbox_port))
        if socket.has_ipv6:
            try:
                sandbox_sockets.append(_listen_socket(socket.AF_INET6, LOOPBACK_V6, config.sandbox_port))
            except OSError as exc:
                if exc.errno not in _IPV6_UNAVAILABLE:
                    raise
    except BaseException:
        for sock in host_sockets + sandbox_sockets:
            sock.close()
        raise
    return host_sockets, sandbox_sockets


async def serve(
    client: PreviewClient,
    config: PreviewConfig,
    *,
    sockets: tuple[list[socket.socket], list[socket.socket]] | None = None,
    log_level: str = "warning",
    on_ready: Callable[[], None] | None = None,
    watch: Sequence[str | Path] = (),
    on_reload: Callable[[ReloadState], None] | None = None,
) -> None:
    """Serve both origins until interrupted. `client` must already be connected.

    With `watch`, every change under those paths restarts the MCP session (and a
    stdio server) and tells the host page to remount the View.
    """
    host_sockets, sandbox_sockets = sockets if sockets is not None else bind_sockets(config)
    watcher = Watcher(watch) if watch else None
    reload_state = ReloadState(watching=tuple(str(path) for path in watcher.paths) if watcher else ())
    plan = [
        (create_host_app(client, config, reload_state), config.host_port, host_sockets),
        (create_sandbox_app(client, config), config.sandbox_port, sandbox_sockets),
    ]
    servers = [
        (
            uvicorn.Server(
                uvicorn.Config(app, host=LOOPBACK, port=port, log_level=log_level, lifespan="off", access_log=False)
            ),
            socks,
        )
        for app, port, socks in plan
    ]

    watch_scope = anyio.CancelScope()

    async def run(server: uvicorn.Server, socks: list[socket.socket]) -> None:
        try:
            await server.serve(sockets=socks)
        finally:
            for other, _ in servers:
                other.should_exit = True
            watch_scope.cancel()

    async def announce() -> None:
        while not all(server.started for server, _ in servers):
            if any(server.should_exit for server, _ in servers):
                return
            await anyio.sleep(0.05)
        if on_ready is not None:
            on_ready()

    async def on_change(changed: list[str]) -> None:
        await reload_state.trigger(client, "watch", changed)
        if on_reload is not None:
            on_reload(reload_state)

    async def watch_files(active: Watcher) -> None:
        with watch_scope:
            await active.run(on_change)

    try:
        async with anyio.create_task_group() as tg:
            for server, socks in servers:
                tg.start_soon(run, server, socks)
            tg.start_soon(announce)
            if watcher is not None:
                tg.start_soon(watch_files, watcher)
    finally:
        for sock in host_sockets + sandbox_sockets:
            sock.close()
