# mcp-views cards API reference

Everything is importable from `mcp_views.cards`. All models are Pydantic v2 with
`extra="forbid"`: unknown fields fail at construction time. Text values are limited to
4,000 characters, lists to 200 items. Numbers are accepted where display text is expected
and formatted (`1234` becomes `"1,234"`, `2.50` becomes `"2.5"`).

## Content primitives

| Model | Fields |
| --- | --- |
| `Card` | `title`, `subtitle`, `variant` (`"native"`, `"status"`, `"hero"`), `header` (small line above the title), `badge: Badge`, `status: Status`, `avatar: Avatar`, `image: Image`, `body: list[...]`, `actions: list[Action]` (max 8), `footer`, `priority: int`, `id` |
| `Field` | `label`, `value`, `emphasis`, `copyable`, `muted` |
| `Badge` | `label`, `tone` (`"neutral"`, `"info"`, `"success"`, `"warning"`, `"danger"`) |
| `Status` | `label`, `state` (`"ok"`, `"info"`, `"warning"`, `"error"`, `"pending"`), `detail` |
| `Avatar` | `src` (optional), `alt`, `initials` (max 3, fallback), `size` (`"sm"`, `"md"`, `"lg"`) |
| `Image` | `src` (optional), `alt`, `caption`, `aspect_ratio` (`"16:9"`, `"4/3"`), `empty_label` |
| `Metric` | `label`, `value`, `unit`, `delta`, `trend` (`"up"`, `"down"`, `"flat"`) |
| `Text` | `text` (newlines kept), `muted` |
| `Table` | `columns` (1 to 20), `rows` (each row as wide as `columns`), `caption`, `empty_label` |
| `ListBlock` (also `CardList`, `List`, `ListSection`) | `items: list[ListItem]`, `title`, `ordered`, `empty_label` |
| `ListItem` | `title`, `description`, `meta`, `badge` |
| `Timeline` | `items: list[TimelineItem]`, `title`, `empty_label` |
| `TimelineItem` | `title`, `timestamp`, `description`, `tone` |

A card `body` accepts any primitive above plus `Stack` and `Grid` (for example a
`Grid(columns=3, items=[Metric(...), ...])` row of KPIs).

## Actions

```python
Action.prompt(label, prompt, *, style="secondary")                  # ui/message
Action.tool(label, tool_name, arguments=None, *, style="secondary") # tools/call
Action.link(label, url, *, style="secondary")                       # ui/open-link
```

`style` is `"primary"`, `"secondary"` or `"danger"`. Serialized fields: `kind`, `label`,
`style`, `message` (prompt), `tool_name` and `arguments` (tool), `href` (link).

- A prompt action suggests a user message to the model.
- A tool action calls a server tool. If the result is a card result, it replaces the
  current view; its first text line is shown as feedback. Errors (`isError`) are shown
  inline and the view is kept.
- A link action asks the host to open an absolute `http:`/`https:` URL in a new tab.

## Compositions

| Model | Fields |
| --- | --- |
| `Carousel` | `cards: list[Card]`, `title`, `sort` (`"priority"` default, highest first and stable, or `"order"`), `empty_label` |
| `Stack` | `items` (cards, compositions or primitives), `direction` (`"vertical"`, `"horizontal"`), `gap` (`"sm"`, `"md"`, `"lg"`), `title` |
| `Grid` | `items`, `columns` (1 to 6, one column on narrow screens), `gap`, `title` |
| `Diff` | `title`, `summary`, `fields: list[DiffField]`, `lines: list[DiffLine]`, `confirm_action`, `cancel_action` |
| `DiffField` | `label`, `before`, `after` (`None` means absent) |
| `DiffLine` | `op` (`"add"`, `"remove"`, `"same"`), `text` |

`Diff.from_text(title, before, after, **kwargs)` builds `lines` from two texts.

The root of a view is a `Card`, `Carousel`, `Stack`, `Grid` or `Diff`. Each of them also
takes `theme: Theme`.

## Theme

Brand design tokens, set in Python. Every token is optional; an unset token keeps the
host theme (its style variables, or the built-in light/dark defaults).

