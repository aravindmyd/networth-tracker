"""Wealth Tracker command-line entry point.

Installed as ``wealth-tracker``. Subcommands:
- ``serve``: run the FastAPI app (REST + MCP + built SPA) with uvicorn.
- ``migrate``: apply Alembic migrations using the bundled migrations directory.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from wealthtracker.config import Settings
from wealthtracker.resources import resolve_migrations_dir


def _package_version() -> str:
    try:
        return version("wealth-tracker")
    except PackageNotFoundError:  # running from a source tree without installing metadata
        return "0.1.0"


def _migrate(revision: str) -> None:
    from alembic import command
    from alembic.config import Config

    migrations_dir: Path = resolve_migrations_dir()
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.set_main_option("sqlalchemy.url", Settings().database_url)
    command.upgrade(config, revision)


def _serve(host: str, port: int, reload: bool) -> None:
    import uvicorn

    uvicorn.run(
        "wealthtracker.main:app",
        host=host,
        port=port,
        reload=reload,
        proxy_headers=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wealth-tracker", description="Wealth Tracker server CLI")
    parser.add_argument("--version", action="version", version=f"%(prog)s {_package_version()}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve = subparsers.add_parser("serve", help="run the web, API and MCP server")
    serve.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8000, help="bind port (default: 8000)")
    serve.add_argument("--reload", action="store_true", help="reload on source changes (development)")

    migrate = subparsers.add_parser("migrate", help="apply database migrations")
    migrate.add_argument("--revision", default="head", help="target revision (default: head)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        _serve(args.host, args.port, args.reload)
        return 0
    if args.command == "migrate":
        _migrate(args.revision)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
