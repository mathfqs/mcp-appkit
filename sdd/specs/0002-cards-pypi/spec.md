# SPEC 0002: mcp-views v0.2 (declarative cards, preview host v0.2, PyPI)

Status: Delivered
Version: 0.2.0
Previous: [0001-mvp](../0001-mvp/spec.md) (v0.1, published as `mcp-appkit`)
Constitution: [../../constituicao.md](../../constituicao.md)

## 1. Problem

v0.1 proved that an MCP App can be written, previewed and tested in pure Python. Three gaps remained:

1. **Every View is hand-written HTML, CSS and JS.** A simple "show this record with two buttons" tool
   needs hundreds of lines, and AI coding agents spend many tokens generating that boilerplate, often with
   unsafe patterns (`innerHTML`, unvalidated links, media from anywhere).
2. **The project is not installable.** It is a repository to clone, not a package on PyPI, and the
   preview host has its own script name.
3. **The preview host lacks developer tools.** There is no way to filter protocol traffic, see what a
   text-only client receives, or reload a View after editing code.

## 2. Goals

- Rename the project to `mcp-views` and publish it on PyPI with Trusted Publishing.
- A typed, declarative card library (`mcp_views.cards`) where a useful View is 10 to 20 lines of Python,
  secure by default, with an automatic text fallback.
- One CLI, `mcp-views`, that works through `uvx` without a clone.
- Preview Host v0.2: live inspector, text-fallback simulator, hot reload.
- A public agent skill and `llms.txt` so coding agents use the API instead of generating HTML.
- Real SDD structure for the repository.

## 3. Non-goals

- Framework UIs (React and others), a bundler, or any Node.js tooling.
- Arbitrary layout or styling from Python (cards expose variants, tones and sizes, not CSS).
- Draft-only MCP Apps features (app-provided tools, view state, downloads), OAuth, remote deployment.
- Media from undeclared origins, `data:` media URLs, or media URLs in the text fallback.

## 4. Pillars

### 4.1 Rename and packaging

- Package `src/mcp_views`, distribution `mcp-views`, version `0.2.0`.
- Single-source version: `mcp_views.__version__` reads `importlib.metadata.version("mcp-views")`.
  `bridge.js` carries the token `__MCP_VIEWS_VERSION__`, filled at inline time; the host page reads the
  version from `/api/info`.
- `[project.urls]`: Homepage, Repository, Issues, Changelog on `https://github.com/mathfqs/mcp-views`.
- Scripts: `mcp-views = "mcp_views.cli:main"` (also `python -m mcp_views`) and
  `metrics-explorer = "mcp_views.apps.metrics_explorer.server:main"`.
- The wheel contains every runtime asset (`bridge.js`, `theme.css`, `cards.js`, `cards.css`,
  `card_app.html`, preview static files, `app.html`) and the public skill, force-included from
  `skills/mcp-views` into `mcp_views/_skills/mcp-views`.
- `playwright` and `pytest-playwright` live only in `[dependency-groups] dev`.
- `CHANGELOG.md` documents 0.1.0 and 0.2.0.

### 4.2 SDD structure and agent skills

- `CLAUDE.md`, `AGENTS.md`, `sdd/constituicao.md`, `sdd/specs/0001-mvp/spec.md` (moved from the root
  `SPEC.md`), this folder, and `.claude/skills/sdd-workflow/SKILL.md` for contributors.
- Public skill `skills/mcp-views/SKILL.md` with `references/` (cards API, security and CSP, CLI and
  preview), installable with `mcp-views skill install`.
- `llms.txt` at the repository root indexing API, CLI, examples, skill and specs.

### 4.3 Declarative cards (`mcp_views.cards`)

See section 5.

### 4.4 Preview Host v0.2 and the unified CLI

See sections 7 and 8.

### 4.5 Publishing, CI and README

- `.github/workflows/publish.yml`: on `release: published`, `permissions: id-token: write, contents: read`,
  `environment: pypi`; checkout, setup-uv, `uv build`, smoke test the wheel with
  `uvx --no-cache --from dist/*.whl mcp-views --help`, publish with
  `pypa/gh-action-pypi-publish@release/v1`. No static tokens.
- `.github/workflows/ci.yml`: Python 3.11, 3.12, 3.13; `ruff check`, `ruff format --check`, `pyright`,
  `pytest -m "not e2e"`, Playwright E2E; a wheel build and `uvx` smoke test; `permissions: contents: read`.
