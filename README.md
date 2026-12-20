# mcp-views

Declarative, secure-by-default views for [MCP Apps](https://modelcontextprotocol.io/specification/draft/extensions/apps) in Python. Return a typed `Card` from a tool; mcp-views renders it in a sandboxed View inside the chat and writes a text fallback for everyone else.

- **Token efficiency.** When you build with Claude Code, Cursor or another coding agent, the agent composes a few typed Python models, guided by a bundled Skill and `llms.txt`, instead of spending thousands of tokens generating and debugging raw HTML, CSS and JavaScript boilerplate for every tool.
- **Far fewer lines of code.** About 15 lines of typed Python per tool instead of hundreds of lines of custom HTML, CSS and JavaScript. Cards, carousels, tables, timelines, diffs and actions come ready to use.
- **Secure by default.** A dual-origin sandbox, a strict CSP plus `frame-ancestors`, zero dynamic `innerHTML`, validated `postMessage`, media restricted to declared domains, and an automatic text fallback that never leaks media URLs.

No Node.js, no bundler, no CDN: Python 3.11+ with inline vanilla JS and CSS.

![Cards, status variants and actions in the mcp-views preview host](docs/screenshots/gallery-cards.png)

## Quickstart

```bash
uvx mcp-views gallery --open          # every component, in a local preview host
```

Add it to a project:

```bash
uv add mcp-views                      # or: pip install mcp-views
uvx mcp-views new my-app --card       # or start from a runnable template
```

Preview any MCP App server, with hot reload:

```bash
uvx mcp-views preview --stdio "uv run my-app" --open --watch src
uvx mcp-views preview --http http://127.0.0.1:8000/mcp
```

## A card tool in 15 lines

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
            Action.link("Tracking", f"https://example.com/track/{order_id}"),
        ],
    )


if __name__ == "__main__":
    app.run()
```

`@app.card_tool` registers the MCP tool, binds it to a `ui://orders/cards.html` View, and declares the CSP `resourceDomains`. The returned card becomes a `CallToolResult`:

- `structuredContent`: the validated view (`{"kind": "mcp-views/cards", "version": 1, "view": {...}}`), with any image URL outside `resource_domains` removed;
- `content`: an automatic text fallback for text-only clients and the model:

```text
# Order A1
Status: Shipped [OK]
Tags: priority
- Items: 3
- Total: $42.00
Actions in the view: Explain delay; Tracking (https://example.com/track/A1)
```

### Components

| Kind | Models |
| --- | --- |
| Content | `Card` (`native`, `status`, `hero`), `Field`, `Badge`, `Status`, `Avatar`, `Image`, `Metric`, `Text`, `Table`, `ListBlock`, `Timeline` |
| Actions | `Action.prompt` (`ui/message`), `Action.tool` (`tools/call`), `Action.link` (`ui/open-link`) |
| Compositions | `Carousel`, `Stack`, `Grid`, `Diff` |
| Theming | `Theme` (validated brand tokens with `light` and `dark` variants) |

The View follows the host's light or dark theme and style variables. A tool action calls a server tool (give it `visibility=["app"]` so only the View can call it) and replaces the view with the result. See the [cards API reference](skills/mcp-views/references/cards-api.md), the [gallery source](src/mcp_views/apps/gallery/server.py) and the [catalog example](src/mcp_views/apps/catalog/server.py).

Need a fully custom UI? Write an `app.html` and inline the bridge with `mcp_views.ui.load_app_html()`, as the [Metrics Explorer](src/mcp_views/apps/metrics_explorer/) does.

### Theming without CSS

`Theme` sets brand tokens in Python: `accent`, `accent_text`, `surface`, `surface_muted`, `text`, `border`, `radius` and `font_family`, plus optional `light` and `dark` variants that switch live with the host theme. Every token is optional; unset tokens keep the host's look. Primary actions are ink in light mode and `#2563EB` with white text (5.17:1) in dark mode; an `accent` replaces both, so keep it dark enough for white text or set `accent_text`.

```python
from mcp_views.cards import MCPViews, Theme

BRAND = Theme(
    accent="#2563EB",
    radius="8px",
    font_family='Inter, "Segoe UI", system-ui, sans-serif',
    dark=Theme(surface="#0B1628", text="#F8FAFC"),  # same #2563EB primary, white text
)
app = MCPViews("triage", theme=BRAND)
```

Use it app-wide (`MCPViews(theme=...)`), per tool (`@app.card_tool(theme=...)`), per result (`card_result(..., theme=...)`, `render_card_app_html(theme=...)`) or per view (`Card`, `Carousel`, `Diff`, `Stack`, `Grid` all take `theme=`). The closest theme wins, token by token. Values are validated strictly (hex, `rgb()`/`rgba()`, `hsl()`/`hsla()`, `px`/`rem`, plain font names; no `;`, braces, `url(`, comments or newlines) and the View applies them with `style.setProperty` on CSS custom properties, re-validating them first.

