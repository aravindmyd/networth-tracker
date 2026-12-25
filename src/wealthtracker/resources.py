"""Locate bundled resources (SPA build, migrations) in source checkouts and wheels."""

from __future__ import annotations

from pathlib import Path

from wealthtracker.config import Settings

_PACKAGE_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def resolve_static_dir(settings: Settings | None = None) -> Path | None:
    """Return the built SPA directory, or ``None`` when no build is available.

    Search order:
    1. ``WT_STATIC_DIR`` (explicit override);
    2. ``wealthtracker/static`` inside an installed wheel;
    3. ``apps/web/dist`` in a source checkout (``just ui-build`` / ``just serve``).
    """
    candidates: list[Path] = []
    override = (settings.static_dir if settings is not None else "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(
        [
            _PACKAGE_DIR / "static",
            _PROJECT_ROOT / "apps" / "web" / "dist",
        ]
    )
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def resolve_migrations_dir() -> Path:
    """Return the Alembic migrations directory (bundled in wheels, repo in checkouts)."""
    candidates = [_PACKAGE_DIR / "migrations", _PROJECT_ROOT / "migrations"]
    for candidate in candidates:
        if (candidate / "env.py").is_file():
            return candidate
    raise FileNotFoundError(
        "Could not locate the Alembic migrations directory. "
        "Reinstall wealth-tracker or run from a source checkout."
    )