- README in clean global English, led by three positioning pillars: token efficiency, far fewer lines of
  code, secure by default.

## 5. Public API

### 5.1 Models

All models are Pydantic v2, `extra="forbid"`, and serialize with a `type` discriminator.

| Model | Fields (main) |
| --- | --- |
| `Card` | `id`, `title`, `subtitle`, `variant` (`native`, `status`, `hero`), `header`, `badge`, `status`, `avatar`, `image`, `body`, `actions` (max 8), `footer`, `priority` |
| `Field` | `label`, `value`, `emphasis`, `copyable`, `muted` |
| `Badge` | `label`, `tone` (`neutral`, `info`, `success`, `warning`, `danger`) |
| `Status` | `label`, `state` (`ok`, `info`, `warning`, `error`, `pending`), `detail` |
| `Avatar` | `src`, `alt`, `initials` (max 3), `size` (`sm`, `md`, `lg`) |
| `Image` | `src`, `alt`, `caption`, `aspect_ratio` (`16:9`, `4/3`), `empty_label` |
| `Metric` | `label`, `value`, `unit`, `delta`, `trend` (`up`, `down`, `flat`) |
| `Text` | `text`, `muted` |
| `Table` | `columns` (1 to 20), `rows` (each row as wide as `columns`), `caption`, `empty_label` |
| `ListBlock` (also `CardList`, `List`, `ListSection`) | `items` (`ListItem`: `title`, `description`, `meta`, `badge`), `title`, `ordered`, `empty_label` |
| `Timeline` | `items` (`TimelineItem`: `title`, `timestamp`, `description`, `tone`), `title`, `empty_label` |
| `Carousel` | `title`, `cards`, `sort` (`priority` stable descending, or `order`), `empty_label` |
| `Stack` | `items`, `direction` (`vertical`, `horizontal`), `gap`, `title` |
| `Grid` | `items`, `columns` (1 to 6), `gap`, `title` |
| `Diff` | `title`, `summary`, `fields` (`DiffField`: `label`, `before`, `after`), `lines` (`DiffLine`: `op` `add`/`remove`/`same`, `text`), `confirm_action`, `cancel_action`; `Diff.from_text(title, before, after, ...)` |
| `Theme` | `accent`, `accent_text`, `surface`, `surface_muted`, `text`, `border`, `radius`, `font_family`, `light`, `dark` (see 6.3) |

`Card`, `Carousel`, `Diff`, `Stack` and `Grid` also take `theme: Theme | None`.

Display values (`Field.value`, `Metric.value`, `Metric.delta`, table cells, diff values) accept
`str | int | float` and are stored as text (`1234` becomes `"1,234"`, `True` becomes `"Yes"`).

A card `body` accepts content primitives and `Stack`/`Grid`. A `Stack` or `Grid` accepts anything,
including cards, carousels and diffs. The root of a view is `Card`, `Carousel`, `Stack`, `Grid` or `Diff`.

### 5.2 Actions

| Constructor | Wire method | Behavior in the View |
| --- | --- | --- |
| `Action.prompt(label, prompt)` | `ui/message` | Suggests a follow-up user message to the model. |
| `Action.tool(label, tool_name, arguments=None)` | `tools/call` | Calls a server tool, usually `visibility=["app"]`. A card result replaces the current view. |
| `Action.link(label, url)` | `ui/open-link` | Asks the host to open an `http:`/`https:` URL (no credentials). |

All take `style` (`primary`, `secondary`, `danger`). Tool names must match `[A-Za-z0-9_.\-/]{1,128}`.

### 5.3 Results and HTML

- Envelope (the `structuredContent`): `{"kind": "mcp-views/cards", "version": 1, "view": {...}}`, plus
  `"theme": {...}` when a result-level theme is given, serialized with `exclude_none=True`.
- `card_result(view, text=None, resource_domains=None, *, is_error=False, theme=None) -> CallToolResult`:
  validates the view (model or plain JSON), removes disallowed media, wraps it in the envelope, and puts
  `text` or the automatic fallback in `content`.
- `render_card_app_html(*, title, resource_domains, app_name, theme=None) -> str`: one self-contained
  document inlining `theme.css`, `cards.css`, an inert JSON config (`<script type="application/json"
  id="mcp-views-config">`, which carries `theme` when given), `bridge.js` and `cards.js`.
