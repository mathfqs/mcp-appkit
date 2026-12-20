"""Load a View HTML file and inline the shared bridge and theme.

Source files stay separate for readability (`app.html`, `bridge/bridge.js`,
`bridge/theme.css`), while the resource served to hosts is one self-contained
HTML document. That matters because the MCP Apps default CSP only allows inline
scripts and styles (`script-src 'self' 'unsafe-inline'`), so a CDN script would
be blocked unless the resource declares it in `_meta.ui.csp.resourceDomains`.

Usage:

    html = load_app_html(Path(__file__).with_name("app.html"))
    apps.add_html_resource("ui://my-app/app.html", html)

`app.html` must contain each placeholder exactly once:

- `<!-- theme -->` is replaced by `<style>...theme.css...</style>`.
- `<!-- bridge -->` is replaced by `<script>...bridge.js...</script>`.

Declarative card views do not need an `app.html` at all: see `mcp_views.cards`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from mcp_views import __version__

BRIDGE_PLACEHOLDER = "<!-- bridge -->"
THEME_PLACEHOLDER = "<!-- theme -->"
VERSION_TOKEN = "__MCP_VIEWS_VERSION__"

ASSETS_DIR = Path(__file__).parent / "bridge"
BRIDGE_JS = ASSETS_DIR / "bridge.js"
THEME_CSS = ASSETS_DIR / "theme.css"

_SCRIPT_CLOSE = re.compile(r"</(script)", re.IGNORECASE)
_STYLE_CLOSE = re.compile(r"</(style)", re.IGNORECASE)
_COMMENT_OPEN = re.compile(r"<!--")
_SAFE_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,40}\Z")


def escape_inline_script(source: str) -> str:
    """Make JavaScript safe to embed between `<script>` tags.

    `</script` would end the element early and `<!--` can switch the HTML parser
    into the "script data escaped" state. Both only occur inside JS strings,
    regexes or comments, where `<\\/` and `<\\!` mean the same thing.
    """
    return _COMMENT_OPEN.sub(r"<\\!--", _SCRIPT_CLOSE.sub(r"<\\/\1", source))


def escape_inline_style(source: str) -> str:
    """Make CSS safe to embed between `<style>` tags (`</style` would close the element)."""
    return _STYLE_CLOSE.sub(r"<\\/\1", source)


def script_block(source: str) -> str:
    """JavaScript source as an inline `<script>` element, escaped."""
    return "<script>\n" + escape_inline_script(source) + "\n</script>"


def style_block(source: str) -> str:
    """CSS source as an inline `<style>` element, escaped."""
    return "<style>\n" + escape_inline_style(source) + "\n</style>"


def json_script_block(element_id: str, data: Mapping[str, Any]) -> str:
    """Data as an inert `<script type="application/json">` element.

    `<`, `>` and `&` are written as JSON unicode escapes, so no value can close the
    element or open a comment, whatever it contains. Read it back with
    `JSON.parse(document.getElementById(id).textContent)`.
    """
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", element_id):
        raise ValueError(f"invalid element id: {element_id!r}")
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/json" id="{element_id}">{payload}</script>'


def bridge_source() -> str:
    """bridge.js with the package version filled in."""
    version = __version__ if _SAFE_VERSION.match(__version__) else "0.0.0"
    return BRIDGE_JS.read_text(encoding="utf-8").replace(VERSION_TOKEN, version)


def bridge_script() -> str:
    """The bridge as an inline `<script>` element."""
    return script_block(bridge_source())


def theme_style() -> str:
    """The shared theme as an inline `<style>` element."""
    return style_block(THEME_CSS.read_text(encoding="utf-8"))


def inline_blocks(html: str, blocks: Mapping[str, str]) -> str:
    """Replace each placeholder (an HTML comment) with its block. Each must appear exactly once.

    The replacement is one pass, so text inside an inlined block is never treated as a placeholder.
    """
    for placeholder in blocks:
        count = html.count(placeholder)
        if count != 1:
            raise ValueError(f"expected exactly one {placeholder!r} placeholder in the app HTML, found {count}")
    pattern = re.compile("|".join(re.escape(placeholder) for placeholder in blocks))
    return pattern.sub(lambda match: blocks[match.group(0)], html)


def inline_assets(html: str) -> str:
    """Replace the `<!-- bridge -->` and `<!-- theme -->` placeholders. Each must appear exactly once."""
    return inline_blocks(html, {BRIDGE_PLACEHOLDER: bridge_script(), THEME_PLACEHOLDER: theme_style()})


def load_app_html(path: str | Path) -> str:
    """Read an app HTML file and return it with the bridge and theme inlined."""
    return inline_assets(Path(path).read_text(encoding="utf-8"))
