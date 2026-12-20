> **Historical spec (v0.1).** This document was written when the project was named `mcp-appkit`
> and is kept unchanged as a record. Package and command names changed in v0.2: `mcp_appkit` is now
> `mcp_views`, and `mcp-appkit-preview ...` is now `mcp-views preview ...`. For the current
> specification see [`../0002-cards-pypi/spec.md`](../0002-cards-pypi/spec.md).

# SPEC: mcp-appkit (MVP)

Status: Approved (MVP)
Target repo: `mathfqs/mcp-appkit` (new, public, created from scratch, MIT)
Scope: one weekend MVP
Research date: 2026-12-20

Verified sources (cloned and read locally on 2026-12-20):

| Source | Version / revision | Used for |
| --- | --- | --- |
| `modelcontextprotocol/ext-apps` | SDK `@modelcontextprotocol/ext-apps` 2.2.0, commit `28501ce` | `specification/2026-01-26/apps.mdx` (Status: Stable), `specification/draft/apps.mdx` (Status: Draft), `src/constants.ts`, `src/spec.types.ts`, `examples/basic-host`, `examples/qr-server` (Python) |
| `modelcontextprotocol/python-sdk` (PyPI `mcp`) | 2.4.0 (current stable v2 line), commit `73dee24` | `src/mcp/server/apps.py`, `docs/advanced/apps.md` |
| `PrefectHQ/fastmcp` (PyPI `fastmcp`) | 4.x, commit `32c6e60` | `docs/apps/low-level.mdx`, `fastmcp/cli/apps_dev.py` |

Wire-format facts marked **[probed]** were confirmed by running `mcp` 2.4.0 locally with an in-memory `Client`. Facts marked **[confirmed]** were verified during implementation against `mcp` 2.4.0 over stdio and Streamable HTTP (see section 10).

---

## 1. Problem

MCP Apps (extension `io.modelcontextprotocol/ui`) let an MCP tool render an interactive HTML UI inside the chat. Today:

- Every starter template and framework with traction in `ext-apps` is TypeScript/Node (React, Vue, Svelte, Preact, Solid, Vanilla JS). The official Python examples in `ext-apps` (`qr-server`, `say-server`) are single-file scripts on `mcp>=1.26.0` using the old `mcp.server.fastmcp.FastMCP`, with the browser SDK loaded from `https://unpkg.com` and no tests or preview host of their own.
- The official local preview, `examples/basic-host`, requires Node.js. Issue #857 (2026-12-17) reports that it could not connect to servers that only speak MCP `2026-07-28` unless the client opts into `versionNegotiation: { mode: "auto" }`, and that it does not declare `io.modelcontextprotocol/ui` in its client capabilities.
- Python SDK v2 renamed `FastMCP` to `MCPServer` (`mcp.server.fastmcp` now raises `ModuleNotFoundError` with a migration hint) and ships a built-in `Apps` extension. Most Python tutorials still show the v1 API.

Python developers who build data, analytics and backend MCP servers have no small, tested, Python-only path to: write an MCP App, preview it in a browser, and test the `ui://` contract and the host/iframe protocol in CI.

## 2. Goals (MVP)

1. A minimal, copyable template: a Python MCP server (`mcp` v2 `MCPServer` + `Apps`) that exposes one interactive MCP App.
2. A reference app, **Metrics Explorer**, that shows the full bidirectional flow: host pushes tool input/result to the UI, the UI calls Python tools back, and the UI sends context to the model.
3. A **local preview host written in Python** (no Node.js) that runs the app in a sandboxed iframe in the browser, with debug panels and a `postMessage` log.
4. A tiny **vanilla JS bridge** (no bundler, no CDN) implementing the View side of the `postMessage` protocol, so the served HTML is self-contained and works under the default restrictive CSP.
5. Tests: `pytest` contract tests for tools/resources metadata and results, plus Playwright E2E against the preview host.
6. GitHub Actions CI running lint, type check, unit tests and E2E on Linux.
7. A README in English that gets a new user from `git clone` to a working preview in under 5 minutes.

## 3. Non-Goals (MVP)

