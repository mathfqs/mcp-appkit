# Security, CSP and media in mcp-views

## What the View may load

An MCP Apps host serves each `ui://` resource with a Content-Security-Policy built from
`_meta.ui.csp`. With no `csp`, hosts use the spec default (inline scripts and styles,
`img-src 'self' data:`, `connect-src 'none'`). The card View is one self-contained
document: the bridge, theme, `cards.css` and `cards.js` are inlined, so it needs nothing
from the network.

`MCPViews(resource_domains=[...])` (or `card_tool(resource_domains=...)`) declares
`_meta.ui.csp.resourceDomains`, which lets the View load images (and fonts, styles,
scripts) from those origins.

Accepted source forms: `https://cdn.example.com`, `https://*.example.com`,
`https://cdn.example.com:8443`, `https://cdn.example.com/media/`. Invalid entries
(bare hosts, keywords, `data:`, `*`, anything with spaces, `;`, `,`, quotes or newlines)
are dropped, never placed in a header.

## Media policy

`Avatar.src` and `Image.src` must be `http:`/`https:` URLs without credentials whose origin
matches a declared source:

- the scheme must be equal (an `https` source does not allow `http`);
- `*.example.com` matches subdomains only, not `example.com`;
- without a port only the default port matches, `:*` matches any port;
- a path ending in `/` is a prefix, any other path must match exactly.

The check runs twice: in Python before the result is sent (`sanitize_media`), and again in
`cards.js` before an `<img>` is created. A URL that fails either check is removed and the
View renders an explicit empty state (`Image.empty_label`, or the avatar's initials). Images
that fail to load also fall back to the empty state. Images use `referrerpolicy="no-referrer"`.

## Text fallback

`content` always carries a readable text version of the view (`render_text_fallback`).
It never contains `Avatar.src` or `Image.src`: images are described by `alt` and `caption`.
Signed or temporary media URLs therefore never reach the model's context through the text.
Link action URLs are included on purpose, so a text-only user can still follow them.
Everything else you put in a card (titles, fields, table cells) is visible to the model:
never put secrets there.

## Actions and tool visibility

- `Action.tool` calls go through the host's `tools/call`. Hosts must reject a View's call to
  a tool whose `_meta.ui.visibility` excludes `"app"`; the mcp-views preview host does, on
  the server side. Use `visibility=["app"]` for tools the model should not call directly.
- Visibility is not authorization. Validate every argument in the tool itself.
- `Action.link` URLs are validated three times (Pydantic model, `cards.js`, host) and opened
  with `noopener,noreferrer`.

## The View code

- `cards.js` builds the DOM with `createElement`, `textContent` and fixed attribute names.
  There is no `innerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `new Function`.
- Enum values that become class names are checked against allow-lists.
- The bridge accepts messages only from `window.parent`, pins the host origin from the
  `ui/initialize` response and posts only to that origin afterwards.
- Inlined assets are escaped (`</script`, `</style`, `<!--`), and the JSON config element
  escapes `<`, `>` and `&`, so no value can break out of its element.

## The preview host

- Two loopback origins: the host page on `http://127.0.0.1:PORT`, the View on
  `http://localhost:PORT+1` (IPv4 and IPv6), each accepting only its own `Host` header.
- The View is served with its CSP plus `frame-ancestors <host origin>`.
- `POST /api/*` requires `Origin` equal to the host origin and `Content-Type: application/json`.
- `postMessage` is accepted only from the sandbox origin and the current iframe window.
