"""Preview host tests (AC8, AC9, AC10, AC12) plus its security hardening."""

from __future__ import annotations

import errno
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from mcp.server.apps import Apps, ResourceCsp, ResourcePermissions
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import Tool

from mcp_views.cli import build_parser
from mcp_views.preview.csp import SPEC_DEFAULT_CSP, build_csp, iframe_allow, validate_source
from mcp_views.preview.host import (
    PreviewConfig,
    bind_sockets,
    create_host_app,
    create_sandbox_app,
    host_page_csp,
    view_frame_ancestors_csp,
)
from mcp_views.preview.mcp_client import (
    UI_EXTENSION_SETTINGS,
    AppResource,
    HttpTarget,
    PreviewClient,
    StdioTarget,
    parse_http_url,
    parse_stdio_command,
    tool_ui,
)
from tests.helpers import free_port

pytestmark = pytest.mark.anyio

CONFIG = PreviewConfig.from_port(8765)
HOST = CONFIG.host_origin
SANDBOX = CONFIG.sandbox_origin
METRICS_URI = "ui://metrics-explorer/app.html"
FRAME_ANCESTORS_CSP = "frame-ancestors http://127.0.0.1:8765;"


# --------------------------------------------------------------------------- fixtures


def visibility_server() -> MCPServer:
    """A server with one tool per visibility, plus a model-only one, for AC12."""
    apps = Apps()
    uri = "ui://visibility/app.html"

    @apps.tool(resource_uri=uri, visibility=["model"])
    def model_only() -> str:
        return "model"

    @apps.tool(resource_uri=uri, visibility=["app"])
    def app_only() -> str:
        return "app"

    @apps.tool(resource_uri=uri)
    def both() -> str:
        return "both"

    @apps.tool(resource_uri=uri)
    def client_extensions(ctx: Context) -> dict[str, Any]:
        caps = ctx.client_capabilities
        return {"extensions": (caps.extensions if caps else None) or {}}

    apps.add_html_resource(
        uri,
        "<!doctype html><title>v</title>",
        csp=ResourceCsp(
            connect_domains=["https://api.example.com"],
            resource_domains=[
                "https://cdn.example.com",
                "https://evil.example.com; script-src *",
                "https://x.example.com\r\nSet-Cookie: a=b",
                "'unsafe-eval'",
                "data:",
                "*",
                "javascript://x",
                "https://a.example.com,https://b.example.com",
            ],
        ),
        permissions=ResourcePermissions(camera={}, clipboard_write={}),
    )
    return MCPServer("visibility", extensions=[apps])


TRAILING_NEWLINE_URI = "ui://trailing-newline/app.html"


def trailing_newline_csp_server() -> MCPServer:
    """A server whose declared CSP sources end in a newline (or carry non-ASCII port digits)."""
    apps = Apps()

    @apps.tool(resource_uri=TRAILING_NEWLINE_URI)
    def show() -> str:
        return "ok"

    apps.add_html_resource(
        TRAILING_NEWLINE_URI,
        "<!doctype html><title>t</title>",
        csp=ResourceCsp(
            connect_domains=["https://example.com\n"],
            resource_domains=[
                "https://cdn.example.com\n",
                "https://ok.example.com",
                "https://example.com:\u0668\u0660",
            ],
            frame_domains=["https://embed.example.com\r\n"],
            base_uri_domains=["https://base.example.com/\n"],
        ),
    )
    return MCPServer("trailing-newline", extensions=[apps])


@asynccontextmanager
async def preview(server: MCPServer) -> AsyncIterator[tuple[httpx.AsyncClient, httpx.AsyncClient, PreviewClient]]:
    async with PreviewClient(server) as client:
        host_app = create_host_app(client, CONFIG)
        sandbox_app = create_sandbox_app(client, CONFIG)
        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app=host_app), base_url=HOST) as host,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=sandbox_app), base_url=SANDBOX) as sandbox,
        ):
            yield host, sandbox, client