- No framework UI (React/Vue/etc.), no bundler, no npm dependency.
- No Prefab / FastMCP "app=True" component model. FastMCP custom HTML apps are documented as a compatibility note only.
- No scaffolding CLI (`create-...`). A template repo plus copy instructions is enough.
- No draft-only protocol features: app-provided tools, `entrypoints`, view state (`ui/set-view-state`), `ui/download-file`, `ui/notifications/request-teardown` initiated by the View.
- No OAuth, no remote deployment, no multi-server preview.
- No support for `mcp` v1 (`mcp<2`).

## 4. Exact Protocol Contract

All items below are from the stable spec `2026-01-26` unless marked *(draft)*.

### 4.1 Extension and negotiation

- Extension identifier: `io.modelcontextprotocol/ui`.
- A host that supports MCP Apps advertises it in client capabilities:
  `capabilities.extensions["io.modelcontextprotocol/ui"] = { "mimeTypes": ["text/html;profile=mcp-app"] }`. `mimeTypes` is REQUIRED.
- The server advertises the extension in its capabilities. **[probed]** `mcp` 2.4.0 returns `"extensions": {"io.modelcontextprotocol/ui": {}}`.
- Protocol eras: MCP `2026-07-28` removed the `initialize` handshake (clients probe with `server/discover` and send capabilities in each request `_meta`). **[probed]** The `mcp` 2.4.0 in-memory client negotiated `2026-07-28`, and `Context.client_capabilities` still exposed the client's extension settings, so `client_supports_apps(ctx)` works in the modern era.
- Note: the **Apps protocol version** used between View and Host in `ui/initialize` is `2026-01-26` (`LATEST_PROTOCOL_VERSION` in ext-apps `src/spec.types.ts`). It is independent from the MCP protocol version between Host and Server.

### 4.2 UI resource

- URI MUST start with `ui://` (example: `ui://metrics-explorer/app.html`).
- `mimeType` MUST be `text/html;profile=mcp-app`.
- Content via `text` (string) or `blob` (base64). Content MUST be a valid HTML5 document.
- Resource metadata `_meta.ui` fields: `csp` (`connectDomains`, `resourceDomains`, `frameDomains`, `baseUriDomains`), `permissions` (`camera`, `microphone`, `geolocation`, `clipboardWrite`), `domain`, `prefersBorder`. *(draft)* also `availableDisplayModes`.
- *(draft)* Metadata location: `_meta.ui` may appear on the `resources/list` entry and/or on each `resources/read` content item; when both exist, the content item wins. **[probed]** `mcp` 2.4.0 puts the same `_meta.ui` on both.
- Default CSP when `ui.csp` is omitted (host MUST use):
  ```
  default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline';
  img-src 'self' data:; media-src 'self' data:; connect-src 'none';
  ```
  Consequence: inline `<script>` and `<style>` work; any CDN script is blocked unless declared in `resourceDomains`. This is why the starter ships an inline bridge.

### 4.3 Tool metadata

- Preferred: `_meta.ui.resourceUri` and optional `_meta.ui.visibility`.
- `_meta["ui/resourceUri"]` (flat) is **deprecated** and "will be removed before GA". Hosts should still read both.
- `visibility`: array of `"model"` and/or `"app"`; default `["model", "app"]`. Hosts MUST hide tools without `"model"` from the agent and MUST reject app `tools/call` to tools without `"app"`. The server still lists every tool in `tools/list`. Visibility is a declaration, not authorization.
- The referenced resource MUST exist on the server.

### 4.4 View <-> Host messages (JSON-RPC 2.0 over `window.postMessage`)

Handshake:

1. View -> Host request `ui/initialize` with `params: { appInfo: { name, version }, appCapabilities: {...}, protocolVersion: "2026-01-26" }`.
2. Host -> View result `McpUiInitializeResult`: `{ protocolVersion, hostInfo, hostCapabilities, hostContext }`. `hostContext` may carry `theme`, `styles.variables`, `styles.css.fonts`, `displayMode`, `availableDisplayModes`, `containerDimensions`, `locale`, `timeZone`, `platform`, `safeAreaInsets`, `toolInfo`.
3. View -> Host notification `ui/notifications/initialized`. The Host MUST NOT send anything to the View before this.
4. Host -> View `ui/notifications/tool-input-partial` (optional, 0..n), then `ui/notifications/tool-input` with `params.arguments` (complete arguments, at most once, before the result).
5. Host -> View `ui/notifications/tool-result` with `params` = `CallToolResult` (`content`, `structuredContent`, `isError`, `_meta`), or `ui/notifications/tool-cancelled` with `params.reason`.