| Token | Applies to | Allowed values |
| --- | --- | --- |
| `accent` | primary buttons, focus ring, info tone | color |
| `accent_text` | text on `accent` | color |
| `surface` | card background | color |
| `surface_muted` | secondary backgrounds (tables, metrics, chips) | color |
| `text` | primary text | color |
| `border` | card borders and dividers (actions keep the shared control hairline) | color |
| `radius` | card corners (small controls use 60%) | `0px` to `999px`, or `rem` (`0.75rem`) |
| `font_family` | all text | up to 8 comma-separated names: letters, digits, spaces, hyphens, optionally in `"..."` or `'...'` |
| `light`, `dark` | per-mode overrides | a `Theme` without its own `light`/`dark` |

Colors: `#RGB`, `#RRGGBB`, `#RRGGBBAA`, `rgb(r, g, b)`, `rgba(r, g, b, a)`, `hsl(h, s%, l%)`,
`hsla(h, s%, l%, a)` with bounded values (channels 0 to 255 or 0% to 100%, hue 0 to 360,
alpha 0 to 1 or 0% to 100%). Named colors, `var()`, `calc()`, `url()`, `;`, braces, quotes
outside font names, comments, backslashes and newlines are rejected.

```python
BRAND = Theme(
    accent="#2563EB",
    radius="12px",
    font_family="Inter, system-ui, sans-serif",
    light=Theme(surface="#FFFFFF", text="#0F172A"),
    dark=Theme(surface="#0F172A", text="#E2E8F0"),  # keeps the #2563EB accent: white text, 5.17:1
)

app = MCPViews("shop", theme=BRAND)                    # every tool and the View default
@app.card_tool(theme=Theme(accent="#7C3AED"))          # this tool, on top of the app theme
Card(title="Urgent", theme=Theme(accent="#B91C1C"))    # this view and its children
card_result(view, theme=BRAND)                         # one result
render_card_app_html(theme=BRAND)                      # a hand-assembled View's default
```

Precedence, token by token and per mode: the view's own theme, then its enclosing views,
then the result/tool theme, then the app theme, then the host. Within one theme the
`light`/`dark` variant wins over the base tokens. `merge_themes(base, override)` applies
the same rule in Python, and `theme.tokens("dark")` shows what a mode resolves to.

The View re-validates every token and applies it with `style.setProperty` on fixed CSS
custom properties (`--app-accent`, `--app-bg`, ...); when the host switches between light
and dark, the variants switch live. Themes never appear in the text fallback.

## Results and rendering

```python
from mcp_views.cards import card_result, render_card_app_html, render_text_fallback

result = card_result(view, text=None, resource_domains=["https://images.example.com"], theme=None)
html = render_card_app_html(title="My app", resource_domains=[...], theme=None)
text = render_text_fallback(view)
```

`structuredContent` of a card result:

```json
{"kind": "mcp-views/cards", "version": 1, "view": {"type": "card", "title": "..."}, "theme": {"accent": "#2563EB"}}
```

`theme` is present only when a result, tool or app theme is set.

`card_result` also accepts a plain dict (validated against the same schema).

## MCPViews

```python
app = MCPViews(name, *, title=None, version=None, instructions=None, resource_domains=None, theme=None)

@app.card_tool(name=None, *, title=None, description=None, visibility=None,
               resource_domains=None, annotations=None, meta=None, theme=None)
def tool(...) -> Card | Carousel | Stack | Grid | Diff | CallToolResult: ...

app.result(view, text=None, *, is_error=False, theme=None)  # with the app's domains and theme
app.server                                      # the mcp MCPServer (built on first access)
app.run()                                       # stdio; app.run("streamable-http", port=8000)
app.main()                                      # argparse CLI: --transport --host --port
```

- Tool parameters become the input schema, exactly as with `MCPServer` tools (type hints,
  defaults, `Annotated[..., Field(description=...)]`). A `ctx: Context` parameter is injected.
- Sync and async functions are supported.
- Register every tool before `app.server` is first accessed.
- `CardApp` is an alias of `MCPViews`.

## Hand-written views

If a card layout is not enough, write an `app.html` and inline the bridge and theme:

```python
from mcp_views.ui import load_app_html

apps.add_html_resource("ui://my-app/app.html", load_app_html(Path(__file__).with_name("app.html")))
```

`app.html` must contain `<!-- theme -->` and `<!-- bridge -->` once each; the page then
uses `window.McpAppBridge` (`connect`, `ontoolresult`, `callServerTool`, `sendMessage`,
`updateModelContext`, `openLink`). Build DOM with `createElement` and `textContent` only.
