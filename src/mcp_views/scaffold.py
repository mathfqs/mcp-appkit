"""`mcp-views new`: create a small, runnable MCP App project that depends on mcp-views.

Two flavors:

- `--card`: declarative cards (`MCPViews`, `Card`, `Action`), no HTML to write.
- default: a hand-written `app.html` with the inlined bridge (`load_app_html`).

Both include `pyproject.toml` (uv-ready, with a console script), a README and a
pytest file that calls the tool through an in-memory MCP client.
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass, field
from pathlib import Path

NAME_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
RESERVED = frozenset({"mcp", "mcp-views", "mcp-views-app", "test", "tests", "src", "pydantic", "starlette", "uvicorn"})
DEPENDENCY = "mcp-views>=0.2"


class ScaffoldError(Exception):
    """The project could not be created (message is user-facing)."""


@dataclass
class Project:
    name: str
    package: str
    root: Path
    files: list[Path] = field(default_factory=list[Path])


PYPROJECT = """\
[project]
name = "{name}"
version = "0.1.0"
description = "An MCP App built with mcp-views."
readme = "README.md"
requires-python = ">=3.11"
dependencies = ["{dependency}"]

[project.scripts]
{name} = "{package}.server:main"

[dependency-groups]
dev = ["pytest>=8.3"]