Interactive phase:

| Direction | Method | Kind | MVP use |
| --- | --- | --- | --- |
| View -> Host (-> Server) | `tools/call` | request | UI calls Python tools (filters, drill-down) |
| View -> Host (-> Server) | `resources/read` | request | optional, not used in MVP |
| View -> Host | `notifications/message` | notification | debug log panel |
| View -> Host | `ui/message` | request | "Ask the model" button |
| View -> Host | `ui/update-model-context` | request | send current selection/filters to model context |
| View -> Host | `ui/open-link` | request | optional |
| View -> Host | `ui/request-display-mode` | request | optional |
| View -> Host | `ui/notifications/size-changed` | notification | `{ width, height }`, auto-resize |
| View -> Host | `ping` | request | optional |
| Host -> View | `ui/notifications/host-context-changed` | notification | partial `HostContext` (theme toggle, resize) |
| Host -> View | `ui/resource-teardown` | request | graceful teardown before removing iframe |

Data passing rule: `content` is the text for the model and text-only hosts; `structuredContent` is the structured data for the UI; `_meta` is extra metadata. Tools MUST return a meaningful `content` array even when the UI is shown.

Sandbox (web hosts): if the Host is a web page it MUST wrap the View in an iframe on a different origin with `allow-scripts allow-same-origin`. The double-iframe design uses reserved messages `ui/notifications/sandbox-proxy-ready` and `ui/notifications/sandbox-resource-ready`; the single cross-origin iframe design is also allowed *(draft describes both as non-normative)*. `basic-host` uses `sandbox="allow-scripts allow-same-origin allow-forms"`. Receivers SHOULD ignore messages whose `event.source` is not the expected window (ext-apps `message-transport.ts` checks `event.source`).

### 4.5 Python SDK mapping (`mcp` 2.4.0)

```python
from mcp.server.apps import Apps, ResourceCsp, ResourcePermissions, client_supports_apps
from mcp.server.mcpserver import MCPServer

apps = Apps()


@apps.tool(resource_uri="ui://metrics-explorer/app.html", description="Open the metrics explorer.")
def open_metrics_explorer(ctx: Context, dataset: str = "sales") -> CallToolResult: ...


@apps.tool(resource_uri="ui://metrics-explorer/app.html", visibility=["app"])
def query_metrics(dataset: str, group_by: str, metric: str) -> MetricsResult: ...


apps.add_html_resource("ui://metrics-explorer/app.html", html, title="Metrics Explorer", prefers_border=True)

mcp = MCPServer("metrics-explorer", extensions=[apps])
```

Verified behavior:

- Constants: `EXTENSION_ID = "io.modelcontextprotocol/ui"`, `APP_MIME_TYPE = "text/html;profile=mcp-app"`.
- `@apps.tool(resource_uri=..., visibility=..., meta=...)` stamps `_meta.ui.resourceUri` (and `visibility`); other kwargs go to `MCPServer.add_tool`.
- Startup validation (`ValueError`): URI not `ui://`; `meta={"ui": ...}` passed to `@apps.tool`; tool bound to a URI with no registered resource; explicit resource `mime_type` different from the app MIME type.
- `add_html_resource(..., csp=, permissions=, domain=, prefers_border=)` writes `_meta.ui`. `add_resource(FileResource(...))` serves HTML from disk and fills the MIME type if missing.
- `client_supports_apps(ctx)` is `True` only if the client advertised the extension AND listed the app MIME type.
- Legacy hosts: to also emit the deprecated flat key, `meta={"ui/resourceUri": "ui://..."}`.
- **[probed]** Returning a Pydantic model or `dict` yields `structuredContent` with that object, and `content[0].text` is its JSON. Returning `str` yields `structuredContent: {"result": "<str>"}`. Returning `CallToolResult(content=[...], structured_content={...})` gives full control, which is what the examples use so `content` stays a readable sentence.
- Running: `mcp.run()` defaults to stdio; `mcp.run(transport="streamable-http", host=..., port=...)` serves `/mcp`. CLI: `uv run mcp run server.py:mcp --transport streamable-http` (needs `mcp[cli]`).

## 5. Architecture and Repo Layout

