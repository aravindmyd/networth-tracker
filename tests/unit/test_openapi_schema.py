"""Keep the committed web OpenAPI snapshot in sync with the FastAPI app."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPORTER = REPO_ROOT / "scripts" / "export_openapi.py"
SNAPSHOT = REPO_ROOT / "apps" / "web" / "openapi.json"
REGENERATE = "npm --prefix apps/web run generate:api"


def _run_check(*args: str, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(EXPORTER), "--check", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_openapi_snapshot_matches_fastapi_app(tmp_path: Path) -> None:
    # Ambient WT_* variables and a repo/cwd .env must not change either side of the check.
    (tmp_path / ".env").write_text("WT_APP_NAME=Dotenv Override\n", encoding="utf-8")
    env = os.environ.copy()
    env["WT_APP_NAME"] = "Ambient Override"
    result = _run_check(cwd=tmp_path, env=env)
    assert result.returncode == 0, (
        f"{SNAPSHOT} is out of date with FastAPI app.openapi(); run: {REGENERATE}\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )


def test_openapi_check_detects_stale_and_crlf_snapshots(tmp_path: Path) -> None:
    committed = SNAPSHOT.read_bytes()
    stale = tmp_path / "openapi.json"
    # CRLF line endings are byte drift and must not be normalized away by the reader.
    stale.write_bytes(committed.replace(b"\n", b"\r\n"))
    result = _run_check("--output", str(stale), cwd=tmp_path)
    assert result.returncode != 0
    assert "stale" in result.stderr.lower()

    modified = tmp_path / "openapi-modified.json"
    modified.write_bytes(committed.replace(b'"title": "Wealth Tracker"', b'"title": "Drifted App"', 1))
    result = _run_check("--output", str(modified), cwd=tmp_path)
    assert result.returncode != 0
    assert "stale" in result.stderr.lower()


def test_openapi_check_detects_backend_schema_change(tmp_path: Path) -> None:
    # Copy the app/script/snapshot to a temp repo, add a route to the copied backend and
    # verify the check fails instead of only testing snapshot-side mutations.
    temp_repo = tmp_path / "repo"
    shutil.copytree(
        REPO_ROOT / "src",
        temp_repo / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    (temp_repo / "scripts").mkdir()
    shutil.copy2(EXPORTER, temp_repo / "scripts" / "export_openapi.py")
    (temp_repo / "apps" / "web").mkdir(parents=True)
    shutil.copy2(SNAPSHOT, temp_repo / "apps" / "web" / "openapi.json")

    main_py = temp_repo / "src" / "wealthtracker" / "main.py"
    main_py.write_text(
        main_py.read_text(encoding="utf-8")
        + "\n\n@app.get('/__schema_drift_probe', include_in_schema=True)\n"
        + "async def _schema_drift_probe() -> dict[str, bool]:\n"
        + "    return {'ok': True}\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(temp_repo / "scripts" / "export_openapi.py"), "--check"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "stale" in result.stderr.lower()
