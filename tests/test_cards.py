"""Unit tests of `mcp_views.cards`: models, media policy, text fallback, results, View HTML, MCPViews."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent, TextResourceContents
from pydantic import ValidationError

from mcp_views import cards
from mcp_views.cards import (
    Action,
    Avatar,
    Badge,
    Card,
    Carousel,
    Diff,
    DiffField,
    Field,
    Grid,
    Image,
    ListBlock,
    ListItem,
    MCPViews,
    Metric,
    Stack,
    Status,
    Table,
    Text,
    Theme,
    Timeline,
    TimelineItem,
    card_result,
    media_url_allowed,
    merge_themes,
    normalize_resource_domains,
    render_card_app_html,
    render_text_fallback,
    sanitize_media,
)
from mcp_views.cards import models as card_models
from mcp_views.cards.render import CARDS_JS
from tests.helpers import connect

pytestmark = pytest.mark.anyio

SIGNED = "https://img.example.com/covers/1.png?signature=SECRET-TOKEN&expires=60"
DOMAINS = ["https://img.example.com"]


def full_card(**overrides: Any) -> Card:
    values: dict[str, Any] = {
        "title": "Title",
        "subtitle": "Sub",
        "header": "Header",
        "badge": Badge(label="new", tone="info"),
        "status": Status(label="Ready", state="ok", detail="all good"),
        "avatar": Avatar(src=SIGNED, alt="Ana", initials="AN"),
        "image": Image(src=SIGNED, alt="Cover", caption="A caption"),
        "body": [
            Field(label="Count", value=1234),
            Metric(label="Sales", value=12.5, unit="k", delta="+3%", trend="up"),
            Text(text="Hello\nworld"),
            Table(columns=["A", "B"], rows=[[1, "x"]], caption="Tab"),
            ListBlock(title="Items", items=[ListItem(title="one", description="d", badge=Badge(label="b"))]),
            Timeline(items=[TimelineItem(title="Done", timestamp="09:00", tone="success")]),
            Image(src=SIGNED, alt="Body image"),
        ],
        "actions": [
            Action.prompt("Ask", "What next?"),
            Action.tool("Refresh", "refresh", {"id": 1}),
            Action.link("Open", "https://example.com/page"),
        ],
        "footer": "Footer",
    }
    values.update(overrides)
    return Card(**values)


# --------------------------------------------------------------------------- models


def test_public_exports() -> None:
    for name in ("Card", "Field", "Badge", "Status", "Avatar", "Image", "Metric", "Table", "Timeline"):
        assert name in cards.__all__
    for name in ("CardList", "List", "ListSection", "ListBlock", "ListItem", "Carousel", "Stack", "Grid", "Diff"):
        assert name in cards.__all__
    assert cards.List is cards.ListBlock is cards.CardList is cards.ListSection
    assert cards.CardApp is MCPViews


def test_scalars_are_formatted_as_text() -> None:
    assert Field(label="n", value=1234567).value == "1,234,567"
    assert Field(label="f", value=2.50).value == "2.5"
    assert Field(label="b", value=True).value == "Yes"
    assert Metric(label="m", value=3.0, delta=-2).model_dump()["delta"] == "-2"
    assert Table(columns=["a"], rows=[[1.25]]).rows == [["1.25"]]
    assert DiffField(label="x", before=1, after=2).changed


def test_models_reject_unknown_fields_and_bad_values() -> None:
    with pytest.raises(ValidationError):
        Card(title="x", colour="red")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Badge(label="x", tone="purple")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Status(label="x", state="broken")  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="row 0 has 1 cells"):
        Table(columns=["a", "b"], rows=[["only one"]])
    with pytest.raises(ValidationError, match="aspect_ratio"):
        Image(aspect_ratio="wide")
    with pytest.raises(ValidationError):
        Grid(columns=9)


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "data:text/html,x", "ftp://example.com", "//example.com", "https://user:pw@example.com"],
)
def test_link_actions_require_http_urls(url: str) -> None:
    with pytest.raises(ValidationError, match="http"):
        Action.link("Open", url)


def test_action_constructors() -> None:
    assert Action.prompt("Ask", "Why?").model_dump(exclude_none=True) == {
        "type": "action",
        "kind": "prompt",
        "label": "Ask",
        "style": "secondary",
        "message": "Why?",
        "arguments": {},
    }
    tool = Action.tool("Go", "do_it", {"a": 1}, style="primary")
    assert (tool.kind, tool.tool_name, tool.arguments, tool.style) == ("tool", "do_it", {"a": 1}, "primary")
    assert Action.link("Docs", "https://example.com/docs").href == "https://example.com/docs"
    with pytest.raises(ValidationError):
        Action.tool("Bad", "bad name; drop")
    with pytest.raises(ValidationError):
        Action(kind="prompt", label="x")


def test_carousel_sorts_by_priority_stably() -> None:
    carousel = Carousel(
        cards=[Card(title="a", priority=1), Card(title="b", priority=5), Card(title="c", priority=1)],
    )
    assert [card.title for card in carousel.cards] == ["b", "a", "c"]
    ordered = Carousel(sort="order", cards=[Card(title="a", priority=1), Card(title="b", priority=5)])
    assert [card.title for card in ordered.cards] == ["a", "b"]


def test_diff_from_text() -> None:
    diff = Diff.from_text("t", "a\nb\nc", "a\nB\nc")
    assert [(line.op, line.text) for line in diff.lines] == [
        ("same", "a"),
        ("remove", "b"),
        ("add", "B"),
        ("same", "c"),
    ]


def test_nested_compositions_validate() -> None:
    view = Stack(items=[Grid(columns=3, items=[Metric(label="a", value=1)]), Card(title="x", body=[Grid(items=[])])])
    data = card_result(view).structured_content
    assert data is not None
    assert data["view"]["items"][0]["type"] == "grid"
    assert data["view"]["items"][1]["body"][0]["type"] == "grid"


# --------------------------------------------------------------------------- media policy


@pytest.mark.parametrize(
    ("url", "domains", "allowed"),
    [
        ("https://img.example.com/a.png", ["https://img.example.com"], True),
        ("https://IMG.example.com/a.png?x=1", ["https://img.example.com"], True),
        ("https://img.example.com:443/a.png", ["https://img.example.com"], True),
        ("http://img.example.com/a.png", ["https://img.example.com"], False),
        ("https://img.example.com:8443/a.png", ["https://img.example.com"], False),
        ("https://img.example.com:8443/a.png", ["https://img.example.com:8443"], True),
        ("https://img.example.com:9/a.png", ["https://img.example.com:*"], True),
        ("https://a.cdn.example.com/x.png", ["https://*.cdn.example.com"], True),
        ("https://cdn.example.com/x.png", ["https://*.cdn.example.com"], False),
        ("https://evilcdn.example.com/x.png", ["https://*.cdn.example.com"], False),
        ("https://img.example.com.evil.org/a.png", ["https://img.example.com"], False),
        ("https://img.example.com/media/a.png", ["https://img.example.com/media/"], True),
        ("https://img.example.com/other/a.png", ["https://img.example.com/media/"], False),
        ("https://img.example.com/logo.png", ["https://img.example.com/logo.png"], True),
        ("https://user@img.example.com/a.png", ["https://img.example.com"], False),
        ("javascript:alert(1)", ["https://img.example.com"], False),
        ("data:image/png;base64,AAAA", ["https://img.example.com"], False),
        ("https://img.example.com/a.png", [], False),
        ("https://img.example.com/a\n.png", ["https://img.example.com"], False),
        ("https://img.example.com/a.png", ["https://img.example.com; script-src *"], False),
    ],
)
def test_media_url_allowed(url: str, domains: list[str], allowed: bool) -> None:
    assert media_url_allowed(url, domains) is allowed


def test_normalize_resource_domains() -> None:
    assert normalize_resource_domains(
        ["https://a.example.com", "bad", "wss://ws.example.com", "https://a.example.com", "'self'"]
    ) == ["https://a.example.com"]
    assert normalize_resource_domains(None) == []


def test_sanitize_media_removes_undeclared_urls_everywhere() -> None:
    view = Stack(items=[Carousel(cards=[full_card()]), Grid(items=[full_card()]), full_card()])
    kept = json.dumps(sanitize_media(view, DOMAINS).model_dump(mode="json"))
    dropped = json.dumps(sanitize_media(view, ["https://other.example.com"]).model_dump(mode="json"))
    assert kept.count(SIGNED.replace("&", "&")) == 9
    assert "img.example.com" not in dropped
    # The original view is not modified.
    original = full_card().image
    assert original is not None
    assert original.src == SIGNED


# --------------------------------------------------------------------------- text fallback


def test_text_fallback_is_structured_and_never_leaks_media_urls() -> None:
    view = Stack(
        title="Overview",
        items=[full_card(), Carousel(title="More", cards=[full_card(title="Second")]), Grid(items=[full_card()])],
    )
    text = render_text_fallback(view)
    assert "SECRET-TOKEN" not in text
    assert "img.example.com" not in text
    assert "# Overview" in text
    assert "## Title" in text
    assert "- Count: 1,234" in text
    assert "- Sales: 12.5 k (+3%, up)" in text
    assert "Status: Ready [OK] - all good" in text
    assert "Image: Cover (A caption)" in text
    assert "A | B" in text
    assert "1 | x" in text
    assert "- 09:00 Done" in text
    assert "Actions in the view: Ask; Refresh; Open (https://example.com/page)" in text


def test_text_fallback_for_diff_and_empty_states() -> None:
    diff = Diff.from_text(
        "Review",
        "x\ny",
        "x\nz",
        summary="One change",
        fields=[DiffField(label="Price", before="1", after="2"), DiffField(label="Name", before="a", after="a")],
        confirm_action=Action.tool("Apply", "apply"),
        cancel_action=Action.prompt("Wait", "Not yet"),
    )
    text = render_text_fallback(diff)
    assert text.splitlines()[:4] == ["# Review", "One change", "- Price: 1 -> 2", "- Name: a (unchanged)"]
    assert "- y" in text
    assert "+ z" in text
    assert "Actions in the view: Apply; Wait" in text
    assert "Nothing to show" in render_text_fallback(Carousel(title="Empty"))
    assert "No rows" in render_text_fallback(Card(title="t", body=[Table(columns=["a"])]))


def test_text_fallback_truncates_long_tables() -> None:
    table = Table(columns=["n"], rows=[[i] for i in range(40)])
    text = render_text_fallback(Card(title="t", body=[table]))
    assert "... 15 more rows" in text


# --------------------------------------------------------------------------- results


def test_card_result_shape() -> None:
    result = card_result(full_card(), resource_domains=DOMAINS)
    assert isinstance(result, CallToolResult)
    assert not result.is_error
    data = result.structured_content
    assert data is not None
    assert data["kind"] == "mcp-views/cards"
    assert data["version"] == 1
    assert data["view"]["image"]["src"] == SIGNED
    assert isinstance(result.content[0], TextContent)
    assert "SECRET-TOKEN" not in result.content[0].text


def test_card_result_without_domains_drops_media_and_accepts_dicts() -> None:
    result = card_result({"type": "card", "title": "From JSON", "image": {"type": "image", "src": SIGNED}})
    assert result.structured_content is not None
    assert "src" not in result.structured_content["view"]["image"]
    assert card_result(Card(title="x"), text="custom").content[0] == TextContent(type="text", text="custom")
    with pytest.raises(ValidationError):
        card_result({"type": "nope"})


# --------------------------------------------------------------------------- View HTML


def test_render_card_app_html_is_self_contained() -> None:
    html = render_card_app_html(title="<Books & more>", resource_domains=["https://img.example.com", "bad"])
    assert html.lower().startswith("<!doctype html>")
    assert "<!--" not in html.replace("<\\!--", "")  # every placeholder was replaced
    assert "<title>&lt;Books &amp; more&gt;</title>" in html
    assert "window.McpAppBridge" in html
    assert "mcp-views/cards" in html
    assert "--app-bg" in html
    assert ".mv-card" in html
    assert "<script src" not in html.lower()
    assert "__MCP_VIEWS_VERSION__" not in html
    config = re.search(r'<script type="application/json" id="mcp-views-config">(.*?)</script>', html)
    assert config is not None
    assert json.loads(config.group(1))["resourceDomains"] == ["https://img.example.com"]


def test_config_json_cannot_break_out_of_its_script_element() -> None:
    from mcp_views.ui import json_script_block

    block = json_script_block("cfg", {"x": "</script><script>alert(1)</script><!--"})
    assert block.count("</script>") == 1
    assert "<!--" not in block
    assert json.loads(block[block.index(">") + 1 : block.rindex("<")]) == {
        "x": "</script><script>alert(1)</script><!--"
    }
    with pytest.raises(ValueError, match="invalid element id"):
        json_script_block('x" onload="y', {})


def test_cards_js_uses_dom_apis_only() -> None:
    source = CARDS_JS.read_text(encoding="utf-8")
    sinks = r"\.(?:inner|outer)HTML\b|insertAdjacentHTML|document\.write\(|\beval\(|new Function\("
    assert re.search(sinks, source) is None
    assert "textContent" in source
    assert "createElement" in source
    assert 'url.protocol !== "http:" && url.protocol !== "https:"' in source
    # Link actions and media both refuse URLs with embedded credentials.
    assert '(url.protocol === "http:" || url.protocol === "https:") && !url.username && !url.password' in source
    assert ".openLink(" in source
    assert ".callServerTool(" in source
    assert ".sendMessage(" in source
    assert "resourceDomains" in source
    assert 'img.referrerPolicy = "no-referrer"' in source


# --------------------------------------------------------------------------- Theme

BRAND = Theme(
    accent="#2563EB",
    radius="12px",
    font_family="Inter, system-ui, sans-serif",
    light=Theme(surface="#FFFFFF", text="#0F172A"),
    dark=Theme(accent="#60A5FA", surface="#0F172A", text="#E2E8F0"),
)


def test_theme_is_exported() -> None:
    assert "Theme" in cards.__all__
    assert "merge_themes" in cards.__all__
    assert cards.Theme is card_models.Theme


@pytest.mark.parametrize(
    "color",
    [
        "#fff",
        "#2563EB",
        "#2563eb80",
        "rgb(37, 99, 235)",
        "rgb(100%,50%,0%)",
        "rgba(37, 99, 235, 0.5)",
        "rgba(37,99,235,1)",
        "rgba(37, 99, 235, 50%)",
        "hsl(222, 47%, 11%)",
        "hsl(222deg, 47%, 11%)",
        "hsla(222, 47%, 11%, 0.25)",
        "hsl(360, 100%, 100%)",
    ],
)
def test_theme_accepts_valid_colors(color: str) -> None:
    for token in Theme.COLOR_TOKENS:
        assert getattr(Theme.model_validate({token: color}), token) == color


@pytest.mark.parametrize("radius", ["0px", "12px", "0.75rem", "999px", "1.5rem"])
def test_theme_accepts_valid_radius(radius: str) -> None:
    assert Theme(radius=radius).radius == radius


@pytest.mark.parametrize(
    "font",
    [
        "Inter",
        "Inter, system-ui, sans-serif",
        '"Segoe UI", Roboto, sans-serif',
        "'Fira Code', monospace",
        "Noto Sans 2",
    ],
)
def test_theme_accepts_valid_font_family(font: str) -> None:
    assert Theme(font_family=font).font_family == font


INJECTIONS = [
    "#2563EB;",
    "red; background: url(https://evil.test/x)",
    "#fff}body{display:none",
    "{",
    "}",
    "url(https://evil.test/x)",
    "@import 'https://evil.test/x.css'",
    "expression(alert(1))",
    "<script>alert(1)</script>",
    "#fff>",
    "</style>",
    "#2563EB\n",
    "#2563EB\r",
    "#2563EB\nbody{}",
    "\\23 fff",
    "/* x */#fff",
    "#fff/**/",
    "var(--x)",
    "red",
    "rgb(256, 0, 0)",
    "rgb(1, 2)",
    "rgba(1, 2, 3, 1.5)",
    "hsl(361, 50%, 50%)",
    "hsl(200, 50, 50)",
    "hsl(200, 101%, 50%)",
    "rgb(\uff11, 2, 3)",
    "#\uff11\uff11\uff11",
    "",
]


@pytest.mark.parametrize("value", INJECTIONS)
def test_theme_rejects_css_injection_in_colors(value: str) -> None:
    for token in Theme.COLOR_TOKENS:
        with pytest.raises(ValidationError):
            Theme.model_validate({token: value})


@pytest.mark.parametrize(
    "value",
    [
        "12px;",
        "12px}",
        "-4px",
        "12",
        "12em",
        "1e3px",
        "1000px",
        "12px\n",
        "12px\r",
        "calc(1px + 2px)",
        "url(https://evil.test/x)",
        "expression(alert(1))",
        "<b>",
        "12px>",
        "",
    ],
)
def test_theme_rejects_bad_radius(value: str) -> None:
    with pytest.raises(ValidationError):
        Theme(radius=value)


@pytest.mark.parametrize(
    "value",
    [
        "Inter;",
        "Inter; color: red",
        "Inter{",
        "Inter}",
        "url(https://evil.test/x)",
        "@import url(x)",
        "expression(alert(1))",
        "<script>",
        "Inter>",
        "Inter\n",
        "Inter\r",
        "Inter, sans-serif\n",
        "A\\B",
        "/* x */ Inter",
        "Inter */",
        '"Segoe UI',
        "'Mixed\"",
        "Inter,",
        "a, b, c, d, e, f, g, h, i",
        "Int\u0435r",
        "",
    ],
)
def test_theme_rejects_bad_font_family(value: str) -> None:
    with pytest.raises(ValidationError):
        Theme(font_family=value)


def test_theme_rejects_unknown_tokens_and_deep_nesting() -> None:
    with pytest.raises(ValidationError):
        Theme(background="#fff")  # type: ignore[call-arg]
    with pytest.raises(ValidationError, match="cannot have its own light or dark"):
        Theme(dark=Theme(light=Theme(accent="#fff")))
    with pytest.raises(ValidationError, match="cannot have its own light or dark"):
        Theme(light=Theme(dark=Theme(accent="#fff")))
    with pytest.raises(ValidationError):
        Theme.model_validate({"dark": {"accent": "url(x)"}})
    theme = Theme(accent="#fff")
    with pytest.raises(ValidationError):
        theme.accent = "#fff;"


def test_theme_tokens_fall_back_to_base_then_host() -> None:
    assert BRAND.tokens() == {"accent": "#2563EB", "radius": "12px", "font_family": "Inter, system-ui, sans-serif"}
    assert BRAND.tokens("light") == {
        "accent": "#2563EB",
        "surface": "#FFFFFF",
        "text": "#0F172A",
        "radius": "12px",
        "font_family": "Inter, system-ui, sans-serif",
    }
    dark = BRAND.tokens("dark")
    assert dark["accent"] == "#60A5FA"
    assert dark["surface"] == "#0F172A"
    assert dark["radius"] == "12px"
    # Tokens set nowhere are absent: the View leaves the host theme in place for them.
    assert {"border", "accent_text", "surface_muted"}.isdisjoint(dark)
    assert Theme().tokens("dark") == {}
    assert Theme(dark=Theme(accent="#000")).tokens("light") == {}


def test_merge_themes_view_level_wins_token_by_token() -> None:
    app = Theme(accent="#111111", border="#222222", dark=Theme(accent="#333333", surface="#444444"))
    view = Theme(accent="#AAAAAA", light=Theme(border="#BBBBBB"))
    merged = merge_themes(app, view)
    assert merged is not None
    assert merged.tokens("light") == {"accent": "#AAAAAA", "border": "#BBBBBB"}
    # The view's base accent beats the app's dark accent; the app's dark surface still applies.
    assert merged.tokens("dark") == {"accent": "#AAAAAA", "border": "#222222", "surface": "#444444"}
    assert merge_themes(None, view) is view
    assert merge_themes(app, None) is app
    assert merge_themes(None, None) is None


@pytest.mark.parametrize(
    "factory",
    [
        lambda theme: Card(title="c", theme=theme),
        lambda theme: Carousel(cards=[Card(title="c")], theme=theme),
        lambda theme: Diff(title="d", theme=theme),
        lambda theme: Stack(items=[Card(title="c")], theme=theme),
        lambda theme: Grid(items=[Card(title="c")], theme=theme),
    ],
)
def test_every_view_accepts_a_theme(factory: Any) -> None:
    view = factory(BRAND)
    assert view.theme == BRAND
    data = card_result(view).structured_content
    assert data is not None
    assert data["view"]["theme"]["accent"] == "#2563EB"
    assert data["view"]["theme"]["dark"]["surface"] == "#0F172A"
    assert "theme" not in data  # no result-level theme was given
    assert "#2563EB" not in render_text_fallback(view)
    with pytest.raises(ValidationError):
        factory({"accent": "red;}"})


def test_nested_view_themes_survive_validation_and_media_sanitizing() -> None:
    inner = Card(title="inner", image=Image(src=SIGNED), theme=Theme(accent="#B91C1C"))
    view = Stack(items=[Grid(items=[inner], theme=Theme(radius="0px"))], theme=BRAND)
    data = card_result(view).structured_content
    assert data is not None
    grid = data["view"]["items"][0]
    assert data["view"]["theme"]["radius"] == "12px"
    assert grid["theme"] == {"radius": "0px"}
    assert grid["items"][0]["theme"] == {"accent": "#B91C1C"}
    assert "src" not in grid["items"][0]["image"]
    # Plain JSON goes through the same validation.
    with pytest.raises(ValidationError):
        card_result({"type": "card", "title": "x", "theme": {"accent": "expression(alert(1))"}})


def test_card_result_and_render_html_carry_the_global_theme() -> None:
    result = card_result(Card(title="x", theme=Theme(border="#E2E8F0")), theme=BRAND)
    data = result.structured_content
    assert data is not None
    assert data["theme"]["accent"] == "#2563EB"
    assert data["view"]["theme"] == {"border": "#E2E8F0"}
    assert isinstance(result.content[0], TextContent)
    assert "#2563EB" not in result.content[0].text
    html = render_card_app_html(theme=BRAND)
    config = re.search(r'<script type="application/json" id="mcp-views-config">(.*?)</script>', html)
    assert config is not None
    assert json.loads(config.group(1))["theme"]["dark"]["accent"] == "#60A5FA"
    assert '"theme"' not in render_card_app_html().split('id="mcp-views-config">')[1].split("</script>")[0]


def test_cards_js_applies_theme_tokens_with_set_property_only() -> None:
    source = CARDS_JS.read_text(encoding="utf-8")
    assert "style.setProperty(property, tokens[name])" in source
    assert "themeTokenValid" in source
    # The client re-validates with anchored patterns that never use \s (which matches newlines).
    for name in ("HEX_COLOR_RE", "RGB_COLOR_RE", "HSL_COLOR_RE", "RADIUS_RE"):
        pattern = re.search(rf"var {name} =\s*/(.+)/;", source)
        assert pattern is not None, name
        body = pattern.group(1)
        assert body.startswith("^"), name
        assert body.endswith("$"), name
        assert "\\s" not in body, name
        assert "\\d" not in body, name
    assert 'new RegExp("^" + FONT_NAME' in source
    for sink in ("<style", "cssText", "insertRule"):
        assert sink not in source
    # Live light/dark switching follows the host's data-theme.
    assert 'attributeFilter: ["data-theme"]' in source


async def test_mcpviews_global_and_tool_themes() -> None:
    app = MCPViews("themed", theme=Theme(accent="#111111", radius="4px"))

    @app.card_tool()
    def plain() -> Card:
        return Card(title="plain")

    @app.card_tool(theme=Theme(accent="#222222", dark=Theme(surface="#000000")))
    def branded() -> Card:
        return Card(title="branded", theme=Theme(border="#333333"))

    @app.card_tool()
    def custom() -> CallToolResult:
        return app.result(Card(title="custom"), theme=Theme(text="#444444"))

    async with connect(app.server) as client:
        html = (await client.read_resource(app.resource_uri)).contents[0]
        plain_result = await client.call_tool("plain", {})
        branded_result = await client.call_tool("branded", {})
        custom_result = await client.call_tool("custom", {})
    assert isinstance(html, TextResourceContents)
    assert '"theme":{"accent":"#111111","radius":"4px"}' in html.text
    assert plain_result.structured_content is not None
    assert plain_result.structured_content["theme"] == {"accent": "#111111", "radius": "4px"}
    assert branded_result.structured_content is not None
    assert branded_result.structured_content["theme"] == {
        "accent": "#222222",
        "radius": "4px",
        "dark": {"surface": "#000000"},
    }
    assert branded_result.structured_content["view"]["theme"] == {"border": "#333333"}
    assert custom_result.structured_content is not None
    assert custom_result.structured_content["theme"] == {"accent": "#111111", "text": "#444444", "radius": "4px"}


# --------------------------------------------------------------------------- MCPViews


def build_app() -> MCPViews:
    app = MCPViews("Test Cards!", resource_domains=DOMAINS)

    @app.card_tool(description="A card.")
    def show(title: str = "Hello", count: int = 1) -> Card:
        return full_card(title=title, body=[Field(label="Count", value=count)])

    @app.card_tool(visibility=["app"])
    async def refresh(id: int, ctx: Context) -> Card:
        """Refresh (async, with context)."""
        assert ctx is not None
        return Card(title=f"Refreshed {id}")

    @app.card_tool(name="custom_text")
    def custom() -> CallToolResult:
        return app.result(Card(title="x"), text="Custom text")

    @app.card_tool(resource_domains=["https://other.example.com"])
    def other() -> Card:
        return Card(title="other", image=Image(src="https://other.example.com/a.png"))

    @app.card_tool()
    def broken() -> Card:
        return "not a view"  # type: ignore[return-value]

    return app


async def test_mcpviews_registers_tools_resources_and_csp() -> None:
    app = build_app()
    assert app.resource_uri == "ui://test-cards/cards.html"
    async with connect(app.server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        resources = {str(r.uri): r for r in (await client.list_resources()).resources}
        main = (await client.read_resource("ui://test-cards/cards.html")).contents[0]
    assert set(tools) == {"show", "refresh", "custom_text", "other", "broken"}
    assert tools["show"].meta == {"ui": {"resourceUri": "ui://test-cards/cards.html"}}
    assert tools["show"].description == "A card."
    assert tools["show"].input_schema["properties"]["count"] == {"default": 1, "type": "integer"}
    assert tools["show"].output_schema is None
    assert tools["refresh"].meta == {"ui": {"resourceUri": "ui://test-cards/cards.html", "visibility": ["app"]}}
    assert "ctx" not in tools["refresh"].input_schema["properties"]
    assert tools["refresh"].description == "Refresh (async, with context)."
    assert tools["other"].meta == {"ui": {"resourceUri": "ui://test-cards/cards-2.html"}}
    assert resources["ui://test-cards/cards.html"].meta == {
        "ui": {"csp": {"resourceDomains": DOMAINS}, "prefersBorder": False}
    }
    assert resources["ui://test-cards/cards-2.html"].meta == {
        "ui": {"csp": {"resourceDomains": ["https://other.example.com"]}, "prefersBorder": False}
    }
    assert isinstance(main, TextResourceContents)
    assert main.mime_type == "text/html;profile=mcp-app"
    assert '"resourceDomains":["https://img.example.com"]' in main.text


async def test_mcpviews_tool_results() -> None:
    app = build_app()
    async with connect(app.server) as client:
        shown = await client.call_tool("show", {"title": "Hi", "count": 7})
        refreshed = await client.call_tool("refresh", {"id": 3})
        custom = await client.call_tool("custom_text", {})
        other = await client.call_tool("other", {})
        broken = await client.call_tool("broken", {})
    assert shown.structured_content is not None
    assert shown.structured_content["view"]["title"] == "Hi"
    assert shown.structured_content["view"]["image"]["src"] == SIGNED
    assert isinstance(shown.content[0], TextContent)
    assert "- Count: 7" in shown.content[0].text
    assert "SECRET" not in shown.content[0].text
    assert refreshed.structured_content is not None
    assert refreshed.structured_content["view"]["title"] == "Refreshed 3"
    assert custom.content[0] == TextContent(type="text", text="Custom text")
    assert other.structured_content is not None
    assert other.structured_content["view"]["image"]["src"] == "https://other.example.com/a.png"
    assert broken.is_error


def test_mcpviews_rejects_tools_after_build() -> None:
    app = MCPViews("late")
    assert app.server is app.server
    with pytest.raises(RuntimeError, match="before the server is built"):
        app.card_tool()


def test_slugify() -> None:
    assert cards.slugify("My App 2!") == "my-app-2"
    assert cards.slugify("***") == "app"
