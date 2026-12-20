# PLANO 0002: technical plan and module design

Spec: [spec.md](spec.md)

## 1. Module map

```
src/mcp_views/
  __init__.py            __version__ from importlib.metadata (single source)
  __main__.py            python -m mcp_views -> cli.main
  cli.py                 argparse CLI: preview, gallery, new, skill install, --version
  ui.py                  inlining helpers: script/style/json blocks, bridge version token, load_app_html
  csp.py                 CSP source validator and parser, View CSP builder, iframe allow
  scaffold.py            `mcp-views new` templates and name validation
  skills.py              bundled skill lookup (wheel, then source tree) and install
  bridge/                bridge.js (View side of the protocol), theme.css (host tokens)
  cards/
    models.py            Pydantic models, Action constructors, Theme and merge_themes, unions, envelope
    media.py             resourceDomains normalization, media URL matching, view sanitization
    text.py              render_text_fallback
    render.py            validate_view, card_result, render_card_app_html
    app.py               MCPViews (CardApp), card_tool wrapper, resources per domain set
    assets/              card_app.html (template), cards.js (DOM renderer), cards.css
  preview/
    host.py              host and sandbox Starlette apps, ReloadState, sockets, serve (+ watcher task)
    mcp_client.py        PreviewClient (restartable session task), tool_ui, AppResource, targets
    watch.py             polling file watcher
    csp.py               re-export of mcp_views.csp (v0.1 import path)
    __main__.py          python -m mcp_views.preview -> mcp-views preview
    static/              host.html, host.js (inspector, text mode, reload), host.css
  apps/
    metrics_explorer/    v0.1 reference app (hand-written app.html)
    catalog/             book catalog and release diff (cards, all action kinds)
    gallery/             every primitive, composition, variant and action; brand Theme showcase
skills/mcp-views/        public agent skill (force-included into the wheel)
```

## 2. Data flow

### 2.1 A card tool call

```
 tool function ---> Card / Carousel / Stack / Grid / Diff
        |
        v  (_card_tool_wrapper)
 card_result(view, resource_domains)
   validate_view ---> sanitize_media ---> ViewEnvelope.model_dump(exclude_none)
        |                                      |
        |                                      +--> structuredContent  -> View (cards.js)
        +--> render_text_fallback(sanitized) ----> content[0].text    -> model / text-only client
```

### 2.2 Card View in a host

```
 host                                   View iframe (sandbox origin)
  | resources/read ui://<slug>/cards.html
  |   -> theme.css + cards.css + JSON config + bridge.js + cards.js
  | ui/initialize <-----------------------  bridge.connect()
  | tool-input / tool-result ------------>  render(envelope) with DOM APIs, media policy again
  | <----------- ui/message                 Action.prompt
  | <----------- tools/call (app-only)      Action.tool -> new envelope replaces the view
  | <----------- ui/open-link               Action.link (http/https only)
```

### 2.3 Hot reload

```
 watcher (mtime poll) --change--> ReloadState.trigger("watch")
 POST /api/reload ---------------> ReloadState.trigger("manual")
                                      |
                                      v
                       PreviewClient.reconnect(): signal the session task
                       session task: exit Client (stdio process ends), open a new one
                                      |
                              generation += 1, error recorded if any
 host page: poll GET /api/reload-state (or POST response) -> loadTools -> /api/resource -> remount iframe
```

## 3. Key decisions and trade-offs

1. **Wrapper without `__wrapped__`.** `card_tool` wraps the user function in a sync or async wrapper that
   returns `CallToolResult`, copies `__name__`, `__doc__`, `__module__`, sets an explicit `__signature__`
   (evaluated parameter annotations, return `CallToolResult`) and `__annotations__`. Not setting
   `__wrapped__` means the SDK sees `CallToolResult` (no output schema, no structured-output wrapping)
   while the input schema and `Context` injection still come from the user's parameters. The decorator
   returns the original function so it stays callable in tests and from other tools.
