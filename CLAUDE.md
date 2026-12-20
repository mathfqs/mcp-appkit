# mcp-views: guide for contributors and coding agents

Declarative, secure-by-default views for MCP Apps in Python (`src/mcp_views`). MIT, 100% open source.
Read [`sdd/constituicao.md`](sdd/constituicao.md) first: it is the rulebook.

## Workflow (spec-driven development)

1. Find or create the spec: `sdd/specs/NNNN-slug/spec.md` (requirements, acceptance criteria).
2. Write `plano.md` (design) and `tarefas.md` (checklist) before coding.
3. Implement with tests; keep every acceptance criterion mapped to a test.
4. Record the result in `entrega.md` (what shipped, verification commands and outcomes).

The internal skill `.claude/skills/sdd-workflow/SKILL.md` walks through it.

## Commands (uv only)

```bash
uv sync                                   # install (dev group includes pytest, pyright, ruff, playwright)
uv run ruff check && uv run ruff format --check
uv run pyright
uv run pytest -m "not e2e"                # unit and contract tests
uv run playwright install chromium        # once
uv run pytest -m e2e                      # Playwright end-to-end tests
uv run mcp-views gallery --open           # manual check of the card View
uv build                                  # wheel + sdist (dist/ is gitignored)
```

## Architecture

- `cards/`: Pydantic models (`models.py`), `MCPViews` (`app.py`), `card_result` and the View HTML
  (`render.py`), text fallback (`text.py`), media policy (`media.py`), View assets (`assets/`).
- `bridge/bridge.js`, `bridge/theme.css`: the View side of the MCP Apps protocol, inlined by `ui.py`.
- `csp.py`: CSP builder used by the preview host and the media policy.
- `preview/`: the preview host (`host.py`), MCP client with restartable session (`mcp_client.py`),
  polling watcher (`watch.py`), static host page (`static/`).
- `cli.py`, `scaffold.py`, `skills.py`: the `mcp-views` command.
- `apps/`: Metrics Explorer (hand-written View), Catalog and Gallery (cards).
- `skills/mcp-views/`: the public agent skill, force-included in the wheel as `mcp_views/_skills/mcp-views`.

## Security invariants (never weaken; add a test when you touch one)

- No dynamic `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `new Function` in any JS.
- `postMessage`: check `event.origin` and `event.source`; never post to `"*"` after the handshake.
- CSP sources are validated with `\Z` and `[0-9]` (no trailing newline, ASCII digits); invalid ones are dropped.
- `/view` carries `frame-ancestors <host origin>`; host and sandbox use different loopback origins with `TrustedHostMiddleware`.
- `POST /api/*` requires `Origin == host origin` and `application/json`.
- `ui/open-link`: `http:`/`https:` only, `noopener,noreferrer`.
- Inlined assets escape `</script`, `</style`, `<!--`; JSON config escapes `<`, `>`, `&`.
- Tool visibility is enforced server-side in the preview host.
- Media renders only from CSP `resourceDomains` (Python and JS checks); media URLs never enter the text fallback.
- `Theme` tokens are validated by anchored allow-lists in Python and `cards.js`, and applied only via `style.setProperty`.

## Conventions

- Python 3.11+, typed (`pyright` standard), `ruff` line length 120.
- Zero Node.js, bundlers or CDNs. Runtime deps stay minimal; Playwright stays in the dev group.
- Generic, original examples only: no names, paths or data from any private organization.
- Clean global English in docs; no badge walls.
- Version lives only in `pyproject.toml` (read through `importlib.metadata`).
