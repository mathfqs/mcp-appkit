"""Media URL policy for card views.

An `Avatar.src` or `Image.src` reaches the View only if it is an `http:`/`https:`
URL whose origin matches one of the view's CSP `resourceDomains`. Anything else
is dropped on the server (and `cards.js` applies the same check again in the
browser), so the View renders its explicit empty state instead of a broken
image or a request to an undeclared origin.

Matching follows CSP host-source rules, strictly:

- the scheme must be equal (`https://cdn.example.com` does not allow `http:`);
- `*.example.com` matches subdomains of `example.com`, not `example.com` itself;
- without an explicit port only the scheme's default port matches, `:*` matches any;
- a source path ending in `/` is a prefix, any other path must match exactly.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from urllib.parse import urlsplit

from mcp_views.cards.models import Avatar, Card, Carousel, Diff, Grid, Image, Stack, ViewModel
from mcp_views.cards.models import is_http_url as _is_http_url
from mcp_views.csp import MAX_DOMAINS_PER_KEY, HostSource, parse_source

_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_resource_domains(domains: Iterable[str] | None) -> list[str]:
    """Keep the valid `http(s)` CSP host-sources, in order, without duplicates.

    Invalid entries are dropped silently here; the preview host reports the ones a
    server declares in `_meta.ui.csp`.
    """
    accepted: list[str] = []
    for domain in domains or ():
        source = parse_source(domain)
        if source is None or source.scheme not in _DEFAULT_PORTS:
            continue
        if domain not in accepted and len(accepted) < MAX_DOMAINS_PER_KEY:
            accepted.append(domain)
    return accepted


def _host_matches(pattern: str, host: str) -> bool:
    if pattern.startswith("*."):
        suffix = pattern[1:]  # ".example.com"
        return host.endswith(suffix) and len(host) > len(suffix)
    return host == pattern


def _source_allows(source: HostSource, scheme: str, host: str, port: int, path: str) -> bool:
    if source.scheme != scheme or not _host_matches(source.host, host):
        return False
    if source.port is None:
        if port != _DEFAULT_PORTS[scheme]:
            return False
    elif source.port != "*" and int(source.port) != port:
        return False
    if source.path:
        if source.path.endswith("/"):
            return path.startswith(source.path)
        return path == source.path
    return True


def media_url_allowed(url: object, resource_domains: Sequence[str]) -> bool:
    """Whether a media URL may be rendered by a View whose CSP declares `resource_domains`."""
    if not isinstance(url, str) or not url or len(url) > 2048 or not _is_http_url(url):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    effective_port = port if port is not None else _DEFAULT_PORTS[scheme]
    path = parts.path or "/"
    for domain in resource_domains:
        source = parse_source(domain)
        if source is not None and _source_allows(source, scheme, host, effective_port, path):
            return True
    return False


def _clean_media(media: Avatar | Image | None, domains: Sequence[str]) -> Avatar | Image | None:
    if media is None or media.src is None or media_url_allowed(media.src, domains):
        return media
    return media.model_copy(update={"src": None})


def sanitize_media(view: ViewModel, resource_domains: Sequence[str] | None) -> ViewModel:
    """Return a copy of `view` where every disallowed `Avatar.src`/`Image.src` is set to None."""
    domains = normalize_resource_domains(resource_domains)
    return _sanitize(view, domains)


def _sanitize_node(node: object, domains: Sequence[str]) -> object:
    if isinstance(node, Image):
        return _clean_media(node, domains)
    if isinstance(node, Card | Carousel | Diff | Stack | Grid):
        return _sanitize(node, domains)
    return node


def _sanitize(view: ViewModel, domains: Sequence[str]) -> ViewModel:
    if isinstance(view, Card):
        return view.model_copy(
            update={
                "avatar": _clean_media(view.avatar, domains),
                "image": _clean_media(view.image, domains),
                "body": [_sanitize_node(block, domains) for block in view.body],
            }
        )
    if isinstance(view, Carousel):
        return view.model_copy(update={"cards": [_sanitize(card, domains) for card in view.cards]})
    if isinstance(view, Stack | Grid):
        return view.model_copy(update={"items": [_sanitize_node(item, domains) for item in view.items]})
    return view
