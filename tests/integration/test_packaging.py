"""Packaging, CLI and resource-discovery tests."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

from wealthtracker import cli, resources
from wealthtracker.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_env_example_is_a_valid_development_config():
    settings = Settings(_env_file=PROJECT_ROOT / ".env.example")
    assert settings.environment == "development"
    assert settings.force_https is None
    assert settings.enforce_https is False
    assert settings.cookies_secure is False
    assert settings.stale_valuation_days == 45


def test_blank_force_https_uses_environment_default():
    assert Settings(environment="development", force_https="").enforce_https is False
    assert Settings(environment="production", force_https="").enforce_https is True
    assert Settings(environment="production", force_https=False).enforce_https is False
    assert Settings(environment="development", force_https=True).enforce_https is True


def test_resolve_static_dir_precedence(tmp_path, monkeypatch):
    package_dir = tmp_path / "package"
    project_dir = tmp_path / "project"
    static_build = project_dir / "apps" / "web" / "dist"
    package_build = package_dir / "static"
    override = tmp_path / "custom-build"
    for directory in (static_build, package_build, override):
        directory.mkdir(parents=True)
        (directory / "index.html").write_text("<!doctype html><title>test</title>", encoding="utf-8")

    monkeypatch.setattr(resources, "_PACKAGE_DIR", package_dir)
    monkeypatch.setattr(resources, "_PROJECT_ROOT", project_dir)

    # Repo build is used when no wheel/override exists.
    monkeypatch.setattr(resources, "_PACKAGE_DIR", tmp_path / "missing-package")
    assert resources.resolve_static_dir() == static_build

    # Bundled wheel build wins over the repo build.
    monkeypatch.setattr(resources, "_PACKAGE_DIR", package_dir)
    assert resources.resolve_static_dir() == package_build

    # Explicit WT_STATIC_DIR override wins over both.
    assert resources.resolve_static_dir(Settings(static_dir=str(override))) == override

    # No build anywhere -> None (app runs API/MCP only).
    empty_project = tmp_path / "empty-project"
    empty_package = tmp_path / "empty-package"
    empty_project.mkdir()
    empty_package.mkdir()
    monkeypatch.setattr(resources, "_PROJECT_ROOT", empty_project)
    monkeypatch.setattr(resources, "_PACKAGE_DIR", empty_package)
    assert resources.resolve_static_dir() is None


def test_resolve_migrations_dir_points_at_migrations():
    migrations = resources.resolve_migrations_dir()
    assert (migrations / "env.py").is_file()
    assert list((migrations / "versions").glob("*.py"))


def test_cli_migrate_creates_schema_on_sqlite(tmp_path, monkeypatch):
    db_path = tmp_path / "cli-migrate.db"
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    assert cli.main(["migrate"]) == 0
    with sqlite3.connect(db_path) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert {"households", "users", "assets", "loans", "alembic_version"} <= tables
    assert revision is not None


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value
    return values


def test_home_lab_install_assets_are_present():
    root = PROJECT_ROOT
    installer = root / "install.sh"
    assert installer.is_file()
    assert installer.stat().st_mode & 0o111
    # The installer is POSIX-compatible under bash; verify syntax with the system sh.
    subprocess.run(["sh", "-n", str(installer)], check=True)
    installer_text = installer.read_text(encoding="utf-8")
    for needle in ("/opt/wealth-tracker", "WT_HTTPS_PORT", "WT_SECRET_KEY", "docker compose"):
        assert needle in installer_text

    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${WT_IMAGE:-aravindmdy/wealth-tracker}:${WT_VERSION:-latest}" in compose
    assert "WT_HTTPS_PORT:-8443" in compose
    assert "caddy reverse-proxy" in compose
    assert (root / "docker-compose.build.yml").is_file()
    assert (root / "docker-compose.development.yml").is_file()
    publish = (root / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    assert "ghcr.io" in publish and "packages: write" in publish
    assert "aravindmdy/wealth-tracker" in publish


def test_bootstrap_script_generates_secrets_and_preserves_existing(tmp_path):
    env_file = tmp_path / ".env"
    env = {**os.environ, "ENV_FILE": str(env_file)}
    script = PROJECT_ROOT / "scripts" / "bootstrap.sh"
    assert "umask 077" in script.read_text(encoding="utf-8")

    first = subprocess.run(
        ["sh", str(script)], env=env, capture_output=True, text=True, check=True
    )
    assert "Created" in first.stdout
    assert env_file.stat().st_mode & 0o777 == 0o600
    values = _parse_env_file(env_file)
    assert len(values["WT_SECRET_KEY"]) == 64
    assert len(values["POSTGRES_PASSWORD"]) == 36
    assert len(values["WT_MCP_AUTH_TOKEN"]) == 64
    assert values["WT_PUBLIC_BASE_URL"] == "https://localhost:8443"
    assert values["WT_IMAGE"] == "aravindmdy/wealth-tracker"
    assert values["WT_VERSION"] == "latest"
    assert values["WT_DATABASE_URL"] == (
        f"postgresql+asyncpg://wealth:{values['POSTGRES_PASSWORD']}@localhost:5432/wealthtracker"
    )

    original = env_file.read_text(encoding="utf-8")
    second = subprocess.run(
        ["sh", str(script)], env=env, capture_output=True, text=True, check=True
    )
    assert "Using existing" in second.stdout
    assert env_file.read_text(encoding="utf-8") == original


def test_pwa_public_assets_are_present_and_sdist_includes_them():
    web = PROJECT_ROOT / "apps" / "web"
    public = web / "public"
    required = [
        "manifest.webmanifest",
        "sw.js",
        "offline.html",
        "icons/icon.svg",
        "icons/icon-192.png",
        "icons/icon-512.png",
        "icons/icon-maskable-512.png",
        "icons/apple-touch-icon.png",
        "icons/favicon-32.png",
    ]
    for relative in required:
        assert (public / relative).is_file(), relative

    manifest = json.loads((public / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["name"] == "Wealth Tracker"
    assert manifest["short_name"]
    assert manifest["description"]
    assert manifest["start_url"] == "./"
    assert manifest["scope"] == "./"
    assert manifest["display"] == "standalone"
    assert manifest["background_color"].startswith("#")
    assert manifest["theme_color"].startswith("#")
    purposes = {icon["purpose"] for icon in manifest["icons"]}
    assert {"any", "maskable"} <= purposes
    for icon in manifest["icons"]:
        assert (public / icon["src"]).is_file(), icon["src"]

    index = (web / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest"' in index
    assert "%BASE_URL%manifest.webmanifest" in index
    assert "apple-touch-icon" in index

    pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"/apps/web/public"' in pyproject
    assert '"/apps/web/scripts"' in pyproject
    assert '"/apps/web/e2e"' in pyproject
    assert '"/apps/web/playwright.config.ts"' in pyproject
    assert '"/apps/web/tsconfig.e2e.json"' in pyproject
    sdist_start = pyproject.index("[tool.hatch.build.targets.sdist]")
    exclude_start = pyproject.index("exclude = [", sdist_start)
    exclude_end = pyproject.index("]", exclude_start)
    sdist_excludes = pyproject[exclude_start:exclude_end]
    for path in (
        "/apps/web/e2e/.auth",
        "/apps/web/playwright-report",
        "/apps/web/test-results",
        "/apps/web/blob-report",
    ):
        assert f'"{path}"' in sdist_excludes, path
    web_gitignore = (web / ".gitignore").read_text(encoding="utf-8")
    for entry in ("e2e/.auth/", "playwright-report/", "test-results/", "blob-report/"):
        assert entry in web_gitignore, entry
    package = json.loads((web / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["test:e2e"] == "node scripts/run-e2e.mjs"
    assert "tsc -p tsconfig.e2e.json" in package["scripts"]["typecheck"]
    assert "tsc -p tsconfig.e2e.json" in package["scripts"]["typecheck:e2e"]
    hatch = (PROJECT_ROOT / "hatch_build.py").read_text(encoding="utf-8")
    assert "wealthtracker/static" in hatch

    sw_source = (public / "sw.js").read_text(encoding="utf-8")
    assert "__WT_BUILD_VERSION__" in sw_source
    stamp_script = web / "scripts" / "stamp-service-worker.mjs"
    assert stamp_script.is_file()
    package = json.loads((web / "package.json").read_text(encoding="utf-8"))
    assert "stamp-service-worker.mjs" in package["scripts"]["build"]
    assert package["engines"]["node"].startswith(">=22")
    assert package["scripts"]["test:sw"].startswith("node --test")
    assert "--experimental-strip-types" not in package["scripts"]["test:sw"]

    # When a local build exists, verify the build stamped the SW placeholder and caches.
    built_sw = web / "dist" / "sw.js"
    if built_sw.is_file():
        built = built_sw.read_text(encoding="utf-8")
        assert "__WT_BUILD_VERSION__" not in built
        assert re.search(r"const CACHE_VERSION = '[0-9a-f]{16}';", built)
