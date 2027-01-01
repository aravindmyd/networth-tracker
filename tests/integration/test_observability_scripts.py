"""Backup/restore alert hooks and Compose smoke script checks (no Docker/live network)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml

from wealthtracker.auth.passwords import validate_password_strength

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def _copy_scripts(root: Path, *names: str) -> None:
    scripts_dir = root / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for name in {*names, "alert.sh"}:
        target = scripts_dir / name
        target.write_bytes((PROJECT_ROOT / "scripts" / name).read_bytes())
        target.chmod(0o755)


def _fake_curl_alert(bin_dir: Path) -> None:
    """Fake curl that logs argv/config/body so tests can inspect without live network."""
    _write_executable(
        bin_dir / "curl",
        "#!/bin/sh\n"
        'printf "%s\\n" "$*" >> "$FAKE_CURL_ARGS_LOG"\n'
        'config_path=""\n'
        'prev=""\n'
        'for arg in "$@"; do\n'
        '  if [ "$prev" = "--config" ]; then config_path=$arg; fi\n'
        "  prev=$arg\n"
        "done\n"
        'if [ -n "$config_path" ] && [ -f "$config_path" ]; then\n'
        '  cat "$config_path" >> "$FAKE_CURL_CONFIG_LOG"\n'
        '  printf "\\n" >> "$FAKE_CURL_CONFIG_LOG"\n'
        "fi\n"
        'if [ -n "${FAKE_CURL_BODY_LOG:-}" ]; then\n'
        '  cat >> "$FAKE_CURL_BODY_LOG"\n'
        '  printf "\\n" >> "$FAKE_CURL_BODY_LOG"\n'
        "fi\n"
        'exit "${FAKE_CURL_EXIT:-0}"\n',
    )


def _alert_env(bin_dir: Path, tmp_path: Path, **extra: str) -> dict[str, str]:
    args_log = tmp_path / "curl-args.log"
    config_log = tmp_path / "curl-config.log"
    body_log = tmp_path / "curl-body.log"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:{env.get('PATH', '')}",
            "FAKE_CURL_ARGS_LOG": str(args_log),
            "FAKE_CURL_CONFIG_LOG": str(config_log),
            "FAKE_CURL_BODY_LOG": str(body_log),
        }
    )
    for key in (
        "WT_ALERT_WEBHOOK_URL",
        "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS",
    ):
        env.pop(key, None)
    env.update(extra)
    return env


def _alert_logs(tmp_path: Path) -> tuple[str, str, list[dict]]:
    args = (tmp_path / "curl-args.log").read_text(encoding="utf-8")
    config = (tmp_path / "curl-config.log").read_text(encoding="utf-8")
    bodies = [
        json.loads(line)
        for line in (tmp_path / "curl-body.log").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return args, config, bodies


def test_backup_script_alerts_on_failure_without_leaking_secrets(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root, "backup.sh")
    db_password = "super-secret-db-password"
    webhook_token = "secret-alert-token-123"
    (root / ".env").write_text(
        f"POSTGRES_PASSWORD={db_password}\n"
        f'export WT_ALERT_WEBHOOK_URL="https://hooks.example.test/{webhook_token}" # inline comment\n'
        "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS=7 # timeout comment\n"
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    _write_executable(
        fake_bin / "docker",
        "#!/bin/sh\n"
        'echo "$*" >> "$FAKE_LOG"\n'
        'case "$*" in\n'
        '  *"compose ps --services --filter status=running"*) echo app ;;\n'
        '  *"compose exec -T db"*) echo "database connection failed" >&2; exit 1 ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n",
    )
    _fake_curl_alert(fake_bin)
    env = _alert_env(fake_bin, tmp_path, FAKE_LOG=str(docker_log))
    result = subprocess.run(
        ["sh", str(root / "scripts" / "backup.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "pg_dump returned an error" in combined
    assert webhook_token not in combined
    assert db_password not in combined
    assert "Alert webhook" not in combined
    docker_calls = docker_log.read_text().splitlines()
    assert any("compose stop app" in call for call in docker_calls)
    assert any("compose start app" in call for call in docker_calls)
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert webhook_token not in args_log  # URL not exposed in curl process args
    assert "--max-time 7" in args_log
    assert f'url = "https://hooks.example.test/{webhook_token}"' in config_log
    assert len(bodies) == 1
    payload = bodies[0]
    assert payload["event"] == "wealthtracker.alert"
    assert payload["source"] == "backup"
    assert payload["alert"] == "backup_failed"
    assert payload["summary"] == "Backup failed while dumping the database."
    assert payload["environment"] == "script"
    assert webhook_token not in json.dumps(payload)
    assert db_password not in json.dumps(payload)


def test_backup_missing_env_and_process_env_override(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root, "backup.sh")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_curl_alert(fake_bin)
    webhook_url = "https://hooks.example.test/from-process-env"
    env = _alert_env(
        fake_bin,
        tmp_path,
        WT_ALERT_WEBHOOK_URL=webhook_url,
        WT_ALERT_WEBHOOK_TIMEOUT_SECONDS="9",
    )
    result = subprocess.run(
        ["sh", str(root / "scripts" / "backup.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "Missing .env" in result.stderr
    assert "from-process-env" not in result.stdout + result.stderr
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert "from-process-env" not in args_log
    assert f'url = "{webhook_url}"' in config_log
    assert "--max-time 9" in args_log
    assert bodies[0]["source"] == "backup"
    assert bodies[0]["summary"] == "Backup failed: missing .env configuration."

    # Process environment takes precedence over an existing .env URL/timeout.
    (root / ".env").write_text(
        "WT_ALERT_WEBHOOK_URL=https://hooks.example.test/from-dotenv\n"
        "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS=7\n"
    )
    for log in ("curl-args.log", "curl-config.log", "curl-body.log"):
        (tmp_path / log).unlink()
    result = subprocess.run(
        ["sh", str(root / "scripts" / "backup.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    args_log, config_log, _ = _alert_logs(tmp_path)
    assert "from-dotenv" not in config_log
    assert f'url = "{webhook_url}"' in config_log
    assert "--max-time 9" in args_log


def test_restore_script_alerts_on_failure_without_leaking_secrets(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root, "restore.sh")
    (root / "backups").mkdir()
    db_password = "super-secret-restore-db-password"
    webhook_token = "restore-alert-secret-456"
    (root / ".env").write_text(
        f"POSTGRES_PASSWORD={db_password}\r\n"
        f"WT_ALERT_WEBHOOK_URL='https://hooks.example.test/{webhook_token}' # comment\r\n"
    )
    corrupt_backup = root / "backups" / "wealthtracker-20261227-010101.sql.gz"
    corrupt_backup.write_bytes(b"not-a-gzip-archive")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    _write_executable(
        fake_bin / "docker",
        "#!/bin/sh\n"
        'echo "$*" >> "$FAKE_LOG"\n'
        "exit 0\n",
    )
    _fake_curl_alert(fake_bin)
    env = _alert_env(fake_bin, tmp_path, FAKE_LOG=str(docker_log), WT_RESTORE_YES="1")
    result = subprocess.run(
        ["sh", str(root / "scripts" / "restore.sh"), str(corrupt_backup)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "Failed to decompress" in combined
    assert webhook_token not in combined
    assert db_password not in combined
    assert not docker_log.exists() or "docker" not in docker_log.read_text()
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert webhook_token not in args_log
    assert f'url = "https://hooks.example.test/{webhook_token}"' in config_log
    assert len(bodies) == 1
    payload = bodies[0]
    assert payload["source"] == "restore"
    assert payload["alert"] == "restore_failed"
    assert payload["summary"] == "Restore failed: could not decompress database backup."
    assert webhook_token not in json.dumps(payload)
    assert db_password not in json.dumps(payload)


def test_restore_missing_env_and_unexpected_signal_alert(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root, "restore.sh")
    backup_file = root / "backups" / "wealthtracker-20261227-020202.sql.gz"
    backup_file.parent.mkdir()
    backup_file.write_bytes(b"anything")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_curl_alert(fake_bin)
    env = _alert_env(
        fake_bin,
        tmp_path,
        WT_RESTORE_YES="1",
        WT_ALERT_WEBHOOK_URL="https://hooks.example.test/restore-env-token",
    )
    result = subprocess.run(
        ["sh", str(root / "scripts" / "restore.sh"), str(backup_file)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "Missing .env" in result.stderr
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert "restore-env-token" not in args_log
    assert "restore-env-token" in config_log
    assert bodies[-1]["source"] == "restore"
    assert bodies[-1]["summary"] == "Restore failed: missing .env configuration."


def test_alert_library_validates_timeout_and_escapes_json(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root)
    (root / ".env").write_text(
        'export WT_ALERT_WEBHOOK_URL="https://hooks.example.test/dotenv-token#fragment" # comment\n'
        "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS=7 # comment\n"
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_curl_alert(fake_bin)
    env = _alert_env(
        fake_bin,
        tmp_path,
        WT_ALERT_WEBHOOK_URL="https://hooks.example.test/env-token",
    )
    # Let .env supply URL + timeout while the environment stays unset for both.
    env.pop("WT_ALERT_WEBHOOK_URL", None)
    summary = 'quote" slash\\ tab\t newline\nend'
    script = (
        'cd "$ROOT"\n'
        '. scripts/alert.sh\n'
        'wt_alert_send backup backup_failed "$SUMMARY"\n'
    )
    result = subprocess.run(
        ["sh", "-c", script],
        env={**env, "ROOT": str(root), "SUMMARY": summary},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert 'url = "https://hooks.example.test/dotenv-token#fragment"' in config_log
    assert "--max-time 7" in args_log
    assert "dotenv-token" not in args_log
    assert bodies[-1]["summary"] == summary

    # Invalid timeouts (0/negative/non-numeric/too large) are rejected, never --max-time 0.
    for invalid in ("0", "-1", "abc", "31"):
        for log in ("curl-args.log", "curl-config.log", "curl-body.log"):
            (tmp_path / log).unlink(missing_ok=True)
        bad_env = {
            **env,
            "ROOT": str(root),
            "SUMMARY": "timeout check",
            "WT_ALERT_WEBHOOK_URL": "https://hooks.example.test/env-token",
            "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS": invalid,
        }
        bad = subprocess.run(
            ["sh", "-c", script], env=bad_env, capture_output=True, text=True
        )
        assert bad.returncode == 0
        assert "Invalid WT_ALERT_WEBHOOK_TIMEOUT_SECONDS; using 5." in bad.stderr
        args_log, _, _ = _alert_logs(tmp_path)
        assert "--max-time 5" in args_log
        assert "--max-time 0" not in args_log

    # Insecure/non-loopback HTTP and link-local/metadata URLs are rejected by scripts too.
    for rejected in (
        "http://hooks.example.test/cleartext",
        "https://169.254.169.254/latest/meta-data",
        "https://metadata.google.internal/hook",
        "https://user:pass@hooks.example.test/hook",
    ):
        for log in ("curl-args.log", "curl-config.log", "curl-body.log"):
            (tmp_path / log).unlink(missing_ok=True)
        rejected_env = {
            **env,
            "ROOT": str(root),
            "SUMMARY": "url validation",
            "WT_ALERT_WEBHOOK_URL": rejected,
        }
        rejected_run = subprocess.run(
            ["sh", "-c", script], env=rejected_env, capture_output=True, text=True
        )
        assert rejected_run.returncode == 0
        assert "Alert webhook URL is invalid" in rejected_run.stderr
        assert not (tmp_path / "curl-args.log").exists()



def test_alert_library_url_policy_allows_at_in_path_and_blocks_bypasses(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root)
    script = 'cd "$ROOT" && . scripts/alert.sh && wt_alert_url_valid "$URL"'
    allowed = [
        "https://hooks.example.test/hook",
        "https://hooks.example.test/hooks/@team",
        "https://hooks.example.test/notify?email=team@example.test",
        "https://hooks.example.test:8443/hooks/@team?token=abc",
        "https://192.168.1.20/hook",
        "http://localhost:9000/hook",
        "http://127.0.0.1:9000/hook",
        "http://[::1]:9000/hook",
    ]
    rejected = [
        "http://hooks.example.test/hook",
        "http://localhost.evil.com/hook",
        "http://127.0.0.1.evil.com/hook",
        "https://[::ffff:169.254.169.254]/hook",
        "https://[::ffff:100.100.100.200]/hook",
        "https://[::ffff:a9fe:a9fe]/hook",
        "https://[::ffff:7f00:1]/hook",
        "https://169.254.169.254/hook",
        "https://100.100.100.200/hook",
        "https://0xa9fea9fe/hook",
        "https://0x7f000001/hook",
        "https://2130706433/hook",
        "https://0177.0.0.1/hook",
        "https://0127.0.0.1/hook",
        "https://127.1/hook",
        "https://metadata.google.internal/hook",
        "https://metadata.azure.com/hook",
        "https://user:pass@hooks.example.test/hook",
        "https://",
        "https:///hook",
        "https://hooks.example.test:99999/hook",
        "https://hooks.example.test:abc/hook",
        "https://hooks.example.test:/hook",
        "http://localhost:/hook",
        "https://[::1]:/hook",
        "http://127.0.0.5:9000/hook",
        "https://hooks.example.test\\evil/hook",
        "https://exa mple.test/hook",
        "ftp://hooks.example.test/hook",
    ]
    for url in allowed:
        result = subprocess.run(
            ["sh", "-c", script],
            env={**os.environ, "ROOT": str(root), "URL": url},
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (url, result.stderr)
    for url in rejected:
        result = subprocess.run(
            ["sh", "-c", script],
            env={**os.environ, "ROOT": str(root), "URL": url},
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0, url

    # Allowed '@' path/query URL is sent exactly (not stripped or rejected).
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_curl_alert(fake_bin)
    url = "https://hooks.example.test/hooks/@team?email=team@example.test"
    sent = subprocess.run(
        ["sh", "-c", 'cd "$ROOT" && . scripts/alert.sh && wt_alert_send backup backup_failed "ok"'],
        env={
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "FAKE_CURL_ARGS_LOG": str(tmp_path / "curl-args.log"),
            "FAKE_CURL_CONFIG_LOG": str(tmp_path / "curl-config.log"),
            "FAKE_CURL_BODY_LOG": str(tmp_path / "curl-body.log"),
            "ROOT": str(root),
            "WT_ALERT_WEBHOOK_URL": url,
        },
        capture_output=True,
        text=True,
    )
    assert sent.returncode == 0
    assert f'url = "{url}"' in (tmp_path / "curl-config.log").read_text()
    assert url not in (tmp_path / "curl-args.log").read_text()

    # Also exercise the no-Python POSIX-shell fallback validator with the same key bypasses.
    fallback_bin = tmp_path / "fallback-bin"
    fallback_bin.mkdir()
    import shutil

    for tool in ("tr", "awk", "grep", "sed"):
        path = shutil.which(tool)
        assert path, tool
        (fallback_bin / tool).symlink_to(path)
    fallback_env = {"PATH": str(fallback_bin), "ROOT": str(root)}
    for url in allowed:
        result = subprocess.run(
            ["/bin/sh", "-c", script],
            env={**fallback_env, "URL": url},
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, ("fallback", url, result.stderr)
    for url in rejected:
        result = subprocess.run(
            ["/bin/sh", "-c", script],
            env={**fallback_env, "URL": url},
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0, ("fallback", url)



def test_alert_url_trailing_colons_loopback_exact_and_fallback_ipv6_parity(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root)
    script = 'cd "$ROOT" && . scripts/alert.sh && wt_alert_url_valid "$URL"'
    python_env = {**os.environ, "ROOT": str(root)}

    fallback_bin = tmp_path / "fallback-bin"
    fallback_bin.mkdir()
    import shutil

    for tool in ("tr", "awk", "grep", "sed"):
        path = shutil.which(tool)
        assert path, tool
        (fallback_bin / tool).symlink_to(path)
    fallback_env = {"PATH": str(fallback_bin), "ROOT": str(root)}

    def valid(env: dict[str, str], url: str) -> bool:
        result = subprocess.run(
            ["/bin/sh" if env is fallback_env else "sh", "-c", script],
            env={**env, "URL": url},
            capture_output=True,
            text=True,
        )
        return result.returncode == 0

    # Empty trailing-colon ports must be rejected by both the Python and shell paths.
    for url in (
        "https://hooks.example.test:/hook",
        "http://localhost:/hook",
        "https://[::1]:/hook",
        "http://localhost:",
        "https://[::1]::443/hook",
    ):
        assert valid(python_env, url) is False, ("python", url)
        assert valid(fallback_env, url) is False, ("fallback", url)
    for url in (
        "https://hooks.example.test:8443/hook",
        "http://localhost:8000/hook",
        "http://127.0.0.1:8000/hook",
        "https://[::1]:8443/hook",
    ):
        assert valid(python_env, url) is True, ("python", url)
        assert valid(fallback_env, url) is True, ("fallback", url)

    # Exact loopback HTTP only (127.0.0.5 is loopback range but not the exact allowed host).
    assert valid(python_env, "http://127.0.0.5:9000/hook") is False
    assert valid(fallback_env, "http://127.0.0.5:9000/hook") is False

    # Digit-leading hostnames and uppercase schemes are accepted by both paths (not treated
    # as legacy numeric IPv4 forms).
    for url in (
        "https://1.2.3.4.example.com/hook",
        "https://1.2.3.4com/hook",
        "HTTPS://hooks.example.test/hook",
        "HTTPS://localhost:8000/hook",
        "https://my-hook.example.com/hook",
        "https://hooks.my-domain.test/hook",
        "https://a-b.example.test/hook",
    ):
        assert valid(python_env, url) is True, ("python", url)
        assert valid(fallback_env, url) is True, ("fallback", url)

    for url in ("https://-bad.example.test/hook", "https://bad-.example.test/hook"):
        assert valid(python_env, url) is False, ("python", url)
        assert valid(fallback_env, url) is False, ("fallback", url)

    # Documented parity difference: Python supports private/public IPv6 literals over HTTPS;
    # no-Python fallback supports IPv4/hostnames and only [::1] bracket IPv6.
    for url in ("https://[fd00::1]/hook", "https://[2606:4700:4700::1111]/hook"):
        assert valid(python_env, url) is True, url
        assert valid(fallback_env, url) is False, url

    # Aligned length/hostname limits: >2048-char URL, >253-char hostname and >63-char label
    # are rejected by both paths.
    for url in (
        "https://hooks.example.test/" + "a" * 2050,
        "https://" + "a" * 250 + ".example/hook",
        "https://" + "a" * 64 + ".example/hook",
    ):
        assert valid(python_env, url) is False, ("python", url[:60])
        assert valid(fallback_env, url) is False, ("fallback", url[:60])


def test_backup_signal_path_still_alerts(tmp_path):
    root = tmp_path / "project"
    _copy_scripts(root, "backup.sh")
    (root / ".env").write_text("POSTGRES_PASSWORD=x\n")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "dump-started"
    _fake_curl_alert(fake_bin)
    _write_executable(
        fake_bin / "docker",
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"compose ps --services --filter status=running"*) echo app ;;\n'
        '  *"compose stop app"*) exit 0 ;;\n'
        '  *"compose start app"*) exit 0 ;;\n'
        '  *"compose exec -T db"*) touch "$FAKE_MARKER"; kill -TERM "$PPID"; sleep 0.3; exit 0 ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n",
    )
    env = _alert_env(
        fake_bin,
        tmp_path,
        FAKE_MARKER=str(marker),
        WT_ALERT_WEBHOOK_URL="https://hooks.example.test/signal-token",
    )
    proc = subprocess.Popen(
        ["sh", str(root / "scripts" / "backup.sh")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 5
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.exists(), "fake pg_dump did not start"
    stdout, stderr = proc.communicate(timeout=5)
    assert proc.returncode != 0
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert "signal-token" not in args_log
    assert "signal-token" in config_log
    assert bodies[-1]["source"] == "backup"
    assert bodies[-1]["alert"] == "backup_failed"
    assert "interrupted" in bodies[-1]["summary"]
    assert "signal-token" not in stdout + stderr

    # Restore signal path also alerts (restore stops/blocks in psql with a valid backup).
    # Reuse backup script root with a tiny valid gzip dump and a fake docker psql that signals.
    restore_root = tmp_path / "restore-project"
    _copy_scripts(restore_root, "restore.sh")
    (restore_root / ".env").write_text("POSTGRES_PASSWORD=x\n")
    backup_file = restore_root / "backups" / "wealthtracker-20261227-030303.sql.gz"
    backup_file.parent.mkdir()
    import gzip

    backup_file.write_bytes(gzip.compress(b"SELECT 1;"))
    restore_marker = tmp_path / "restore-started"
    _write_executable(
        fake_bin / "docker",
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"compose exec -T db"*) cat >/dev/null; touch "$FAKE_MARKER"; kill -TERM "$PPID"; sleep 0.3; exit 0 ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n",
    )
    for log in ("curl-args.log", "curl-config.log", "curl-body.log"):
        (tmp_path / log).unlink(missing_ok=True)
    restore_env = _alert_env(
        fake_bin,
        tmp_path,
        FAKE_MARKER=str(restore_marker),
        WT_RESTORE_YES="1",
        WT_ALERT_WEBHOOK_URL="https://hooks.example.test/restore-signal-token",
    )
    restore_proc = subprocess.Popen(
        ["sh", str(restore_root / "scripts" / "restore.sh"), str(backup_file)],
        env=restore_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 5
    while not restore_marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert restore_marker.exists(), "fake psql did not start"
    restore_out, restore_err = restore_proc.communicate(timeout=5)
    assert restore_proc.returncode != 0
    args_log, config_log, bodies = _alert_logs(tmp_path)
    assert "restore-signal-token" not in args_log
    assert "restore-signal-token" in config_log
    assert bodies[-1]["source"] == "restore"
    assert bodies[-1]["alert"] == "restore_failed"
    assert "interrupted" in bodies[-1]["summary"]
    assert "restore-signal-token" not in restore_out + restore_err


# --- Compose smoke script tests -------------------------------------------------------


def _fake_smoke_curl(bin_dir: Path) -> None:
    script = f"""#!{sys.executable}
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

