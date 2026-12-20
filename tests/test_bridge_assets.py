"""Static checks of the View assets: inlining, escaping and security invariants."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mcp_views import __version__, ui
from mcp_views.apps.metrics_explorer.server import APP_HTML_PATH
from mcp_views.cards import render_card_app_html

PREVIEW_STATIC = Path(ui.__file__).parent / "preview" / "static"
BRIDGE = ui.BRIDGE_JS.read_text(encoding="utf-8")
THEME = ui.THEME_CSS.read_text(encoding="utf-8")
APP_HTML = APP_HTML_PATH.read_text(encoding="utf-8")
HOST_JS = (PREVIEW_STATIC / "host.js").read_text(encoding="utf-8")
HOST_HTML = (PREVIEW_STATIC / "host.html").read_text(encoding="utf-8")
CARDS_JS = (Path(ui.__file__).parent / "cards" / "assets" / "cards.js").read_text(encoding="utf-8")
CARD_VIEW_HTML = render_card_app_html(resource_domains=["https://img.example.com"])


# --------------------------------------------------------------------------- ui.py


def test_load_app_html_inlines_both_assets() -> None:
    html = ui.load_app_html(APP_HTML_PATH)
    assert ui.BRIDGE_PLACEHOLDER not in html
    assert ui.THEME_PLACEHOLDER not in html
    assert "window.McpAppBridge" in html
    assert "--app-bg" in html
    assert html.count("<script>") == 2  # bridge + app code
    assert html.lower().startswith("<!doctype html>")


def test_placeholders_must_appear_exactly_once() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        ui.inline_assets("<!doctype html><!-- theme -->")
    with pytest.raises(ValueError, match="found 2"):
        ui.inline_assets("<!-- theme --><!-- bridge --><!-- bridge -->")


def test_inlining_is_single_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = tmp_path / "bridge.js"
    bridge.write_text("var s = '<!-- theme -->';", encoding="utf-8")
    monkeypatch.setattr(ui, "BRIDGE_JS", bridge)
    html = ui.inline_assets("<!-- theme --><!-- bridge -->")
    # The placeholder text inside the inlined bridge is escaped and not replaced by the theme.
    assert "var s = '<\\!-- theme -->';" in html
    assert html.count("<style>") == 1
    assert html.count("<script>") == 1


def test_script_escaping() -> None:
    escaped = ui.escape_inline_script('x = "</script><script>alert(1)</SCRIPT>"; y = "<!--";')
    assert "</script" not in escaped.lower()
    assert "<!--" not in escaped
    assert escaped == 'x = "<\\/script><script>alert(1)<\\/SCRIPT>"; y = "<\\!--";'


def test_style_escaping() -> None:
    escaped = ui.escape_inline_style("a::after { content: '</style><script>'; }")
    assert "</style" not in escaped.lower()


def test_hostile_assets_cannot_break_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = tmp_path / "bridge.js"
    theme = tmp_path / "theme.css"
    bridge.write_text("var a = '</script><img src=x onerror=alert(1)>';", encoding="utf-8")
    theme.write_text("p::before { content: '</STYLE><script>alert(1)</script>'; }", encoding="utf-8")
    monkeypatch.setattr(ui, "BRIDGE_JS", bridge)
    monkeypatch.setattr(ui, "THEME_CSS", theme)
    html = ui.inline_assets("<head><!-- theme --></head><body><!-- bridge --></body>")
    lowered = html.lower()
    style_block = lowered[lowered.index("<style>") : lowered.index("</style>")]
    script_block = lowered[lowered.index("<body><script>") : lowered.rindex("</script>")]
    # Each raw-text element can only be closed by its own final closing tag.
    assert lowered.count("</style") == 1
    assert "</style" not in style_block
    assert "</script" not in script_block
    assert lowered.endswith("</script></body>")


# --------------------------------------------------------------------------- bridge.js


def test_bridge_protocol_constants() -> None:
    assert 'PROTOCOL_VERSION = "2026-01-26"' in BRIDGE
    for method in (
        "ui/initialize",
        "ui/notifications/initialized",
        "ui/notifications/tool-input",
        "ui/notifications/tool-input-partial",
        "ui/notifications/tool-result",
        "ui/notifications/tool-cancelled",
        "ui/notifications/host-context-changed",
        "ui/notifications/size-changed",
        "ui/resource-teardown",
        "ui/message",
        "ui/update-model-context",
        "ui/open-link",
        "notifications/message",
        "tools/call",
    ):
        assert f'"{method}"' in BRIDGE, method


def test_bridge_public_api() -> None:
    for name in (
        "ontoolinput",
        "ontoolresult",
        "ontoolcancelled",
        "onhostcontextchanged",
        "onteardown",
        "connect",
        "callServerTool",
        "sendMessage",
        "updateModelContext",
        "openLink",
        "log",
    ):
        assert re.search(rf"\b{name}\s*:", BRIDGE), name
    assert "ResizeObserver" in BRIDGE
    assert 'setAttribute("data-theme"' in BRIDGE
    assert "style.setProperty(" in BRIDGE


def test_bridge_message_validation() -> None:
    assert "event.source !== window.parent" in BRIDGE
    assert "event.origin !== parentOrigin" in BRIDGE
    # The origin is pinned from the ui/initialize response only, and never to an opaque origin.
    assert 'entry.method === "ui/initialize" && parentOrigin === null' in BRIDGE
    assert 'event.origin !== "null"' in BRIDGE
    assert 'parentOrigin || "*"' in BRIDGE
    # Nothing but the initialize response is processed before the handshake completes.
    assert "if (!connected || typeof message.method" in BRIDGE


def test_bridge_open_link_only_http() -> None:
    assert 'parsed.protocol !== "http:" && parsed.protocol !== "https:"' in BRIDGE
    assert "if (parsed.username || parsed.password)" in BRIDGE


# --------------------------------------------------------------------------- no innerHTML anywhere

DOM_SINKS = re.compile(r"\.(?:inner|outer)HTML\b|insertAdjacentHTML|document\.write\(|\beval\(|new Function\(")


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("bridge.js", BRIDGE),
        ("app.html", APP_HTML),
        ("host.js", HOST_JS),
        ("host.html", HOST_HTML),
        ("cards.js", CARDS_JS),
        ("card view", CARD_VIEW_HTML),
    ],
)
def test_no_html_injection_sinks(name: str, source: str) -> None:
    assert DOM_SINKS.search(source) is None, f"{name} uses an HTML/JS injection sink"


def test_app_html_has_no_external_urls() -> None:
    assert re.search(r"https?://", APP_HTML.replace("http://www.w3.org/2000/svg", "")) is None
    assert re.search(r"https?://", THEME) is None
    assert re.search(r"https?://", BRIDGE) is None


def test_svg_built_with_create_element_ns() -> None:
    assert "createElementNS(SVG_NS" in APP_HTML


# --------------------------------------------------------------------------- host.js invariants


def test_host_validates_origin_and_source() -> None:
    assert "event.origin !== state.sandboxOrigin || event.source !== view.iframe.contentWindow" in HOST_JS
    assert "postMessage(message, state.sandboxOrigin)" in HOST_JS
    assert 'postMessage(message, "*")' not in HOST_JS


def test_host_iframe_sandbox_attribute() -> None:
    assert 'setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms")' in HOST_JS


def test_host_gates_messages_until_initialized() -> None:
    assert "Refusing to send" in HOST_JS
    assert 'APPS_PROTOCOL_VERSION = "2026-01-26"' in HOST_JS


def test_host_open_link_only_http() -> None:
    assert 'url.protocol !== "http:" && url.protocol !== "https:"' in HOST_JS
    assert "if (url.username || url.password)" in HOST_JS
    assert '"noopener,noreferrer"' in HOST_JS


def test_host_proxies_view_tool_calls_through_app_endpoint() -> None:
    assert 'api("/api/app/tools/call"' in HOST_JS


def test_host_page_has_no_inline_script() -> None:
    # The host page CSP is script-src 'self'; inline scripts would be blocked.
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", HOST_HTML) is None


# --------------------------------------------------------------------------- v0.2


def test_bridge_version_is_filled_from_the_package() -> None:
    assert 'BRIDGE_VERSION = "__MCP_VIEWS_VERSION__"' in BRIDGE
    inlined = ui.bridge_script()
    assert "__MCP_VIEWS_VERSION__" not in inlined
    assert f'BRIDGE_VERSION = "{__version__}"' in inlined


def test_card_view_has_no_external_urls() -> None:
    # Only the configured resource domain appears, inside the inert JSON config.
    assert re.findall(r"https?://[^\"'\s<]+", CARD_VIEW_HTML) == ["https://img.example.com"]
    assert CARD_VIEW_HTML.count("<script>") == 2  # bridge + cards.js (the config is application/json)


def test_host_inspector_and_text_fallback() -> None:
    for testid in ("inspector-filter", "inspector-direction", "clear-log", "mode-view", "mode-text", "reload-view"):
        assert f'data-testid="{testid}"' in HOST_HTML, testid
    assert 'inspect("rpc"' in HOST_JS
    assert 'rpc("/api/reload", {})' in HOST_JS
    assert 'api("/api/reload-state")' in HOST_JS
    # The text fallback is written with textContent, from the text items only.
    assert 'item.type === "text"' in HOST_JS
    assert "node.textContent = parts.length" in HOST_JS
