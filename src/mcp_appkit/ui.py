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
"""

from __future__ import annotations

import re
from pathlib import Path

BRIDGE_PLACEHOLDER = "<!-- bridge -->"
THEME_PLACEHOLDER = "<!-- theme -->"

ASSETS_DIR = Path(__file__).parent / "bridge"
BRIDGE_JS = ASSETS_DIR / "bridge.js"
THEME_CSS = ASSETS_DIR / "theme.css"

_SCRIPT_CLOSE = re.compile(r"</(script)", re.IGNORECASE)
_STYLE_CLOSE = re.compile(r"</(style)", re.IGNORECASE)
_COMMENT_OPEN = re.compile(r"<!--")
_PLACEHOLDERS = re.compile(re.escape(BRIDGE_PLACEHOLDER) + "|" + re.escape(THEME_PLACEHOLDER))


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


def bridge_script() -> str:
    """The bridge as an inline `<script>` element."""
    return "<script>\n" + escape_inline_script(BRIDGE_JS.read_text(encoding="utf-8")) + "\n</script>"


def theme_style() -> str:
    """The shared theme as an inline `<style>` element."""
    return "<style>\n" + escape_inline_style(THEME_CSS.read_text(encoding="utf-8")) + "\n</style>"


def inline_assets(html: str) -> str:
    """Replace both placeholders in an HTML string. Each must appear exactly once."""
    for placeholder in (BRIDGE_PLACEHOLDER, THEME_PLACEHOLDER):
        count = html.count(placeholder)
        if count != 1:
            raise ValueError(f"expected exactly one {placeholder!r} placeholder in the app HTML, found {count}")
    blocks = {BRIDGE_PLACEHOLDER: bridge_script(), THEME_PLACEHOLDER: theme_style()}
    # One pass, so text inside an inlined asset is never treated as a placeholder.
    return _PLACEHOLDERS.sub(lambda match: blocks[match.group(0)], html)


def load_app_html(path: str | Path) -> str:
    """Read an app HTML file and return it with the bridge and theme inlined."""
    return inline_assets(Path(path).read_text(encoding="utf-8"))
