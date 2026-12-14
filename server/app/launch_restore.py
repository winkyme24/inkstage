"""Restore a verified SQLite copy while keeping the displaced database files."""

import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.launch_backup import (
    VerifiedCopy,
    _read_database,
    _verify,
    copies,
    launcher_migrations,
    launcher_pending,
    snapshot_database,
    sqlite_revisions,
)
from app.launch_config import LaunchConfig
from app.launch_files import open_guard, sync_directory, try_lock
from app.launch_messages import LaunchError, message, say

_SAFETY_FOLDER = re.compile(r"restore-safety-(\d{8}T\d{6}Z)-[0-9a-f]{32}")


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
        restored_data = database.stat().st_size > 0
    except (OSError, ValueError):
        raise LaunchError("restore_pending", path=pending) from None
    if restored_data:
        say("restore_ok", path=destination / archive.name)
        say("restore_password_after")


def _source_set(source: Path) -> dict[Path, tuple[int, int, int, int]]:
    files = {}
    for path in _database_files(source):
        if _regular(path):
            info = path.stat()
            files[path] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    if source not in files:
        raise FileNotFoundError
    return files


def _restore_snapshot(source: Path, incoming: Path) -> None:
    files = _source_set(source)
    if len(files) == 1:
        snapshot_database(source, incoming)
        return
    # Recover hot rollback journals in a scratch set. A WAL index can be rebuilt.
    with tempfile.TemporaryDirectory(dir=incoming.parent) as temporary:
        scratch = Path(temporary)
        for path in files:
            if path != source.with_name(source.name + "-shm"):
                shutil.copyfile(path, scratch / path.name)
        if _source_set(source) != files:
            raise OSError("The source database files changed during restore")
        snapshot_database(scratch / source.name, incoming, recover=True)


def _describe_copy(source: Path) -> VerifiedCopy:
    if len(_source_set(source)) == 1:
        return _verify(source)
    with tempfile.TemporaryDirectory() as temporary:
        incoming = Path(temporary) / "incoming.db"
        _restore_snapshot(source, incoming)
        return _verify(incoming)


def _safety_copies(database: Path) -> list[tuple[datetime, Path]]:
    entries = []
    for folder in database.parent.glob("restore-safety-*"):
        match = _SAFETY_FOLDER.fullmatch(folder.name)
        if not match or folder.is_symlink() or folder.is_junction():
            continue
        archive = folder / folder.name
        if archive.is_symlink() or archive.is_junction():
            continue
        try:
            date = datetime.strptime(match[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except ValueError:
            continue
        entries.append(
            (date, (archive if archive.is_dir() else folder) / database.name)
        )
    return sorted(entries, reverse=True)


def has_safety_copy(database: Path | None) -> bool:
    if database is None:
        return False
    for _, source in _safety_copies(database):
        try:
            if _describe_copy(source).revisions:
                return True
        except (OSError, sqlite3.Error, LaunchError):
            continue
    return False


def _choose(folder: Path, database: Path, *, browse: bool = False) -> Path | None:
    candidates: list[Path] = []
    for entry in copies(folder):
        try:
            projects = _describe_copy(entry.path).projects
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
    for date, source in _safety_copies(database):
        try:
            _describe_copy(source)
        except (OSError, sqlite3.Error, LaunchError):
            continue
        candidates.append(source)
        say(
            "restore_safety_item",
            number=len(candidates),
            date=date.astimezone().isoformat(timespec="seconds"),
        )
    if not candidates:
        if not browse or sys.stdin is None or not sys.stdin.isatty():
            raise LaunchError("no_recovery_copy", path=folder)
        say("no_recovery_copy", path=folder)
        return _choose_other_folder(database)
    try:
        prompt = "restore_choose_or_browse" if browse else "restore_choose"
        choice = input(message(prompt)).strip()
    except EOFError:
        return None
    if not choice:
        return None
    if browse and choice.casefold() == "f":
        return _choose_other_folder(database)
    if choice.isascii() and choice.isdecimal() and len(choice) <= 9:
        number = int(choice)
        if 1 <= number <= len(candidates):
            return candidates[number - 1]
    raise LaunchError("restore_choice_invalid")


def _choose_other_folder(database: Path) -> Path | None:
    try:
        folder = input(message("restore_folder_prompt")).strip().strip('"')
    except EOFError:
        return None
    if not folder:
        return None
    path = Path(folder)
    if not path.is_dir():
        raise LaunchError("restore_folder_missing", path=path)
    database_copy = path / database.name
    if _regular(database_copy):
        # A moved data folder can hold the original database rather than a named copy.
        say("restore_found_database", path=database_copy)
        try:
            confirmed = input(message("restore_moved_copy")).strip().casefold() == "y"
        except EOFError:
            return None
        return database_copy if confirmed else None
    return _choose(path, database)


def restore(config: LaunchConfig, source: Path | None, folder: Path | None) -> None:
    database = config.database
    if database is None:
        raise LaunchError("restore_postgres")
    with open_guard(config.directory / "launch.guard") as guard:
        if not try_lock(guard):
            raise LaunchError("restore_running")
        say("restore_password_before")
        if _journal(database).exists():
            finish_restore(database)
            return
        if source is None:
            source = _choose(
                folder or config.settings.data_dir / "backups",
                database,
                browse=folder is None,
            )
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
        for path in _database_files(database):
            _regular(path)
        staging = Path(
            tempfile.mkdtemp(prefix=".inkstage-restore-", dir=database.parent)
        )
        incoming = staging / "incoming"
        if source is None:
            incoming.touch(exist_ok=False)
        else:
            try:
                _restore_snapshot(source, incoming)
            except (OSError, sqlite3.Error) as exc:
                raise LaunchError("restore_invalid", path=source) from exc
        with incoming.open("rb+") as staged:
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
    _, plan = launcher_migrations(config.settings)
    try:
        core = _verify(incoming).revisions
        if not core:
            raise LaunchError("restore_invalid")
        with closing(_read_database(incoming, immutable=True)) as connection:
            revisions = sqlite_revisions(connection, plan, core)
    except (sqlite3.Error, LaunchError):
        raise LaunchError("restore_invalid", path=source) from None
    # Older copies can be restored and upgraded on the next launch.
    launcher_pending(plan, revisions, source)
