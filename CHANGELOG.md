# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- A sober default design system shared by the card View, the Metrics Explorer and the preview host:
  white and slate surfaces in light mode, deep navy in dark mode, a single blue accent, hairline borders,
  8 to 10 px radii, tabular numbers on metrics, tables and diffs, and tighter heading letter-spacing.
- Primary actions use an ink color (`--app-primary`) by default; a `Theme` accent still drives them.
- `status` cards drop the colored side stripe for a hairline card with a small state dot and a plain label.
- Empty image placeholders are a clean surface with a small outline icon instead of a striped fill.
- Preview host: a quieter top bar with a geometric inline SVG mark, small uppercase panel labels and
  less visual weight around the rendered View.
- Gallery: the hero card has no empty banner; empty-image and missing-avatar states move to two
  compact "Empty states" cards; the brand `Theme` showcase uses navy, white and blue.
- Screenshots in `docs/screenshots/` are regenerated.
- Dark mode has one primary action style everywhere (default theme, card View, Metrics Explorer,
  preview host): `#2563EB` with white text (5.17:1), darker on hover; no more white or mid-blue
  primaries with dark text. Secondary and danger actions share a `#2A4365` hairline with a transparent
  fill (`--app-control-border`), so a per-card `Theme` border or surface never restyles them.
- Accent text in dark mode (info tone, avatar initials, hero eyebrow) is a lightened accent
  (`--app-accent-ink`), at least 4.5:1 on its background; a `Theme` accent is lightened the same way.
- Gallery: the brand `Theme` dark variant keeps the base `#2563EB` accent, and the urgent triage card
  is set apart by a blue border instead of an ink accent, so all three cards share the same buttons.
  The README examples and `theme-dark-custom.png` match.

## [0.2.0] - 2026-12-20

The project is renamed from `mcp-appkit` to `mcp-views` and published to PyPI.

### Added

- `mcp_views.cards`: declarative, typed card views (Pydantic v2).
  - Primitives: `Card` (variants `native`, `status`, `hero`), `Field`, `Badge`, `Status`, `Avatar`,
    `Image`, `Metric`, `Text`, `Table`, `ListBlock` (also `CardList`, `List`, `ListSection`), `Timeline`.
  - Actions: `Action.prompt` (`ui/message`), `Action.tool` (`tools/call`), `Action.link` (`ui/open-link`).
  - Compositions: `Carousel` (sorted by priority), `Stack`, `Grid`, `Diff` (fields or lines, confirm and cancel).
  - `MCPViews` (alias `CardApp`) with `@app.card_tool`: registers the tool, the `ui://` View and its CSP.
  - `card_result`, `render_card_app_html` and `render_text_fallback`.
  - A self-contained card View (`cards.js`, `cards.css`) that renders with DOM APIs only and follows the host theme.
  - Media policy: `Avatar.src` and `Image.src` render only from CSP `resourceDomains` (checked in Python and in
    the View), with explicit empty states; media URLs never appear in the text fallback.
  - `Theme`: validated brand tokens (accent, surfaces, text, border, radius, font) with `light` and `dark`
    variants, usable app-wide, per tool, per result and per view; applied with `style.setProperty` only and
    switched live with the host theme. `merge_themes` exposes the precedence rule.
- Unified `mcp-views` CLI (also `python -m mcp_views`): `preview`, `gallery`, `new`, `skill install`.
- Preview Host v0.2: live JSON-RPC and `postMessage` inspector (filter, direction, expandable payloads, Clear),
  text-fallback simulator, "Reload view" and `--watch` hot reload that restarts a stdio server, three-column layout.
- Example apps: `mcp_views.apps.catalog` (book catalog and release diff) and `mcp_views.apps.gallery`
  (including `show_brand_theme`, a triage board styled by a custom `Theme`).
- Public agent skill (`skills/mcp-views`, bundled in the wheel) and `llms.txt`.
- Spec-driven development layout: `sdd/constituicao.md`, `sdd/specs/0001-mvp`, `sdd/specs/0002-cards-pypi`,
  `CLAUDE.md`, `AGENTS.md`.
- PyPI Trusted Publishing workflow (`.github/workflows/publish.yml`) and a wheel smoke test job in CI.

### Changed

- Package `mcp_appkit` is now `mcp_views`; the `mcp-appkit-preview` command is now `mcp-views preview`
  (`python -m mcp_views.preview` still works).
- The version is read from the installed package metadata (single source in `pyproject.toml`); the bridge
  reports the same version.
- The CSP builder moved to `mcp_views.csp` (`mcp_views.preview.csp` re-exports it).
- The preview client keeps its MCP session in a background task so it can restart; while the server is down,
  the host API answers 503 instead of failing.

## [0.1.0] - 2026-12-20

First release, as `mcp-appkit`.

### Added

- Metrics Explorer: a reference MCP App server on the official Python SDK (`mcp` v2, `MCPServer` + `Apps`).
- `bridge.js`: a dependency-free View-side implementation of the MCP Apps protocol (`2026-01-26`), inlined
  with `load_app_html()` together with a host-aware theme.
- A Python preview host (no Node.js) with a cross-origin sandboxed iframe, CSP from `_meta.ui.csp`,
  visibility enforcement, CSRF and DNS-rebinding protection, and debug panels.
- Contract tests in both protocol eras and Playwright end-to-end tests, run in CI on Python 3.11 to 3.13.

[0.2.0]: https://github.com/mathfqs/mcp-views/releases/tag/v0.2.0
[0.1.0]: https://github.com/mathfqs/mcp-views/releases/tag/v0.1.0
