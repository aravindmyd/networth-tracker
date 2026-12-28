#!/usr/bin/env python3
"""Bump or validate the Wealth Tracker semantic version across all release files.

Usage:
  python scripts/bump_version.py 1.2.3
  python scripts/bump_version.py --check
  python scripts/bump_version.py --check v1.2.3
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")

PYPROJECT_PATH = ROOT / "pyproject.toml"
INIT_PATH = ROOT / "src" / "wealthtracker" / "__init__.py"
PACKAGE_JSON_PATH = ROOT / "apps" / "web" / "package.json"
PACKAGE_LOCK_PATH = ROOT / "apps" / "web" / "package-lock.json"
OPENAPI_PATH = ROOT / "apps" / "web" / "openapi.json"


def _normalize(raw: str) -> str:
    value = raw.strip()
    if value.startswith("v"):
        value = value[1:]
    if not SEMVER_RE.match(value):
        raise SystemExit(f"Invalid semantic version: {raw!r} (expected X.Y.Z or vX.Y.Z)")
    return value


def _read_versions() -> dict[str, str]:
    pyproject = PYPROJECT_PATH.read_text(encoding="utf-8")
    init_py = INIT_PATH.read_text(encoding="utf-8")
    pkg = json.loads(PACKAGE_JSON_PATH.read_text(encoding="utf-8"))
    lock = json.loads(PACKAGE_LOCK_PATH.read_text(encoding="utf-8"))
    openapi = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))

    m_proj = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M)
    m_init = re.search(r'^__version__\s*=\s*"([^"]+)"', init_py, re.M)
    if not m_proj or not m_init:
        raise SystemExit("Could not locate version in pyproject.toml or __init__.py")

    return {
        "pyproject.toml": m_proj.group(1),
        "src/wealthtracker/__init__.py": m_init.group(1),
        "apps/web/package.json": str(pkg["version"]),
        "apps/web/package-lock.json": str(lock["version"]),
        'apps/web/package-lock.json[packages.""]': str(lock["packages"][""]["version"]),
        "apps/web/openapi.json": str(openapi["info"]["version"]),
    }


def _bump(new_version: str) -> None:
    pyproject = PYPROJECT_PATH.read_text(encoding="utf-8")
    PYPROJECT_PATH.write_text(
        re.sub(r'^(version\s*=\s*)"[^"]+"', rf'\1"{new_version}"', pyproject, count=1, flags=re.M),
        encoding="utf-8",
    )

    init_py = INIT_PATH.read_text(encoding="utf-8")
    INIT_PATH.write_text(
        re.sub(r'^(__version__\s*=\s*)"[^"]+"', rf'\1"{new_version}"', init_py, count=1, flags=re.M),
        encoding="utf-8",
    )

    for path, updater in (
        (PACKAGE_JSON_PATH, lambda data: data.__setitem__("version", new_version)),
        (
            PACKAGE_LOCK_PATH,
            lambda data: (
                data.__setitem__("version", new_version),
                data["packages"][""].__setitem__("version", new_version),
            ),
        ),
        (OPENAPI_PATH, lambda data: data["info"].__setitem__("version", new_version)),
    ):
        text = path.read_text(encoding="utf-8")
        if path == OPENAPI_PATH:
            # Preserve exact float formatting emitted by FastAPI (e.g. 12.0, 0.0).
            updated = re.sub(
                r'("info"\s*:\s*\{[^{}]*?"version"\s*:\s*)"[^"]+"',
                rf'\1"{new_version}"',
                text,
                count=1,
                flags=re.S,
            )
            if updated == text:
                raise SystemExit(f"Could not update info.version in {path}")
            path.write_text(updated, encoding="utf-8")
        else:
            data = json.loads(text)
            updater(data)
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    print(f"Updated version to {new_version} across all release files.")


def _check(expected_raw: str | None) -> None:
    versions = _read_versions()
    unique = set(versions.values())
    if len(unique) != 1:
        print("Version mismatch across release files:", file=sys.stderr)
        for label, value in versions.items():
            print(f"  {label}: {value}", file=sys.stderr)
        raise SystemExit(1)

    current = next(iter(unique))
    if expected_raw is not None:
        expected = _normalize(expected_raw)
        if current != expected:
            print(
                f"Version mismatch: release files are {current}, expected {expected}.",
                file=sys.stderr,
            )
            raise SystemExit(1)

    print(f"Versions OK: {current}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify all release files share the same version (and match the optional argument).",
    )
    parser.add_argument("version", nargs="?", help="Semantic version (X.Y.Z or vX.Y.Z).")
    args = parser.parse_args()

    if args.check:
        _check(args.version)
        return
    if not args.version:
        parser.error("Provide a version (e.g. 1.0.0) or pass --check.")
    _bump(_normalize(args.version))


if __name__ == "__main__":
    main()
