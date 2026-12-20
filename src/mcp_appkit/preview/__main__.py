"""`mcp-appkit-preview` / `python -m mcp_appkit.preview`: preview an MCP App in the browser.

Examples:

    uv run mcp-appkit-preview --stdio "uv run metrics-explorer"
    uv run mcp-appkit-preview --http http://127.0.0.1:8000/mcp
"""

from __future__ import annotations

import argparse
import sys
import webbrowser

import anyio
from mcp.types.version import MODERN_PROTOCOL_VERSIONS

from mcp_appkit.preview.host import PreviewConfig, bind_sockets, serve
from mcp_appkit.preview.mcp_client import (
    PreviewClient,
    ServerTarget,
    StdioTarget,
    parse_http_url,
    parse_stdio_command,
)

DEFAULT_PORT = 8765


MODES = ("auto", "legacy", *MODERN_PROTOCOL_VERSIONS)


def describe_error(exc: BaseException, target: ServerTarget) -> str:
    """A one-line description of the innermost error, unwrapping task-group exception groups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    if isinstance(exc, FileNotFoundError) and isinstance(target, StdioTarget):
        return f"server command not found: {target.command!r}"
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-appkit-preview",
        description="Local preview host for MCP Apps (no Node.js). Serves the host page on "
        "http://127.0.0.1:PORT and the sandboxed View on http://localhost:PORT+1.",
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--stdio", metavar="COMMAND", help='Server command line, e.g. "uv run metrics-explorer".')
    target.add_argument("--http", metavar="URL", help="Streamable HTTP endpoint, e.g. http://127.0.0.1:8000/mcp.")
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Host page port (default {DEFAULT_PORT}); the sandbox uses PORT+1.",
    )
    parser.add_argument(
        "--mode",
        default="auto",
        choices=MODES,
        help="MCP protocol negotiation: 'auto' (default: try 2026-07-28 server/discover, fall back to the "
        "initialize handshake), 'legacy' (initialize handshake only) or a modern version such as 2026-07-28.",
    )
    parser.add_argument("--open", action="store_true", help="Open the host page in the default browser.")
    parser.add_argument("--log-level", default="warning", choices=["debug", "info", "warning", "error"])
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        target: ServerTarget = parse_stdio_command(args.stdio) if args.stdio else parse_http_url(args.http)
    except ValueError as exc:
        sys.exit(f"error: {exc}")
    if not 1024 <= args.port <= 65534:
        sys.exit("error: --port must be between 1024 and 65534")
    config = PreviewConfig.from_port(args.port)
    try:
        sockets = bind_sockets(config)
    except OSError as exc:
        sys.exit(f"error: cannot listen on ports {config.host_port}/{config.sandbox_port} ({exc}); try another --port")

    def ready() -> None:
        url = config.host_origin + "/"
        print(f"MCP Apps preview: {url}", flush=True)
        print(f"  sandbox origin:  {config.sandbox_origin}", flush=True)
        print(f"  server:          {target.describe()}", flush=True)
        print("Press Ctrl+C to stop.", flush=True)
        if args.open:
            webbrowser.open(url)

    async def run() -> None:
        async with PreviewClient(target, mode=args.mode) as client:
            info = client.info()
            print(
                f"Connected to {info['server']['name'] if info['server'] else 'server'} "
                f"(MCP {info['protocolVersion']}, {info['era']}).",
                flush=True,
            )
            await serve(client, config, sockets=sockets, log_level=args.log_level, on_ready=ready)

    try:
        anyio.run(run)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        if args.log_level == "debug":
            raise
        for sock in (*sockets[0], *sockets[1]):
            sock.close()
        sys.exit(f"error: {describe_error(exc, target)} (rerun with --log-level debug for the traceback)")


if __name__ == "__main__":
    main()