def post(host: httpx.AsyncClient, path: str, body: Any, origin: str | None = HOST, **headers: str) -> Any:
    sent = {"content-type": "application/json", **headers}
    if origin is not None:
        sent["origin"] = origin
    return host.post(path, json=body, headers=sent)


# --------------------------------------------------------------------------- AC8: transports and eras


async def test_ac8_stdio_auto_negotiates_2026_07_28() -> None:
    target = StdioTarget(command=sys.executable, args=("-m", "mcp_views.apps.metrics_explorer"))
    async with PreviewClient(target) as client:
        info = client.info()
        assert info["protocolVersion"] == "2026-07-28"
        assert info["era"] == "server/discover"
        assert info["serverSupportsApps"] is True
        result = await client.call_tool("open_metrics_explorer", {})
        assert result.structured_content is not None
        assert not result.is_error
        resource = await client.read_app_resource(METRICS_URI)
        assert resource.html.lower().startswith("<!doctype html>")


async def test_ac8_stdio_legacy_handshake() -> None:
    target = StdioTarget(command=sys.executable, args=("-m", "mcp_views.apps.metrics_explorer"))
    async with PreviewClient(target, mode="legacy") as client:
        assert client.info()["protocolVersion"] == "2025-11-25"
        assert client.info()["era"] == "legacy initialize handshake"
        assert await client.call_tool("query_metrics", {"dataset": "sales", "group_by": "region", "metric": "orders"})


@pytest.mark.parametrize(
    ("mode", "version"), [("auto", "2026-07-28"), ("2026-07-28", "2026-07-28"), ("legacy", "2025-11-25")]
)
async def test_ac8_streamable_http(http_metrics_server: str, mode: str, version: str) -> None:
    async with PreviewClient(HttpTarget(http_metrics_server), mode=mode) as client:
        assert client.info()["protocolVersion"] == version
        assert client.info()["transport"] == "http"
        tools = {tool.name for tool in await client.refresh_tools()}
        assert {"open_metrics_explorer", "query_metrics", "get_metric_detail"} <= tools
        result = await client.call_tool("open_metrics_explorer", {"group_by": "channel"})
        assert result.structured_content is not None
        assert result.structured_content["filters"]["group_by"] == "channel"


async def test_ac8_host_api_end_to_end_over_http(http_metrics_server: str) -> None:
    async with PreviewClient(HttpTarget(http_metrics_server)) as client:
        transport = httpx.ASGITransport(app=create_host_app(client, CONFIG))
        async with httpx.AsyncClient(transport=transport, base_url=HOST) as host:
            info = (await host.get("/api/info")).json()
            assert info["protocolVersion"] == "2026-07-28"
            response = await post(host, "/api/tools/call", {"name": "open_metrics_explorer", "arguments": {}})
            assert response.status_code == 200
            assert response.json()["result"]["structuredContent"]["kind"] == "explorer_state"


# --------------------------------------------------------------------------- AC9: advertised extension


def test_ac9_ui_extension_settings() -> None:
    assert UI_EXTENSION_SETTINGS == {"mimeTypes": ["text/html;profile=mcp-app"]}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_ac9_server_sees_ui_extension(mode: str) -> None:
    async with PreviewClient(visibility_server(), mode=mode) as client:
        result = await client.call_tool("client_extensions", {})
    assert result.structured_content == {
        "extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}
    }


