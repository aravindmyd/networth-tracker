"""Wealth Tracker command-line entry point.

Installed as ``wealth-tracker``. Subcommands:
- ``serve``: run the FastAPI app (REST + MCP + built SPA) with uvicorn.
- ``migrate``: apply Alembic migrations using the bundled migrations directory.
- ``uploads-restore``: safely verify/restore an uploaded-files (images and documents) tar.gz archive.
- ``cleanup-uploads``: remove orphan image/document files not referenced by the database.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import shutil
import sys
import tempfile
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from wealthtracker import __version__
from wealthtracker.config import Settings
from wealthtracker.resources import resolve_migrations_dir


def _package_version() -> str:
    try:
        return version("wealth-tracker")
    except PackageNotFoundError:  # running from a source tree without installing metadata
        return __version__


def _migrate(revision: str) -> None:
    from alembic import command
    from alembic.config import Config

    migrations_dir: Path = resolve_migrations_dir()
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.set_main_option("sqlalchemy.url", Settings().database_url)
    command.upgrade(config, revision)


def _uploads_archive_path(archive: str) -> tuple[Path, bool]:
    if archive == "-":
        fd, temp_name = tempfile.mkstemp(prefix="wt-uploads-", suffix=".tar.gz")
        with os.fdopen(fd, "wb") as handle:
            shutil.copyfileobj(sys.stdin.buffer, handle)
        return Path(temp_name), True
    return Path(archive), False


def _uploads_restore(archive: str, uploads_dir: str | None, verify_only: bool) -> int:
    from wealthtracker.uploads_archive import (
        UploadArchiveError,
        restore_uploads_archive,
        verify_uploads_archive,
    )

    settings = Settings()
    target = uploads_dir or settings.uploads_dir
    path, temporary = _uploads_archive_path(archive)
    try:
        if verify_only:
            count = verify_uploads_archive(path)
            print(f"Uploads archive is valid ({count} file(s)).")
            return 0
        count = restore_uploads_archive(path, target)
        print(f"Restored {count} uploaded file(s) to {target}.")
        return 0
    except (UploadArchiveError, OSError) as exc:
        print(f"Uploads archive error: {exc}", file=sys.stderr)
        return 1
    finally:
        if temporary:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)


def _cleanup_uploads() -> int:
    from wealthtracker.db import init_db, session_factory
    from wealthtracker.services.asset_images import cleanup_orphan_files
    from wealthtracker.services.entity_documents import cleanup_orphan_document_files

    settings = Settings()
    settings.validate_uploads_dir()
    init_db()

    async def run() -> tuple[int, int]:
        async with session_factory()() as session:
            images_removed = await cleanup_orphan_files(
                session, uploads_dir=settings.uploads_dir
            )
            documents_removed = await cleanup_orphan_document_files(
                session, uploads_dir=settings.uploads_dir
            )
            await session.commit()
            return images_removed, documents_removed

    images_removed, documents_removed = asyncio.run(run())
    print(
        f"Removed {images_removed} orphan uploaded image file(s) and "
        f"{documents_removed} orphan document file(s)."
    )
    return 0


def _serve(host: str, port: int, reload: bool) -> None:
    import uvicorn

    from wealthtracker.observability import configure_logging
    from wealthtracker.security import install_access_log_redaction_filter

    configure_logging(Settings())
    install_access_log_redaction_filter()
    uvicorn.run(
        "wealthtracker.main:app",
        host=host,
        port=port,
        reload=reload,
        proxy_headers=True,
        # RequestObservabilityMiddleware emits the structured access log (with request_id);
        # keep our configured formatters/handlers instead of uvicorn's default dictConfig.
        log_config=None,
        access_log=False,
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

    restore = subparsers.add_parser(
        "uploads-restore",
        help="safely verify and restore an uploaded-files tar.gz archive (use - for stdin)",
    )
    restore.add_argument("archive", help="path to the tar.gz archive, or - to read stdin")
    restore.add_argument(
        "--uploads-dir",
        default=None,
        help="target uploads directory (default: WT_UPLOADS_DIR)",
    )
    restore.add_argument(
        "--verify-only",
        action="store_true",
        help="validate archive structure without changing the uploads directory",
    )

    subparsers.add_parser(
        "cleanup-uploads",
        help="remove orphan uploaded image/document files not referenced by the database",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        _serve(args.host, args.port, args.reload)
        return 0
    if args.command == "migrate":
        _migrate(args.revision)
        return 0
    if args.command == "uploads-restore":
        return _uploads_restore(args.archive, args.uploads_dir, args.verify_only)
    if args.command == "cleanup-uploads":
        return _cleanup_uploads()
    return 2


if __name__ == "__main__":
    sys.exit(main())
