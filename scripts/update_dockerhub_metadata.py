#!/usr/bin/env python3
"""Sync the Docker Hub repository description and full description from repo files.

Uses only Python's standard library. Credentials come from DOCKERHUB_USERNAME and
DOCKERHUB_TOKEN; neither value is ever logged. Run ``--dry-run`` to validate the local
metadata files without making network requests.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_NAMESPACE = "aravindmdy"
DEFAULT_REPOSITORY = "wealth-tracker"
API_BASE = "https://hub.docker.com/v2"
DEFAULT_SHORT_FILE = Path(__file__).resolve().parents[1] / "docs" / "DOCKERHUB_SHORT_DESCRIPTION.txt"
DEFAULT_FULL_FILE = Path(__file__).resolve().parents[1] / "docs" / "DOCKERHUB.md"
SHORT_DESCRIPTION_MAX = 100
FULL_DESCRIPTION_MAX = 25_000
USER_AGENT = "wealth-tracker-dockerhub-metadata/1.0"
NAME_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"


class MetadataError(Exception):
    """Invalid local metadata or a Docker Hub API failure (never includes credentials)."""


def load_metadata(short_path: str | Path, full_path: str | Path) -> tuple[str, str]:
    """Read and validate the short and full descriptions."""
    try:
        short = Path(short_path).read_text(encoding="utf-8").strip()
        full = Path(full_path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise MetadataError(f"could not read Docker Hub metadata file: {exc}") from exc
    if not short:
        raise MetadataError("Docker Hub short description is empty")
    if "\n" in short or "\r" in short:
        raise MetadataError("Docker Hub short description must be a single line")
    if len(short) > SHORT_DESCRIPTION_MAX:
        raise MetadataError(
            f"Docker Hub short description is too long (max {SHORT_DESCRIPTION_MAX} characters)"
        )
    if not full:
        raise MetadataError("Docker Hub full description is empty")
    full_payload = full + "\n"
    if len(full_payload) > FULL_DESCRIPTION_MAX:
        raise MetadataError(
            f"Docker Hub full description is too long (max {FULL_DESCRIPTION_MAX} characters)"
        )
    return short, full_payload


def build_payload(short: str, full: str) -> dict[str, str]:
    return {"description": short, "full_description": full}


def _error_detail(exc: urllib.error.HTTPError) -> str:
    """Return a short, token-free error message from a Docker Hub error response."""
    try:
        try:
            raw = exc.read(2048)
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except (OSError, ValueError, TypeError):
            return ""
        if isinstance(data, dict):
            for key in ("message", "detail", "error"):
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()[:200]
        return ""
    finally:
        with contextlib.suppress(Exception):
            exc.close()


def request_json(
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    token: str | None = None,
    timeout: float = 30.0,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    data: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = _error_detail(exc)
        suffix = f": {detail}" if detail else ""
        raise MetadataError(f"Docker Hub API {method} failed with HTTP {exc.code}{suffix}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise MetadataError(f"Docker Hub API {method} failed: {type(exc).__name__}") from None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise MetadataError(f"Docker Hub API {method} returned invalid JSON") from None
    if not isinstance(parsed, dict):
        raise MetadataError(f"Docker Hub API {method} returned an unexpected payload")
    return parsed


def login(username: str, token: str, *, timeout: float = 30.0, opener: Callable[..., Any] | None = None) -> str:
    data = request_json(
        "POST",
        f"{API_BASE}/users/login",
        payload={"username": username, "password": token},
        timeout=timeout,
        opener=opener,
    )
    jwt = data.get("token")
    if not isinstance(jwt, str) or not jwt:
        raise MetadataError("Docker Hub login response did not include a token")
    return jwt


def update_repository(
    namespace: str,
    repository: str,
    payload: dict[str, str],
    jwt: str,
    *,
    timeout: float = 30.0,
    opener: Callable[..., Any] | None = None,
) -> None:
    url = (
        f"{API_BASE}/repositories/{urllib.parse.quote(namespace, safe='')}/"
        f"{urllib.parse.quote(repository, safe='')}/"
    )
    request_json("PATCH", url, payload=payload, token=jwt, timeout=timeout, opener=opener)


def _valid_name(value: str, label: str) -> str:
    import re

    if not re.fullmatch(NAME_PATTERN, value):
        raise MetadataError(f"invalid Docker Hub {label}")
    return value


def main(
    argv: list[str] | None = None,
    *,
    environ: dict[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--short-file", type=Path, default=DEFAULT_SHORT_FILE)
    parser.add_argument("--full-file", type=Path, default=DEFAULT_FULL_FILE)
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    parser.add_argument("--repository", default=DEFAULT_REPOSITORY)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        namespace = _valid_name(args.namespace, "namespace")
        repository = _valid_name(args.repository, "repository")
        short, full = load_metadata(args.short_file, args.full_file)
        payload = build_payload(short, full)
        if args.dry_run:
            print(
                f"Would update Docker Hub repository {namespace}/{repository} metadata "
                f"({len(short)}-char description, {len(full)}-char full description)."
            )
            return 0
        username = env.get("DOCKERHUB_USERNAME", "").strip()
        token = env.get("DOCKERHUB_TOKEN", "").strip()
        if not username or not token:
            raise MetadataError(
                "DOCKERHUB_USERNAME and DOCKERHUB_TOKEN must both be set"
            )
        jwt = login(username, token, opener=opener)
        update_repository(namespace, repository, payload, jwt, opener=opener)
    except MetadataError as exc:
        print(f"Docker Hub metadata update failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Updated Docker Hub repository {namespace}/{repository} metadata "
        f"({len(short)}-char description, {len(full)}-char full description)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
