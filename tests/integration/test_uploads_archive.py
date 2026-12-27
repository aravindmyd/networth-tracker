"""Safe uploads archive/restore, CLI hooks and backup/restore script checks."""

from __future__ import annotations

import io
import os
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from wealthtracker import cli
from wealthtracker.uploads_archive import (
    UploadArchiveError,
    restore_uploads_archive,
    verify_uploads_archive,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_archive(path: Path, files: dict[str, bytes], *, extra_members=()):
    with tarfile.open(path, "w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o600
            archive.addfile(info, io.BytesIO(data))
        for info in extra_members:
            archive.addfile(info, io.BytesIO(b"") if info.isreg() else None)


def _symlink_member(name: str = "link.png", target: str = "file.png") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    return info


def test_uploads_restore_validates_extracts_swaps_and_permissions(tmp_path):
    archive = tmp_path / "uploads.tar.gz"
    _make_archive(archive, {"a.png": b"alpha", "nested/b.webp": b"beta"})
    assert verify_uploads_archive(archive) == 2

    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "old.txt").write_text("old")
    count = restore_uploads_archive(archive, uploads)
    assert count == 2
    assert not (uploads / "old.txt").exists()
    assert (uploads / "a.png").read_bytes() == b"alpha"
    assert (uploads / "nested" / "b.webp").read_bytes() == b"beta"
    assert stat.S_IMODE(uploads.stat().st_mode) == 0o700
    assert stat.S_IMODE((uploads / "a.png").stat().st_mode) == 0o600
    assert stat.S_IMODE((uploads / "nested").stat().st_mode) == 0o700
    # No staging directories left behind.
    assert not [p for p in uploads.iterdir() if p.name.startswith(".restore-")]


def test_uploads_restore_rejects_unsafe_or_corrupt_archives_without_touching_live(tmp_path):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "keep.png").write_bytes(b"keep")
    unsafe_names = ["../escape.png", "/abs.png", ".restore-evil.png", "dir/../../x.png"]
    for index, name in enumerate(unsafe_names):
        archive = tmp_path / f"unsafe-{index}.tar.gz"
        _make_archive(archive, {name: b"bad"})
        with pytest.raises(UploadArchiveError):
            restore_uploads_archive(archive, uploads)
        assert (uploads / "keep.png").read_bytes() == b"keep"
        assert sorted(p.name for p in uploads.iterdir()) == ["keep.png"]

    link_archive = tmp_path / "symlink.tar.gz"
    _make_archive(link_archive, {"file.png": b"ok"}, extra_members=[_symlink_member()])
    with pytest.raises(UploadArchiveError, match="regular file or directory"):
        restore_uploads_archive(link_archive, uploads)
    assert (uploads / "keep.png").read_bytes() == b"keep"

    corrupt = tmp_path / "corrupt.tar.gz"
    corrupt.write_bytes(b"not a gzip archive")
    with pytest.raises(UploadArchiveError):
        verify_uploads_archive(corrupt)
    with pytest.raises(UploadArchiveError):
        restore_uploads_archive(corrupt, uploads)
    assert (uploads / "keep.png").read_bytes() == b"keep"
    assert sorted(p.name for p in uploads.iterdir()) == ["keep.png"]


def test_uploads_restore_rollback_preserves_all_old_files_on_partial_new_move(
    tmp_path, monkeypatch
):
    from wealthtracker import uploads_archive

    archive = tmp_path / "uploads.tar.gz"
    _make_archive(archive, {"new1.png": b"one", "new2.png": b"two"})
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "old1.txt").write_text("old one")
    (uploads / "old2.txt").write_text("old two")
    real_move = uploads_archive.shutil.move
    failed = {"done": False}

    def flaky_move(src, dst):
        if ".restore-stage-" in str(src) and not failed["done"]:
            failed["done"] = True
            raise OSError("simulated new-file move failure")
        return real_move(src, dst)

    monkeypatch.setattr(uploads_archive.shutil, "move", flaky_move)
    with pytest.raises(UploadArchiveError, match="could not swap restored uploads"):
        restore_uploads_archive(archive, uploads)
    assert (uploads / "old1.txt").read_text() == "old one"
    assert (uploads / "old2.txt").read_text() == "old two"
    assert sorted(p.name for p in uploads.iterdir()) == ["old1.txt", "old2.txt"]


