"""Preview Host v0.2: hot reload (restartable session, /api/reload, /api/reload-state) and the file watcher."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import anyio
import httpx
import pytest

from mcp_views.cards import Card, MCPViews
from mcp_views.preview.host import PreviewConfig, ReloadState, create_host_app, create_sandbox_app
from mcp_views.preview.mcp_client import NotConnected, PreviewClient, StdioTarget
from mcp_views.preview.watch import Watcher, changed_files, snapshot

pytestmark = pytest.mark.anyio

CONFIG = PreviewConfig.from_port(8765)
HOST = CONFIG.host_origin

SERVER_SOURCE = textwrap.dedent(
    """
    from mcp_views.cards import Card, MCPViews

    app = MCPViews("reloadable")

    @app.card_tool()
    def show() -> Card:
        return Card(title=TITLE)

    if __name__ == "__main__":
        app.run()
    """
)


def write_server(path: Path, title: str) -> None:
    path.write_text(f"TITLE = {title!r}\n" + SERVER_SOURCE, encoding="utf-8")


def in_process_app() -> MCPViews:
    app = MCPViews("in-process")

    @app.card_tool()
    def show() -> Card:
        return Card(title="hello")

    return app


async def test_reload_endpoints_restart_the_session() -> None:
    state = ReloadState()
    async with PreviewClient(in_process_app().server) as client:
        assert client.generation == 1
        transport = httpx.ASGITransport(app=create_host_app(client, CONFIG, state))
        async with httpx.AsyncClient(transport=transport, base_url=HOST) as host:
            before = (await host.get("/api/reload-state")).json()
            info = (await host.get("/api/info")).json()
            denied = await host.post("/api/reload", json={}, headers={"origin": "http://evil.example"})
            wrong_type = await host.post(
                "/api/reload", content=b"{}", headers={"origin": HOST, "content-type": "text/plain"}
            )
            reloaded = await host.post("/api/reload", json={}, headers={"origin": HOST})
            after = (await host.get("/api/reload-state")).json()
            called = await host.post(
                "/api/tools/call", json={"name": "show"}, headers={"origin": HOST, "content-type": "application/json"}
            )
        assert client.generation == 2
    assert before == {"generation": 0, "watching": [], "reason": None, "changed": [], "error": None, "at": None}
    assert info["reload"]["generation"] == 0
    assert info["hostVersion"]
    assert info["transport"] == "in-process"
    assert denied.status_code == 403
    assert wrong_type.status_code == 415
    assert reloaded.status_code == 200
    assert reloaded.json()["generation"] == 1
    assert after["reason"] == "manual"
    assert after["error"] is None
    assert called.status_code == 200
    assert called.json()["result"]["structuredContent"]["view"]["title"] == "hello"


async def test_stdio_restart_picks_up_code_changes_and_survives_errors(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    write_server(server, "First")
    target = StdioTarget(command=sys.executable, args=(str(server),))
    with anyio.fail_after(90):
        async with PreviewClient(target) as client:
            first = await client.call_tool("show", {})
            assert first.structured_content is not None
            assert first.structured_content["view"]["title"] == "First"

            write_server(server, "Second")
            assert await client.reconnect() is True
            second = await client.call_tool("show", {})
            assert second.structured_content is not None
            assert second.structured_content["view"]["title"] == "Second"

            # A broken edit: the restart fails, the host stays up and reports it.
            server.write_text("raise SystemExit(3)\n", encoding="utf-8")
            assert await client.reconnect() is False
            assert client.last_error
            with pytest.raises(NotConnected):
                client.info()
            host_app = create_host_app(client, CONFIG)
            sandbox_app = create_sandbox_app(client, CONFIG)
            async with (
                httpx.AsyncClient(transport=httpx.ASGITransport(app=host_app), base_url=HOST) as host,
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=sandbox_app), base_url=CONFIG.sandbox_origin
                ) as sandbox,
            ):
                assert (await host.get("/api/info")).status_code == 503
                assert (await host.get("/api/tools")).status_code == 503
                assert (await sandbox.get("/view", params={"uri": "ui://reloadable/cards.html"})).status_code == 503

            # Fixing the file and reloading again recovers.
            write_server(server, "Third")
            assert await client.reconnect() is True
            third = await client.call_tool("show", {})
            assert third.structured_content is not None
            assert third.structured_content["view"]["title"] == "Third"


def test_snapshot_and_changed_files(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("a")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "a.cpython-311.pyc").write_text("x")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "view.html").write_text("<p>")
    before = snapshot([tmp_path])
    assert sorted(Path(key).name for key in before) == ["a.py", "view.html"]
    (tmp_path / "pkg" / "view.html").write_text("<p>changed</p>")
    (tmp_path / "b.py").write_text("b")
    after = snapshot([tmp_path])
    assert [Path(key).name for key in changed_files(before, after)] == ["b.py", "view.html"]
    single = snapshot([tmp_path / "a.py", tmp_path / "missing.py"])
    assert [Path(key).name for key in single] == ["a.py"]


async def test_watcher_reports_changes(tmp_path: Path) -> None:
    watched = tmp_path / "app.html"
    watched.write_text("one")
    seen: list[list[str]] = []
    done = anyio.Event()

    async def on_change(changed: list[str]) -> None:
        seen.append(changed)
        done.set()

    with anyio.fail_after(20):
        async with anyio.create_task_group() as tg:
            tg.start_soon(Watcher([watched], interval=0.05).run, on_change)
            await anyio.sleep(0.3)
            watched.write_text("two, longer")
            await done.wait()
            tg.cancel_scope.cancel()
    assert seen == [[str(watched.resolve())]]
