"""Re-export of `mcp_views.csp` (the View CSP builder), kept at its v0.1 import path."""

from mcp_views.csp import (
    CSP_DOMAIN_KEYS,
    MAX_DOMAINS_PER_KEY,
    MAX_SOURCE_LENGTH,
    PERMISSION_FEATURES,
    SPEC_DEFAULT_CSP,
    CspBuild,
    build_csp,
    iframe_allow,
    validate_source,
)

__all__ = [
    "CSP_DOMAIN_KEYS",
    "MAX_DOMAINS_PER_KEY",
    "MAX_SOURCE_LENGTH",
    "PERMISSION_FEATURES",
    "SPEC_DEFAULT_CSP",
    "CspBuild",
    "build_csp",
    "iframe_allow",
    "validate_source",
]
