# ENTREGA 0002: delivery summary and verification record

Spec: [spec.md](spec.md) | Plan: [plano.md](plano.md) | Tasks: [tarefas.md](tarefas.md)
Date: 2026-12-20
Version: 0.2.0

## Delivered

- **Rename and packaging**: `mcp-views` 0.2.0 with a single-sourced version, complete project metadata,
  the `mcp-views` and `metrics-explorer` scripts, every runtime asset and the public skill in the wheel,
  and `CHANGELOG.md`.
- **Declarative cards** (`mcp_views.cards`): typed models, three action kinds, compositions, a DOM-only
  renderer with light and dark themes, server and browser media policy, automatic text fallback,
  `card_result`, `render_card_app_html` and `MCPViews` (`CardApp`).
- **Example apps**: Metrics Explorer (unchanged behavior), Catalog (books, carousel, details, stock,
  release diff, all action kinds, signed cover URLs kept out of the text) and the Gallery.
- **CLI**: `mcp-views preview`, `gallery`, `new`, `skill install`, `--version`; `python -m mcp_views`.
- **Preview Host v0.2**: live inspector with filters, text-fallback simulator, Reload View and `--watch`
  hot reload with server restart and failure recovery, 1440x900 layout in light and dark themes.
- **SDD and agents**: `CLAUDE.md`, `AGENTS.md`, constitution, specs 0001 and 0002, contributor skill,
  public `mcp-views` skill with references, `llms.txt`.
- **CI and publishing**: CI matrix on Python 3.11 to 3.13 with E2E and a wheel smoke test; PyPI Trusted
  Publishing workflow on release.
- **Theme (pass 2)**: `Theme` brand tokens (colors, radius, font family) with `light`/`dark` variants,
  `merge_themes`, `theme=` on `MCPViews`, `card_tool`, `MCPViews.result`, `card_result`,
  `render_card_app_html` and on every view (`Card`, `Carousel`, `Diff`, `Stack`, `Grid`). Strict anchored
  validation in Python and again in `cards.js`, applied with `style.setProperty` only, switched live with
  the host theme. Gallery tools `show_brand_theme` and `gallery_triage` (AC-24 to AC-27).
- **Preview host fix (pass 2)**: edited tool arguments are kept after a call; defaults are filled only when
  the selected tool changes (AC-28).
- **Docs (pass 2)**: five live Playwright captures of the preview host in `docs/screenshots/` (1440x900:
  `gallery-cards.png`, `theme-dark-custom.png`, `card-diff.png`, `metrics-explorer.png`,
  `preview-inspector-fallback.png`), replacing `docs/screenshot.png`; README "Theming without CSS" and
  "Real-world use cases"; `Theme` in the skill, `cards-api.md`, `llms.txt`, the constitution and this spec.

## Verification record

| Step | Command | Result |
| --- | --- | --- |
| Install | `uv sync` | pass |
| Lint | `uv run ruff check` | pass |
| Format | `uv run ruff format --check` | pass |
| Types | `uv run pyright` | pass |
| Unit and contract | `uv run pytest -m "not e2e"` | pass (351 tests) |
| End to end | `uv run pytest -m e2e` | pass (28 tests) |
| Build | `uv build` | pass (`mcp_views-0.2.0-py3-none-any.whl`, sdist) |
| Wheel smoke test | `uvx --no-cache --from dist/mcp_views-0.2.0-py3-none-any.whl mcp-views --help` | pass |
| Screenshots | `docs/screenshots/*.png` (5 files, 1440x900, non-empty) | pass |

## Notes

- Screenshots were captured from the live preview host with a throwaway Playwright script (not kept in the
  repository). The servers were launched as `python -m ...` so no local path appears in the Server panel.

- The preview default port stays 8765 (sandbox 8766) so it never collides with the example servers'
  streamable-http default port 8000.
- The Metrics Explorer seed keeps its v0.1 string so sample numbers and documented results are unchanged.
- PyPI publishing requires a `pypi` environment and a Trusted Publisher entry for the repository on PyPI.
