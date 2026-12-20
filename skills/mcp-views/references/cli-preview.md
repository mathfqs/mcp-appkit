# mcp-views CLI and preview host

Run without installing: `uvx mcp-views <command>`. Inside a project: `uv run mcp-views <command>`.
`python -m mcp_views` is equivalent.

## preview

```bash
mcp-views preview --stdio "uv run my-server" [--port 8765] [--open] [--watch PATH ...]
mcp-views preview --http http://127.0.0.1:8000/mcp [--mode auto|legacy|2026-07-28]
```

- The host page is served on `http://127.0.0.1:PORT` (default 8765) and the sandboxed View
  on `http://localhost:PORT+1`. Both ports must be free.
- `--watch PATH ...` polls files and directories (caches and virtual environments are
  skipped). On a change the preview restarts the MCP session (for `--stdio`, the server
  process), re-reads the `ui://` resource and remounts the View with the same tool call.
  If the edited server fails to start, the error is shown and the next change retries.
- `--mode auto` (default) negotiates MCP `2026-07-28` and falls back to the legacy
  `initialize` handshake; `--mode legacy` forces the handshake.

Host page:

- **Tool** panel: pick a tool with a UI resource, edit JSON arguments, Call tool, Hold the
  result and Deliver it later, Cancel (`ui/notifications/tool-cancelled`), Teardown.
- **View / Text fallback** toggle: "Text fallback" hides the iframe and shows exactly the
  text items of the tool result's `content`, which is what a text-only client and the model
  receive.
- **Reload view**: restarts the server connection and remounts the View.
- **Theme** toggle: sends `ui/notifications/host-context-changed` with light or dark styles.
- **Inspector**: every `postMessage` (IN: View to Host, OUT: Host to View) and every host
  call to the server (RPC), with time, method and the full JSON payload (click to expand).
  Filter by text or direction; Clear empties the log.
- Panels: Tool Input, Tool Result, Messages (`ui/message`), Model Context
  (`ui/update-model-context`), Logs (`notifications/message`).

## gallery

```bash
mcp-views gallery [--port 8765] [--open]
```

Runs the preview host connected to the built-in gallery server: every primitive,
composition, variant and action type. Read its source in `mcp_views/apps/gallery/server.py`
as a living example.

## new

```bash
mcp-views new my-app [--card] [--dir PATH]
```

Creates `pyproject.toml` (console script `my-app`), `src/my_app/server.py`, a README and
`tests/test_server.py`. With `--card` the server uses `MCPViews` and cards; without it,
a hand-written `app.html` with the inlined bridge. Then:

```bash
cd my-app && uv sync
uv run mcp-views preview --stdio "uv run my-app" --open --watch src
uv run pytest
```

## skill install

```bash
mcp-views skill install [--target claude|agents] [--dir PATH] [--force]
```

Copies this skill to `.claude/skills/mcp-views/` (Claude Code, default) or
`.agents/skills/mcp-views/` (other coding agents) under `--dir` (default: current
directory). `--force` replaces an existing copy.

## Example servers

```bash
uv run metrics-explorer                       # hand-written View (app.html + bridge)
python -m mcp_views.apps.catalog              # cards: Carousel, Diff, Timeline, Table, actions
python -m mcp_views.apps.gallery              # cards: everything
```
