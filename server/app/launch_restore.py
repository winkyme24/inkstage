"""Restore a verified SQLite copy while keeping the displaced database files."""

import os
import shutil
import sqlite3
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.launch_backup import _verify, copies, migration_scripts
from app.launch_config import LaunchConfig
from app.launch_files import open_guard, sync_directory, try_lock
from app.launch_messages import LaunchError, message, say


def _journal(database: Path) -> Path:
    return database.with_name(f".{database.name}.restore-pending")


def _database_files(database: Path) -> tuple[Path, ...]:
    return tuple(
        database.with_name(database.name + suffix)
        for suffix in ("", "-wal", "-shm", "-journal")
    )


def _regular(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise PermissionError("Expected an ordinary file")
    return True


def finish_restore(database: Path) -> None:
    pending = _journal(database)
    if not pending.exists() and not pending.is_symlink():
        return
    try:
        if pending.is_symlink() or pending.is_junction():
            raise PermissionError
        (archive,) = pending.glob("restore-safety-*")
        if not archive.is_dir() or archive.is_symlink() or archive.is_junction():
            raise PermissionError
        incoming = pending / "incoming"
        if _regular(incoming):
            # A POSIX crash between linking and unlinking can leave both names.
            installed = _regular(database) and incoming.samefile(database)
            if not installed:
                for path in _database_files(database):
                    saved = archive / path.name
                    if _regular(path):
                        if saved.exists():
                            raise FileExistsError
                        path.rename(saved)
                sync_directory(archive)
                sync_directory(database.parent)
                if os.name == "nt":
                    incoming.rename(database)
                else:
                    os.link(incoming, database)
            sync_directory(database.parent)
            incoming.unlink(missing_ok=True)
        elif not _regular(database):
            raise FileNotFoundError
        sync_directory(pending)
        destination = database.parent / archive.name
        if destination.exists():
            raise FileExistsError
        # Rename the entire journal to retire it in one operation; its archive
        # remains available even if shutdown happens immediately after this.
        pending.rename(destination)
        sync_directory(database.parent)
    except (OSError, ValueError):
        raise LaunchError("restore_pending", path=pending) from None
    say("restore_ok", path=destination / archive.name)


def _choose(folder: Path) -> Path | None:
    candidates = []
    for entry in copies(folder):
        try:
            projects = _verify(entry.path).projects
            size = entry.path.stat().st_size
        except (OSError, sqlite3.Error, LaunchError):
            continue
        candidates.append(entry.path)
        say(
            "restore_item",
            number=len(candidates),
            date=entry.date.astimezone().isoformat(timespec="seconds"),
            size=size,
            projects=projects,
            name=entry.path.name,
        )
    if not candidates:
        raise LaunchError("no_recovery_copy", path=folder)
    try:
        choice = input(message("restore_choose")).strip()
    except EOFError:
        return None
    if not choice:
        return None
    if choice.isascii() and choice.isdecimal() and len(choice) <= 9:
        number = int(choice)
        if 1 <= number <= len(candidates):
            return candidates[number - 1]
    raise LaunchError("restore_choice_invalid")


def restore(config: LaunchConfig, source: Path | None, folder: Path | None) -> None:
    database = config.database
    if database is None:
        raise LaunchError("restore_postgres")
    with open_guard(config.directory / "launch.guard") as guard:
        if not try_lock(guard):
            raise LaunchError("restore_running")
        if _journal(database).exists():
            finish_restore(database)
            return
        if source is None:
            source = _choose(folder or config.settings.data_dir / "backups")
        if source is None:
            say("restore_cancelled")
            return
        _stage_restore(config, database, source.absolute())
        finish_restore(database)


def deliberate_empty_start(config: LaunchConfig) -> None:
    assert config.database is not None
    _stage_restore(config, config.database, None)
    finish_restore(config.database)


def _stage_restore(config: LaunchConfig, database: Path, source: Path | None) -> None:
    staging: Path | None = None
    try:
        if source is not None and (
            not _regular(source) or (_regular(database) and source.samefile(database))
        ):
            raise LaunchError("restore_invalid", path=source)
        if source is not None and any(
            _regular(path) for path in _database_files(source)[1:]
        ):
            raise LaunchError("restore_invalid", path=source)
        for path in _database_files(database):
            _regular(path)
        staging = Path(
            tempfile.mkdtemp(prefix=".inkstage-restore-", dir=database.parent)
        )
        incoming = staging / "incoming"
        with incoming.open("xb") as staged:
            if source is not None:
                with source.open("rb") as original:
                    shutil.copyfileobj(original, staged)
            staged.flush()
            os.fsync(staged.fileno())
        if source is not None:
            _verify_restore(config, incoming, source)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        (staging / f"restore-safety-{stamp}-{uuid4().hex}").mkdir()
        sync_directory(staging)
        staging.rename(_journal(database))
        sync_directory(database.parent)
    except OSError:
        raise LaunchError("restore_failed", path=database.parent) from None
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _verify_restore(config: LaunchConfig, incoming: Path, source: Path) -> None:
    try:
        revisions = _verify(incoming).revisions
    except (sqlite3.Error, LaunchError):
        raise LaunchError("restore_invalid", path=source) from None
    _, scripts = migration_scripts(config.settings)
    if not revisions:
        raise LaunchError("restore_invalid", path=source)
    if not set(revisions) <= {
        revision.revision for revision in scripts.walk_revisions()
    }:
        raise LaunchError("newer", path=source)
