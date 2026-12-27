"""Docker Hub metadata files and sync script checks (no live network)."""

from __future__ import annotations

import importlib.util
import json
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PROJECT_ROOT / "scripts" / "update_dockerhub_metadata.py"


def _module():
    spec = importlib.util.spec_from_file_location("update_dockerhub_metadata", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Response:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def test_dockerhub_metadata_files_are_present_and_valid():
    module = _module()
    short, full = module.load_metadata(
        PROJECT_ROOT / "docs" / "DOCKERHUB_SHORT_DESCRIPTION.txt",
        PROJECT_ROOT / "docs" / "DOCKERHUB.md",
    )
    assert 1 <= len(short) <= module.SHORT_DESCRIPTION_MAX
    assert "\n" not in short
    assert len(full) <= module.FULL_DESCRIPTION_MAX
    assert "Wealth Tracker" in full
    assert "## Image tags" in full
    for tag in ("`latest`", "`X.Y.Z`", "`X.Y`", "`main`", "`sha-<short>`"):
        assert tag in full, tag
    assert "linux/amd64" in full
    assert "https://github.com/aravindmyd/networth-tracker" in full


def test_dockerhub_metadata_sync_logs_in_and_patches_without_leaking_credentials(
    tmp_path, capsys
):
    module = _module()
    short = tmp_path / "short.txt"
    full = tmp_path / "full.md"
    short.write_text("Short description", encoding="utf-8")
    full.write_text("# Full description\n\nBody\n", encoding="utf-8")
    calls = []

    def fake_urlopen(request, timeout=30):
        body = request.data.decode("utf-8") if request.data else ""
        calls.append((request.get_method(), request.full_url, dict(request.header_items()), body))
        if request.full_url.endswith("/users/login"):
            return _Response({"token": "jwt-secret-value"})
        return _Response({"name": "wealth-tracker"})

    code = module.main(
        [
            "--short-file",
            str(short),
            "--full-file",
            str(full),
            "--namespace",
            "aravindmdy",
            "--repository",
            "wealth-tracker",
        ],
        environ={"DOCKERHUB_USERNAME": "aravindmdy", "DOCKERHUB_TOKEN": "pat-secret-value"},
        opener=fake_urlopen,
    )
    assert code == 0
    assert len(calls) == 2
    method, url, headers, body = calls[0]
    assert (method, url) == ("POST", "https://hub.docker.com/v2/users/login")
    assert json.loads(body) == {"username": "aravindmdy", "password": "pat-secret-value"}
    method, url, headers, body = calls[1]
    assert method == "PATCH"
    assert url == "https://hub.docker.com/v2/repositories/aravindmdy/wealth-tracker/"
    assert headers.get("Authorization") == "Bearer jwt-secret-value"
    assert json.loads(body) == {
        "description": "Short description",
        "full_description": "# Full description\n\nBody\n",
    }
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "Updated Docker Hub repository aravindmdy/wealth-tracker metadata" in captured.out
    for secret in ("pat-secret-value", "jwt-secret-value", "DOCKERHUB_TOKEN"):
        assert secret not in output


def test_dockerhub_metadata_dry_run_and_validation_do_not_call_network(tmp_path, capsys):
    module = _module()
    short = tmp_path / "short.txt"
    full = tmp_path / "full.md"
    short.write_text("Short description", encoding="utf-8")
    full.write_text("# Full description\n", encoding="utf-8")

    def fail_urlopen(*args, **kwargs):
        raise AssertionError("network must not be called")

    assert (
        module.main(
            ["--short-file", str(short), "--full-file", str(full), "--dry-run"],
            environ={},
            opener=fail_urlopen,
        )
        == 0
    )
    assert "Would update Docker Hub repository aravindmdy/wealth-tracker metadata" in capsys.readouterr().out

    # Missing credentials fails before network access.
    assert (
        module.main(
            ["--short-file", str(short), "--full-file", str(full)],
            environ={},
            opener=fail_urlopen,
        )
        == 1
    )

    # Description length/single-line validation fails before network access.
    short.write_text("x" * 101, encoding="utf-8")
    assert (
        module.main(
            ["--short-file", str(short), "--full-file", str(full)],
            environ={"DOCKERHUB_USERNAME": "u", "DOCKERHUB_TOKEN": "t"},
            opener=fail_urlopen,
        )
        == 1
    )
    short.write_text("two\nlines", encoding="utf-8")
    assert (
        module.main(
            ["--short-file", str(short), "--full-file", str(full)],
            environ={"DOCKERHUB_USERNAME": "u", "DOCKERHUB_TOKEN": "t"},
            opener=fail_urlopen,
        )
        == 1
    )
    short.write_text("ok", encoding="utf-8")
    full.write_text("y" * 25_001, encoding="utf-8")
    assert (
        module.main(
            ["--short-file", str(short), "--full-file", str(full)],
            environ={"DOCKERHUB_USERNAME": "u", "DOCKERHUB_TOKEN": "t"},
            opener=fail_urlopen,
        )
        == 1
    )
    capsys.readouterr()


def test_dockerhub_metadata_http_errors_are_sanitized(capsys):
    module = _module()
    error = urllib.error.HTTPError(
        "https://hub.docker.com/v2/users/login",
        401,
        "Unauthorized",
        {},
        BytesIO(b'{"message": "invalid credentials"}'),
    )

    def fail_urlopen(request, timeout=30):
        raise error

    with pytest.raises(module.MetadataError) as exc_info:
        module.login("aravindmdy", "pat-secret-value", opener=fail_urlopen)
    message = str(exc_info.value)
    assert "HTTP 401" in message
    assert "pat-secret-value" not in message


def test_dockerhub_metadata_full_description_boundary_and_file_validation(tmp_path):
    module = _module()
    short = tmp_path / "short.txt"
    full = tmp_path / "full.md"
    short.write_text("Short description", encoding="utf-8")

    full.write_text("x" * (module.FULL_DESCRIPTION_MAX - 1), encoding="utf-8")
    _, payload = module.load_metadata(short, full)
    assert len(payload) == module.FULL_DESCRIPTION_MAX
    assert payload.endswith("\n")

    full.write_text("x" * module.FULL_DESCRIPTION_MAX, encoding="utf-8")
    with pytest.raises(module.MetadataError):
        module.load_metadata(short, full)

    full.write_bytes(b"\xff\xfeinvalid")
    with pytest.raises(module.MetadataError):
        module.load_metadata(short, full)

    with pytest.raises(module.MetadataError):
        module.load_metadata(tmp_path / "missing.txt", tmp_path / "full.md")
    with pytest.raises(module.MetadataError):
        module.load_metadata(short, tmp_path / "missing-full.md")


def test_dockerhub_metadata_invalid_names_and_api_response_shapes(tmp_path, capsys):
    module = _module()
    short = tmp_path / "short.txt"
    full = tmp_path / "full.md"
    short.write_text("Short description", encoding="utf-8")
    full.write_text("# Full description\n", encoding="utf-8")
    calls = []

    def fake_urlopen(request, timeout=30):
        calls.append((request.get_method(), request.full_url))
        if request.full_url.endswith("/users/login"):
            return _Response({"unexpected": "shape"})
        return _Response({"ok": True})

    base_args = ["--short-file", str(short), "--full-file", str(full)]
    assert module.main([*base_args, "--namespace", "Bad Name"], environ={}) == 1
    assert module.main([*base_args, "--repository", "../escape"], environ={}) == 1
    assert calls == []

    assert (
        module.main(
            base_args,
            environ={"DOCKERHUB_USERNAME": "aravindmdy", "DOCKERHUB_TOKEN": "pat"},
            opener=fake_urlopen,
        )
        == 1
    )
    assert len(calls) == 1

    class BadResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"not json"

    def bad_json_urlopen(request, timeout=30):
        calls.append((request.get_method(), request.full_url))
        if request.full_url.endswith("/users/login"):
            return _Response({"token": "jwt"})
        return BadResponse()

    calls.clear()
    assert (
        module.main(
            base_args,
            environ={"DOCKERHUB_USERNAME": "aravindmdy", "DOCKERHUB_TOKEN": "pat"},
            opener=bad_json_urlopen,
        )
        == 1
    )
    assert len(calls) == 2
    captured = capsys.readouterr()
    assert "pat" not in captured.out + captured.err
    assert "jwt" not in captured.out + captured.err
