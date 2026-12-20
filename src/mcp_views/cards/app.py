"""`MCPViews`: register card tools, their `ui://` View and its CSP in a few lines.

    from mcp_views.cards import Action, Card, Field, MCPViews

    app = MCPViews("books")

    @app.card_tool(description="Show one book.")
    def show_book(title: str = "Dune") -> Card:
        return Card(
            title=title,
            body=[Field(label="Status", value="Available")],
            actions=[Action.prompt("Summarize", f"Summarize {title} in three bullet points.")],
        )

    if __name__ == "__main__":
        app.run()

A card tool returns a view (`Card`, `Carousel`, `Stack`, `Grid` or `Diff`).
`MCPViews` turns it into a `CallToolResult` with the media-sanitized view in
`structuredContent` and the automatic text fallback in `content`. Return
`app.result(view, text=...)` (or any `CallToolResult`) to control the text.
"""

from __future__ import annotations

import argparse
import inspect
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, TypeVar

from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ToolAnnotations

from mcp_views import __version__
from mcp_views.cards.media import normalize_resource_domains
from mcp_views.cards.models import Card, Carousel, Diff, Grid, Stack, Theme, ViewModel, merge_themes
from mcp_views.cards.render import card_result, render_card_app_html

Visibility = Literal["model", "app"]
_F = TypeVar("_F", bound=Callable[..., Any])
_VIEW_TYPES = (Card, Carousel, Diff, Grid, Stack)


def slugify(name: str) -> str:
    """A `ui://` authority-safe slug: lowercase letters, digits and dashes."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:60] or "app"


class MCPViews:
    """An MCP server whose tools return declarative card views.

    Args:
        name: Server name (also used for the `ui://<slug>/cards.html` resource URI).
        title: Human-readable server title.
        version: Server version (defaults to the mcp-views version).
        instructions: Server instructions for the model.
        resource_domains: CSP `resourceDomains` for the card View, for example
            `["https://images.example.com"]`. Media from any other origin is
            removed from results and replaced by an empty state in the View.
        theme: App-wide brand tokens (`Theme`) for every card tool. A tool's
            `theme=` and a view's own `theme` override it, token by token; unset
            tokens follow the host theme.
    """

    def __init__(
        self,
        name: str,
        *,
        title: str | None = None,
        version: str | None = None,
        instructions: str | None = None,
        resource_domains: Sequence[str] | None = None,
        theme: Theme | None = None,
    ) -> None:
        self.name = name
        self.theme = theme
        self.title = title
        self.version = version or __version__
        self.instructions = instructions
        self.slug = slugify(name)
        self.resource_domains = normalize_resource_domains(resource_domains)
        self.apps = Apps()
        self._resources: dict[tuple[str, ...], str] = {}
        self._server: MCPServer | None = None
        self.resource_uri = self._resource_for(self.resource_domains)

    # ------------------------------------------------------------------ resources

    def _resource_for(self, domains: Sequence[str]) -> str:
        key = tuple(domains)
        if key in self._resources:
            return self._resources[key]
        suffix = "" if not self._resources else f"-{len(self._resources) + 1}"
        uri = f"ui://{self.slug}/cards{suffix}.html"
        self.apps.add_html_resource(
            uri,
            render_card_app_html(
                title=self.title or self.name, resource_domains=domains, app_name=self.slug, theme=self.theme
            ),
            name=f"{self.slug}-cards{suffix}",
            title=f"{self.title or self.name} cards",
            description="Declarative card view rendered by mcp-views.",
            csp=ResourceCsp(resource_domains=list(domains)) if domains else None,
            prefers_border=False,
        )
        self._resources[key] = uri
        return uri

    # ------------------------------------------------------------------ results

    def result(
        self,
        view: ViewModel | Mapping[str, Any],
        text: str | None = None,
        *,
        is_error: bool = False,
        resource_domains: Sequence[str] | None = None,
        theme: Theme | None = None,
    ) -> CallToolResult:
        """`card_result` with this app's resource domains and theme (`theme` overrides the app theme)."""
        domains = self.resource_domains if resource_domains is None else resource_domains
        return card_result(
            view, text=text, resource_domains=domains, is_error=is_error, theme=merge_themes(self.theme, theme)
        )

    # ------------------------------------------------------------------ tools

    def card_tool(
        self,
        name: str | None = None,
        *,
        title: str | None = None,
        description: str | None = None,
        visibility: Sequence[Visibility] | None = None,
        resource_domains: Sequence[str] | None = None,
        annotations: ToolAnnotations | None = None,
        meta: dict[str, Any] | None = None,
        theme: Theme | None = None,
    ) -> Callable[[_F], _F]:
        """Register a tool that returns a card view (sync or async).

        Args:
            name: Tool name (defaults to the function name).
            title: Human-readable title.
            description: Description for the model (defaults to the docstring).
            visibility: `["model", "app"]` by default. Use `["app"]` for tools that
                only the View calls (for example the target of `Action.tool`).
            resource_domains: CSP `resourceDomains` for this tool's View, when it
                differs from the app-wide value (a separate `ui://` resource is
                registered for it).
            annotations: MCP tool annotations.
            meta: Extra `_meta` keys (the `ui` key is managed for you).
            theme: Brand tokens for this tool's results, on top of the app theme.
        """
        if self._server is not None:
            raise RuntimeError("register every card tool before the server is built (app.server / app.run)")
        domains = self.resource_domains if resource_domains is None else normalize_resource_domains(resource_domains)
        uri = self._resource_for(domains)
        tool_theme = merge_themes(self.theme, theme)

        def decorator(fn: _F) -> _F:
            wrapper = _card_tool_wrapper(fn, domains, tool_theme)
            kwargs: dict[str, Any] = {"name": name, "title": title, "description": description}
            if annotations is not None:
                kwargs["annotations"] = annotations
            self.apps.tool(resource_uri=uri, visibility=visibility, meta=meta, **kwargs)(wrapper)
            return fn

        return decorator

    # ------------------------------------------------------------------ server

    @property
    def server(self) -> MCPServer:
        """The `MCPServer` (built on first access; register tools before)."""
        if self._server is None:
            self._server = MCPServer(
                self.name,
                title=self.title,
                version=self.version,
                instructions=self.instructions,
                extensions=[self.apps],
            )
        return self._server

    def run(self, transport: Literal["stdio", "streamable-http"] = "stdio", **kwargs: Any) -> None:
        """Run the server (stdio by default; `host=`/`port=` for streamable-http)."""
        if transport == "stdio":
            self.server.run()
        else:
            self.server.run("streamable-http", **kwargs)

    def main(self, argv: Sequence[str] | None = None, *, prog: str | None = None) -> None:
        """A small CLI: `--transport stdio|streamable-http`, `--host`, `--port`."""
        parser = argparse.ArgumentParser(prog=prog or self.slug, description=f"Run the {self.name} MCP server.")
        parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
        parser.add_argument("--host", default="127.0.0.1", help="Bind address for streamable-http (default 127.0.0.1).")
        parser.add_argument("--port", type=int, default=8000, help="Port for streamable-http (default 8000).")
        args = parser.parse_args(list(argv) if argv is not None else None)
        if args.transport == "stdio":
            self.run()
        else:
            self.run("streamable-http", host=args.host, port=args.port)


