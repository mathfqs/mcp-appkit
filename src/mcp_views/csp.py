"""Content-Security-Policy for a View, built from `_meta.ui.csp`.

The MCP Apps spec (2026-01-26) says a host MUST serve the View with a
restrictive default CSP when the resource declares no `csp`, and MAY widen it
with the declared domains. Those domains come from the MCP server, which the
host does not fully trust, so every entry is validated before it is placed in
an HTTP header: one bad value must never be able to add a directive (`;`), a
second policy (`,`), a keyword (`'unsafe-eval'`), a scheme source (`data:`), or
a new header line (CR/LF). Invalid entries are dropped and reported.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

SPEC_DEFAULT_CSP = (
    "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; media-src 'self' data:; connect-src 'none';"
)
"""The default CSP from the spec, used verbatim when the resource declares no `csp`."""

CSP_DOMAIN_KEYS = ("connectDomains", "resourceDomains", "frameDomains", "baseUriDomains")
MAX_DOMAINS_PER_KEY = 32
MAX_SOURCE_LENGTH = 255
_NONE = "'none'"
_SELF = "'self'"

_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# `\Z`, not `$`: `$` also matches before a trailing newline, which would let
# "https://example.com\n" through. `[0-9]`, not `\d`: `\d` matches non-ASCII digits,
# which `int()` accepts but an HTTP header (latin-1) cannot carry.
_SOURCE_RE = re.compile(
    r"^(?P<scheme>https?|wss?)://"
    rf"(?P<host>(?:\*\.)?{_LABEL}(?:\.{_LABEL})*)"
    r"(?::(?P<port>[0-9]{1,5}|\*))?"
    r"(?P<path>/[A-Za-z0-9._~%/-]*)?\Z"
)


def validate_source(value: object) -> str | None:
    """Return the value if it is a safe CSP host-source with an explicit scheme, else None.

    Accepted: `https://cdn.example.com`, `https://*.example.com`, `wss://example.com:8443`,
    `http://localhost:3000/api/`. Rejected: anything with whitespace, `;`, `,`, quotes or
    control characters, keywords, bare hosts, `*`, and schemes other than http(s) and ws(s).
    """
    if not isinstance(value, str) or not value or len(value) > MAX_SOURCE_LENGTH:
        return None
    match = _SOURCE_RE.match(value)
    if match is None:
        return None
    port = match.group("port")
    if port is not None and port != "*" and not 0 < int(port) <= 65535:
        return None
    return value


@dataclass(frozen=True)
class HostSource:
    """A validated CSP host-source, split into parts (all lowercase except the path)."""

    scheme: str
    host: str
    port: str | None
    path: str | None


def parse_source(value: object) -> HostSource | None:
    """Split a CSP host-source into parts, or return None if `validate_source` rejects it."""
    source = validate_source(value)
    if source is None:
        return None
    match = _SOURCE_RE.match(source)
    assert match is not None  # validate_source matched the same pattern
    return HostSource(
        scheme=match.group("scheme").lower(),
        host=match.group("host").lower(),
        port=match.group("port"),
        path=match.group("path"),
    )


@dataclass
class CspBuild:
    header: str
    source: str
    """Where the policy came from: "default", "content" (resources/read item) or "listing" (resources/list)."""
    domains: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    rejected: list[str] = field(default_factory=list[str])


def _domains(csp: Mapping[str, Any], key: str, rejected: list[str]) -> list[str]:
    raw = csp.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list):
        rejected.append(f"{key}: expected a list")
        return []
    accepted: list[str] = []
    for item in raw:
        source = validate_source(item)
        if source is None:
            rejected.append(f"{key}: {item!r}"[:200])
        elif source not in accepted and len(accepted) < MAX_DOMAINS_PER_KEY:
            accepted.append(source)
    return accepted


def build_csp(csp: object, source: str = "content") -> CspBuild:
    """Build the CSP header value for a View.

    `csp` is the `_meta.ui.csp` object, or None when the resource declares none.
    """
    if csp is None:
        return CspBuild(header=SPEC_DEFAULT_CSP, source="default")
    if not isinstance(csp, Mapping):
        return CspBuild(header=SPEC_DEFAULT_CSP, source="default", rejected=["csp: expected an object"])

    rejected: list[str] = []
    domains = {key: _domains(csp, key, rejected) for key in CSP_DOMAIN_KEYS}

    def joined(key: str, fallback: str) -> str:
        return " ".join(domains[key]) or fallback

    resources = "".join(" " + d for d in domains["resourceDomains"])
    directives = [
        "default-src 'none'",
        f"script-src 'self' 'unsafe-inline'{resources}",
        f"style-src 'self' 'unsafe-inline'{resources}",
        f"img-src 'self' data:{resources}",
        f"font-src 'self'{resources}",
        f"media-src 'self' data:{resources}",
        f"connect-src {joined('connectDomains', _NONE)}",
        f"frame-src {joined('frameDomains', _NONE)}",
        "object-src 'none'",
        f"base-uri {joined('baseUriDomains', _SELF)}",
    ]
    header = "; ".join(directives) + ";"
    _assert_header_safe(header)
    return CspBuild(header=header, source=source, domains=domains, rejected=rejected)


def _assert_header_safe(header: str) -> None:
    # Defense in depth: validate_source already guarantees this.
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch == "," for ch in header):
        raise ValueError("unsafe character in generated CSP header")


PERMISSION_FEATURES = {
    "camera": "camera",
    "microphone": "microphone",
    "geolocation": "geolocation",
    "clipboardWrite": "clipboard-write",
}


def iframe_allow(permissions: object) -> str:
    """Translate `_meta.ui.permissions` into an iframe `allow` attribute value."""
    if not isinstance(permissions, Mapping):
        return ""
    features = [
        feature
        for key, feature in PERMISSION_FEATURES.items()
        if isinstance(permissions.get(key), Mapping) or permissions.get(key) is True
    ]
    return "; ".join(features)
