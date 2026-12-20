---
name: mcp-views
description: Build MCP App views in Python with mcp-views: declarative, typed cards (Card, Carousel, Diff, Table, Timeline, Action) rendered in a secure sandboxed View with an automatic text fallback, plus a Node-free preview host. Use when adding a UI to an MCP server tool, building cards, carousels or diffs for MCP Apps, configuring CSP or media for a View, or previewing and testing an MCP App locally. Prefer it over writing HTML, CSS or JavaScript by hand.
---

# mcp-views

mcp-views turns typed Python models into MCP App views. A tool returns a `Card` (or a
`Carousel`, `Stack`, `Grid`, `Diff`); mcp-views renders it in a self-contained, sandboxed
HTML View and writes a plain-text fallback for text-only clients and the model.

Do not write HTML, CSS or JavaScript for a card UI. Compose models instead: it is shorter,
typed, and secure by default.

## Install

```bash
uv add mcp-views          # in a uv project
pip install mcp-views     # or with pip
uvx mcp-views gallery     # see every component without installing anything
```

Requires Python 3.11+. Runtime dependencies: `mcp` v2, `pydantic` v2, `starlette`, `uvicorn`.
No Node.js, no bundler, no CDN.

## The 15-line pattern

```python
from mcp_views.cards import Action, Badge, Card, Field, MCPViews, Status

app = MCPViews("orders", resource_domains=["https://images.example.com"])


@app.card_tool(description="Show one order.")
def show_order(order_id: str) -> Card:
    return Card(
        title=f"Order {order_id}",
        status=Status(label="Shipped", state="ok"),
        badge=Badge(label="priority", tone="warning"),
        body=[Field(label="Items", value=3), Field(label="Total", value="$42.00", emphasis=True)],
        actions=[
            Action.prompt("Explain delay", f"Why could order {order_id} be late?"),
            Action.tool("Refresh", "refresh_order", {"order_id": order_id}),
            Action.link("Tracking", f"https://example.com/track/{order_id}"),
        ],
    )


@app.card_tool(visibility=["app"])  # only the View may call it (target of Action.tool)
def refresh_order(order_id: str) -> Card:
    return show_order(order_id)


if __name__ == "__main__":
    app.run()  # stdio; app.main() adds --transport streamable-http --port
```

What `@app.card_tool` does for you:

- registers the MCP tool and binds it to a `ui://<name>/cards.html` resource;
- serves the card View with CSP `resourceDomains` from `resource_domains`;
- turns the returned model into a `CallToolResult`: `structuredContent` holds the validated,
  media-sanitized view, `content` holds the automatic text fallback.

Return `app.result(view, text="...")` (or any `CallToolResult`) to write the text yourself, and
`app.result(view, is_error=True)` for errors.

## Choosing components

| Need | Use |
| --- | --- |
| One entity with details and buttons | `Card(variant="native")` with `Field`, `Metric`, `Action` |
| A health or state summary | `Card(variant="status", status=Status(state="ok"/"warning"/...))` |
| A highlighted item with a wide image | `Card(variant="hero", image=Image(...))` |
| Several similar items | `Carousel(cards=[...])` (sorted by `priority`, highest first) |
| Dashboards | `Grid(columns=3, items=[Metric(...), ...])`, `Stack(items=[...])` |
| Review before applying a change | `Diff(fields=[DiffField(...)], confirm_action=Action.tool(...))` or `Diff.from_text(...)` |
| Rows of data | `Table(columns=[...], rows=[[...]])` |
| Events | `Timeline(items=[TimelineItem(...)])` |
| A follow-up question to the model | `Action.prompt(label, prompt)` |
| A server call from the View | `Action.tool(label, tool_name, arguments)` to a tool with `visibility=["app"]` |
| An external page | `Action.link(label, "https://...")` |
| Brand colors, radius or font (no CSS) | `Theme(accent="#2563EB", dark=Theme(...))` on `MCPViews`, `card_tool` or any view |

Full field reference: [references/cards-api.md](references/cards-api.md).

## Rules that keep views safe

1. Media (`Avatar.src`, `Image.src`) renders only if its origin is in `resource_domains`;
   otherwise it is removed and an explicit placeholder is shown. Declare every image host.
2. Never put secrets or signed URLs in text fields: titles, fields and the text fallback are
   visible to the model. Media URLs are the exception: they never reach the text fallback.
3. Give every tool that only the View calls `visibility=["app"]`, and validate its arguments:
   visibility is a declaration, not authorization.
4. `Action.link` accepts `http:`/`https:` only (validated in Python, in the View and in the host).
5. Keep tools fast and deterministic; tool actions replace the current view with their result.
6. Style with `Theme` tokens, never with CSS strings. Colors are hex, `rgb()`/`rgba()` or
   `hsl()`/`hsla()`; `radius` is `px` or `rem`; `font_family` is plain font names. Anything
   else (`;`, braces, `url(`, comments, newlines) fails validation.

Details: [references/security-csp.md](references/security-csp.md).

## Preview and test

```bash
uvx mcp-views gallery                                          # every component, actions, themes
uv run mcp-views preview --stdio "uv run python server.py" --open --watch .
uv run mcp-views preview --http http://127.0.0.1:8000/mcp
uv run mcp-views new my-app --card                             # runnable starter with a test
```

The preview host shows the View in a cross-origin sandbox, a live JSON-RPC inspector, a
"Text fallback" mode (what text-only clients see) and a "Reload view" button; `--watch`
restarts the server on file changes. See [references/cli-preview.md](references/cli-preview.md).

Test a tool without a browser:

```python
import anyio
from mcp import Client

from my_app.server import app


def test_show_order() -> None:
    async def scenario() -> None:
        async with Client(app.server) as client:
            result = await client.call_tool("show_order", {"order_id": "A1"})
        assert result.structured_content["kind"] == "mcp-views/cards"
        assert "Order A1" in result.content[0].text

    anyio.run(scenario)
```

## Checklist before you finish

- [ ] Every tool returns a view model (or `app.result(...)`), never raw HTML.
- [ ] Image hosts are listed in `resource_domains`; nothing else is expected to load.
- [ ] Brand styling, if any, is a `Theme` (with `light`/`dark` variants when colors differ by mode).
- [ ] Every `Action.tool` target exists and has `visibility=["app"]` (or the default).
- [ ] The text fallback reads well on its own (switch to "Text fallback" in the preview).
- [ ] A test calls each tool through `mcp.Client` and checks `structuredContent` and `content`.