def _to_result(value: object, domains: Sequence[str], theme: Theme | None) -> CallToolResult:
    if isinstance(value, CallToolResult):
        return value
    if isinstance(value, _VIEW_TYPES):
        return card_result(value, resource_domains=domains, theme=theme)
    raise TypeError(
        f"a card tool must return Card, Carousel, Stack, Grid, Diff or CallToolResult, not {type(value).__name__}"
    )


def _card_tool_wrapper(fn: Callable[..., Any], domains: Sequence[str], theme: Theme | None) -> Callable[..., Any]:
    """Wrap `fn` so it returns a `CallToolResult`, keeping its parameters for the input schema."""
    try:
        signature = inspect.signature(fn, eval_str=True)
    except NameError:
        signature = inspect.signature(fn)
    frozen = list(domains)

    if inspect.iscoroutinefunction(fn):

        async def async_wrapper(*args: Any, **kwargs: Any) -> CallToolResult:
            return _to_result(await fn(*args, **kwargs), frozen, theme)

        wrapper: Callable[..., Any] = async_wrapper
    else:

        def sync_wrapper(*args: Any, **kwargs: Any) -> CallToolResult:
            return _to_result(fn(*args, **kwargs), frozen, theme)

        wrapper = sync_wrapper

    # No __wrapped__: the SDK must see this signature (returning CallToolResult), not fn's.
    wrapper.__name__ = fn.__name__
    wrapper.__qualname__ = fn.__qualname__
    wrapper.__doc__ = fn.__doc__
    wrapper.__module__ = fn.__module__
    wrapper.__signature__ = signature.replace(return_annotation=CallToolResult)  # type: ignore[attr-defined]
    annotations = {
        parameter.name: parameter.annotation
        for parameter in signature.parameters.values()
        if parameter.annotation is not inspect.Parameter.empty
    }
    wrapper.__annotations__ = {**annotations, "return": CallToolResult}
    return wrapper