args = sys.argv[1:]
url = next((a for a in reversed(args) if a.startswith(("http://", "https://"))), "")
path = urlsplit(url).path if url else ""
headers_path = None
body_path = None
write_code = False
i = 0
while i < len(args):
    arg = args[i]
    if arg == "-D" and i + 1 < len(args):
        headers_path = args[i + 1]
        i += 2
        continue
    if arg == "-o" and i + 1 < len(args):
        body_path = args[i + 1]
        i += 2
        continue
    if arg == "-w":
        write_code = True
        i += 2
        continue
    if arg in ("-H", "--max-time", "-c", "-b", "--data-binary", "-F", "-X"):
        i += 2
        continue
    i += 1

log_path = os.environ.get("FAKE_CURL_ARGS_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(args) + "\\n")

status = 200
headers = ["Content-Type: application/json"]
body = "{{}}"
if path == "/ready":
    if os.environ.get("FAKE_CURL_FAIL_READY") == "1":
        status = 503
        body = '{{"status":"not_ready","checks":{{"database":"unavailable","rate_limit_store":"unavailable"}}}}'
    elif os.environ.get("FAKE_CURL_READY_UNHEALTHY_CHECK") == "1":
        body = '{{"status":"ready","checks":{{"database":"unavailable","rate_limit_store":"ok"}}}}'
    else:
        body = '{{"status":"ready","checks":{{"database":"ok","rate_limit_store":"ok"}}}}'
    headers += [
        "X-Request-ID: smoke-ext-ready-1",
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
    ]
elif path == "/ready/":
    status = 307
    headers += [
        "Location: /ready",
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
    ]
elif path == "/health":
    body = '{{"status":"ok"}}'
elif path == "/":
    headers = ["Content-Type: text/html; charset=utf-8"]
    body = (
        '<!doctype html><html><body><div id="root"></div>'
        '<script type="module" src="/assets/app.js"></script></body></html>'
    )
elif path == "/api/v1/auth/me":
    status = 401
    body = '{{"detail":"Not authenticated"}}'
    headers += [
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
        "X-Frame-Options: DENY",
    ]
elif path == "/api/v1/auth/login":
    body = '{{"user":{{"id":1}},"csrf_token":"csrf-token"}}'
elif path == "/api/v1/networth":
    body = '{{"net_worth_paise":0}}'
elif path in ("/ready", "/ready/") and url.startswith("http://"):
    status = 307
    headers += [
        f"Location: https://{{urlsplit(url).netloc}}{{path}}",
        "Cache-Control: no-store",
    ]

if headers_path:
    Path(headers_path).write_text("\\r\\n".join(headers) + "\\r\\n", encoding="utf-8")
if body_path and body_path != "/dev/null":
    Path(body_path).write_text(body, encoding="utf-8")
if write_code:
    sys.stdout.write(str(status))
"""
    _write_executable(bin_dir / "curl", script)


def test_smoke_compose_script_external_mode_and_failure(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_smoke_curl(fake_bin)
    args_log = tmp_path / "curl-args.log"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env.get('PATH', '')}",
            "FAKE_CURL_ARGS_LOG": str(args_log),
            "WT_SMOKE_BASE_URL": "https://staging.example.test",
            "WT_SMOKE_EMAIL": "staging@example.test",
            "WT_SMOKE_PASSWORD": "StagingSecret#2026",
        }
    )
    result = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "external smoke checks passed" in result.stdout
    assert "staging login + authenticated API check passed" in result.stdout
    combined = result.stdout + result.stderr
    assert "StagingSecret#2026" not in combined
    assert "staging.example.test" not in combined  # URLs redacted from logs
    logged_calls = args_log.read_text()
    assert "X-Request-ID: smoke-ext-ready-1" in logged_calls
    assert "/api/v1/auth/me" in logged_calls
    assert "/api/v1/networth" in logged_calls
    assert "/ready/" in logged_calls

    args_log.unlink()
    failing_env = env.copy()
    failing_env["FAKE_CURL_FAIL_READY"] = "1"
    failed = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=failing_env,
        capture_output=True,
        text=True,
    )
    assert failed.returncode != 0
    assert "FAIL: GET /ready returned HTTP 503" in failed.stderr
    assert "StagingSecret#2026" not in failed.stdout + failed.stderr

    args_log.unlink()
    unhealthy_env = env.copy()
    unhealthy_env["FAKE_CURL_READY_UNHEALTHY_CHECK"] = "1"
    unhealthy = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=unhealthy_env,
        capture_output=True,
        text=True,
    )
    assert unhealthy.returncode != 0
    assert "FAIL: /ready response database check not ok" in unhealthy.stderr


def test_smoke_compose_script_url_validation():
    base_env = {**os.environ}
    for bad_base, expected in (
        ("http://insecure.example.test", "must use https://"),
        ("http://hooks.example.test:8000", "must use https://"),
        ("https://user:pass@staging.example.test", "without credentials"),
        ("https://staging.example.test?token=secret", "without credentials"),
    ):
        env = {
            **base_env,
            "WT_SMOKE_BASE_URL": bad_base,
        }
        result = subprocess.run(
            ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert expected in result.stderr
        assert "secret" not in result.stderr

    for bad_http in (
        "https://staging.example.test",
        "http://user:pass@staging.example.test",
        "http://staging.example.test?token=secret",
        "ftp://staging.example.test",
    ):
        env = {
            **base_env,
            "WT_SMOKE_BASE_URL": "https://staging.example.test",
            "WT_SMOKE_HTTP_URL": bad_http,
        }
        result = subprocess.run(
            ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert "WT_SMOKE_HTTP_URL" in result.stderr
        assert "secret" not in result.stderr



def _fake_smoke_docker(
    bin_dir: Path, log_path: Path, *, up_exit: int = 1, down_exit: int = 0
) -> None:
    _write_executable(
        bin_dir / "docker",
        "#!/bin/sh\n"
        'printf "%s|%s\\n" "$PWD" "$*" >> "$FAKE_DOCKER_LOG"\n'
        'case "$*" in\n'
        "  info) exit 0 ;;\n"
        "  'compose version') exit 0 ;;\n"
        '  image\\ inspect\\ *) exit 0 ;;\n'
        f'  *" up -d") exit {up_exit} ;;\n'
        f'  *" down -v --remove-orphans") exit {down_exit} ;;\n'
        '  *" logs "*) exit 0 ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n",
    )
    _write_executable(bin_dir / "curl", "#!/bin/sh\nexit 0\n")


def _fake_smoke_local_docker(bin_dir: Path, log_path: Path) -> None:
    script = r"""#!/bin/sh
printf '%s|%s|%s\n' "$PWD" "${COMPOSE_PROJECT_NAME:-}" "$*" >> "$FAKE_DOCKER_LOG"
case "$*" in
  info) exit 0 ;;
  'compose version') exit 0 ;;
  image\ inspect\ *) exit 0 ;;
  *" up -d") exit 0 ;;
  *" down -v --remove-orphans") exit 0 ;;
  *" logs --no-color app") printf '%s\n' '{"event": "http_request", "request_id": "smoke-ready-1"}'; exit 0 ;;
  *" logs "*) exit 0 ;;
  *"ps --services --filter status=running"*) echo app ;;
  *"pg_dump"*) printf 'SELECT 1;\n' ;;
  *"psql -v ON_ERROR_STOP=1"*) cat >/dev/null ;;
  *"--entrypoint sh app"*) gzip -c /dev/null ;;
  *"uploads-restore --verify-only -"*) cat >/dev/null ;;
  *"uploads-restore --uploads-dir /data/uploads -"*) cat >/dev/null ;;
  *" stop app"*|*" start app"*) exit 0 ;;
  *) exit 0 ;;