- `merge_themes(base, override) -> Theme | None`: the precedence rule of 6.3 in Python.
- `render_text_fallback(view) -> str`: see section 6.2.

### 5.4 `MCPViews` (alias `CardApp`)

```python
app = MCPViews("books", resource_domains=["https://covers.example.com"])


@app.card_tool(description="Show one book.")
def show_book(title: str = "Example") -> Card:
    return Card(title=title, actions=[Action.prompt("Summarize", f"Summarize {title}.")])
```

- `MCPViews(name, *, title, version, instructions, resource_domains, theme)` registers
  `ui://<slug>/cards.html` with CSP `resourceDomains` when given and `prefersBorder: false`; `theme` is the
  app-wide default (in the View config and in every result).
- `card_tool(name=None, *, title, description, visibility, resource_domains, annotations, meta, theme)`:
  registers a sync or async tool returning `Card`, `Carousel`, `Stack`, `Grid`, `Diff` or a
  `CallToolResult`. A different `resource_domains` set registers its own resource
  (`ui://<slug>/cards-2.html`, ...). `theme` is merged over the app theme for this tool's results.
  The decorated function is returned unchanged.
- `result(view, text=None, *, is_error=False, resource_domains=None, theme=None)`: `card_result` with the
  app domains and the app theme (merged with `theme`).
- `server` (built on first access; registering a tool afterwards raises), `run(transport, **kwargs)`,
  `main(argv, *, prog)` (`--transport stdio|streamable-http`, `--host`, `--port`, default 8000).

## 6. Rules

### 6.1 Media policy

`Avatar.src`/`Image.src` reach the View only if `media_url_allowed(url, resource_domains)`:

- the URL is absolute `http:`/`https:`, at most 2048 characters, with a host, no credentials and no
  control or space characters;
- some declared source, validated by the CSP validator and restricted to `http`/`https`, matches:
  - same scheme (an `https` source does not allow `http`);
  - host equal (case-insensitive), or `*.example.com` matching a strict subdomain (never the apex);
  - without a port, only the scheme default port; `:*` any port; otherwise the exact port;
  - a path ending in `/` is a prefix; any other path must match exactly.

The server applies the check in `card_result` (disallowed `src` becomes `None`). `cards.js` repeats it
with the domains from its config, renders allowed images with `referrerPolicy="no-referrer"` and
`loading="lazy"`, and falls back to the placeholder or initials on a load error.

### 6.2 Text fallback

- Titles become Markdown-style headings by nesting level; subtitles, headers and footers are plain lines.
- `Status: <label> [<State>] - <detail>`, `Tags: ...`, `- Label: value`, `- Metric: value unit (delta, trend)`.
- Tables: caption, header and pipe-separated rows, at most 25 rows then `... N more rows`.
- Lists and timelines: at most 25 items; diffs: changed fields as `before -> after`, at most 60 changed lines.
- Images and avatars: `alt` text and caption only. Media URLs are never written.
- Actions: one closing line, `Actions in the view: ...`; link actions include their URL.
- Whitespace in values collapses to single spaces; empty views read `(empty view)`.

### 6.3 Theme tokens

- Every token is optional. An unset token keeps the host theme (host style variables, or the built-in
  light/dark defaults of `theme.css`).
- Colors (`accent`, `accent_text`, `surface`, `surface_muted`, `text`, `border`): `#RGB`, `#RRGGBB`,
  `#RRGGBBAA`, or comma syntax `rgb()`/`rgba()` (channels 0 to 255 or 0% to 100%, alpha 0 to 1 or 0% to
  100%) and `hsl()`/`hsla()` (hue 0 to 360 with optional `deg`, saturation and lightness 0% to 100%).
  Numbers have at most 3 integer and 4 decimal digits.
- `radius`: `[0-9]{1,3}(\.[0-9]{1,3})?(px|rem)`.
- `font_family`: 1 to 8 comma-separated names; each is letters, digits, spaces and hyphens (unquoted
  names start with a letter), optionally wrapped in matching `"` or `'`; 256 characters at most.
