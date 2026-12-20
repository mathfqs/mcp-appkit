"""Declarative, typed card views for MCP Apps.

Build a view from Pydantic models, return it from a tool, and mcp-views renders
it in a self-contained, CSP-friendly HTML View (no Node.js, no CDN), with an
automatic text fallback for text-only clients and the model.

    from mcp_views.cards import Action, Badge, Card, Field, MCPViews

    app = MCPViews("hello-cards")

    @app.card_tool(description="Greet someone with a card.")
    def greet(name: str = "world") -> Card:
        return Card(
            title=f"Hello, {name}!",
            badge=Badge(label="new", tone="info"),
            body=[Field(label="Name", value=name)],
            actions=[Action.prompt("Say more", f"Tell me a fun fact about the name {name}.")],
        )

    if __name__ == "__main__":
        app.run()
"""

from mcp_views.cards.app import MCPViews, slugify
from mcp_views.cards.media import media_url_allowed, normalize_resource_domains, sanitize_media
from mcp_views.cards.models import (
    Action,
    ActionKind,
    ActionStyle,
    Avatar,
    Badge,
    Block,
    Card,
    CardList,
    Carousel,
    Diff,
    DiffField,
    DiffLine,
    Field,
    Grid,
    Image,
    List,
    ListBlock,
    ListItem,
    ListSection,
    Metric,
    Node,
    Stack,
    State,
    Status,
    Table,
    Text,
    Theme,
    Timeline,
    TimelineItem,
    Tone,
    Trend,
    Variant,
    View,
    ViewEnvelope,
    ViewModel,
    merge_themes,
)
from mcp_views.cards.render import card_result, render_card_app_html, validate_view
from mcp_views.cards.text import render_text_fallback

CardApp = MCPViews
"""Alias of `MCPViews`."""

__all__ = [
    "Action",
    "ActionKind",
    "ActionStyle",
    "Avatar",
    "Badge",
    "Block",
    "Card",
    "CardApp",
    "CardList",
    "Carousel",
    "Diff",
    "DiffField",
    "DiffLine",
    "Field",
    "Grid",
    "Image",
    "List",
    "ListBlock",
    "ListItem",
    "ListSection",
    "MCPViews",
    "Metric",
    "Node",
    "Stack",
    "State",
    "Status",
    "Table",
    "Text",
    "Theme",
    "Timeline",
    "TimelineItem",
    "Tone",
    "Trend",
    "Variant",
    "View",
    "ViewEnvelope",
    "ViewModel",
    "card_result",
    "media_url_allowed",
    "merge_themes",
    "normalize_resource_domains",
    "render_card_app_html",
    "render_text_fallback",
    "sanitize_media",
    "slugify",
    "validate_view",
]