esac
"""
    _write_executable(bin_dir / "docker", script)


def _fake_smoke_local_curl(bin_dir: Path) -> None:
    script = rf"""#!{sys.executable}
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

args = sys.argv[1:]
url = next((a for a in reversed(args) if a.startswith(("http://", "https://"))), "")
parsed = urlsplit(url)
path = parsed.path
headers_path = None
body_path = None
write_code = False
data_file = None
multipart = False
request_id = ""
request_headers = []
i = 0
while i < len(args):
    arg = args[i]
    if arg == "-D" and i + 1 < len(args):
        headers_path = args[i + 1]
        i += 2
        continue
    if arg == "-o" and i + 1 < len(args):
        body_path = args[i + 1]
        i += 2
        continue
    if arg == "-w":
        write_code = True
        i += 2
        continue
    if arg == "--data-binary" and i + 1 < len(args):
        value = args[i + 1]
        if value.startswith("@"):
            data_file = value[1:]
        i += 2
        continue
    if arg == "-H" and i + 1 < len(args):
        request_headers.append(args[i + 1])
        i += 2
        continue
    if arg in ("--max-time", "-c", "-b", "-X"):
        i += 2
        continue
    if arg == "-F":
        multipart = True
        i += 2
        continue
    i += 1

request_body = Path(data_file).read_text(encoding="utf-8") if data_file else ""
status = 200
headers = ["Content-Type: application/json"]
body = "{{}}"
if path == "/ready":
    body = '{{"status":"ready","checks":{{"database":"ok","rate_limit_store":"ok"}}}}'
    headers += [
        "Cache-Control: no-store",
        "X-Content-Type-Options: nosniff",
    ]