### 5.1 Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Server SDK | official `mcp>=2.4,<3` (`MCPServer` + `Apps`) | Native Apps extension, startup validation, works on stdio and Streamable HTTP, speaks both protocol eras |
| FastMCP (Prefect) | not a dependency | Separate project; its Apps story centers on Prefab. Add a short "Using FastMCP custom HTML" note in docs mapping `AppConfig(resource_uri=...)` |
| UI | one self-contained HTML file per app, inline CSS/JS | Works under default CSP, no build, easy to read |
| View bridge | `bridge.js` written for this repo, inlined at load time | No CDN, no npm; readable reference of the protocol |
| Preview host | Python (Starlette + uvicorn, already SDK deps) + `mcp.Client` | No Node; controls protocol era negotiation and declares the UI extension |
| Packaging | `uv`, `pyproject.toml`, `src/` layout | Standard Python workflow |
| Tooling | `ruff`, `pyright` (or `mypy`), `pytest`, `pytest-playwright` | CI-friendly |

### 5.2 Layout

```
mcp-appkit/
├── README.md
├── LICENSE                      # MIT
├── SPEC.md                      # this document
├── pyproject.toml               # uv; deps: mcp[cli]>=2.4,<3, pydantic, starlette, uvicorn
├── uv.lock
├── src/mcp_appkit/              # distribution: mcp-appkit
│   ├── __init__.py
│   ├── ui.py                    # load_app_html(): read html, inline bridge.js + shared css
│   ├── bridge/
│   │   ├── bridge.js            # View-side postMessage client (window.McpAppBridge)
│   │   └── theme.css            # maps host CSS variables with safe fallbacks
│   ├── apps/
│   │   └── metrics_explorer/
│   │       ├── server.py        # MCPServer + Apps, tools; CLI `metrics-explorer`
│   │       ├── data.py          # deterministic generated sample data (seeded)
│   │       ├── logic.py         # validation, aggregation, text summaries (pure functions)
│   │       ├── models.py        # Pydantic result models
│   │       └── app.html
│   └── preview/
│       ├── __main__.py          # CLI `mcp-appkit-preview` / python -m mcp_appkit.preview
│       ├── host.py              # Starlette apps: host page + JSON API, sandbox origin
│       ├── csp.py               # CSP header from _meta.ui.csp, with strict domain validation
│       ├── mcp_client.py        # connects to stdio or Streamable HTTP server
│       └── static/              # host.html, host.css, host.js
├── tests/
│   ├── test_contract_resources.py
│   ├── test_contract_tools.py
│   ├── test_metrics_logic.py
│   ├── test_bridge_assets.py
│   ├── test_preview_host.py
│   └── e2e/
│       ├── conftest.py          # starts server + preview host on free ports
│       └── test_metrics_explorer.py
└── .github/workflows/ci.yml
```

### 5.3 UI loading (`ui.py`)

- `load_app_html(path)` reads `app.html` and replaces the placeholders `<!-- bridge -->` and `<!-- theme -->` with inline `<script>` and `<style>` blocks. Keeps source files separate for readability while the served resource stays self-contained.
- A test asserts the served HTML contains no `src="http`, `href="http` or `@import` to external origins.

### 5.4 View bridge (`bridge.js`)

Exposes `window.McpAppBridge` with:

- `connect({ name, version, appCapabilities })`: sends `ui/initialize` (`protocolVersion: "2026-01-26"`), waits for the result, sends `ui/notifications/initialized`, returns `{ hostContext, hostCapabilities }`.
- Handlers set before `connect()`: `ontoolinput`, `ontoolresult`, `ontoolcancelled`, `onhostcontextchanged`, `onteardown`.
- `callServerTool(name, args)` -> Promise of `CallToolResult`.
- `sendMessage({ role: "user", content })`, `updateModelContext({ content?, structuredContent? })`, `openLink(url)`, `log(level, data)`.
- Auto-resize: `ResizeObserver` on `document.body`, debounced `ui/notifications/size-changed`.
- Theme: applies `hostContext.theme` as `data-theme` and host `styles.variables` as CSS custom properties; reacts to `ui/notifications/host-context-changed` by merging partial context.
- Request/response correlation by `id`; JSON-RPC errors reject the Promise.
- Ignores `message` events whose `event.source !== window.parent`.

### 5.5 Local preview host (`preview/`)

Command:

```bash
uv run mcp-appkit-preview --stdio "uv run metrics-explorer"
# or
uv run mcp-appkit-preview --http http://127.0.0.1:8000/mcp
# also: python -m mcp_appkit.preview ...; --port (default 8765, sandbox on port+1); --mode auto|legacy|2026-07-28
```