- Patterns are anchored with `\Z` (Python) and `^...$` without the `m` flag (JavaScript), use `[0-9]` and
  literal spaces only (never `\s` or `\d`). Everything else is rejected, including `;`, `{`, `}`,
  `url(`, `@import`, `expression(`, `var(`, `calc(`, `<`, `>`, `\`, `/*`, `*/`, CR, LF and non-ASCII digits.
- `light` and `dark` are `Theme` values without their own `light`/`dark`.
- Precedence, token by token and per mode: the view's own theme, its enclosing views, the result theme
  (`card_result(theme=)`, which `card_tool` sets to the tool theme merged over the app theme), the View
  default (`render_card_app_html(theme=)`), then the host. Within one theme, the variant for the current
  mode wins over the base tokens; a base token of a more specific theme wins over a variant of a less
  specific one.
- `cards.js` re-validates every token with the same patterns and sets only fixed custom properties with
  `style.setProperty` (`--app-accent`, `--app-accent-contrast`, `--app-bg`, `--app-surface`,
  `--app-surface-2`, `--app-text`, `--app-border`, `--app-radius`, `--app-font`, plus the derived
  `--app-accent-soft` and `--app-radius-sm`). It never writes CSS text. When the host's `data-theme`
  (or `prefers-color-scheme` without one) changes, every themed element is repainted for the new mode.
- Themes never appear in the text fallback.

## 7. CLI

```
mcp-views preview (--stdio CMD | --http URL) [--port 8765] [--mode M] [--open] [--watch PATH ...]
mcp-views gallery [--port 8765] [--open] [--watch PATH ...]
mcp-views new NAME [--card] [--dir PATH]
mcp-views skill install [--target claude|agents] [--dir PATH] [--force]
mcp-views --version
```

- Default host port is **8765**, sandbox **PORT+1**. 8765 is chosen deliberately instead of 8000 so the
  preview never collides with the example servers, whose streamable-http default is 8000.
- `python -m mcp_views.preview ...` is kept as an alias of `mcp-views preview ...`.
- `gallery` previews the built-in gallery server over stdio with the current interpreter.
- `new` validates the name (lowercase, digits, single dashes, starts with a letter, not reserved, max 50),
  refuses a non-empty directory, and writes `pyproject.toml`, `README.md`, `.gitignore`,
  `src/<pkg>/server.py` (plus `app.html` without `--card`) and `tests/test_server.py`.
- `skill install` copies the bundled skill to `<dir>/.claude/skills/mcp-views` or
  `<dir>/.agents/skills/mcp-views`; an existing copy needs `--force`, which replaces only that folder.

## 8. Preview Host v0.2

- **Inspector**: every `postMessage` (View to Host, Host to View) and every host call to the server (Host
  to Server) is logged with direction, method, kind, time and the full JSON payload in an expandable row.
  A text filter, a direction filter, an event counter and Clear.
- **Text fallback mode**: a toolbar toggle (View / Text fallback) that hides the iframe and shows exactly
  the text items of the last model-side tool result, with a note on the number of content items and
  `structuredContent` keys.
- **Hot reload**: `POST /api/reload` (same CSRF rules as other mutating endpoints) restarts the MCP
  session, which restarts a stdio server process, and bumps a generation counter. `GET /api/reload-state`
  reports `generation`, `watching`, `reason`, `changed`, `error`, `at`. With `--watch`, a polling watcher
  (mtime and size, caches and virtual environments skipped, at most 5000 files) triggers the same restart.
  The host page polls the state, re-reads the tool list and the `ui://` resource and remounts the iframe
  with the last tool call. A failed restart keeps the host up, returns 503 from server-backed endpoints,
  shows the error, and recovers on the next reload.
- Layout tuned for 1440x900: tool sidebar, View in the center with the protocol panels below, inspector
  on the right; light and dark host themes.

## 9. Security invariants