async def test_ac9_info_reports_client_extension(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (host, _, _client):
        info = (await host.get("/api/info")).json()
    assert info["clientExtensions"] == {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}
    assert info["sandboxOrigin"] == "http://localhost:8766"
    assert info["hostOrigin"] == "http://127.0.0.1:8765"


# --------------------------------------------------------------------------- AC10: sandbox origin and CSP


def test_ac10_origins_differ() -> None:
    assert CONFIG.host_origin == "http://127.0.0.1:8765"
    assert CONFIG.sandbox_origin == "http://localhost:8766"
    assert CONFIG.host_origin != CONFIG.sandbox_origin


async def test_ac10_sandbox_serves_view_with_spec_default_csp(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (_, sandbox, _client):
        response = await sandbox.get("/view", params={"uri": METRICS_URI})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers.get_list("content-security-policy") == [SPEC_DEFAULT_CSP, FRAME_ANCESTORS_CSP]
    assert SPEC_DEFAULT_CSP == (
        "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; media-src 'self' data:; connect-src 'none';"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.text.lower().startswith("<!doctype html>")


async def test_ac10_resource_summary_for_host_page(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (host, _, _client):
        summary = (await host.get("/api/resource", params={"uri": METRICS_URI})).json()
    assert summary["isAppMimeType"] is True
    assert summary["csp"] == {"header": SPEC_DEFAULT_CSP, "source": "default", "domains": {}, "rejected": []}
    assert summary["prefersBorder"] is True


async def test_sandbox_rejects_non_ui_uris_and_unknown_resources(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (_, sandbox, _client):
        assert (await sandbox.get("/view", params={"uri": "file:///etc/passwd"})).status_code == 404
        assert (await sandbox.get("/view", params={"uri": "ui://nope/app.html"})).status_code == 502


async def test_declared_csp_is_sanitized() -> None:
    async with preview(visibility_server()) as (host, sandbox, _client):
        response = await sandbox.get("/view", params={"uri": "ui://visibility/app.html"})
        summary = (await host.get("/api/resource", params={"uri": "ui://visibility/app.html"})).json()
    view_csp, frame_ancestors = response.headers.get_list("content-security-policy")
    assert frame_ancestors == FRAME_ANCESTORS_CSP
    header = view_csp
    assert "https://cdn.example.com" in header
    assert "connect-src https://api.example.com;" in header
    for bad in ("evil", "Set-Cookie", "unsafe-eval", "data: ", "javascript", "a.example.com", " * "):
        assert bad not in header.replace("img-src 'self' data:", "").replace("media-src 'self' data:", ""), bad
    assert header.count(";") == 10
    assert summary["csp"]["source"] == "content"
    assert len(summary["csp"]["rejected"]) == 7
    assert summary["allow"] == "camera; clipboard-write"


async def test_view_is_framable_only_by_the_host_origin(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (_, sandbox, _client):
        response = await sandbox.get("/view", params={"uri": METRICS_URI})
    assert response.status_code == 200
    policies = response.headers.get_list("content-security-policy")
    assert len(policies) == 2  # two headers: the browser enforces both (intersection)
    assert policies[0] == SPEC_DEFAULT_CSP  # AC10: the View CSP is unchanged
    assert "frame-ancestors" not in policies[0]
    assert policies[1] == FRAME_ANCESTORS_CSP
    assert "frame-ancestors http://127.0.0.1:8765;" in policies[1]
    assert view_frame_ancestors_csp(CONFIG) == f"frame-ancestors {CONFIG.host_origin};"


@pytest.mark.parametrize("port", [0, -1, 65536, "8765", "8765\r\nX: y", 8765.0, True])
def test_preview_config_rejects_ports_that_are_not_header_safe(port: Any) -> None:
    with pytest.raises(ValueError, match="invalid port"):
        PreviewConfig(host_port=port, sandbox_port=8766)
    with pytest.raises(ValueError, match="invalid port"):
        PreviewConfig(host_port=8765, sandbox_port=port)


def test_preview_config_rejects_last_port() -> None:
    with pytest.raises(ValueError, match="invalid port"):
        PreviewConfig.from_port(65535)  # the sandbox would need 65536


async def test_trailing_newline_csp_sources_never_cause_500() -> None:
    async with preview(trailing_newline_csp_server()) as (host, sandbox, _client):
        view = await sandbox.get("/view", params={"uri": TRAILING_NEWLINE_URI})
        summary_response = await host.get("/api/resource", params={"uri": TRAILING_NEWLINE_URI})
    assert view.status_code == 200
    assert summary_response.status_code == 200
    view_csp, frame_ancestors = view.headers.get_list("content-security-policy")
    assert frame_ancestors == FRAME_ANCESTORS_CSP
    # The bad sources are dropped; the policy falls back to the safe values for each directive.
    assert "connect-src 'none';" in view_csp
    assert "frame-src 'none';" in view_csp
    assert "base-uri 'self';" in view_csp
    assert "https://ok.example.com" in view_csp
    for dropped in ("https://example.com", "cdn.example.com", "embed.example.com", "base.example.com"):
        assert dropped not in view_csp, dropped
    assert all(0x20 <= ord(ch) < 0x7F for ch in view_csp)
    summary = summary_response.json()
    assert summary["csp"]["header"] == view_csp
    assert len(summary["csp"]["rejected"]) == 5


# --------------------------------------------------------------------------- AC12: visibility enforcement


async def test_ac12_view_cannot_call_model_only_tool() -> None:
    async with preview(visibility_server()) as (host, _, _client):
        denied = await post(host, "/api/app/tools/call", {"name": "model_only", "arguments": {}})
        allowed_app = await post(host, "/api/app/tools/call", {"name": "app_only", "arguments": {}})
        allowed_both = await post(host, "/api/app/tools/call", {"name": "both"})
    assert denied.status_code == 403
    assert "not callable by the app" in denied.json()["error"]["message"]
    assert allowed_app.status_code == 200
    assert allowed_app.json()["result"]["structuredContent"] == {"result": "app"}
    assert allowed_both.status_code == 200


async def test_model_side_cannot_call_app_only_tool() -> None:
    async with preview(visibility_server()) as (host, _, _client):
        denied = await post(host, "/api/tools/call", {"name": "app_only"})
        allowed = await post(host, "/api/tools/call", {"name": "model_only"})
    assert denied.status_code == 403
    assert allowed.status_code == 200


async def test_unknown_tool_and_bad_payloads() -> None:
    async with preview(visibility_server()) as (host, _, _client):
        unknown = await post(host, "/api/app/tools/call", {"name": "does_not_exist"})
        no_name = await post(host, "/api/app/tools/call", {"arguments": {}})
        bad_args = await post(host, "/api/app/tools/call", {"name": "both", "arguments": [1]})
        not_object = await post(host, "/api/app/tools/call", [1, 2])
        bad_json = await host.post(
            "/api/app/tools/call", content=b"{", headers={"origin": HOST, "content-type": "application/json"}
        )
    assert unknown.status_code == 404
    assert no_name.status_code == 400
    assert bad_args.status_code == 400
    assert not_object.status_code == 400
    assert bad_json.status_code == 400


def make_tool(meta: dict[str, Any] | None) -> Tool:
    return Tool(name="t", input_schema={"type": "object"}, _meta=meta)  # type: ignore[call-arg]


def test_tool_ui_reads_both_metadata_locations() -> None:
    modern = tool_ui(make_tool({"ui": {"resourceUri": "ui://a/app.html", "visibility": ["app"]}}))
    assert (modern.resource_uri, modern.resource_uri_source, modern.visibility) == (
        "ui://a/app.html",
        "ui.resourceUri",
        ("app",),
    )
    legacy = tool_ui(make_tool({"ui/resourceUri": "ui://b/app.html"}))
    assert (legacy.resource_uri, legacy.resource_uri_source, legacy.visibility) == (
        "ui://b/app.html",
        "ui/resourceUri",
        ("model", "app"),
    )
    plain = tool_ui(make_tool(None))
    assert plain.resource_uri is None
    assert plain.visibility == ("model", "app")
    assert tool_ui(make_tool({"ui": {"resourceUri": "https://x/app.html"}})).resource_uri is None


@pytest.mark.parametrize("visibility", ["app", {"app": True}, [1], None])
def test_malformed_visibility_grants_nothing(visibility: object) -> None:
    ui: dict[str, Any] = {"resourceUri": "ui://a/app.html", "visibility": visibility}
    result = tool_ui(make_tool({"ui": ui}))
    if visibility is None:
        assert result.visibility == ("model", "app")
    else:
        assert result.visibility == ()
        assert not result.visible_to("app")
        assert not result.visible_to("model")


# --------------------------------------------------------------------------- CSRF, DNS rebinding, headers


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        (None, 403),
        ("http://evil.example", 403),
        ("http://localhost:8766", 403),
        ("http://127.0.0.1:8766", 403),
        ("null", 403),
        (HOST, 200),
    ],
)
async def test_mutating_endpoints_require_host_origin(origin: str | None, status: int) -> None:
    async with preview(visibility_server()) as (host, _, _client):
        for path in ("/api/tools/call", "/api/app/tools/call"):
            response = await post(host, path, {"name": "both"}, origin=origin)
            assert response.status_code == status, (path, origin)


async def test_mutating_endpoints_require_json_content_type() -> None:
    async with preview(visibility_server()) as (host, _, _client):
        response = await host.post(
            "/api/app/tools/call",
            content=b'{"name": "both"}',
            headers={"origin": HOST, "content-type": "text/plain"},
        )
        get = await host.get("/api/app/tools/call")
    assert response.status_code == 415
    assert get.status_code == 405


async def test_host_header_is_enforced(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (host, sandbox, _client):
        rebinding = await host.get("/api/info", headers={"host": "attacker.example:8765"})
        swapped = await sandbox.get("/view", params={"uri": METRICS_URI}, headers={"host": "127.0.0.1:8766"})
    assert rebinding.status_code == 400
    assert swapped.status_code == 400


async def test_host_page_headers(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (host, _, _client):
        page = await host.get("/")
        script = await host.get("/static/host.js")
        missing = await host.get("/static/../host.py")
        other = await host.get("/static/secret.txt")
    assert page.status_code == 200
    assert page.headers["content-security-policy"] == host_page_csp(CONFIG)
    assert "frame-src http://localhost:8766;" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    assert script.headers["content-type"].startswith("text/javascript")
    assert missing.status_code == 404
    assert other.status_code == 404


async def test_tools_listing_for_picker(metrics_server: MCPServer) -> None:
    async with preview(metrics_server) as (host, _, _client):
        tools = {tool["name"]: tool for tool in (await host.get("/api/tools")).json()["tools"]}
    assert tools["open_metrics_explorer"]["visibility"] == ["model", "app"]
    assert tools["open_metrics_explorer"]["resourceUriSource"] == "ui.resourceUri"
    assert tools["query_metrics"]["visibility"] == ["app"]


# --------------------------------------------------------------------------- CSP builder and helpers


@pytest.mark.parametrize(
    "source",
    ["https://cdn.example.com", "https://*.example.com", "wss://rt.example.com:8443", "http://localhost:3000/api/"],
)
def test_valid_csp_sources(source: str) -> None:
    assert validate_source(source) == source


@pytest.mark.parametrize(
    "source",
    [
        "cdn.example.com",
        "https://",
        "*",
        "https://*",
        "'self'",
        "data:",
        "blob:",
        "ftp://example.com",
        "javascript:alert(1)",
        "https://example.com;script-src *",
        "https://example.com script-src",
        "https://example.com\nX: y",
        "https://example.com\n",
        "https://example.com/\n",
        "https://example.com:443\n",
        "https://example.com\r\n",
        "https://example.com:\u0668\u0660",
        "https://example.com\x00",
        "https://a.example.com,https://b.example.com",
        "https://example.com:99999",
        "https://exa'mple.com",
        "https://" + "a" * 300 + ".com",
        42,
        None,
    ],
)
def test_invalid_csp_sources(source: object) -> None:
    assert validate_source(source) is None


def test_build_csp_shapes() -> None:
    assert build_csp(None).header == SPEC_DEFAULT_CSP
    not_object = build_csp("default-src *")
    assert not_object.header == SPEC_DEFAULT_CSP
    assert not_object.rejected
    empty = build_csp({})
    assert "connect-src 'none'" in empty.header
    assert "frame-src 'none'" in empty.header
    assert "base-uri 'self'" in empty.header
    full = build_csp(
        {
            "connectDomains": ["https://api.example.com"],
            "frameDomains": ["https://embed.example.com"],
            "baseUriDomains": ["https://base.example.com"],
            "resourceDomains": "https://not-a-list.example.com",
        },
        "listing",
    )
    assert "frame-src https://embed.example.com;" in full.header
    assert "base-uri https://base.example.com;" in full.header
    assert "not-a-list" not in full.header
    assert full.rejected == ["resourceDomains: expected a list"]
    assert full.source == "listing"


def test_csp_location_prefers_content_item() -> None:
    def resource(content: dict[str, Any] | None, listing: dict[str, Any] | None) -> AppResource:
        return AppResource(uri="ui://a", mime_type=None, html="", content_meta=content, listing_meta=listing)

    content = {"ui": {"csp": {"connectDomains": ["https://content.example.com"]}}}
    listing = {"ui": {"csp": {"connectDomains": ["https://listing.example.com"]}, "prefersBorder": True}}
    assert resource(content, listing).csp_meta() == (content["ui"]["csp"], "content")
    assert resource(None, listing).csp_meta() == (listing["ui"]["csp"], "listing")
    assert resource(None, None).csp_meta() == (None, "default")
    assert resource(content, listing).ui_meta()["prefersBorder"] is True


def test_iframe_allow() -> None:
    assert iframe_allow({"camera": {}, "microphone": {}, "geolocation": True, "clipboardWrite": {}}) == (
        "camera; microphone; geolocation; clipboard-write"
    )
    assert iframe_allow({"camera": "yes; geolocation *"}) == ""
    assert iframe_allow(None) == ""


def test_cli_target_parsing() -> None:
    target = parse_stdio_command("uv run metrics-explorer --flag")
    assert (target.command, target.args) == ("uv", ("run", "metrics-explorer", "--flag"))
    assert parse_stdio_command('"python" -m x').command == "python"
    with pytest.raises(ValueError, match="needs a command"):
        parse_stdio_command("   ")
    assert parse_http_url("http://127.0.0.1:8000/mcp").url == "http://127.0.0.1:8000/mcp"
    with pytest.raises(ValueError, match="http"):
        parse_http_url("ftp://x")


def test_cli_requires_exactly_one_target() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["preview"])
    with pytest.raises(SystemExit):
        parser.parse_args(["preview", "--stdio", "x", "--http", "http://y"])
    with pytest.raises(SystemExit):
        parser.parse_args(["preview", "--stdio", "x", "--mode", "2025-11-25"])
    args = parser.parse_args(["preview", "--http", "http://127.0.0.1:8000/mcp", "--mode", "legacy", "--port", "9000"])
    assert (args.http, args.mode, args.port) == ("http://127.0.0.1:8000/mcp", "legacy", 9000)


def test_bind_sockets_loopback_only_and_port_in_use() -> None:
    config = PreviewConfig.from_port(free_port(count=2))
    host_sockets, sandbox_sockets = bind_sockets(config)
    try:
        assert [s.getsockname()[:2] for s in host_sockets] == [("127.0.0.1", config.host_port)]
        assert {s.getsockname()[0] for s in sandbox_sockets} <= {"127.0.0.1", "::1"}
        assert sandbox_sockets[0].getsockname()[:2] == ("127.0.0.1", config.sandbox_port)
        for sock in host_sockets + sandbox_sockets:  # already listening: a client can connect
            with socket.create_connection(sock.getsockname()[:2], timeout=2):
                pass
        with pytest.raises(OSError) as excinfo:  # noqa: PT011 - the message is OS-specific; errno is checked
            bind_sockets(config)
        in_use = {errno.EADDRINUSE, errno.EACCES, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE)}
        assert excinfo.value.errno in in_use
    finally:
        for sock in host_sockets + sandbox_sockets:
            sock.close()