Design:

- Two local origins: host page on `http://127.0.0.1:<port>`, sandbox on `http://localhost:<port+1>` (different host name = different origin, as the spec requires for web hosts).
- Sandbox origin serves the app HTML from `resources/read` with `Content-Type: text/html` and a `Content-Security-Policy` header built from the resource `_meta.ui.csp` (content item first, then listing entry), falling back to the spec default CSP. Every declared domain is validated (explicit `http`, `https`, `ws` or `wss` scheme, host with optional `*.` prefix, optional port and path; no whitespace, `;`, `,`, quotes, control characters or keywords); invalid entries are dropped and shown in the host page. The MVP uses the single cross-origin iframe design: the host page embeds the sandbox URL directly and exchanges `postMessage` with it (no relay page).
- MCP client: official `mcp` `Client`, advertising `io.modelcontextprotocol/ui` with `{"mimeTypes": ["text/html;profile=mcp-app"]}` via `mcp.client.advertise(...)`. Connects to both legacy-handshake and `2026-07-28` servers with `Client(mode="auto")` **[confirmed]** (details in section 10).
- Host page UI:
  - tool picker listing tools whose `_meta.ui.resourceUri` (or legacy `_meta["ui/resourceUri"]`) is set, showing visibility;
  - JSON editor for tool arguments, "Call tool" button;
  - theme toggle (light/dark) that sends `ui/notifications/host-context-changed`;
  - debug panels: Tool Input, Tool Result, Messages (`ui/message`), Model Context (`ui/update-model-context`), Logs (`notifications/message`), and a chronological `postMessage` log with direction and method;
  - "Cancel" and "Teardown" buttons to exercise `ui/notifications/tool-cancelled` and `ui/resource-teardown`.
- Host-side lifecycle follows section 4.4 exactly: render, wait for `ui/initialize`, answer, wait for `ui/notifications/initialized`, then send `tool-input`, then `tool-result`.
- Proxy rules: `tools/call` from the View is forwarded to the server only if the target tool's visibility includes `"app"` (a malformed `visibility` grants nothing); the host page itself (acting as the model) may only call tools whose visibility includes `"model"`. `ui/*` requests are handled by the host and logged. `ui/open-link` accepts only `http:` and `https:` URLs.
- Message validation: the host accepts a message only if `event.origin` is the sandbox origin and `event.source` is the current iframe's `contentWindow`, and always posts to the sandbox origin. The bridge accepts only `event.source === window.parent` and pins `event.origin` from the `ui/initialize` response (when not opaque).
- Binds to loopback only (127.0.0.1; the sandbox also binds [::1] when available because browsers may resolve `localhost` there). Each origin accepts only its own `Host` header (DNS rebinding), and mutating `/api/*` endpoints require `Origin` equal to the host origin plus a JSON body (CSRF). No `innerHTML` with dynamic data anywhere in the host page or the View.

### 5.6 CI (`.github/workflows/ci.yml`)

- Triggers: `push`, `pull_request`.
- Matrix: Python 3.11, 3.12, 3.13 (SDK requires >= 3.11).
- Steps: `astral-sh/setup-uv`, `uv sync --locked`, `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`, `uv run pytest -m "not e2e"`, `uv run playwright install --with-deps chromium`, `uv run pytest -m e2e`. Upload Playwright traces on failure.

## 6. Reference App: Metrics Explorer

Generic, self-contained, no external data or network.

### 6.1 Data

- `data.py` generates two deterministic datasets (fixed seed) of daily records for 2025: `date`, `region` (4 values), `channel` (3 values per dataset), 365 x 4 x 3 = 4,380 records each. `sales` has `revenue` and `orders`; `support` has `tickets` and `escalations`. `group_by` is one of `region`, `channel`, `month`, `weekday`.

### 6.2 Tools

