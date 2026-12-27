"""Safe backup/restore helpers for the uploaded-files directory (images and documents).

Restore validates the whole tar.gz before touching the live uploads directory, rejects
absolute/traversal/link/device entries, extracts into a staging directory owned by the
application, and swaps contents with rollback so a corrupt archive never wipes existing
uploads.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

MAX_ARCHIVE_MEMBERS = 10_000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB


class UploadArchiveError(Exception):
    """Invalid or unreadable uploads archive."""


def _validated_members(
    archive_path: str | Path,
    *,
    max_members: int | None = None,
    max_total_bytes: int | None = None,
) -> tuple[tarfile.TarFile, list[tarfile.TarInfo]]:
    member_limit = MAX_ARCHIVE_MEMBERS if max_members is None else max_members
    byte_limit = MAX_ARCHIVE_UNCOMPRESSED_BYTES if max_total_bytes is None else max_total_bytes
    try:
        archive = tarfile.open(archive_path, "r:gz")  # noqa: SIM115 (closed in finally)
    except (OSError, tarfile.TarError) as exc:
        raise UploadArchiveError(f"could not open uploads archive: {exc}") from exc
    try:
        members: list[tarfile.TarInfo] = []
        total_bytes = 0
        while (member := archive.next()) is not None:
            if len(members) >= member_limit:
                raise UploadArchiveError(
                    f"uploads archive exceeds maximum member count ({member_limit})"
                )
            name = member.name
            if not name or "\\" in name or name.startswith("/"):
                raise UploadArchiveError(f"unsafe archive member path: {name!r}")
            if len(name) >= 2 and name[1] == ":":
                raise UploadArchiveError(f"unsafe archive member drive: {name!r}")
            parts = PurePosixPath(name).parts
            if any(part == ".." for part in parts):
                raise UploadArchiveError(f"unsafe archive member path: {name!r}")
            if any(part.startswith(".restore-") for part in parts):
                raise UploadArchiveError(f"reserved archive member name: {name!r}")
            if not (member.isdir() or member.isreg()):
                raise UploadArchiveError(
                    f"archive member must be a regular file or directory: {name!r}"
                )
            if member.isreg():
                if member.size < 0:
                    raise UploadArchiveError(f"invalid archive member size: {name!r}")
                total_bytes += member.size
                if total_bytes > byte_limit:
                    raise UploadArchiveError(
                        f"uploads archive exceeds maximum uncompressed size ({byte_limit} bytes)"
                    )
            members.append(member)
        return archive, members
    except Exception:
        archive.close()
        raise


def verify_uploads_archive(
    archive_path: str | Path,
    *,
    max_members: int | None = None,
    max_total_bytes: int | None = None,
) -> int:
    """Validate archive structure and return the number of regular files it contains."""
    archive, members = _validated_members(
        archive_path,
        max_members=max_members,
        max_total_bytes=max_total_bytes,
    )
    try:
        return sum(1 for member in members if member.isreg())
    finally:
        archive.close()


def _apply_private_permissions(root: Path) -> None:
    with contextlib.suppress(OSError):
        os.chmod(root, 0o700)
    for current, dirs, files in os.walk(root):
        current_path = Path(current)
        for directory in dirs:
            with contextlib.suppress(OSError):
                os.chmod(current_path / directory, 0o700)
        for filename in files:
            with contextlib.suppress(OSError):
                os.chmod(current_path / filename, 0o600)


def restore_uploads_archive(
    archive_path: str | Path,
    uploads_dir: str | Path,
    *,
    max_members: int | None = None,
    max_total_bytes: int | None = None,
) -> int:
    """Validate, extract to staging, then swap uploads safely; returns restored file count."""
    archive, members = _validated_members(
        archive_path,
        max_members=max_members,
        max_total_bytes=max_total_bytes,
    )
    base = Path(uploads_dir).expanduser()
    if base.exists() and not base.is_dir():
        archive.close()
        raise UploadArchiveError(f"uploads path is not a directory: {base}")
    stage: Path | None = None
    old: Path | None = None
    try:
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(base, 0o700)
        stage = Path(tempfile.mkdtemp(prefix=".restore-stage-", dir=str(base)))
        with contextlib.suppress(OSError):
            os.chmod(stage, 0o700)
        try:
            archive.extractall(stage, members=members, filter="data")
        except (OSError, tarfile.TarError) as exc:
            raise UploadArchiveError(f"could not extract uploads archive: {exc}") from exc
        _apply_private_permissions(stage)
        file_count = sum(1 for member in members if member.isreg())
        old = Path(tempfile.mkdtemp(prefix=".restore-old-", dir=str(base)))
        with contextlib.suppress(OSError):
            os.chmod(old, 0o700)
        moved_old: list[str] = []
        moved_new: list[str] = []
        try:
            for child in list(base.iterdir()):
                if child.name.startswith(".restore-"):
                    continue
                shutil.move(str(child), str(old / child.name))
                moved_old.append(child.name)
            for child in list(stage.iterdir()):
                # Track before moving so a partially-moved target is cleaned on rollback too.
                moved_new.append(child.name)
                shutil.move(str(child), str(base / child.name))
        except Exception as exc:
            # Roll back only entries we introduced; leave any un-moved old entries untouched.
            for name in moved_new:
                target = base / name
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target, ignore_errors=True)
                elif target.exists() or target.is_symlink():
                    with contextlib.suppress(OSError):
                        target.unlink()
            for name in moved_old:
                source = old / name
                if source.exists():
                    shutil.move(str(source), str(base / name))
            raise UploadArchiveError("could not swap restored uploads") from exc
        _apply_private_permissions(base)
        return file_count
    finally:
        archive.close()
        if stage is not None and stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        if old is not None and old.exists():
            shutil.rmtree(old, ignore_errors=True)
