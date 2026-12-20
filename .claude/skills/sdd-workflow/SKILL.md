---
name: sdd-workflow
description: Contribute to mcp-views with spec-driven development. Use when starting a feature, fix or refactor in this repository, when asked to write a spec, plan or task list, or before opening a pull request, to follow the spec -> plano -> tarefas -> entrega flow, the uv commands and the security checklist.
---

# SDD workflow for mcp-views

Read `sdd/constituicao.md` first. Every rule there is binding.

## 1. Open a spec folder

Create `sdd/specs/NNNN-slug/` with the next free number (for example `0003-table-sorting`):

| File | Content |
| --- | --- |
| `spec.md` | Problem, goals and non-goals, requirements, public API, security impact, numbered acceptance criteria (`AC-1`, ...) mapped to test files. |
| `plano.md` | Modules touched, data flow, key decisions and trade-offs, test plan. |
| `tarefas.md` | Checklist grouped by area, each task naming its files. Tick items as they land. |
| `entrega.md` | What was delivered and a verification table with every command and its result. |

Small fixes may skip `plano.md`, never the acceptance criteria.

## 2. Implement

- Python 3.11+, Pydantic v2 models with `extra="forbid"`, type hints everywhere.
- Views: inline vanilla JS and CSS only. No Node.js, bundler or CDN.
- Keep examples generic (invented data, `example.com` URLs). No private names or paths.
- Update `README.md`, `llms.txt`, `skills/mcp-views/` and `CHANGELOG.md` when the public API or CLI changes.

## 3. Commands

```bash
uv sync
uv run ruff check
uv run ruff format --check
uv run pyright
uv run pytest -m "not e2e"
uv run playwright install chromium   # once
uv run pytest -m e2e
uv build
uvx --no-cache --from dist/mcp_views-0.2.0-py3-none-any.whl mcp-views --help   # adjust the version
```

Delete `dist/` afterwards (it is git-ignored).

## 4. Security checklist

- [ ] No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `new Function` in JS.
- [ ] `postMessage` checks both `event.origin` and `event.source`, and posts to an explicit origin.
- [ ] CSP sources go through `mcp_views.csp.validate_source` (`\Z`, `[0-9]`, invalid entries dropped).
- [ ] View responses keep `frame-ancestors <host_origin>`; host and sandbox stay on separate loopback origins with `TrustedHostMiddleware`.
- [ ] New mutating `/api/*` endpoints use `_read_json_body` (Origin and JSON checks).
- [ ] Links are `http:`/`https:` only and open with `noopener,noreferrer`.
- [ ] Inlined assets go through `script_block`, `style_block` or `json_script_block`.
- [ ] Tool calls from a View go through the visibility check.
- [ ] Media renders only from declared `resourceDomains`; media URLs never reach the text fallback.
- [ ] Every tool result keeps readable text in `content`.

## 5. Definition of done

- Acceptance criteria covered by tests; E2E tests added for user-visible host or View behavior.
- All commands in section 3 pass on a clean checkout.
- `tarefas.md` fully ticked and `entrega.md` filled with real results.
- Docs, skill, `llms.txt` and changelog updated; working tree free of temporary files.