| Tool | Visibility | Input | Output |
| --- | --- | --- | --- |
| `open_metrics_explorer` | `["model", "app"]` (default) | `dataset: str = "sales"`, `group_by: str = "region"`, `metric: str \| None = None` (the dataset's primary metric: `revenue` or `tickets`) | `CallToolResult`: `content` = one readable sentence with totals; `structuredContent` = `ExplorerState` (dataset, filters, grouped rows, totals, available options) |
| `query_metrics` | `["app"]` | `dataset`, `group_by`, `metric`, optional `regions[]`, `channels[]`, `date_from`, `date_to` | `CallToolResult` with `ExplorerState` in `structuredContent` |
| `get_metric_detail` | `["app"]` | `dataset`, `group_by`, `key`, `metric`, same filters | `CallToolResult` with time series for the selected group |

Both app-only tools are bound to `ui://metrics-explorer/app.html` as well, so the same resource is reused. Invalid input returns `isError: true` with a clear message (no stack traces).

### 6.3 UI behavior

- On `ui/notifications/tool-input`: show the requested filters.
- On `ui/notifications/tool-result`: render KPI cards (total, average, count), a bar chart of the grouped metric (inline SVG, no chart library) and a sortable table.
- Filters (dataset, group by, metric, region/channel chips, date range): on change, call `query_metrics` via `callServerTool` and re-render from the returned `structuredContent`.
- Row click: call `get_metric_detail` and show a small inline SVG line chart for that group.
- "Send selection to model": `ui/update-model-context` with the current filters and totals.
- "Ask about this": `ui/message` with a short question built from the selection.
- Handles `isError` results with an inline error state, and `ui/notifications/tool-cancelled`.
- Light/dark via host theme; layout adapts to `containerDimensions`.

This demonstrates the full loop host -> app (input/result) -> Python tool (live calls) -> host (model context/message).

### 6.4 Optional second minimal example

If time allows after all acceptance criteria pass: a "Hello App" of about 60 lines showing only handshake + `tool-result`, as the first thing a newcomer reads. Not required for MVP.

## 7. Acceptance Criteria

Contract (pytest, in-memory `mcp.Client`):

- AC1. `tools/list` includes `open_metrics_explorer` with `_meta.ui.resourceUri == "ui://metrics-explorer/app.html"`.
- AC2. `query_metrics` and `get_metric_detail` carry `_meta.ui.visibility == ["app"]`.
- AC3. `resources/read` for `ui://metrics-explorer/app.html` returns `mimeType == "text/html;profile=mcp-app"`, non-empty HTML5 (`<!doctype html>`), and the served HTML has no external network references.
- AC4. Every tool returns a non-empty `content` array with human-readable text, and `structuredContent` matching its documented shape (validated against the Pydantic models).
- AC5. Invalid arguments to `query_metrics` return `isError: true` with a clear message.
- AC6. `query_metrics` results are deterministic for the same input.
- AC7. Registering a tool with an unknown `ui://` URI fails at startup (guards inherited from the SDK stay effective).

Bridge and preview host:

- AC8. The preview host connects to the example server over stdio and over Streamable HTTP, including a server negotiating MCP `2026-07-28`.
- AC9. The preview host advertises `io.modelcontextprotocol/ui` with the app MIME type.
- AC10. The sandbox iframe is served from an origin different from the host page, with `sandbox` including `allow-scripts allow-same-origin`, and with a CSP header equal to the spec default when the resource declares no `csp`.
- AC11. Message order observed in the log is `ui/initialize` -> result -> `ui/notifications/initialized` -> `ui/notifications/tool-input` -> `ui/notifications/tool-result`; nothing is sent to the View before `initialized`.
- AC12. The host rejects a View `tools/call` to a tool whose visibility excludes `"app"`.

E2E (Playwright, Chromium):

- AC13. Opening the preview, selecting `open_metrics_explorer` and calling it renders KPI cards, chart and table inside the iframe.
- AC14. Changing a filter triggers a `tools/call` to `query_metrics` (visible in the log) and updates the rendered totals.
- AC15. Clicking a table row shows the detail chart from `get_metric_detail`.
- AC16. "Send selection to model" produces a `ui/update-model-context` entry in the Model Context panel.
- AC17. Toggling theme updates `data-theme` inside the iframe.
- AC18. The iframe height follows content via `ui/notifications/size-changed`.
- AC19. No browser console errors during AC13 to AC18.

Project quality:

- AC20. `uv run ruff check`, `ruff format --check`, `pyright` and the full test suite pass in CI on Python 3.11 to 3.13.
- AC21. README quickstart works on a clean machine with only `uv` installed (no Node.js).
- AC22. The repository contains no reference to any employer, client or private project; license MIT.

## 8. Known Pitfalls

1. **`mcp` v1 vs v2.** `mcp.server.fastmcp.FastMCP` is gone in v2; use `mcp.server.mcpserver.MCPServer`. Pin `mcp>=2.4,<3`.
2. **Protocol eras.** MCP `2026-07-28` has no `initialize` handshake. Hosts/clients that only do the legacy handshake fail against 2026-07-28-only servers (see ext-apps #857). The preview host must handle both.
3. **Apps protocol version is `2026-01-26`.** Do not send the MCP server protocol version in `ui/initialize`.
4. **CSP blocks CDNs.** Loading `ext-apps` from unpkg requires `resourceDomains: ["https://unpkg.com"]`. The starter avoids this with the inline bridge. Optional docs section: how to use the official browser SDK instead.
5. **`structuredContent` wrapping.** Returning `str` gives `{"result": ...}`. Return models/dicts or explicit `CallToolResult`.
6. **Text fallback is mandatory.** The model and text-only clients only see `content`.
7. **Visibility is not security.** Enforce authorization and validation on the server.
8. **Deprecated flat key.** `_meta["ui/resourceUri"]` still appears in older hosts; emit it only as an opt-in compatibility flag.
9. **Draft vs stable.** The draft adds metadata location rules, entrypoints, app-provided tools and view state. The MVP targets stable `2026-01-26` and reads metadata from both locations defensively.
10. **Host divergence.** Real hosts differ in sandboxing, CSP enforcement and theme variables. The UI must degrade gracefully when optional host features are missing.

## 9. Delivery Plan (one weekend)

1. Scaffold: `uv` project, layout, CI skeleton, license, README outline.
2. Bridge + `ui.py` inlining, with unit tests.
3. Metrics Explorer server: data, models, tools, contract tests (AC1 to AC7).
4. Preview host: MCP client, sandbox origin, lifecycle, panels (AC8 to AC12).
5. UI of Metrics Explorer (AC13 to AC19).
6. Polish README, screenshots/GIF, CI green (AC20 to AC22).
7. Independent adversarial PR review before anything is published.

## 10. Implementation Notes (confirmed against `mcp` 2.4.0)

Client negotiation (`mcp.Client`):

- `Client(server, mode=...)` accepts `"auto"` (default), `"legacy"`, or a modern version string (`"2026-07-28"`). Handshake-era strings such as `"2025-11-25"` are rejected at construction with a hint to use `mode="legacy"`.
- `mode="auto"` probes `server/discover` and adopts `2026-07-28` when the server supports it, otherwise falls back to the `initialize` handshake. Against the Metrics Explorer it negotiates `2026-07-28` over both stdio and Streamable HTTP. `mode="legacy"` negotiates `2025-11-25`. Both are covered by tests (AC8).
- Capabilities are advertised with `extensions=[mcp.client.advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})]`. In both eras the server sees them in `ctx.client_capabilities.extensions`, so `client_supports_apps(ctx)` returns `True` (AC9).
- Server targets: a URL string (Streamable HTTP), `StdioServerParameters` (stdio subprocess) or an in-process `MCPServer` (tests). `Client.protocol_version`, `server_info` (may be `None` in the modern era) and `server_capabilities` are available after `__aenter__`.
- The preview host passes `validate_tool_results=False` (it proxies results, it does not consume them) and `cache=None` (always show the current server state while developing).

Server behavior:

- A tool that raises an exception yields `isError: true` with the generic text `Error executing tool <name>` and the traceback is logged on the server only. The Metrics Explorer returns an explicit `CallToolResult(is_error=True)` with a readable message for validation errors instead. Argument type errors caught by the SDK return a Pydantic validation message without a traceback.
- `MCPServer(extensions=[apps])` calls `Apps.tools()` at construction, so a tool bound to an unregistered `ui://` URI raises `ValueError` at startup (AC7).
- The Metrics Explorer can also emit the deprecated flat key with `metrics-explorer --legacy-ui-meta` (`build_server(legacy_meta=True)`).

Test layout:

- `uv run pytest -m "not e2e"`: contract and unit tests (AC1 to AC12), including stdio and Streamable HTTP subprocesses.
- `uv run pytest -m e2e`: Playwright Chromium tests (AC11, AC13 to AC19); every E2E test fails if the page or the iframe logs a console error. In a combined run, E2E tests are ordered last because Playwright's sync API keeps an event loop alive for the session.