All invariants of the [constitution](../../constituicao.md#2-strict-view-security) apply to the cards
library and Preview Host v0.2. New in v0.2:

- `cards.js` uses DOM APIs only and checks every enum against an allow-list before it becomes a class.
- Media policy (6.1) on the server and in the browser; media URLs never in the text fallback.
- Link actions validated in the model, in `cards.js`, in the bridge and in the host.
- The JSON config element escapes `<`, `>`, `&`; its element id is validated.
- `/api/reload` is CSRF-protected; `/api/reload-state` is read-only.
- `Theme` tokens are validated by anchored allow-list patterns in Python and again in `cards.js`, and
  applied only through `style.setProperty` on fixed custom property names (6.3).

## 10. Acceptance criteria

| AC | Criterion | Tests |
| --- | --- | --- |
| AC-1 | Package imports as `mcp_views`; `__version__ == "0.2.0"` from metadata. | `tests/test_cli.py` |
| AC-2 | Models validate, reject unknown fields and bad enums, format scalars, sort carousels stably, build line diffs. | `tests/test_cards.py` |
| AC-3 | `Action.link` rejects non-http(s) and credentialed URLs; tool names are validated. | `tests/test_cards.py` |
| AC-4 | Media matching follows 6.1, including wildcard, port, path and injection cases. | `tests/test_cards.py` |
| AC-5 | `card_result` returns the envelope and text; disallowed media is removed everywhere in nested views. | `tests/test_cards.py` |
| AC-6 | The text fallback is structured, truncates long content and never contains media URLs. | `tests/test_cards.py`, `tests/test_contract_card_apps.py`, `tests/e2e/test_gallery.py` |
| AC-7 | The card View is self-contained, has no injection sinks, and its JSON config cannot break out. | `tests/test_cards.py`, `tests/test_bridge_assets.py` |
| AC-8 | `MCPViews` registers tools, visibility, resources and CSP; sync, async and context tools work; invalid returns are errors. | `tests/test_cards.py` |
| AC-9 | Gallery and Catalog honor the MCP contract in both protocol eras; every tool action targets an app-visible tool. | `tests/test_contract_card_apps.py` |
| AC-10 | CLI parses every command; `python -m mcp_views` and `python -m mcp_views.preview` print help. | `tests/test_cli.py` |
| AC-11 | `mcp-views new` creates runnable projects (both flavors) whose generated tests pass. | `tests/test_cli.py` |
| AC-12 | `mcp-views skill install` copies the bundled skill for both targets and honors `--force`. | `tests/test_cli.py` |
| AC-13 | Reload endpoints restart the session, enforce CSRF, and survive a broken server edit (503, then recovery). | `tests/test_preview_reload.py` |
| AC-14 | The watcher detects changes and skips caches. | `tests/test_preview_reload.py` |
| AC-15 | All v0.1 preview host guarantees hold: CSP builder, `frame-ancestors`, dual origin, Host header, CSRF, visibility. | `tests/test_preview_host.py` |
| AC-16 | The gallery renders every primitive, composition and variant, with placeholders for undeclared media, and follows the host theme. | `tests/e2e/test_gallery.py` |
| AC-17 | Prompt, tool and link actions produce `ui/message`, `tools/call` (view replaced) and `ui/open-link` with `noopener,noreferrer`; `javascript:` is refused. | `tests/e2e/test_gallery.py` |
| AC-18 | The inspector filters by text and direction, expands payloads and clears. | `tests/e2e/test_gallery.py` |
| AC-19 | The text-fallback mode shows the content text and hides the iframe. | `tests/e2e/test_gallery.py` |
| AC-20 | Reload View and `--watch` remount the View with a new generation. | `tests/e2e/test_gallery.py` |
| AC-21 | Metrics Explorer still passes every v0.1 browser test under the new host. | `tests/e2e/test_metrics_explorer.py` |
| AC-22 | No browser console errors in any E2E test. | `tests/e2e/conftest.py` |
| AC-23 | `uv build` produces `mcp_views-0.2.0-py3-none-any.whl` and `uvx --no-cache --from <wheel> mcp-views --help` succeeds. | CI and publish workflows |
| AC-24 | `Theme` accepts valid hex, `rgb`/`rgba`, `hsl`/`hsla` colors, `px`/`rem` radius and font lists, and rejects every CSS injection vector of 6.3 (including a trailing newline) and nested variants. | `tests/test_cards.py` |
| AC-25 | `Theme` works globally (`MCPViews`, `card_tool`, `card_result`, `render_card_app_html`) and per view (`Card`, `Carousel`, `Diff`, `Stack`, `Grid`); precedence and host fallback follow 6.3; themes stay out of the text fallback. | `tests/test_cards.py`, `tests/test_contract_card_apps.py` |
| AC-26 | In the browser, brand tokens apply in light and dark, switch live with the host theme, a per-view theme overrides only its own tokens, and tampered tokens are dropped by `cards.js`. | `tests/e2e/test_gallery.py` |
| AC-27 | `cards.js` applies tokens with `style.setProperty` only, with anchored patterns that never use `\s` or `\d`. | `tests/test_cards.py` |
| AC-28 | The preview host keeps edited tool arguments after a call and resets them only when the tool changes. | `tests/e2e/test_gallery.py` |