elif path == "/health":
    body = '{{"status":"ok"}}'
elif path == "/api/v1/auth/register":
    body = '{{"csrf_token":"csrf-token"}}'
elif path == "/api/v1/auth/login":
    body = '{{"csrf_token":"csrf-token"}}'
elif path == "/api/v1/assets":
    if request_body:
        asset_id = 2 if "Post-backup asset" in request_body else 1
        body = json.dumps({{"id": asset_id, "name": "Smoke cash"}}, separators=(",", ":"))
    else:
        body = json.dumps([{{"id": 1, "name": "Smoke cash"}}], separators=(",", ":"))
elif path.endswith("/documents"):
    if multipart:
        body = json.dumps([{{"id": 5, "original_name": "smoke-doc.txt"}}], separators=(",", ":"))
    else:
        body = json.dumps([{{"id": 5, "original_name": "smoke-doc.txt"}}], separators=(",", ":"))
elif path.endswith("/documents/5/content"):
    headers = ["Content-Type: text/plain"]
    body = "smoke upload marker\n"
else:
    body = "{{}}"

for header in request_headers:
    if header.lower().startswith("x-request-id:"):
        request_id = header.split(":", 1)[1].strip()
if request_id:
    headers.append(f"X-Request-ID: {{request_id}}")

if headers_path:
    Path(headers_path).write_text("\r\n".join(headers) + "\r\n", encoding="utf-8")
