# TAREFAS 0002: task checklist

Spec: [spec.md](spec.md) | Plan: [plano.md](plano.md)

## Pillar 1: rename and packaging

- [x] Rename `src/mcp_appkit` to `src/mcp_views` and update imports, tests and entry points.
- [x] `pyproject.toml`: name, version 0.2.0, URLs, keywords, classifiers, scripts, force-include of the skill.
- [x] Single-source version (`src/mcp_views/__init__.py`), bridge version token (`src/mcp_views/ui.py`, `bridge/bridge.js`).
- [x] Move the CSP builder to `src/mcp_views/csp.py`, keep `preview/csp.py` as a re-export.
- [x] Keep Playwright in the dev dependency group only.
- [x] `CHANGELOG.md` with 0.1.0 and 0.2.0.

## Pillar 2: SDD and agent skills

- [x] `CLAUDE.md` and `AGENTS.md`.
- [x] `sdd/constituicao.md`.
- [x] Move `SPEC.md` to `sdd/specs/0001-mvp/spec.md` with a historical note.
- [x] `sdd/specs/0002-cards-pypi/` spec, plano, tarefas, entrega.
- [x] `.claude/skills/sdd-workflow/SKILL.md`.
- [x] Public skill `skills/mcp-views/SKILL.md` and `references/`.
- [x] `llms.txt`.

## Pillar 3: declarative cards

- [x] Models and actions: `src/mcp_views/cards/models.py`.
- [x] Media policy: `src/mcp_views/cards/media.py`.
- [x] Text fallback: `src/mcp_views/cards/text.py`.
- [x] Results and View HTML: `src/mcp_views/cards/render.py`, `cards/assets/card_app.html`.
- [x] DOM-only renderer and styles: `cards/assets/cards.js`, `cards/assets/cards.css`.
- [x] `MCPViews` / `CardApp`: `src/mcp_views/cards/app.py`; exports in `cards/__init__.py`.
- [x] Catalog app: `src/mcp_views/apps/catalog/`.
- [x] Gallery app: `src/mcp_views/apps/gallery/`.
- [x] Metrics Explorer kept working (`apps/metrics_explorer/`, v0.1 seed preserved).
- [x] Tests: `tests/test_cards.py`, `tests/test_contract_card_apps.py`.

## Pillar 4: Preview Host v0.2 and CLI

- [x] Unified CLI `src/mcp_views/cli.py`, `python -m mcp_views`, `python -m mcp_views.preview` alias.
- [x] `mcp-views new`: `src/mcp_views/scaffold.py`.
- [x] `mcp-views skill install`: `src/mcp_views/skills.py`.
- [x] Restartable session and `NotConnected`: `src/mcp_views/preview/mcp_client.py`.
- [x] `ReloadState`, `/api/reload`, `/api/reload-state`, watcher task: `src/mcp_views/preview/host.py`.
- [x] Polling watcher: `src/mcp_views/preview/watch.py`.
- [x] Inspector, text-fallback mode, reload UI: `preview/static/host.html`, `host.js`, `host.css`.
- [x] Tests: `tests/test_cli.py`, `tests/test_preview_reload.py`, `tests/test_bridge_assets.py`,
      `tests/test_preview_host.py`, `tests/e2e/test_gallery.py`, `tests/e2e/conftest.py`.

## Pillar 5: publishing, CI and README

- [x] `.github/workflows/publish.yml` (Trusted Publishing, wheel smoke test).
- [x] `.github/workflows/ci.yml` (matrix, lint, format, types, tests, E2E, wheel smoke test).
- [x] `README.md` with the three positioning pillars.

## Pass 2: `Theme` and real-world use cases

- [x] `Theme` model, token validators and `merge_themes`: `src/mcp_views/cards/models.py`; exports.
- [x] `theme=` on `Card`, `Carousel`, `Diff`, `Stack`, `Grid` and on the envelope.
- [x] `theme=` on `MCPViews`, `card_tool`, `MCPViews.result`, `card_result`, `render_card_app_html`.
- [x] `cards.js`: re-validation, `style.setProperty`, live light/dark repaint; `cards.css`: `.mv-themed`.
- [x] Gallery: `show_brand_theme` and app-only `gallery_triage` with a brand theme and a per-view override.
- [x] Tests: `tests/test_cards.py` (valid tokens, injections, nesting, precedence, propagation, JS),
      `tests/test_contract_card_apps.py`, `tests/e2e/test_gallery.py` (light, dark, tampered tokens).
- [x] Preview host keeps edited arguments after a call (`preview/static/host.js`), with an E2E test.
- [x] Five live Playwright screenshots in `docs/screenshots/` (1440x900); old `docs/screenshot.png` removed.
- [x] README "Theming without CSS" and "Real-world use cases"; SKILL.md, `cards-api.md`, `llms.txt`.

## Verification

- [x] `uv sync`, `ruff check`, `ruff format --check`, `pyright`.
- [x] `pytest -m "not e2e"` and `pytest -m e2e`.
- [x] `uv build` and `uvx --no-cache --from dist/mcp_views-0.2.0-py3-none-any.whl mcp-views --help`.
- [x] Record results in [entrega.md](entrega.md).
