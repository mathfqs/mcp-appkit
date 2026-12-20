# mcp-appkit

A small, tested, Python-only starter kit for [MCP Apps](https://modelcontextprotocol.io/specification/draft/extensions/apps): interactive HTML views that an MCP tool renders inside the chat.

It gives you:

- **A reference MCP App server**, Metrics Explorer, built on the official Python SDK (`mcp` v2, `MCPServer` + `Apps`).
- **A vanilla JS view bridge** (`bridge.js`, under 500 lines, no npm, no bundler, no CDN) that implements the View side of the protocol and gets inlined into your HTML.
- **A local preview host written in Python** (no Node.js) that renders your app in a sandboxed, cross-origin iframe with debug panels and a live `postMessage` log.
- **Tests you can copy**: contract tests for the `ui://` resource and tool metadata, plus Playwright end-to-end tests that drive the real host/iframe protocol in CI.

![Metrics Explorer in the preview host](docs/screenshot.png)

## Why

MCP Apps (extension `io.modelcontextprotocol/ui`) let a tool return a UI, not only text. Most starter templates for it are TypeScript, the official local preview host needs Node.js, and many Python tutorials still show the v1 SDK API (`FastMCP` from `mcp.server.fastmcp`, which no longer exists in `mcp` v2).

If you build data, analytics or backend MCP servers in Python, this repo is a short path to: write an MCP App, preview it in a browser, and test the contract in CI.

## Quickstart

Requirements: [uv](https://docs.astral.sh/uv/). That is all (uv installs Python if needed).

```bash
git clone https://github.com/mathfqs/mcp-appkit.git
cd mcp-appkit
uv sync
uv run mcp-appkit-preview --stdio "uv run metrics-explorer" --open
```

The preview opens at `http://127.0.0.1:8765/`. Pick `open_metrics_explorer`, click **Call tool**, and the app renders in the iframe. Change a filter, click a table row, or press **Send selection to model** and watch the messages in the panels below.

Other ways to run:

```bash
# The server over Streamable HTTP, previewed over HTTP
uv run metrics-explorer --transport streamable-http --port 8000
uv run mcp-appkit-preview --http http://127.0.0.1:8000/mcp

# Force the legacy initialize handshake instead of MCP 2026-07-28 discovery
uv run mcp-appkit-preview --stdio "uv run metrics-explorer" --mode legacy

# Use it from any MCP Apps host (stdio command)
uv run --directory /path/to/mcp-appkit metrics-explorer
```

## How it works

```
 Browser                                              Python
┌──────────────────────────────────────────┐        ┌──────────────────────────┐
│ Host page  http://127.0.0.1:8765         │  HTTP  │ mcp-appkit-preview       │
│  tool picker, panels, postMessage log    │◄──────►│  Starlette + mcp.Client  │
│  ┌────────────────────────────────────┐  │  JSON  │  (stdio or HTTP)         │
│  │ iframe  http://localhost:8766      │  │        └────────────┬─────────────┘
│  │ sandbox="allow-scripts             │  │                     │ MCP
│  │   allow-same-origin allow-forms"   │  │                     ▼
│  │ CSP from _meta.ui.csp              │  │        ┌──────────────────────────┐
│  │ app.html + inlined bridge.js       │  │        │ metrics-explorer         │
│  └────────────────────────────────────┘  │        │  MCPServer + Apps        │
│  host page <-> iframe: postMessage       │        │  ui://metrics-explorer/  │
│  (JSON-RPC 2.0, origin-checked)          │        │  app.html                │
└──────────────────────────────────────────┘        └──────────────────────────┘
```

1. The host calls `open_metrics_explorer`. Its `_meta.ui.resourceUri` points at `ui://metrics-explorer/app.html`.
2. The host renders that resource in a sandboxed iframe on a different origin, with a Content-Security-Policy built from the resource's `_meta.ui.csp` (or the spec default).
3. The View sends `ui/initialize`, the host answers with the theme and host context, the View confirms with `ui/notifications/initialized`.
4. The host sends `ui/notifications/tool-input` and then `ui/notifications/tool-result`.
5. From then on, the View calls Python tools (`tools/call` to the app-only `query_metrics` and `get_metric_detail`), updates the model context (`ui/update-model-context`), posts a message (`ui/message`), and reports its size (`ui/notifications/size-changed`).

Every tool returns readable text in `content` (what the model and text-only hosts see) and typed data in `structuredContent` (what the View renders).

## Repository layout

```
src/mcp_appkit/
  ui.py                          load_app_html(): inline bridge.js and theme.css into your HTML
  bridge/bridge.js, theme.css    View-side protocol client and host theme mapping
  apps/metrics_explorer/         reference app: server.py, data.py, logic.py, models.py, app.html
  preview/                       local preview host: __main__.py, host.py, csp.py, mcp_client.py, static/
tests/                           contract, unit and preview host tests
tests/e2e/                       Playwright (Chromium) end-to-end tests
```

## Build your own app

The smallest useful server:

```python
from pathlib import Path

from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from mcp_appkit.ui import load_app_html

URI = "ui://hello/app.html"
apps = Apps()


@apps.tool(resource_uri=URI, description="Say hello with a UI.")
def hello(name: str = "world") -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=f"Hello, {name}!")],  # for the model
        structured_content={"name": name},  # for the View
    )


apps.add_html_resource(URI, load_app_html(Path(__file__).with_name("app.html")))
mcp = MCPServer("hello", extensions=[apps])

if __name__ == "__main__":
    mcp.run()
```

And its `app.html`:

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <!-- theme -->
  </head>
  <body>
    <h1 id="greeting">Waiting for the host...</h1>
    <!-- bridge -->
    <script>
      const bridge = window.McpAppBridge;
      bridge.ontoolresult = (result) => {
        document.getElementById("greeting").textContent = "Hello, " + result.structuredContent.name + "!";
      };
      bridge.connect({ name: "hello", version: "1.0.0" });
    </script>
  </body>
</html>
```

`load_app_html()` replaces `<!-- theme -->` and `<!-- bridge -->` with inline `<style>` and `<script>` blocks, so the served resource is one self-contained document. That matters because the default MCP Apps CSP only allows inline scripts and styles: a script from a CDN is blocked unless the resource declares that domain in `_meta.ui.csp.resourceDomains`.

Preview it with `uv run mcp-appkit-preview --stdio "uv run python hello.py"`.

### Bridge API

```js
const bridge = window.McpAppBridge;

// Set handlers before connect()
bridge.ontoolinput = (params) => {};          // params.arguments
bridge.ontoolresult = (result) => {};         // CallToolResult: content, structuredContent, isError
bridge.ontoolcancelled = (params) => {};      // params.reason
bridge.onhostcontextchanged = (partial, full) => {};
bridge.onteardown = async () => {};           // before the host removes the iframe

const { hostContext } = await bridge.connect({ name: "my-app", version: "1.0.0" });

await bridge.callServerTool("query_metrics", { dataset: "sales", group_by: "region", metric: "revenue" });
await bridge.updateModelContext({ content: [{ type: "text", text: "..." }], structuredContent: {} });
await bridge.sendMessage({ role: "user", content: [{ type: "text", text: "..." }] });
await bridge.openLink("https://example.com"); // http and https only
bridge.log("info", { anything: true });
```

The bridge also applies `hostContext.theme` as `data-theme` on `<html>`, applies host style variables as CSS custom properties (mapped to app tokens in `theme.css`), and reports the document height with a debounced `ResizeObserver`.

### Tool visibility

`visibility=["app"]` hides a tool from the model while letting the View call it. Hosts must reject a View's `tools/call` to a tool without `"app"`, and the preview host does. Visibility is a declaration, not authorization: validate every argument on the server, as `logic.py` does.

## The preview host

`mcp-appkit-preview` connects with the official `mcp.Client`, advertises `io.modelcontextprotocol/ui` with `{"mimeTypes": ["text/html;profile=mcp-app"]}`, and negotiates either protocol era (`--mode auto`, the default, tries MCP `2026-07-28` discovery and falls back to the `initialize` handshake).

Panels: Tool Input, Tool Result, Messages (`ui/message`), Model Context (`ui/update-model-context`), Logs (`notifications/message`), and a chronological `postMessage` log. Controls: tool picker with visibility badges, JSON arguments, Call tool, theme toggle, **Hold result** / **Deliver**, **Cancel** (sends `ui/notifications/tool-cancelled`) and **Teardown** (sends `ui/resource-teardown`).

Security defaults, useful as a reference for real hosts:

- Loopback only. The host page is `http://127.0.0.1:<port>`, the View is `http://localhost:<port+1>`: a different origin, as the spec requires for web hosts.
- `postMessage` is accepted only from the expected origin and window, and always sent to an explicit target origin.
- CSP domains from `_meta.ui.csp` are validated before they reach the header, so server metadata cannot add directives or headers.
- `/api/*` endpoints that call tools require the host's own `Origin` and a JSON body, and each server accepts only its own `Host` header.
- No `innerHTML` with dynamic data, in the host page or in the example View.

## Tests

```bash
uv run ruff check && uv run ruff format --check && uv run pyright
uv run pytest -m "not e2e"          # contract and unit tests
uv run playwright install chromium  # once
uv run pytest -m e2e                # browser tests
```

The contract tests use an in-memory `mcp.Client` in both protocol eras and check, among other things, that tools point at an existing `ui://` resource with the right visibility, that the resource is HTML5 served as `text/html;profile=mcp-app` with no external network references, that every tool returns readable `content` plus `structuredContent` matching its Pydantic model, and that invalid input returns `isError` with a clear message. The E2E tests check the lifecycle order (`ui/initialize`, result, `initialized`, `tool-input`, `tool-result`), filters, drill-down, model context, theme, auto-resize, cancellation, teardown, and that no console errors occur.

CI (`.github/workflows/ci.yml`) runs all of it on Python 3.11, 3.12 and 3.13.

## Using FastMCP instead of the official SDK

[FastMCP](https://gofastmcp.com) (a separate project) supports custom HTML apps through its low-level apps API, where a tool references the UI with `AppConfig(resource_uri="ui://...")` and the HTML is registered as a `ui://` resource with the `text/html;profile=mcp-app` MIME type. The wire contract is the same, so `app.html`, `bridge.js`, `load_app_html()` and the preview host work unchanged with a FastMCP server: point `mcp-appkit-preview --stdio` or `--http` at it. Check the FastMCP docs for the exact decorator arguments of your version. This repo does not depend on FastMCP.

## Scope

This is an MVP targeting the stable MCP Apps spec (`2026-01-26`). Not included: framework UIs (React and others), draft-only features (app-provided tools, view state, `ui/download-file`), OAuth, remote deployment, and `mcp` v1. See [SPEC.md](SPEC.md) for the full contract and acceptance criteria.

## License

[MIT](LICENSE)
