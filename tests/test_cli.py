"""Tests of the `mcp-views` command line: parser, `new` (scaffold) and `skill install`."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from mcp_views import __version__
from mcp_views.cli import build_parser, main
from mcp_views.scaffold import ScaffoldError, create_project, validate_name
from mcp_views.skills import SkillError, bundled_skill_dir, install_skill

REPO = Path(__file__).resolve().parent.parent


def test_version_is_single_sourced() -> None:
    from importlib.metadata import version

    assert __version__ == version("mcp-views") == "0.2.0"


def test_parser_commands() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
    args = parser.parse_args(["preview", "--stdio", "uv run x", "--watch", "src", "app.html", "--open"])
    assert (args.command, args.stdio, args.watch, args.open, args.port) == (
        "preview",
        "uv run x",
        ["src", "app.html"],
        True,
        8765,
    )
    gallery = parser.parse_args(["gallery", "--port", "9100"])
    assert (gallery.command, gallery.port, gallery.watch) == ("gallery", 9100, [])
    new = parser.parse_args(["new", "my-app", "--card", "--dir", "out"])
    assert (new.name, new.card, new.dir) == ("my-app", True, Path("out"))
    skill = parser.parse_args(["skill", "install", "--target", "agents", "--force"])
    assert (skill.skill_command, skill.target, skill.force) == ("install", "agents", True)
    with pytest.raises(SystemExit):
        parser.parse_args(["skill", "install", "--target", "other"])


@pytest.mark.parametrize("module", ["mcp_views", "mcp_views.preview"])
def test_module_entry_points_print_help(module: str) -> None:
    result = subprocess.run([sys.executable, "-m", module, "--help"], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"mcp-views {__version__}"


# --------------------------------------------------------------------------- new


@pytest.mark.parametrize("name", ["My-App", "1app", "app_", "a--b", "-a", "mcp", "mcp-views", "class", "x" * 51])
def test_invalid_project_names(name: str) -> None:
    with pytest.raises(ScaffoldError):
        validate_name(name)


def run_generated_test(root: Path, package: str) -> None:
    """Import the generated server and run the generated test function in-process."""
    for path in (root / "src", root):
        sys.path.insert(0, str(path))
    try:
        spec = importlib.util.spec_from_file_location(f"{package}_generated_test", root / "tests" / "test_server.py")
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        tests = [getattr(module, name) for name in dir(module) if name.startswith("test_")]
        assert tests
        for test in tests:
            test()
    finally:
        for path in (root / "src", root):
            sys.path.remove(str(path))
        for name in [name for name in sys.modules if name == package or name.startswith(package + ".")]:
            del sys.modules[name]


@pytest.mark.parametrize("card", [True, False])
def test_new_project_is_runnable(tmp_path: Path, card: bool) -> None:
    name = "demo-cards" if card else "demo-html"
    project = create_project(name, directory=tmp_path / name, card=card)
    package = name.replace("-", "_")
    relative = sorted(path.relative_to(project.root).as_posix() for path in project.files)
    expected = {
        "pyproject.toml",
        "README.md",
        ".gitignore",
        f"src/{package}/__init__.py",
        f"src/{package}/server.py",
        "tests/test_server.py",
    }
    if not card:
        expected.add(f"src/{package}/app.html")
    assert set(relative) == expected
    pyproject = (project.root / "pyproject.toml").read_text(encoding="utf-8")
    assert f'{name} = "{package}.server:main"' in pyproject
    assert '"mcp-views>=0.2"' in pyproject
    compile((project.root / "src" / package / "server.py").read_text(encoding="utf-8"), "server.py", "exec")
    run_generated_test(project.root, package)


def test_new_refuses_non_empty_directory(tmp_path: Path) -> None:
    target = tmp_path / "taken"
    target.mkdir()
    (target / "file.txt").write_text("x")
    with pytest.raises(ScaffoldError, match="not empty"):
        create_project("taken", directory=target)


def test_new_command_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["new", "hello-views", "--card", "--dir", str(tmp_path / "hello")])
    out = capsys.readouterr().out
    assert "Created" in out
    assert "uv run mcp-views preview" in out
    with pytest.raises(SystemExit, match="invalid project name"):
        main(["new", "Bad Name"])


# --------------------------------------------------------------------------- skill install


def test_bundled_skill_is_found() -> None:
    skill = bundled_skill_dir()
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: mcp-views\n")
    assert (skill / "references").is_dir()


@pytest.mark.parametrize(("target", "folder"), [("claude", ".claude"), ("agents", ".agents")])
def test_skill_install(tmp_path: Path, target: str, folder: str) -> None:
    installed = install_skill(target=target, directory=tmp_path)  # type: ignore[arg-type]
    assert installed == tmp_path / folder / "skills" / "mcp-views"
    source = bundled_skill_dir()
    copied = sorted(p.relative_to(installed).as_posix() for p in installed.rglob("*") if p.is_file())
    original = sorted(p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file())
    assert copied == original
    with pytest.raises(SkillError, match="already exists"):
        install_skill(target=target, directory=tmp_path)  # type: ignore[arg-type]
    (installed / "stale.md").write_text("old")
    install_skill(target=target, directory=tmp_path, force=True)  # type: ignore[arg-type]
    assert not (installed / "stale.md").exists()


def test_skill_install_errors(tmp_path: Path) -> None:
    with pytest.raises(SkillError, match="directory not found"):
        install_skill(directory=tmp_path / "missing")
    with pytest.raises(SystemExit, match="directory not found"):
        main(["skill", "install", "--dir", str(tmp_path / "missing")])