[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{package}"]

[tool.pytest.ini_options]
testpaths = ["tests"]
"""

GITIGNORE = """\
__pycache__/
*.py[cod]
.venv/
dist/
.pytest_cache/
"""

README = """\
# {name}

An MCP App built with [mcp-views](https://github.com/mathfqs/mcp-views).

```bash
uv sync
uv run mcp-views preview --stdio "uv run {name}" --open --watch src   # preview with hot reload
uv run pytest                                                          # tests
uv run {name}                                                          # stdio server for any MCP host
```

{flavor}
"""

CARD_FLAVOR = (
    "The tools in `src/{package}/server.py` return declarative cards (`Card`, `Action`, ...).\n"
    "mcp-views renders them in a sandboxed View and writes the text fallback for text-only clients."
)
HTML_FLAVOR = (
    "The View is `src/{package}/app.html`. `load_app_html()` inlines the mcp-views bridge and theme,\n"
    "so the resource is one self-contained HTML document."
)

CARD_SERVER = '''\
"""{name}: an MCP App built with mcp-views cards."""

from __future__ import annotations

from mcp_views.cards import Action, Badge, Card, Field, MCPViews, Metric, Status

app = MCPViews("{name}", instructions="Use show_status to display a project status card.")


@app.card_tool(description="Show a status card for a project.")
def show_status(project: str = "Demo") -> Card:
    return Card(
        title=project,
        subtitle="Weekly status",
        variant="status",
        status=Status(label="On track", state="ok"),
        badge=Badge(label="demo", tone="info"),
        body=[
            Field(label="Owner", value="Sam Rivera"),
            Metric(label="Tasks done", value=12, delta="+3", trend="up"),
        ],
        actions=[
            Action.prompt("Summarize", f"Summarize the status of {{project}} in two sentences."),
            Action.tool("Refresh", "refresh_status", {{"project": project}}),
        ],
    )


@app.card_tool(visibility=["app"], description="Refresh the status card (called from the View only).")
def refresh_status(project: str) -> Card:
    return show_status(project)


mcp = app.server
"""The MCP server, for hosts and tests."""


def main() -> None:
    app.main(prog="{name}")


if __name__ == "__main__":
    main()
'''

CARD_TEST = '''\
"""Call the tools through an in-memory MCP client."""

from __future__ import annotations

import anyio
from mcp import Client
from mcp.types import TextContent

from {package}.server import mcp


def test_show_status_returns_a_card_and_a_text_fallback() -> None:
    async def scenario() -> None:
        async with Client(mcp) as client:
            tools = {{tool.name: tool for tool in (await client.list_tools()).tools}}
            assert tools["refresh_status"].meta is not None
            assert tools["refresh_status"].meta["ui"]["visibility"] == ["app"]
            result = await client.call_tool("show_status", {{"project": "Apollo"}})
        assert not result.is_error
        assert result.structured_content is not None
        assert result.structured_content["kind"] == "mcp-views/cards"
        assert result.structured_content["view"]["title"] == "Apollo"
        text = result.content[0]
        assert isinstance(text, TextContent)
        assert "Apollo" in text.text

    anyio.run(scenario)
'''

HTML_SERVER = '''\
"""{name}: an MCP App with a hand-written View (app.html)."""

from __future__ import annotations

import argparse
from pathlib import Path

from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from mcp_views.ui import load_app_html

RESOURCE_URI = "ui://{name}/app.html"
apps = Apps()


@apps.tool(resource_uri=RESOURCE_URI, description="Say hello with a UI.")
def hello(name: str = "world") -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=f"Hello, {{name}}!")],  # for the model and text-only clients
        structured_content={{"name": name}},  # for the View
    )


apps.add_html_resource(RESOURCE_URI, load_app_html(Path(__file__).with_name("app.html")), name="{name}")
mcp = MCPServer("{name}", extensions=[apps])
"""The MCP server, for hosts and tests."""


def main() -> None:
    parser = argparse.ArgumentParser(prog="{name}")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run("streamable-http", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
'''

HTML_APP = """\
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{name}</title>
    <!-- theme -->
    <style>
      body {{ padding: 16px; }}
      h1 {{ margin: 0; font-size: 20px; }}
    </style>
  </head>
  <body>
    <h1 id="greeting">Waiting for the host...</h1>
    <!-- bridge -->
    <script>
      const bridge = window.McpAppBridge;
      bridge.ontoolresult = (result) => {{
        const name = result.structuredContent && result.structuredContent.name;
        document.getElementById("greeting").textContent = "Hello, " + String(name) + "!";
      }};
      bridge.connect({{ name: "{name}", version: "0.1.0" }});
    </script>
  </body>
</html>
"""

HTML_TEST = '''\
"""Call the tool and read the View through an in-memory MCP client."""

from __future__ import annotations

import anyio
from mcp import Client
from mcp.types import TextContent, TextResourceContents

from {package}.server import RESOURCE_URI, mcp


def test_hello_returns_text_and_structured_content() -> None:
    async def scenario() -> None:
        async with Client(mcp) as client:
            result = await client.call_tool("hello", {{"name": "Ada"}})
            resource = (await client.read_resource(RESOURCE_URI)).contents[0]
        assert result.structured_content == {{"name": "Ada"}}
        text = result.content[0]
        assert isinstance(text, TextContent)
        assert text.text == "Hello, Ada!"
        assert isinstance(resource, TextResourceContents)
        assert "McpAppBridge" in resource.text

    anyio.run(scenario)
'''


def validate_name(name: str) -> str:
    """Return the Python package name for a project name, or raise ScaffoldError."""
    if len(name) > 50 or not NAME_RE.match(name):
        raise ScaffoldError(
            f"invalid project name {name!r}: use lowercase letters, digits and single dashes, starting with a letter"
        )
    package = name.replace("-", "_")
    if name in RESERVED or package in RESERVED or keyword.iskeyword(package):
        raise ScaffoldError(f"project name {name!r} is reserved; pick another one")
    return package


def create_project(name: str, *, directory: str | Path | None = None, card: bool = False) -> Project:
    """Create the project files. The directory must not exist or be empty."""
    package = validate_name(name)
    root = Path(directory) if directory is not None else Path.cwd() / name
    root = root.resolve()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ScaffoldError(f"{root} already exists and is not empty")
    values = {"name": name, "package": package, "dependency": DEPENDENCY}
    flavor = (CARD_FLAVOR if card else HTML_FLAVOR).format(**values)
    files: dict[str, str] = {
        "pyproject.toml": PYPROJECT.format(**values),
        "README.md": README.format(flavor=flavor, **values),
        ".gitignore": GITIGNORE,
        f"src/{package}/__init__.py": f'"""{name}: an MCP App built with mcp-views."""\n',
        f"src/{package}/server.py": (CARD_SERVER if card else HTML_SERVER).format(**values),
        "tests/test_server.py": (CARD_TEST if card else HTML_TEST).format(**values),
    }
    if not card:
        files[f"src/{package}/app.html"] = HTML_APP.format(**values)
    project = Project(name=name, package=package, root=root)
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        project.files.append(path)
    return project
