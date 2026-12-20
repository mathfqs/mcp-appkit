"""`python -m mcp_views.preview ...` is the same as `mcp-views preview ...`."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from mcp_views.cli import main as cli_main


def main(argv: Sequence[str] | None = None) -> None:
    cli_main(["preview", *(sys.argv[1:] if argv is None else argv)])


if __name__ == "__main__":
    main()