def test_uploads_restore_cli_verify_restore_and_stdin(tmp_path, monkeypatch, capsys):
    archive = tmp_path / "uploads.tar.gz"
    _make_archive(archive, {"a.png": b"alpha"})
    assert cli.main(["uploads-restore", str(archive), "--verify-only"]) == 0
    assert "valid" in capsys.readouterr().out.lower()

    uploads = tmp_path / "restored"
    assert cli.main(["uploads-restore", str(archive), "--uploads-dir", str(uploads)]) == 0
    assert (uploads / "a.png").read_bytes() == b"alpha"
    assert "restored" in capsys.readouterr().out.lower()

    # Stdin "-" path as used by scripts/restore.sh.
    monkeypatch.setattr(
        sys, "stdin", SimpleNamespace(buffer=io.BytesIO(archive.read_bytes()))
    )
    assert cli.main(["uploads-restore", "-", "--verify-only"]) == 0

    bad = tmp_path / "bad.tar.gz"
    bad.write_bytes(b"corrupt")
    assert cli.main(["uploads-restore", str(bad), "--verify-only"]) == 1
    assert "error" in capsys.readouterr().err.lower()


def test_cli_cleanup_uploads_removes_only_orphan_uuid_files(tmp_path, monkeypatch):
    db_path = tmp_path / "cli-uploads.db"
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    stray = uploads / ("a" * 32 + ".png")
    stray.write_bytes(b"orphan")
    keep = uploads / "notes.txt"
    keep.write_text("keep")
    monkeypatch.setenv("WT_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("WT_UPLOADS_DIR", str(uploads))
    assert cli.main(["migrate"]) == 0
    assert cli.main(["cleanup-uploads"]) == 0
    assert not stray.exists()
    assert keep.exists()


def test_backup_and_restore_scripts_syntax_and_safe_helpers():
    for name in ("backup.sh", "restore.sh", "alert.sh"):
        script = PROJECT_ROOT / "scripts" / name
        assert os.access(script, os.X_OK)
        result = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    restore = (PROJECT_ROOT / "scripts" / "restore.sh").read_text()
    assert "uploads-restore --verify-only -" in restore
    assert "uploads-restore --uploads-dir /data/uploads -" in restore
    assert "tar -xzf" not in restore
    backup = (PROJECT_ROOT / "scripts" / "backup.sh").read_text()
    assert "umask 077" in backup
    assert "chmod 700 backups" in backup
    assert "docker compose stop app" in backup
    assert "docker compose start app" in backup
    assert "wealthtracker-uploads-" in backup


def _fake_docker(bin_dir: Path, *script_lines: str) -> None:
    path = bin_dir / "docker"
    path.write_text("#!/bin/sh\n" + "\n".join(script_lines) + "\n")
    path.chmod(0o755)


def test_backup_script_quiesces_app_and_archives_db_and_uploads(tmp_path):
    root = tmp_path / "project"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "backup.sh").write_bytes(
        (PROJECT_ROOT / "scripts" / "backup.sh").read_bytes()
    )
    (root / "scripts" / "alert.sh").write_bytes(
        (PROJECT_ROOT / "scripts" / "alert.sh").read_bytes()
    )
    (root / ".env").write_text("POSTGRES_PASSWORD=x\n")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / ("a" * 32 + ".png")).write_bytes(b"img")
    docs_dir = uploads / "documents"
    docs_dir.mkdir()
    doc_name = "c" * 32 + ".pdf"
    (docs_dir / doc_name).write_bytes(b"%PDF-1.4\n%%EOF\n")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "docker.log"
    _fake_docker(
        fake_bin,
        'echo "$*" >> "$FAKE_LOG"',
        'case "$*" in',
        '  *"compose ps --services --filter status=running"*) echo app ;;',
        '  *"compose exec -T db"*) echo "CREATE TABLE backup_marker (id integer);" ;;',
        '  *"compose run --rm --no-deps -T --entrypoint sh app"*) tar -C "$FAKE_UPLOADS" -czf - . ;;',
        'esac',
        "exit 0",
    )
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env.get('PATH', '')}",
            "FAKE_LOG": str(log),
            "FAKE_UPLOADS": str(uploads),
        }
    )
    result = subprocess.run(
        ["sh", str(root / "scripts" / "backup.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    backups = root / "backups"
    assert stat.S_IMODE(backups.stat().st_mode) == 0o700
    sql_files = list(backups.glob("wealthtracker-*.sql.gz"))
    upload_files = list(backups.glob("wealthtracker-uploads-*.tar.gz"))
    assert len(sql_files) == 1 and len(upload_files) == 1
    assert stat.S_IMODE(sql_files[0].stat().st_mode) == 0o600
    assert stat.S_IMODE(upload_files[0].stat().st_mode) == 0o600
    assert "backup_marker" in subprocess.run(
        ["gzip", "-dc", str(sql_files[0])], capture_output=True, text=True
    ).stdout
    with tarfile.open(upload_files[0], "r:gz") as archive:
        names = archive.getnames()
    assert any(name.endswith("a" * 32 + ".png") for name in names)
    assert any(name.endswith(doc_name) for name in names)
    lines = log.read_text().splitlines()
    stop_index = next(i for i, line in enumerate(lines) if "compose stop app" in line)
    dump_index = next(i for i, line in enumerate(lines) if "compose exec -T db" in line)
    tar_index = next(i for i, line in enumerate(lines) if "tar -C /data/uploads" in line)
    start_index = next(i for i, line in enumerate(lines) if "compose start app" in line)
    assert stop_index < dump_index < tar_index < start_index


def test_restore_script_validates_before_changes_and_restores_safely(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "restore.sh").write_bytes(
        (PROJECT_ROOT / "scripts" / "restore.sh").read_bytes()
    )
    (root / "scripts" / "alert.sh").write_bytes(
        (PROJECT_ROOT / "scripts" / "alert.sh").read_bytes()
    )
    (root / ".env").write_text("POSTGRES_PASSWORD=x\n")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "old.png").write_bytes(b"old")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "docker.log"
    python = sys.executable
    _fake_docker(
        fake_bin,
        'echo "$*" >> "$FAKE_LOG"',
        'case "$*" in',
        (
            '  *"uploads-restore --verify-only -"*) "'
            + python
            + '" -m wealthtracker uploads-restore --verify-only -; exit $? ;;'
        ),
        (
            '  *"uploads-restore --uploads-dir /data/uploads -"*) "'
            + python
            + '" -m wealthtracker uploads-restore --uploads-dir "$FAKE_UPLOADS" -; exit $? ;;'
        ),
        '  *"compose exec -T db"*) cat >/dev/null ;;',
        '  *"compose stop app"*|*"compose start app"*) true ;;',
        'esac',
        "exit 0",
    )
    monkeypatch.setenv("PYTHONPATH", str(PROJECT_ROOT / "src"))
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env.get('PATH', '')}",
            "FAKE_LOG": str(log),
            "FAKE_UPLOADS": str(uploads),
            "WT_RESTORE_YES": "1",
            "PYTHONPATH": str(PROJECT_ROOT / "src"),
        }
    )
    db_backup = tmp_path / "wealthtracker-20261226-120000.sql.gz"
    import gzip as gzip_lib

    db_backup.write_bytes(gzip_lib.compress(b"SELECT 1;"))
    uploads_backup = tmp_path / "wealthtracker-uploads-20261226-120000.tar.gz"
    _make_archive(uploads_backup, {"new.png": b"new"})

    result = subprocess.run(
        ["sh", str(root / "scripts" / "restore.sh"), str(db_backup)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert (uploads / "new.png").read_bytes() == b"new"
    assert not (uploads / "old.png").exists()
    lines = log.read_text().splitlines()
    verify_index = next(i for i, line in enumerate(lines) if "uploads-restore --verify-only" in line)
    stop_index = next(i for i, line in enumerate(lines) if "compose stop app" in line)
    restore_index = next(i for i, line in enumerate(lines) if "uploads-restore --uploads-dir" in line)
    start_index = next(i for i, line in enumerate(lines) if "compose start app" in line)
    assert verify_index < stop_index < restore_index < start_index

    # Corrupt/traversal archive is rejected BEFORE stopping the app or restoring DB/uploads.
    log.write_text("")
    (uploads / "keep.png").write_bytes(b"keep")
    bad_uploads = tmp_path / "wealthtracker-uploads-20261226-130000.tar.gz"
    _make_archive(bad_uploads, {"../evil.png": b"evil"})
    bad_db = tmp_path / "wealthtracker-20261226-130000.sql.gz"
    bad_db.write_bytes(gzip_lib.compress(b"SELECT 1;"))
    failed = subprocess.run(
        ["sh", str(root / "scripts" / "restore.sh"), str(bad_db), str(bad_uploads)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert failed.returncode != 0
    assert (uploads / "keep.png").read_bytes() == b"keep"
    failed_log = log.read_text()
    assert "--verify-only" in failed_log
    assert "compose stop app" not in failed_log
    assert "compose exec -T db" not in failed_log


def test_uploads_restore_includes_document_subdirectory_with_images(tmp_path):
    archive = tmp_path / "uploads-with-documents.tar.gz"
    doc_name = "d" * 32 + ".pdf"
    _make_archive(
        archive,
        {
            "a.png": b"image",
            f"documents/{doc_name}": b"%PDF-1.4\n%%EOF\n",
        },
    )
    assert verify_uploads_archive(archive) == 2
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "old.txt").write_text("old")
    count = restore_uploads_archive(archive, uploads)
    assert count == 2
    assert (uploads / "a.png").read_bytes() == b"image"
    assert (uploads / "documents" / doc_name).read_bytes() == b"%PDF-1.4\n%%EOF\n"
    assert not (uploads / "old.txt").exists()
    assert stat.S_IMODE((uploads / "documents").stat().st_mode) == 0o700
    assert stat.S_IMODE((uploads / "documents" / doc_name).stat().st_mode) == 0o600


def test_uploads_restore_rejects_hardlinks_and_special_files(tmp_path):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "keep.png").write_bytes(b"keep")

    hardlink = tarfile.TarInfo("hard.png")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = "file.png"
    hardlink_archive = tmp_path / "hardlink.tar.gz"
    _make_archive(hardlink_archive, {"file.png": b"ok"}, extra_members=[hardlink])
    with pytest.raises(UploadArchiveError, match="regular file or directory"):
        restore_uploads_archive(hardlink_archive, uploads)
    assert sorted(p.name for p in uploads.iterdir()) == ["keep.png"]

    fifo = tarfile.TarInfo("pipe")
    fifo.type = tarfile.FIFOTYPE
    fifo_archive = tmp_path / "fifo.tar.gz"
    _make_archive(fifo_archive, {"file.png": b"ok"}, extra_members=[fifo])
    with pytest.raises(UploadArchiveError, match="regular file or directory"):
        restore_uploads_archive(fifo_archive, uploads)
    assert sorted(p.name for p in uploads.iterdir()) == ["keep.png"]


def test_uploads_restore_enforces_member_and_size_bounds(tmp_path):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "keep.png").write_bytes(b"keep")

    archive = tmp_path / "bounded.tar.gz"
    _make_archive(archive, {"a.png": b"12345", "b.png": b"67890"})

    # Exact bounds are allowed.
    assert verify_uploads_archive(archive, max_members=2, max_total_bytes=10) == 2

    # Exceeding member count fails without touching live uploads.
    with pytest.raises(UploadArchiveError, match="maximum member count"):
        verify_uploads_archive(archive, max_members=1)
    with pytest.raises(UploadArchiveError, match="maximum member count"):
        restore_uploads_archive(archive, uploads, max_members=1)
    assert sorted(p.name for p in uploads.iterdir()) == ["keep.png"]

    # Exceeding total uncompressed size fails without touching live uploads.
    with pytest.raises(UploadArchiveError, match="maximum uncompressed size"):
        verify_uploads_archive(archive, max_total_bytes=9)
    with pytest.raises(UploadArchiveError, match="maximum uncompressed size"):
        restore_uploads_archive(archive, uploads, max_total_bytes=9)
    assert sorted(p.name for p in uploads.iterdir()) == ["keep.png"]