## Real-world use cases

Each example is a complete card tool; the data sources (`catalog`, `prices`, `sales`, `tracker`) stand in for your own code. Every screenshot is a live capture of the preview host.

### 1. Product and catalog search carousel

```python
@app.card_tool(description="Search the catalog.")
def search_products(query: str) -> Carousel:
    return Carousel(
        title=f"Results for {query}",
        cards=[
            Card(
                title=item.name,
                image=Image(src=item.image_url, alt=item.name, aspect_ratio="4:3"),
                badge=Badge(label="in stock", tone="success") if item.stock else None,
                body=[Field(label="Price", value=item.price, emphasis=True)],
                actions=[
                    Action.tool("Add to cart", "add_to_cart", {"sku": item.sku}, style="primary"),
                    Action.prompt("Compare", f"Compare {item.name} with similar products."),
                ],
                priority=item.score,  # the carousel puts the best matches first
            )
            for item in catalog.search(query)
        ],
    )
```

Images load only from the app's `resource_domains`; anything else becomes an explicit empty state.

![Cards and carousel gallery](docs/screenshots/gallery-cards.png)

### 2. Safe write approval preview

Show the change, let the user confirm, and keep the write in an app-only tool the model cannot call.

```python
@app.card_tool(description="Preview a price change before applying it.")
def preview_price_change(sku: str, new_price: str) -> Diff:
    return Diff(
        title=f"Update the price of {sku}",
        summary="Nothing changes until you confirm.",
        fields=[DiffField(label="Price", before=prices.get(sku), after=new_price)],
        confirm_action=Action.tool("Apply", "apply_price_change", {"sku": sku, "price": new_price}, style="primary"),
        cancel_action=Action.prompt("Not now", "Keep the current price and list the trade-offs."),
    )


@app.card_tool(visibility=["app"])  # only the View can call it, never the model
def apply_price_change(sku: str, price: str) -> Card:
    prices.set(sku, price)
    return Card(title=f"{sku} now costs {price}", status=Status(label="Applied", state="ok"))
```

![Diff card with confirm and cancel actions](docs/screenshots/card-diff.png)

### 3. KPI and metrics dashboard

```python
@app.card_tool(description="Weekly sales KPIs.")
def weekly_kpis() -> Stack:
    week = sales.weekly()
    return Stack(
        items=[
            Grid(
                columns=3,
                items=[
                    Metric(label="Revenue", value=week.revenue, unit="USD", delta="+8%", trend="up"),
                    Metric(label="Orders", value=week.orders, delta="+12", trend="up"),
                    Metric(label="Returns", value=week.returns, delta="-3", trend="down"),
                ],
            ),
            Table(columns=["Region", "Revenue", "Share"], rows=week.by_region),
        ]
    )
```

When you need filters, charts and drill-down, switch to a hand-written View with the same bridge and security model, like the bundled [Metrics Explorer](src/mcp_views/apps/metrics_explorer/) (`uvx mcp-views preview --stdio "python -m mcp_views.apps.metrics_explorer"`).

![Metrics Explorer with filters, KPIs and a drill-down chart](docs/screenshots/metrics-explorer.png)

### 4. Issue triage with quick actions and a brand theme

```python
triage = MCPViews("triage", theme=BRAND)  # BRAND from "Theming without CSS"


@triage.card_tool(description="Show one issue with quick actions.")
def show_issue(number: int) -> Card:
    issue = tracker.get(number)
    return Card(
        variant="status",
        header=f"Issue #{number}",
        title=issue.title,
        status=Status(label=issue.priority, state="error" if issue.urgent else "warning"),
        badge=Badge(label=issue.area, tone="info"),
        actions=[
            Action.tool("Mark as fixed", "close_issue", {"number": number}, style="primary"),
            Action.prompt("Draft a reply", f"Draft a short status update for issue #{number}."),
        ],
        # per-view override: a crisp blue border; the buttons stay the same as on every other card
        theme=Theme(border="#2563EB") if issue.urgent else None,
    )
```

The gallery's `show_brand_theme` tool renders this pattern; toggle the host theme to see the `dark` variant applied live.

![Dark mode with a custom brand Theme](docs/screenshots/theme-dark-custom.png)

### 5. Automatic text fallback and the live inspector

Every card result carries Markdown-like text for text-only clients and the model, built from the same models. Media URLs never appear in it.

```python
result = card_result(
    Card(title="Order A1", status=Status(label="Shipped", state="ok"), body=[Field(label="Total", value="$42.00")])
)
print(result.content[0].text)
# # Order A1
# Status: Shipped [OK]
# - Total: $42.00
```

Pass `text=` to write your own. In the preview host (`uvx mcp-views preview --stdio "uv run my-app"`), the **Text fallback** mode shows exactly that text, next to the live inspector of every `postMessage` and JSON-RPC call.

![Text fallback simulator and the JSON-RPC inspector](docs/screenshots/preview-inspector-fallback.png)

