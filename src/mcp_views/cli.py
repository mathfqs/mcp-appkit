"""`mcp-views`: the command line (also `python -m mcp_views`).

mcp-views preview --stdio "uv run my-server" [--port 8765] [--open] [--watch src]
mcp-views preview --http http://127.0.0.1:8000/mcp
mcp-views gallery [--port 8765] [--open]
mcp-views new my-app [--card] [--dir PATH]
mcp-views skill install [--target claude|agents] [--dir PATH] [--force]
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from mcp_views import __version__

DEFAULT_PORT = 8765
PREVIEW_MODES_HELP = (
    "MCP protocol negotiation: 'auto' (default: try 2026-07-28 server/discover, fall back to the "
    "initialize handshake), 'legacy' (initialize handshake only) or a modern version such as 2026-07-28."
)


def _modes() -> tuple[str, ...]:
    from mcp.types.version import MODERN_PROTOCOL_VERSIONS

    return ("auto", "legacy", *MODERN_PROTOCOL_VERSIONS)


def _add_host_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Host page port (default {DEFAULT_PORT}); the sandbox uses PORT+1.",
    )
    parser.add_argument("--mode", default="auto", choices=_modes(), help=PREVIEW_MODES_HELP)
    parser.add_argument("--open", action="store_true", help="Open the host page in the default browser.")
    parser.add_argument(
        "--watch",
        metavar="PATH",
        nargs="+",
        action="extend",
        default=[],
        help="Files or directories to watch: on change, restart the server (stdio) and reload the View.",
    )
    parser.add_argument("--log-level", default="warning", choices=["debug", "info", "warning", "error"])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-views",
        description="Declarative views for MCP Apps: preview host, gallery, project scaffold and agent skill.",
    )
    parser.add_argument("--version", action="version", version=f"mcp-views {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    preview = commands.add_parser(
        "preview",
        help="Preview any MCP App server in a local, sandboxed host (no Node.js).",
        description="Serve the host page on http://127.0.0.1:PORT and the sandboxed View on http://localhost:PORT+1.",
    )
    target = preview.add_mutually_exclusive_group(required=True)
    target.add_argument("--stdio", metavar="COMMAND", help='Server command line, e.g. "uv run metrics-explorer".')
    target.add_argument("--http", metavar="URL", help="Streamable HTTP endpoint, e.g. http://127.0.0.1:8000/mcp.")
    _add_host_options(preview)

    gallery = commands.add_parser(
        "gallery",
        help="Open the built-in gallery of every card, composition, variant and action.",
        description="Run the preview host connected to the built-in mcp-views gallery server.",
    )
    _add_host_options(gallery)

    new = commands.add_parser(
        "new",
        help="Create a runnable starter project (server, pyproject.toml, test).",
        description="Create a starter MCP App project that depends on mcp-views.",
    )
    new.add_argument("name", help="Project name, for example my-app (lowercase letters, digits and dashes).")
    new.add_argument("--card", action="store_true", help="Use declarative cards instead of a hand-written app.html.")
    new.add_argument("--dir", type=Path, default=None, help="Target directory (default ./NAME).")

    skill = commands.add_parser("skill", help="Manage the bundled mcp-views agent skill.")
    skill_commands = skill.add_subparsers(dest="skill_command", required=True, metavar="ACTION")
    install = skill_commands.add_parser(
        "install",
        help="Copy the skill into .claude/skills/ (Claude Code) or .agents/skills/ (other coding agents).",
    )
    install.add_argument("--target", choices=["claude", "agents"], default="claude")
    install.add_argument("--dir", type=Path, default=Path("."), help="Project directory (default: current).")
    install.add_argument("--force", action="store_true", help="Replace an existing installed copy.")
    return parser


# --------------------------------------------------------------------------- preview and gallery


def run_preview(
    target_spec: tuple[str, str | Sequence[str]],
    *,
    port: int,
    mode: str,
    open_browser: bool,
    log_level: str,
    watch: Sequence[str],
) -> None:
    """Connect to the server, bind both origins and serve until Ctrl+C."""
    import anyio

    from mcp_views.preview.host import PreviewConfig, ReloadState, bind_sockets, serve
    from mcp_views.preview.mcp_client import (
        PreviewClient,
        ServerTarget,
        StdioTarget,
        describe_exception,
        parse_http_url,
        parse_stdio_command,
    )

    kind, value = target_spec
    try:
        if kind == "stdio" and isinstance(value, str):
            target: ServerTarget = parse_stdio_command(value)
        elif kind == "stdio":
            parts = list(value)
            target = StdioTarget(command=parts[0], args=tuple(parts[1:]))
        else:
            target = parse_http_url(str(value))
    except ValueError as exc:
        sys.exit(f"error: {exc}")
    if not 1024 <= port <= 65534:
        sys.exit("error: --port must be between 1024 and 65534")
    for path in watch:
        if not Path(path).exists():
            sys.exit(f"error: --watch path does not exist: {path}")
    config = PreviewConfig.from_port(port)
    try:
        sockets = bind_sockets(config)
    except OSError as exc:
        sys.exit(f"error: cannot listen on ports {config.host_port}/{config.sandbox_port} ({exc}); try another --port")

    def ready() -> None:
        url = config.host_origin + "/"
        print(f"mcp-views preview: {url}", flush=True)
        print(f"  sandbox origin:  {config.sandbox_origin}", flush=True)
        print(f"  server:          {target.describe()}", flush=True)
        if watch:
            print(f"  watching:        {', '.join(watch)}", flush=True)
        print("Press Ctrl+C to stop.", flush=True)
        if open_browser:
            webbrowser.open(url)

    def reloaded(state: ReloadState) -> None:
        status = "reloaded" if state.error is None else f"reload failed: {state.error}"
        print(f"[watch] {len(state.changed)} file(s) changed, {status}", flush=True)

    async def run() -> None:
        async with PreviewClient(target, mode=mode) as client:
            info = client.info()
            name = info["server"]["name"] if info["server"] else "server"
            print(f"Connected to {name} (MCP {info['protocolVersion']}, {info['era']}).", flush=True)
            await serve(
                client,
                config,
                sockets=sockets,
                log_level=log_level,
                on_ready=ready,
                watch=list(watch),
                on_reload=reloaded,
            )

    try:
        anyio.run(run)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        if log_level == "debug":
            raise
        for sock in (*sockets[0], *sockets[1]):
            sock.close()
        message = describe_exception(exc)
        if isinstance(target, StdioTarget) and "FileNotFoundError" in message:
            message = f"server command not found: {target.command!r}"
        sys.exit(f"error: {message} (rerun with --log-level debug for the traceback)")


def gallery_command() -> list[str]:
    """The stdio command of the built-in gallery server (the current interpreter)."""
    return [sys.executable, "-m", "mcp_views.apps.gallery"]


# --------------------------------------------------------------------------- main


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if args.command == "preview":
        spec: tuple[str, str | Sequence[str]] = ("stdio", args.stdio) if args.stdio else ("http", args.http)
        run_preview(
            spec,
            port=args.port,
            mode=args.mode,
            open_browser=args.open,
            log_level=args.log_level,
            watch=args.watch,
        )
    elif args.command == "gallery":
        run_preview(
            ("stdio", gallery_command()),
            port=args.port,
            mode=args.mode,
            open_browser=args.open,
            log_level=args.log_level,
            watch=args.watch,
        )
    elif args.command == "new":
        from mcp_views.scaffold import ScaffoldError, create_project

        try:
            project = create_project(args.name, directory=args.dir, card=args.card)
        except ScaffoldError as exc:
            sys.exit(f"error: {exc}")
        print(f"Created {project.root}", flush=True)
        for file in project.files:
            print(f"  {file.relative_to(project.root).as_posix()}", flush=True)
        print("\nNext steps:", flush=True)
        print(f"  cd {project.root}", flush=True)
        print("  uv sync", flush=True)
        print(f'  uv run mcp-views preview --stdio "uv run {project.name}" --open --watch src', flush=True)
        print("  uv run pytest", flush=True)
    elif args.command == "skill":
        from mcp_views.skills import SkillError, install_skill

        try:
            installed = install_skill(target=args.target, directory=args.dir, force=args.force)
        except SkillError as exc:
            sys.exit(f"error: {exc}")
        print(f"Installed the mcp-views skill in {installed}", flush=True)


if __name__ == "__main__":
    main()