if body_path and body_path != "/dev/null":
    Path(body_path).write_text(body, encoding="utf-8")
if write_code:
    sys.stdout.write(str(status))
"""
    _write_executable(bin_dir / "curl", script)


def test_smoke_compose_local_partial_up_cleanup_and_keep(tmp_path):
    tmp_parent = tmp_path / "tmp"
    tmp_parent.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    _fake_smoke_docker(fake_bin, docker_log, up_exit=1)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "FAKE_DOCKER_LOG": str(docker_log),
        "TMPDIR": str(tmp_parent),
        "WT_SMOKE_SKIP_BUILD": "1",
        "WT_SMOKE_IMAGE": "wealth-tracker:test",
        "WT_SMOKE_HTTPS_PORT": "18443",
        "WT_SMOKE_APP_PORT": "18000",
    }
    for key in ("WT_ALERT_WEBHOOK_URL", "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS"):
        env.pop(key, None)
    result = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    calls = docker_log.read_text().splitlines()
    up_calls = [line for line in calls if " up -d" in line]
    down_calls = [line for line in calls if " down -v --remove-orphans" in line]
    assert len(up_calls) == 1
    assert "compose -p wealth-tracker-smoke-" in up_calls[0]
    # Cleanup must attempt teardown even though `compose up` failed partway.
    assert len(down_calls) == 1
    assert "compose -p wealth-tracker-smoke-" in down_calls[0]
    assert list(tmp_parent.glob("wealthtracker-smoke.*")) == []

    # WT_SMOKE_KEEP=1 retains both the running stack (no down) and the temp directory.
    docker_log.unlink()
    keep_env = {**env, "WT_SMOKE_KEEP": "1"}
    kept = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=keep_env,
        capture_output=True,
        text=True,
    )
    assert kept.returncode != 0
    kept_calls = docker_log.read_text().splitlines()
    assert any(" up -d" in line for line in kept_calls)
    assert not any(" down -v --remove-orphans" in line for line in kept_calls)
    leftover_dirs = list(tmp_parent.glob("wealthtracker-smoke.*"))
    assert len(leftover_dirs) == 1
    assert "keeping running stack + temp dir" in kept.stderr
    assert "teardown:" in kept.stderr
    # Test cleans up the retained temp dir itself.
    import shutil

    shutil.rmtree(leftover_dirs[0])

    # If teardown (`compose down`) itself fails, retain the temp dir and print its path.
    docker_log.unlink()
    down_fail_bin = tmp_path / "down-fail-bin"
    down_fail_bin.mkdir()
    _fake_smoke_docker(down_fail_bin, docker_log, up_exit=1, down_exit=1)
    down_fail_env = {
        **env,
        "PATH": f"{down_fail_bin}:{os.environ.get('PATH', '')}",
    }
    down_failed = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=down_fail_env,
        capture_output=True,
        text=True,
    )
    assert down_failed.returncode != 0
    retained = list(tmp_parent.glob("wealthtracker-smoke.*"))
    assert len(retained) == 1
    assert "compose down failed" in down_failed.stderr
    assert str(retained[0]) in down_failed.stderr
    assert any(" down -v --remove-orphans" in line for line in docker_log.read_text().splitlines())
    assert (retained[0] / "docker-compose.yml").is_file()
    shutil.rmtree(retained[0])


def test_smoke_compose_local_happy_path_copies_alert_and_runs_backup_restore(tmp_path):
    tmp_parent = tmp_path / "tmp"
    tmp_parent.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    _fake_smoke_local_docker(fake_bin, docker_log)
    _fake_smoke_local_curl(fake_bin)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "FAKE_DOCKER_LOG": str(docker_log),
        "TMPDIR": str(tmp_parent),
        "WT_SMOKE_SKIP_BUILD": "1",
        "WT_SMOKE_IMAGE": "wealth-tracker:test",
        "WT_SMOKE_HTTPS_PORT": "18443",
        "WT_SMOKE_APP_PORT": "18000",
        "WT_SMOKE_KEEP": "1",
    }
    for key in ("WT_ALERT_WEBHOOK_URL", "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS"):
        env.pop(key, None)
    result = subprocess.run(
        ["sh", str(PROJECT_ROOT / "scripts" / "smoke_compose.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "compose smoke + backup/restore validation passed" in result.stdout
    calls = docker_log.read_text().splitlines()
    assert any(" up -d" in line for line in calls)
    assert any("pg_dump" in line for line in calls)
    assert any("psql -v ON_ERROR_STOP=1" in line for line in calls)
    assert any("uploads-restore --verify-only -" in line for line in calls)
    assert any("uploads-restore --uploads-dir /data/uploads -" in line for line in calls)
    assert any(" stop app" in line for line in calls)
    assert any(" start app" in line for line in calls)
    leftovers = list(tmp_parent.glob("wealthtracker-smoke.*"))
    assert len(leftovers) == 1
    register_payload = json.loads(
        (leftovers[0] / "responses" / "register.json").read_text()
    )
    validate_password_strength(
        register_payload["password"],
        email=register_payload["email"],
        name=register_payload["name"],
    )
    scripts_dir = leftovers[0] / "scripts"
    assert sorted(path.name for path in scripts_dir.iterdir()) == [
        "alert.sh",
        "backup.sh",
        "restore.sh",
    ]
    for script in scripts_dir.iterdir():
        assert os.access(script, os.X_OK), script
    import shutil

    shutil.rmtree(leftovers[0])


def test_backup_restore_scripts_include_safe_alert_hooks_and_smoke_script_is_executable():
    for name in ("backup.sh", "restore.sh", "alert.sh", "smoke_compose.sh"):
        script = PROJECT_ROOT / "scripts" / name
        assert script.is_file()
        assert os.access(script, os.X_OK)
        syntax = subprocess.run(
            ["sh", "-n", str(script)], capture_output=True, text=True
        )
        assert syntax.returncode == 0, syntax.stderr
    for name in ("backup.sh", "restore.sh"):
        text = (PROJECT_ROOT / "scripts" / name).read_text(encoding="utf-8")
        assert ". \"$ROOT/scripts/alert.sh\"" in text
    alert_lib = (PROJECT_ROOT / "scripts" / "alert.sh").read_text(encoding="utf-8")
    assert "wealthtracker.alert" in alert_lib
    assert "wt_alert_send" in alert_lib


def test_ci_compose_smoke_job_pins_checkout_and_uploads_failure_log():
    workflow = yaml.safe_load(
        (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["compose-smoke"]
    assert job["permissions"] if "permissions" in job else workflow["permissions"] == {"contents": "read"}
    steps = job["steps"]
    checkout = next(step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["uses"] == "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
    assert checkout["with"]["persist-credentials"] is False
    run_step = next(step for step in steps if "smoke_compose.sh" in str(step.get("run", "")))
    assert "set -o pipefail" in run_step["run"]
    assert "compose-smoke.log" in run_step["run"]
    artifact = next(
        step
        for step in steps
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    )
    assert artifact["uses"] == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert "failure()" in artifact["if"]
    assert artifact["with"]["path"] == "compose-smoke.log"
