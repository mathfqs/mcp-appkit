# AGENTS.md

Instructions for AI coding agents (and humans) contributing to mcp-views. The same rules
as [`CLAUDE.md`](CLAUDE.md), in short form.

## Before you change code

- Read [`sdd/constituicao.md`](sdd/constituicao.md) and the spec you are implementing under `sdd/specs/`.
- New behavior needs a spec entry (or a new `sdd/specs/NNNN-slug/` folder) with acceptance criteria.

## Setup and checks

```bash
uv sync
uv run ruff check && uv run ruff format --check && uv run pyright
uv run pytest -m "not e2e"
uv run playwright install chromium && uv run pytest -m e2e
```

All five must pass before you hand work back. Run `uv build` when packaging changes, and check
`uvx --no-cache --from dist/mcp_views-<version>-py3-none-any.whl mcp-views --help`.

## Where things live

| Area | Path |
| --- | --- |
| Card models, `MCPViews`, results, text fallback, media policy | `src/mcp_views/cards/` |
| Card View assets (DOM-only renderer, styles) | `src/mcp_views/cards/assets/` |
| View bridge and theme | `src/mcp_views/bridge/` |
| Preview host, MCP client, watcher, host page | `src/mcp_views/preview/` |
| CLI, scaffold, skill installer | `src/mcp_views/cli.py`, `scaffold.py`, `skills.py` |
| Example apps | `src/mcp_views/apps/` |
| Public agent skill | `skills/mcp-views/` |
| Tests (unit, contract, E2E) | `tests/`, `tests/e2e/` |

## Hard rules

- Never use dynamic `innerHTML` (or any HTML/JS injection sink). Build DOM with `createElement` and `textContent`.
- Never relax origin/source checks, CSP validation, `frame-ancestors`, CSRF, Host checks or visibility enforcement.
- Media URLs render only from declared `resourceDomains` and never appear in text fallbacks.
- `Theme` tokens are validated by anchored allow-lists in Python and `cards.js`, and applied only via `style.setProperty`.
- No Node.js, bundlers or CDNs. No new runtime dependency without a spec decision.
- Keep examples generic and original. No private names, paths, credentials or machine details.
- Do not commit `dist/`, `.venv/`, caches or Playwright artifacts.
