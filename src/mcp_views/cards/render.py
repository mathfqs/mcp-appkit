"""Turn card views into MCP results and into the self-contained card View HTML."""

from __future__ import annotations

import html as html_lib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from mcp.types import CallToolResult, TextContent
from pydantic import TypeAdapter

from mcp_views import __version__
from mcp_views.cards.media import normalize_resource_domains, sanitize_media
from mcp_views.cards.models import Theme, View, ViewEnvelope, ViewModel
from mcp_views.cards.text import render_text_fallback
from mcp_views.ui import (
    BRIDGE_PLACEHOLDER,
    THEME_PLACEHOLDER,
    bridge_script,
    inline_blocks,
    json_script_block,
    script_block,
    style_block,
    theme_style,
)

ASSETS_DIR = Path(__file__).parent / "assets"
CARDS_JS = ASSETS_DIR / "cards.js"
CARDS_CSS = ASSETS_DIR / "cards.css"
CARD_APP_HTML = ASSETS_DIR / "card_app.html"
CONFIG_ELEMENT_ID = "mcp-views-config"

_VIEW_ADAPTER: TypeAdapter[ViewModel] = TypeAdapter(View)


def validate_view(view: ViewModel | Mapping[str, Any]) -> ViewModel:
    """Validate a view given as a model or as plain JSON data."""
    if isinstance(view, Mapping):
        return _VIEW_ADAPTER.validate_python(dict(view))
    return _VIEW_ADAPTER.validate_python(view)


def card_result(
    view: ViewModel | Mapping[str, Any],
    text: str | None = None,
    resource_domains: Sequence[str] | None = None,
    *,
    is_error: bool = False,
    theme: Theme | None = None,
) -> CallToolResult:
    """A `CallToolResult` for a card view.

    - `structuredContent`: the validated view, with any `Avatar.src`/`Image.src`
      outside `resource_domains` removed (the View shows its empty state instead),
      plus `theme` (tokens for the whole view; a view's own `theme` wins over it).
    - `content`: `text` if given, else the automatic text fallback, which never
      contains media URLs (and never mentions the theme).
    """
    safe = sanitize_media(validate_view(view), resource_domains)
    payload = ViewEnvelope(view=safe, theme=theme).model_dump(mode="json", exclude_none=True)
    fallback = text if text is not None else render_text_fallback(safe)
    return CallToolResult(
        content=[TextContent(type="text", text=fallback)],
        structured_content=payload,
        is_error=is_error,
    )


def render_card_app_html(
    *,
    title: str = "mcp-views",
    resource_domains: Sequence[str] | None = None,
    app_name: str = "mcp-views-cards",
    theme: Theme | None = None,
) -> str:
    """The card View: one self-contained HTML document (bridge, theme, cards.css, cards.js inline).

    `resource_domains` must match the CSP `resourceDomains` declared on the
    resource; `cards.js` only renders media from those origins. `theme` is the
    default for every result shown in this View (a result's theme wins over it).
    """
    config: dict[str, Any] = {
        "appName": app_name,
        "version": __version__,
        "resourceDomains": normalize_resource_domains(resource_domains),
    }
    if theme is not None:
        config["theme"] = theme.model_dump(mode="json", exclude_none=True)
    blocks = {
        "<!-- title -->": f"<title>{html_lib.escape(title)}</title>",
        THEME_PLACEHOLDER: theme_style(),
        "<!-- cards-style -->": style_block(CARDS_CSS.read_text(encoding="utf-8")),
        "<!-- config -->": json_script_block(CONFIG_ELEMENT_ID, config),
        BRIDGE_PLACEHOLDER: bridge_script(),
        "<!-- cards-script -->": script_block(CARDS_JS.read_text(encoding="utf-8")),
    }
    return inline_blocks(CARD_APP_HTML.read_text(encoding="utf-8"), blocks)
