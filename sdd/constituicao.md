# Constitution of mcp-views

These principles bind every change to the project. A spec, plan or pull request that conflicts with
them must either change or amend this document first (see "Amending" below).

## 1. Open source and generic

- The project is MIT licensed and developed in the open.
- Code, comments, docs, examples, tests and fixtures are generic and original. They never contain names,
  strings, paths, usernames, machine names or data from any private company, client or local machine.
- Example data is invented (books, notebooks, sample metrics). Example URLs use reserved domains such as
  `example.com`.

## 2. Strict View security

A View is untrusted code running in a sandbox, and the server that provides it is only partly trusted.
These invariants are mandatory and covered by tests. Removing one requires amending this constitution.

1. **No dynamic HTML.** No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or
   `new Function` anywhere in the shipped JavaScript. Untrusted data is rendered with `createElement`,
   `textContent` and fixed attribute names only. Enum values that become class names go through allow-lists.
2. **Validated `postMessage`.** The host accepts a message only when `event.origin` is the sandbox origin
   AND `event.source` is the current iframe window, and always posts to an explicit target origin. The
   bridge accepts messages only from `window.parent`, pins the parent origin from the `ui/initialize`
   response and ignores everything else before the handshake.
3. **Strict CSP builder.** Domains from `_meta.ui.csp` are validated with an anchored pattern that ends in
   `\Z` (not `$`) and uses `[0-9]` (not `\d`), so trailing newlines, CR/LF, non-ASCII digits, `;`, `,`,
   quotes, keywords and scheme sources can never reach a header. Invalid sources are dropped and reported,
   never turned into an HTTP 500.
4. **`frame-ancestors`.** Every View response carries a second policy, `frame-ancestors <host_origin>;`, so
   only the preview host page may frame it.
5. **Dual origin.** The host page is served on `http://127.0.0.1:<port>` and the View on
   `http://localhost:<port+1>` (bound on IPv4 and, when available, IPv6 `::1`). Both servers bind loopback
   only and use `TrustedHostMiddleware` with their own host name (DNS rebinding protection).
6. **CSRF protection.** Mutating `/api/*` endpoints require `Origin` equal to the host origin and a
   `Content-Type: application/json` body.
7. **Safe links.** `ui/open-link` accepts only `http:` and `https:` URLs and opens them with
   `noopener,noreferrer`. Link actions are validated on the server, in the View and in the host.
8. **Defensive inlining.** Inlined scripts escape `</script` and `<!--`, inlined styles escape `</style`,
   and inline JSON escapes `<`, `>` and `&` as unicode escapes.
9. **Server-side visibility.** The host rejects a View's `tools/call` to a tool whose `_meta.ui.visibility`
   excludes `"app"`, and a model-side call to a tool that excludes `"model"`. A malformed visibility grants
   nothing.
10. **Declared media only.** `Avatar.src` and `Image.src` are rendered only if they are `http:`/`https:`
    URLs whose origin matches the View's CSP `resourceDomains`. Otherwise they are removed on the server
    and refused again in the browser, and the View shows an explicit empty or initials placeholder.
11. **No media URLs in text.** The automatic text fallback never contains `Avatar.src` or `Image.src`
    values, which may be temporary or signed.
12. **Theme tokens are values, never CSS.** `Theme` tokens pass anchored allow-list patterns (`\Z`,
    `[0-9]`, literal spaces) in Python and again in `cards.js`, and are applied only with
    `style.setProperty` on fixed custom property names. No token reaches a `<style>` element or `cssText`.

## 3. Text fallback, always

Every tool result carries readable text in `content` for text-only clients and the model, in addition to
`structuredContent` for the View. Card results get it automatically from `render_text_fallback`.

## 4. Zero Node.js, zero bundler, zero CDN

- Runtime code is Python plus inline vanilla JavaScript and CSS. Views are single self-contained HTML
  documents that work under the spec default CSP.
- No npm, no build step, no script or style loaded from a CDN.
- Playwright is a development dependency only (`[dependency-groups] dev`), never a runtime dependency.

## 5. uvx-first ergonomics

- `uvx mcp-views <command>` must work anywhere without a clone: every runtime asset and the public agent
  skill ship inside the wheel.
- The common paths are one command each: preview, gallery, new project, skill install.
- The version is single-sourced from package metadata.

## 6. Typed, declarative Python API

- Public models are Pydantic v2 with `extra="forbid"`, so mistakes fail on the server at construction.
- A useful view fits in 10 to 20 lines of Python. Raw HTML stays possible (`load_app_html`) but is never
  required.

## 7. Tests are the contract

- Unit and contract tests cover models, security helpers, results and the MCP wire contract in both
  protocol eras.
- Playwright end-to-end tests drive the real host and iframe protocol in Chromium, and fail on any
  browser console error.
- CI runs lint, format check, type check, unit, contract and E2E tests on Python 3.11, 3.12 and 3.13, plus
  a wheel build and `uvx` smoke test.

## 8. Spec-driven development

Every meaningful change follows `spec -> plano -> tarefas -> entrega` in `sdd/specs/NNNN-slug/`:

- `spec.md`: problem, goals, requirements, security impact, numbered acceptance criteria.
- `plano.md`: technical plan and module design.
- `tarefas.md`: task checklist.
- `entrega.md`: delivery summary and verification record.

## Amending

1. Open a spec folder that explains why the principle must change and what replaces it.
2. Update this file in the same pull request, with the reasoning in the spec.
3. Security invariants can only be relaxed with an explicit threat analysis and replacement tests.