## AI coding agents

Give your agent the API instead of letting it improvise HTML:

```bash
uvx mcp-views skill install                    # .claude/skills/mcp-views (Claude Code)
uvx mcp-views skill install --target agents    # .agents/skills/mcp-views (other agents)
```

The skill teaches installation, the card patterns, CSP and media rules, testing, and the preview host. [`llms.txt`](llms.txt) indexes the API, CLI, examples, skill and specs for any agent that reads it.

## The preview host

`mcp-views preview` (and `mcp-views gallery`) runs a local MCP Apps host written in Python:

- the View in a cross-origin sandboxed iframe, served with the CSP from `_meta.ui.csp`;
- a live **inspector** of every `postMessage` and host-to-server JSON-RPC call, with filters and expandable payloads;
- a **Text fallback** mode that shows exactly what a text-only client receives;
- **Reload view** and `--watch PATH`, which restart a stdio server and remount the View on every change;
- theme toggle, tool picker with JSON arguments, hold/deliver, cancel and teardown controls.

CLI reference: [cli-preview.md](skills/mcp-views/references/cli-preview.md).

## Architecture

```
 Browser                                              Python
┌──────────────────────────────────────────┐        ┌───────────────────────────┐
│ Host page  http://127.0.0.1:8765         │  HTTP  │ mcp-views preview         │
│  tools, inspector, text fallback, reload │◄──────►│  Starlette + mcp.Client   │
│  ┌────────────────────────────────────┐  │  JSON  │  file watcher (--watch)   │
│  │ iframe  http://localhost:8766      │  │        └─────────────┬─────────────┘
│  │ sandbox + CSP from _meta.ui.csp    │  │                      │ MCP (stdio or HTTP)
│  │ + frame-ancestors host origin      │  │                      ▼
│  │ card View: bridge.js + cards.js    │  │        ┌───────────────────────────┐
│  └────────────────────────────────────┘  │        │ your server               │
│  host <-> iframe: postMessage            │        │  MCPViews / MCPServer     │
│  (JSON-RPC 2.0, origin + source checked) │        │  @app.card_tool -> Card   │
└──────────────────────────────────────────┘        └───────────────────────────┘
```

```
src/mcp_views/
  cards/        models, MCPViews, card_result, text fallback, media policy, assets/cards.js + cards.css
  bridge/       bridge.js (View side of the MCP Apps protocol) and theme.css
  ui.py         load_app_html() and safe inlining helpers
  csp.py        CSP builder for Views
  preview/      preview host: host.py, mcp_client.py, watch.py, static/
  apps/         metrics_explorer, catalog, gallery
  cli.py        mcp-views preview | gallery | new | skill install
skills/mcp-views/   the public agent skill (bundled in the wheel)
sdd/                constitution and specs (spec-driven development)
```

## Security model

- **Two origins.** The host page runs on `http://127.0.0.1:PORT` and the View on `http://localhost:PORT+1` (IPv4 and IPv6), both bound to loopback only, each accepting only its own `Host` header (DNS rebinding protection).
- **Strict CSP.** Domains from `_meta.ui.csp` are validated before they reach a header; invalid entries are dropped, never turned into a server error. Every View also gets `frame-ancestors <host origin>`.
- **Validated messaging.** The host accepts `postMessage` only from the sandbox origin and the current iframe window, and the bridge pins the host origin at `ui/initialize`.
- **CSRF protection.** `POST /api/*` requires the host's own `Origin` and a JSON body.
- **Visibility enforcement.** A View cannot call a tool whose visibility excludes `"app"`; the model side cannot call app-only tools.
- **No HTML injection.** The bridge, card renderer and host page build DOM with `createElement` and `textContent`; there is no dynamic `innerHTML`. Inlined assets escape `</script`, `</style` and `<!--`.
- **Safe links and media.** `ui/open-link` accepts `http:`/`https:` only and opens with `noopener,noreferrer`. Images render only from declared `resourceDomains`, and media URLs never reach the text fallback.
- **Safe theming.** `Theme` tokens pass anchored allow-list patterns on the server and again in the View, and are applied with `style.setProperty` on fixed custom properties, never as CSS text.

Details: [security-csp.md](skills/mcp-views/references/security-csp.md) and the [constitution](sdd/constituicao.md).

## Development

```bash
git clone https://github.com/mathfqs/mcp-views.git && cd mcp-views
uv sync
uv run ruff check && uv run ruff format --check && uv run pyright
uv run pytest -m "not e2e"            # unit and contract tests
uv run playwright install chromium    # once
uv run pytest -m e2e                  # browser tests
```

The project follows spec-driven development: start from [`sdd/`](sdd/) and read [`CLAUDE.md`](CLAUDE.md) or [`AGENTS.md`](AGENTS.md). Releases are published to PyPI from GitHub releases with Trusted Publishing.

## License

[MIT](LICENSE)
