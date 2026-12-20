"""Contract tests for the card-based example apps (Gallery and Catalog)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, TextResourceContents

from mcp_views.apps.catalog import data as catalog_data
from mcp_views.apps.catalog.server import mcp as catalog_server
from mcp_views.apps.gallery.server import mcp as gallery_server
from mcp_views.cards import ViewEnvelope
from tests.helpers import connect

pytestmark = pytest.mark.anyio

APP_MIME = "text/html;profile=mcp-app"


def text_of(result: CallToolResult) -> str:
    texts = [item.text for item in result.content if isinstance(item, TextContent)]
    assert texts, "every card result carries a text fallback"
    return "\n".join(texts)


def actions_in(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if node.get("type") == "action":
            yield node
        for value in node.values():
            yield from actions_in(value)
    elif isinstance(node, list):
        for value in node:
            yield from actions_in(value)


async def check_app(server: MCPServer, calls: list[tuple[str, dict[str, Any]]], mode: str) -> list[CallToolResult]:
    async with connect(server, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        resources = {str(r.uri): r for r in (await client.list_resources()).resources}
        for tool in tools.values():
            assert tool.meta is not None
            uri = tool.meta["ui"]["resourceUri"]
            assert uri in resources
            item = (await client.read_resource(uri)).contents[0]
            assert isinstance(item, TextResourceContents)
            assert item.mime_type == APP_MIME
            assert item.text.lower().startswith("<!doctype html>")
            assert "<script src" not in item.text.lower()
        results = [await client.call_tool(name, args) for name, args in calls]
    for (name, _), result in zip(calls, results, strict=True):
        assert not result.is_error, name
        assert result.structured_content is not None
        ViewEnvelope.model_validate(result.structured_content)
        text_of(result)
        # Every tool action points at a registered tool the View is allowed to call.
        for action in actions_in(result.structured_content):
            if action["kind"] == "tool":
                target = tools[action["tool_name"]]
                assert target.meta is not None
                assert "app" in target.meta["ui"].get("visibility", ["model", "app"]), action
    return results


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_gallery_contract(mode: str) -> None:
    results = await check_app(
        gallery_server,
        [
            ("show_gallery", {}),
            ("show_gallery", {"section": "diff"}),
            ("gallery_refresh", {"item": "notebook"}),
            ("gallery_apply", {}),
            ("show_brand_theme", {}),
            ("gallery_triage", {"issue": "1042"}),
        ],
        mode,
    )
    full = results[0].structured_content
    assert full is not None
    dumped = json.dumps(full)
    for kind in ("card", "carousel", "stack", "grid", "diff", "field", "metric", "table", "list", "timeline", "image"):
        assert f'"type": "{kind}"' in dumped, kind
    for variant in ("native", "status", "hero"):
        assert f'"variant": "{variant}"' in dumped, variant
    kinds = {action["kind"] for action in actions_in(full)}
    assert kinds == {"prompt", "tool", "link"}
    # The gallery declares no resourceDomains: the external image URL never reaches the View or the text.
    assert "images.example.com" not in dumped
    assert "images.example.com" not in text_of(results[0])
    # The brand showcase carries a tool-level Theme (light and dark) and a per-view override.
    brand = results[4].structured_content
    assert brand is not None
    assert brand["theme"]["accent"] == "#2563EB"
    assert brand["theme"]["dark"]["surface"] == "#0B1628"
    # Dark mode keeps the base accent (#2563EB, white text); the urgent override sets only a border.
    assert {"accent", "accent_text"}.isdisjoint(brand["theme"]["dark"])
    assert '"theme": {"border": "#2563EB"}' in json.dumps(brand["view"])
    assert '"accent": "#0B1628"' not in json.dumps(brand["view"])
    assert "#2563EB" not in text_of(results[4])
    triaged = results[5].structured_content
    assert triaged is not None
    assert triaged["theme"]["accent"] == "#2563EB"


async def test_gallery_app_only_tools() -> None:
    async with connect(gallery_server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert tools["show_gallery"].meta is not None
    assert "visibility" not in tools["show_gallery"].meta["ui"]
    for name in ("gallery_refresh", "gallery_apply", "gallery_triage"):
        meta = tools[name].meta
        assert meta is not None
        assert meta["ui"]["visibility"] == ["app"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_catalog_contract(mode: str) -> None:
    book = catalog_data.BOOKS[0]
    results = await check_app(
        catalog_server,
        [
            ("browse_catalog", {}),
            ("browse_catalog", {"genre": "Nonfiction"}),
            ("book_details", {"book_id": book.id}),
            ("check_stock", {"book_id": book.id}),
            ("preview_release", {"book_id": book.id}),
        ],
        mode,
    )
    browse = results[0].structured_content
    assert browse is not None
    assert browse["view"]["type"] == "carousel"
    assert len(browse["view"]["cards"]) == len(catalog_data.BOOKS)
    # Signed cover URLs from the declared domain reach the View, never the text fallback.
    assert book.cover_url in json.dumps(browse)
    for result in results:
        assert "signature=" not in text_of(result)
        assert "covers.example.com" not in text_of(result)
    nonfiction = results[1].structured_content
    assert nonfiction is not None
    assert {card["header"] for card in nonfiction["view"]["cards"]} == {"Nonfiction"}
    diff = results[4].structured_content
    assert diff is not None
    assert diff["view"]["type"] == "diff"
    assert diff["view"]["confirm_action"]["tool_name"] == "apply_release"


async def test_catalog_resource_declares_cover_domain() -> None:
    async with connect(catalog_server) as client:
        resources = (await client.list_resources()).resources
    assert [r.meta for r in resources] == [
        {"ui": {"csp": {"resourceDomains": [catalog_data.COVER_DOMAIN]}, "prefersBorder": False}}
    ]


async def test_catalog_unknown_book_is_an_error_with_text() -> None:
    async with connect(catalog_server) as client:
        result = await client.call_tool("book_details", {"book_id": "missing"})
    assert result.is_error
    assert "No book with id 'missing'" in text_of(result)
    assert result.structured_content is not None
    assert result.structured_content["view"]["status"]["state"] == "error"


async def test_catalog_release_flow() -> None:
    book = catalog_data.BOOKS[1]
    async with connect(catalog_server) as client:
        applied = await client.call_tool("apply_release", {"book_id": book.id})
        details = await client.call_tool("book_details", {"book_id": book.id})
    assert "Release applied" in text_of(applied)
    assert f"${catalog_data.proposed_price(book):.2f}" in text_of(details)
