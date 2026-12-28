"""Docker Hub + GHCR publishing, Compose defaults and installer checks (no Docker daemon)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
DOCKER_HUB_IMAGE = "aravindmdy/wealth-tracker"
GHCR_IMAGE = "ghcr.io/aravindmyd/networth-tracker"
GATE_GUARD = "steps.gate.outputs.enabled == 'true'"
SECRET_ENV = {
    "DOCKERHUB_USERNAME": "${{ secrets.DOCKERHUB_USERNAME || vars.DOCKERHUB_USERNAME }}",
    "DOCKERHUB_TOKEN": "${{ secrets.DOCKERHUB_TOKEN }}",
}
# Tag matrix: main push -> main + sha-*; stable vX.Y.Z tag -> latest, X.Y.Z, X.Y, sha-*;
# prerelease vX.Y.Z-rc1 tag -> X.Y.Z-rc1 + sha-* (never latest/X.Y); non-semver vfoo -> sha-*.
IMAGE_TAG_RULES = [
    # {{version}} must stay first so metadata-action's outputs.version/labels keep X.Y.Z
    # on release images (pattern=latest later only adds the moving latest alias).
    "type=semver,pattern={{version}}",
    "type=semver,pattern={{major}}.{{minor}},enable=${{ !contains(github.ref_name, '-') }}",
    "type=semver,pattern=latest,enable=${{ !contains(github.ref_name, '-') }}",
    "type=raw,value=main,enable={{is_default_branch}}",
    "type=sha",
]


def _yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path
    return data


def _push_trigger(workflow: dict) -> dict:
    # PyYAML implements YAML 1.1, where the unquoted `on:` key parses as boolean True.
    trigger = workflow.get("on", workflow.get(True))
    assert isinstance(trigger, dict)
    return trigger["push"]


def _steps(job: dict) -> list[dict]:
    steps = job.get("steps")
    assert isinstance(steps, list)
    return steps


def _action(steps: list[dict], action: str) -> dict:
    matches = [step for step in steps if str(step.get("uses", "")).startswith(f"{action}@")]
    assert len(matches) == 1, (action, matches)
    return matches[0]


def _metadata_rules(step: dict) -> tuple[list[str], list[str]]:
    flavor = [line.strip() for line in step["with"].get("flavor", "").splitlines() if line.strip()]
    tags = [line.strip() for line in step["with"]["tags"].splitlines() if line.strip()]
    return flavor, tags


def _resolve_image(template: str, env: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        value = env.get(match.group(1), "")
        return value if value else match.group(2)

    return re.sub(r"\$\{([A-Z0-9_]+):-([^}]*)\}", replace, template)


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value
    return values


def test_publish_workflow_publishes_ghcr_and_docker_hub_independently():
    workflow_path = WORKFLOWS / "publish.yml"
    raw = workflow_path.read_text(encoding="utf-8")
    workflow = _yaml(workflow_path)
    push = _push_trigger(workflow)
    assert push["branches"] == ["main"]
    assert push["tags"] == ["v*"]
    # Publishing runs must not cancel each other mid-flight and leave partial registry state.
    assert workflow["concurrency"] == {
        "group": "publish-${{ github.ref }}",
        "cancel-in-progress": False,
    }
    # The workflow default is read-only; only the GHCR job receives packages: write.
    assert workflow["permissions"] == {"contents": "read"}

    jobs = workflow["jobs"]
    assert set(jobs) == {"publish-ghcr", "publish-dockerhub"}
    ghcr = jobs["publish-ghcr"]
    dockerhub = jobs["publish-dockerhub"]
    assert "needs" not in ghcr and "needs" not in dockerhub
    assert ghcr["permissions"] == {"contents": "read", "packages": "write"}
    assert dockerhub["permissions"] == {"contents": "read"}
    assert ghcr["timeout-minutes"] == 30
    assert dockerhub["timeout-minutes"] == 30

    # Existing GHCR publishing is retained, including its token-based login and tags.
    ghcr_steps = _steps(ghcr)
    ghcr_login = _action(ghcr_steps, "docker/login-action")
    assert ghcr_login["with"]["registry"] == "ghcr.io"
    assert ghcr_login["with"]["username"] == "${{ github.actor }}"
    assert ghcr_login["with"]["password"] == "${{ secrets.GITHUB_TOKEN }}"
    ghcr_meta = _action(ghcr_steps, "docker/metadata-action")
    assert ghcr_meta["with"]["images"] == "ghcr.io/${{ github.repository }}"
    ghcr_flavor, ghcr_tags = _metadata_rules(ghcr_meta)
    assert ghcr_flavor == ["latest=false"]
    assert ghcr_tags == IMAGE_TAG_RULES
    ghcr_build = _action(ghcr_steps, "docker/build-push-action")
    assert ghcr_build["with"]["push"] is True
    assert ghcr_build["with"]["platforms"] == "linux/amd64,linux/arm64"
    assert ghcr_build["with"]["tags"] == "${{ steps.meta.outputs.tags }}"
    assert ghcr_build["with"]["labels"] == "${{ steps.meta.outputs.labels }}"

    # Docker Hub has no job-level credential env; only dedicated steps see credentials.
    assert "env" not in dockerhub
    assert "if" not in dockerhub
    dockerhub_steps = _steps(dockerhub)
    assert len(dockerhub_steps) == 8
    gate = dockerhub_steps[0]
    assert gate["name"] == "Check Docker Hub credentials"
    assert gate["id"] == "gate"
    assert "if" not in gate  # always runs so skipped publishes still write a summary
    assert gate["env"] == SECRET_ENV
    gate_run = gate["run"]
    assert "GITHUB_OUTPUT" in gate_run
    assert "enabled=true" in gate_run and "enabled=false" in gate_run
    assert "GITHUB_STEP_SUMMARY" in gate_run
    assert "Docker Hub publishing skipped" in gate_run

    for step in dockerhub_steps[1:]:
        assert step["if"] == GATE_GUARD, step
    env_steps = [step for step in dockerhub_steps if "env" in step]
    assert [step["name"] for step in env_steps] == [
        "Check Docker Hub credentials",
        "Log in to Docker Hub",
        "Sync Docker Hub repository metadata",
    ]
    for step in env_steps:
        assert step["env"] == SECRET_ENV
    # Username may come from a secret or variable; the token must be a secret.
    # Each reference appears only in the gate, login and metadata-sync step env.
    assert raw.count("secrets.DOCKERHUB_USERNAME") == 3
    assert raw.count("vars.DOCKERHUB_USERNAME") == 3
    assert raw.count("secrets.DOCKERHUB_TOKEN") == 3

    # Secrets are not allowed in `if:` expressions and action pins use full commit SHAs.
    for job in jobs.values():
        for step in _steps(job):
            assert "secrets." not in str(step.get("if", "")), step
            if "uses" in step:
                assert re.fullmatch(r"[^\s]+@[0-9a-f]{40}", str(step["uses"])), step["uses"]

    checkout = _action(dockerhub_steps, "actions/checkout")
    assert checkout["if"] == GATE_GUARD
    assert checkout["with"]["persist-credentials"] is False
    assert _action(dockerhub_steps, "docker/setup-buildx-action")["if"] == GATE_GUARD

    login = _action(dockerhub_steps, "docker/login-action")
    assert login["if"] == GATE_GUARD
    assert login["with"] == {
        "registry": "docker.io",
        "username": "${{ env.DOCKERHUB_USERNAME }}",
        "password": "${{ env.DOCKERHUB_TOKEN }}",
    }

    meta = _action(dockerhub_steps, "docker/metadata-action")
    assert meta["if"] == GATE_GUARD
    assert meta["with"]["images"] == DOCKER_HUB_IMAGE
    meta_flavor, meta_tags = _metadata_rules(meta)
    assert meta_flavor == ["latest=false"]
    assert meta_tags == IMAGE_TAG_RULES
    for label in (
        "org.opencontainers.image.title=Wealth Tracker",
        "org.opencontainers.image.source=https://github.com/aravindmyd/networth-tracker",
        "org.opencontainers.image.url=https://hub.docker.com/r/aravindmdy/wealth-tracker",
        "org.opencontainers.image.documentation=https://github.com/aravindmyd/networth-tracker#readme",
        "org.opencontainers.image.licenses=MIT",
    ):
        assert label in meta["with"]["labels"]

    build = _action(dockerhub_steps, "docker/build-push-action")
    assert build["if"] == GATE_GUARD
    assert build["with"]["context"] == "."
    assert build["with"]["platforms"] == "linux/amd64,linux/arm64"
    assert build["with"]["push"] is True
    assert build["with"]["tags"] == "${{ steps.meta.outputs.tags }}"
    assert build["with"]["labels"] == "${{ steps.meta.outputs.labels }}"
    annotations = build["with"]["annotations"]
    assert "org.opencontainers.image.version=${{ steps.meta.outputs.version }}" in annotations
    assert "org.opencontainers.image.documentation=https://github.com/aravindmyd/networth-tracker#readme" in annotations
    assert "org.opencontainers.image.revision=${{ github.sha }}" in annotations
    assert "scope=publish-dockerhub" in build["with"]["cache-from"]
    assert "scope=publish-dockerhub" in build["with"]["cache-to"]

    metadata_index = next(
        index
        for index, step in enumerate(dockerhub_steps)
        if step["name"] == "Sync Docker Hub repository metadata"
    )
    build_index = dockerhub_steps.index(build)
    assert metadata_index > build_index
    metadata_step = dockerhub_steps[metadata_index]
    assert metadata_step["if"] == GATE_GUARD
    assert metadata_step["env"] == SECRET_ENV
    assert metadata_step["run"] == (
        "python3 scripts/update_dockerhub_metadata.py "
        "--namespace aravindmdy --repository wealth-tracker"
    )
    assert "secrets." not in metadata_step["run"]


def test_compose_defaults_to_docker_hub_and_supports_ghcr_override():
    compose = _yaml(PROJECT_ROOT / "docker-compose.yml")
    app = compose["services"]["app"]
    image = app["image"]
    assert image == "${WT_IMAGE:-aravindmdy/wealth-tracker}:${WT_VERSION:-latest}"
    assert "WT_IMAGE" not in app["environment"]
    assert "WT_VERSION" not in app["environment"]

    assert _resolve_image(image, {}) == "aravindmdy/wealth-tracker:latest"
    assert _resolve_image(image, {"WT_VERSION": "0.1.0"}) == "aravindmdy/wealth-tracker:0.1.0"
    assert _resolve_image(image, {"WT_IMAGE": GHCR_IMAGE}) == f"{GHCR_IMAGE}:latest"
    assert _resolve_image(image, {"WT_IMAGE": GHCR_IMAGE, "WT_VERSION": "0.1.0"}) == f"{GHCR_IMAGE}:0.1.0"

    build = _yaml(PROJECT_ROOT / "docker-compose.build.yml")
    build_app = build["services"]["app"]
    assert build_app["image"] == "wealth-tracker:local"
    assert build_app["build"] == {"context": ".", "dockerfile": "Dockerfile"}

    example = _parse_env_file(PROJECT_ROOT / ".env.example")
    assert example["WT_IMAGE"] == DOCKER_HUB_IMAGE
    assert example["WT_VERSION"] == "latest"
    example_text = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "no leading `v`" in example_text
    assert "Docker Hub is pullable after" in example_text


def test_installer_scripts_and_docs_cover_docker_hub_fallback_and_setup():
    installer = (PROJECT_ROOT / "install.sh").read_text(encoding="utf-8")
    for needle in (
        'DEFAULT_IMAGE="aravindmdy/wealth-tracker"',
        'GHCR_IMAGE="ghcr.io/aravindmyd/networth-tracker"',
        "WT_IMAGE=${WT_IMAGE:-$DEFAULT_IMAGE}",
        'set_env_value .env WT_IMAGE "$GHCR_IMAGE"',
        'WT_IMAGE="$GHCR_IMAGE" docker compose pull',
        'info "Updated .env: WT_IMAGE=${GHCR_IMAGE} (set WT_IMAGE=${DEFAULT_IMAGE} to switch back to Docker Hub)"',
        'Keeping existing .env (existing settings preserved)',
        "docker-compose.build.yml",
        "docker compose pull",
    ):
        assert needle in installer, needle

    bootstrap = (PROJECT_ROOT / "scripts" / "bootstrap.sh").read_text(encoding="utf-8")
    assert "docker compose up -d" in bootstrap
    assert "docker-compose.build.yml" in bootstrap
    assert "ghcr.io/aravindmyd/networth-tracker" in bootstrap
    assert "available after maintainer setup" in bootstrap
    assert "Until the Docker Hub repository is set up" in bootstrap

    docs = (PROJECT_ROOT / "docs" / "DEVELOPMENT.md").read_text(encoding="utf-8")
    for needle in (
        "DOCKERHUB_USERNAME",
        "DOCKERHUB_TOKEN",
        "Read & Write",
        "public",
        "linux/amd64,linux/arm64",
        "arm64",
        "flavor: latest=false",
        "steps.gate.outputs.enabled == 'true'",
        "cancel-in-progress: false",
        "skipped cleanly",
        "DOCKERHUB.md",
        "DOCKERHUB_SHORT_DESCRIPTION.txt",
        "publish.yml` syncs",
        "stable non-prerelease semver `vX.Y.Z` tags move `latest`",
        "vX.Y.Z-rc1",
        "avoid re-running old release tags",
    ):
        assert needle in docs, needle
    deployment = (PROJECT_ROOT / "docs" / "DEPLOYMENT.md").read_text(encoding="utf-8")
    for needle in (
        DOCKER_HUB_IMAGE,
        GHCR_IMAGE,
        "WT_IMAGE",
        "linux/amd64,linux/arm64",
        "arm64",
        "Docker Hub availability",
        "no leading `v`",
        "preserved on re-runs",
        "WT_IMAGE=aravindmdy/wealth-tracker",
        "latest stable release",
        "WT_VERSION=main",
    ):
        assert needle in deployment, needle
    configuration = (PROJECT_ROOT / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    for needle in (
        "WT_IMAGE",
        "WT_VERSION=0.1.0",
        "no leading `v`",
        "flavor: latest=false",
        "latest stable release",
        "`main`",
    ):
        assert needle in configuration, needle
    for path, needles in (
        (
            "docs/ARCHITECTURE.md",
            ("maintainer repository/secrets setup", "linux/amd64,linux/arm64", "GHCR"),
        ),
        (
            "docs/TECH_STACK.md",
            ("after maintainer Docker Hub repo/secrets setup", "linux/amd64,linux/arm64"),
        ),
        (
            "docs/LLD.md",
            ("once the maintainer repo/secrets setup", "linux/amd64,linux/arm64", "flavor: latest=false"),
        ),
        (
            "docs/SECURITY.md",
            ("steps.gate.outputs.enabled", "flavor: latest=false", "cancel-in-progress: false"),
        ),
    ):
        doc = (PROJECT_ROOT / path).read_text(encoding="utf-8")
        for needle in needles:
            assert needle in doc, (path, needle)

    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    for needle in (
        f"https://img.shields.io/docker/pulls/{DOCKER_HUB_IMAGE}",
        f"https://img.shields.io/docker/v/{DOCKER_HUB_IMAGE}",
        f"https://hub.docker.com/r/{DOCKER_HUB_IMAGE}",
        f"docker pull {DOCKER_HUB_IMAGE}:latest",
        "**public** Docker Hub repository",
        "Latest stable release",
        "`main` tracks the default branch",
        "vX.Y.Z-rc1",
        "flavor: latest=false",
        "linux/amd64,linux/arm64",
        "arm64",
        "DOCKERHUB_USERNAME",
        "DOCKERHUB_TOKEN",
        f"WT_IMAGE={GHCR_IMAGE}",
        "updates `WT_IMAGE` in `.env`",
        "docs/DOCKERHUB.md",
    ):
        assert needle in readme, needle


def test_installer_env_value_and_set_env_value_helpers(tmp_path):
    installer = (PROJECT_ROOT / "install.sh").read_text(encoding="utf-8")
    start = installer.index("env_value() {")
    end = installer.index("# ── Checks", start)
    helpers = tmp_path / "helpers.sh"
    helpers.write_text(installer[start:end] + '\n"$@"\n', encoding="utf-8")

    def run(*args: object) -> str:
        result = subprocess.run(
            ["sh", str(helpers), *map(str, args)],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# WT_IMAGE=comment-must-stay\n"
        "WT_IMAGE=aravindmdy/wealth-tracker\n"
        "WT_IMAGE_EXTRA=keep\n"
        'WT_VERSION="first"\n'
        "WT_VERSION=second\n",
        encoding="utf-8",
    )
    env_file.chmod(0o600)

    assert run("env_value", env_file, "WT_IMAGE") == "aravindmdy/wealth-tracker\n"
    assert run("env_value", env_file, "WT_VERSION") == "second\n"
    assert run("env_value", env_file, "MISSING") == ""
    assert run("env_value", tmp_path / "missing.env", "WT_IMAGE") == ""

    run("set_env_value", env_file, "WT_IMAGE", GHCR_IMAGE)
    text = env_file.read_text(encoding="utf-8")
    assert "# WT_IMAGE=comment-must-stay" in text
    assert "WT_IMAGE_EXTRA=keep" in text
    assert "WT_IMAGE=aravindmdy/wealth-tracker" not in text
    assert sum(line.startswith("WT_IMAGE=") for line in text.splitlines()) == 1
    assert "WT_IMAGE=ghcr.io/aravindmyd/networth-tracker" in text
    assert env_file.stat().st_mode & 0o777 == 0o600

    # Updating again replaces the existing line instead of appending a duplicate.
    run("set_env_value", env_file, "WT_VERSION", "0.1.0")
    text = env_file.read_text(encoding="utf-8")
    assert "WT_VERSION=0.1.0" in text
    assert "WT_VERSION=second" not in text and 'WT_VERSION="first"' not in text
    version_lines = [line for line in text.splitlines() if line.startswith("WT_VERSION=")]
    assert version_lines and set(version_lines) == {"WT_VERSION=0.1.0"}
    assert env_file.stat().st_mode & 0o777 == 0o600

    # A missing key is appended once and retains mode 600.
    run("set_env_value", env_file, "NEW_KEY", "value with spaces")
    text = env_file.read_text(encoding="utf-8")
    assert text.rstrip().endswith("NEW_KEY=value with spaces")
    assert sum(line.startswith("NEW_KEY=") for line in text.splitlines()) == 1
    assert run("env_value", env_file, "NEW_KEY") == "value with spaces\n"
    assert env_file.stat().st_mode & 0o777 == 0o600


def test_workflow_and_compose_yaml_syntax_and_shell_scripts_parse():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        data = _yaml(path)
        assert "jobs" in data, path
    for name in ("docker-compose.yml", "docker-compose.development.yml"):
        compose = _yaml(PROJECT_ROOT / name)
        assert isinstance(compose.get("services"), dict), name
        assert "volumes" in compose, name
    build = _yaml(PROJECT_ROOT / "docker-compose.build.yml")
    assert set(build["services"]) == {"app"}

    shells = [PROJECT_ROOT / "install.sh", *sorted((PROJECT_ROOT / "scripts").glob("*.sh"))]
    assert shells
    for script in shells:
        subprocess.run(["sh", "-n", str(script)], check=True)
        if shutil.which("bash"):
            subprocess.run(["bash", "-n", str(script)], check=True)


def test_workflows_pin_all_actions_by_sha_with_version_comments():
    workflow_files = sorted(WORKFLOWS.glob("*.yml"))
    assert workflow_files
    seen = 0
    for path in workflow_files:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not re.match(r"^\s*(?:-\s*)?uses:\s*", line):
                continue
            seen += 1
            assert re.match(
                r"^\s*(?:-\s*)?uses:\s+[^\s]+@[0-9a-f]{40}\s+#\s*v\d+(?:\.\d+)*\s*$",
                line,
            ), f"{path.name}:{lineno}: unpinned or uncommented action: {line!r}"
    assert seen > 0


def test_installer_hardening():
    installer = (PROJECT_ROOT / "install.sh").read_text(encoding="utf-8")
    # No unsafe eval invocations (ignoring comments).
    code_lines = [
        line for line in installer.splitlines() if not line.lstrip().startswith("#")
    ]
    assert not any(re.search(r"\beval\b", line) for line in code_lines), "install.sh must not use eval"
    # Sensitive generated files are created under umask 077.
    assert installer.count("umask 077") >= 2
    # Downloads enforce HTTPS and TLS 1.2+.
    assert "--proto '=https' --tlsv1.2" in installer
    assert "bash" in installer.splitlines()[0]
    shell = shutil.which("bash")
    if shell is None:
        # Minimal sandboxes may ship only a POSIX shell; still catch syntax errors when
        # bash is unavailable (CI runners provide bash and exercise the exact check).
        shell = shutil.which("sh")
        assert shell is not None
    subprocess.run([shell, "-n", str(PROJECT_ROOT / "install.sh")], check=True)
