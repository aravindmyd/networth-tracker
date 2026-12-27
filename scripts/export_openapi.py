#!/usr/bin/env python3
"""Export the FastAPI OpenAPI schema snapshot used by the web client.

Run from anywhere in the repository:

    python scripts/export_openapi.py          # write apps/web/openapi.json
    python scripts/export_openapi.py --check  # fail if the snapshot is stale

The app is imported directly (without starting uvicorn, the database, Redis, or
any optional services) in an isolated working directory with ``WT_*`` variables
removed so a developer ``.env`` cannot influence the committed schema.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / "apps" / "web" / "openapi.json"


def render_openapi(schema: dict[str, Any]) -> str:
    """Return the canonical deterministic representation of an OpenAPI document."""
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def read_snapshot(path: Path) -> str:
    """Read a snapshot without newline normalization so CRLF drift is detected."""
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_snapshot(path: Path, content: str) -> None:
    """Write an LF-only snapshot deterministically on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


def check_snapshot(output: Path) -> int:
    """Compare the committed snapshot with the live FastAPI schema."""
    expected = render_openapi(load_openapi())
    if not output.is_file():
        print(f"OpenAPI snapshot missing: {output}", file=sys.stderr)
        print("Run: npm --prefix apps/web run generate:api", file=sys.stderr)
        return 1
    actual = read_snapshot(output)
    if actual != expected:
        print(f"OpenAPI snapshot is stale: {output}", file=sys.stderr)
        print("Run: npm --prefix apps/web run generate:api", file=sys.stderr)
        return 1
    print(f"OpenAPI snapshot is up to date: {output}")
    return 0


def load_openapi() -> dict[str, Any]:
    """Import the FastAPI app in isolation and return ``app.openapi()``."""
    src_dir = str(REPO_ROOT / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)

    # Keep the generated schema independent of local runtime configuration and avoid
    # writing bytecode alongside source files during schema export.
    sys.dont_write_bytecode = True
    for name in list(os.environ):
        if name.startswith("WT_"):
            del os.environ[name]

    original_cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="wt-openapi-") as temp_dir:
        os.chdir(temp_dir)
        try:
            from wealthtracker.main import app
        finally:
            os.chdir(original_cwd)

    schema = app.openapi()
    if not isinstance(schema, dict):
        raise TypeError("FastAPI app.openapi() did not return a dictionary")
    return schema


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the committed snapshot is up to date without modifying it",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="snapshot path (default: apps/web/openapi.json)",
    )
    args = parser.parse_args()

    output = args.output if args.output.is_absolute() else REPO_ROOT / args.output
    if args.check:
        return check_snapshot(output)

    write_snapshot(output, render_openapi(load_openapi()))
    print(f"Wrote OpenAPI snapshot: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