2. **Restartable session in its own task.** The MCP `Client` uses anyio task groups, which must be exited
   by the task that entered them. `PreviewClient` therefore runs the client inside a background session
   task that loops: connect, wait for a restart signal, exit, reconnect. `reconnect()` can be called from
   any request handler or the watcher. A failure after the first connect is recorded in `last_error`,
   endpoints answer 503 (`NotConnected`) and the next reconnect tries again; a failure while shutting down
   for a restart retries immediately.
3. **Polling watcher.** A dependency-free watcher compares `(mtime_ns, size)` snapshots in a worker thread,
   waits for writes to settle, skips VCS, caches and virtual environments, and caps the file count. It is
   portable and good enough for a development loop.
4. **Inert JSON config.** The card View reads `resourceDomains`, app name and version from
   `<script type="application/json">`. `<`, `>` and `&` are written as `<`, `>`, `&`, so no
   value can close the element or open a comment; the element id is validated.
5. **Scalar typing.** Display values are typed `str | int | float` so type checkers accept numbers, and a
   before-validator stores them as formatted text, so the wire format is always strings.
6. **One resource per domain set.** CSP is a property of the `ui://` resource, so a tool with different
   `resource_domains` gets its own resource (`cards-2.html`, ...). Tools with the app default share one.
7. **Generic renderer, no per-app HTML.** One `cards.js` renders any envelope. Unknown types render
   nothing, nesting is capped at depth 8, and every enum is checked against an allow-list.
8. **Media checked twice.** The server removes disallowed URLs before they leave the process; the browser
   repeats the check (defense in depth for hand-built results) and CSP enforces it a third time.
9. **Default port 8765.** Keeps the preview clear of the example servers' streamable-http port 8000.
10. **Metrics Explorer seed.** `SEED = "mcp-appkit/metrics-explorer/v1"` keeps the v0.1 string on purpose:
    changing it would change every sample number and the documented E2E expectations.
11. **Skill lookup.** In a wheel the skill lives at `mcp_views/_skills/mcp-views`; in an editable install
    it is read from the repository `skills/mcp-views`, so both paths work without duplication.
12. **Bridge version token.** `bridge.js` holds `__MCP_VIEWS_VERSION__`, replaced at inline time with a
    validated version string, so the version stays single-sourced.
13. **Theme as custom properties, not CSS text.** `Theme` maps each token to fixed `--app-*` custom
    properties that `theme.css` and `cards.css` already read. `cards.js` sets them with
    `style.setProperty` on the themed element (`<body>` for the View default, the root for the result
    theme, the view element for a view theme), so CSS inheritance gives the precedence of spec 6.3 for
    free and unset tokens fall through to the host. `.mv-root, .mv-themed` re-derive `--mv-card-bg` and
    `--mv-neutral-bg` so they resolve against the local tokens. Live light/dark switching uses a
    `MutationObserver` on `data-theme` (set by the bridge from the host context) and a
    `prefers-color-scheme` listener; each themed element is repainted from its stored theme.
14. **Strict allow-list instead of a CSS parser.** Tokens accept a deliberately small grammar (hex, comma
    `rgb`/`hsl`, `px`/`rem`, plain font names) matched by anchored patterns that are identical in Python
    and JavaScript. A parser would accept more of CSS and more risk; the small grammar covers brand
    colors, corner radius and fonts.
15. **Merging per mode.** `merge_themes` resolves each mode as override variant, override base, base
    variant, base base, so a tool's plain `accent` also beats the app's `dark.accent`.

## 4. Test plan

| Layer | Files |
| --- | --- |
| Models, media, text, results, HTML, `MCPViews`, `Theme` validation and precedence | `tests/test_cards.py` |
| Example apps contract (both eras) | `tests/test_contract_card_apps.py`, `tests/test_contract_tools.py`, `tests/test_contract_resources.py` |
| CLI, scaffold, skill | `tests/test_cli.py` |
| Hot reload, watcher | `tests/test_preview_reload.py` |
| Preview host security | `tests/test_preview_host.py` |
| Static asset invariants | `tests/test_bridge_assets.py` |
| Browser | `tests/e2e/test_gallery.py`, `tests/e2e/test_metrics_explorer.py` |
