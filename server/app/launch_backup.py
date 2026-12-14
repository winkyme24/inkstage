import asyncio
import os
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.db.base import Base
from app.db.migrations.runner import (
    Migration,
    MigrationConnectionError,
    MigrationError,
    UnknownRevision,
    current_revisions,
    migration_plan,
    pending_migrations,
)
from app.extensions.loader import (
    ExtensionLoadError,
    LoadedExtension,
    discover_extensions,
)
from app.launch_files import private_temp, sync_directory
from app.launch_messages import LaunchError, say

_COPY = re.compile(
    r"inkstage(?P<kind>-auto|-kept|-upgrade)?-(?P<time>\d{8}T\d{12}Z)"
    r"-[a-zA-Z0-9_]+-[0-9a-f]{32}\.db"
)
_DATE = "%Y%m%dT%H%M%S%fZ"
_AUTO_TEMP = re.compile(r"\.inkstage-auto-[a-z0-9_]{8}")


def sqlite_path(settings: Settings) -> Path | None:
    assert settings.database_url is not None
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite":
        return None
    if not url.database or url.database == ":memory:" or url.query:
        raise LaunchError("sqlite")
    return Path(url.database).resolve()


def _read_database(
    path: Path, *, immutable: bool = False, recover: bool = False
) -> sqlite3.Connection:
    options = "mode=rw" if recover else "mode=ro"
    if immutable:
        options += "&immutable=1"
    return sqlite3.connect(f"{path.as_uri()}?{options}", uri=True, timeout=2)


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT GLOB 'sqlite_*'"
        )
    }


def _revisions(connection: sqlite3.Connection) -> tuple[str, ...]:
    tables = _tables(connection)
    if "alembic_version" not in tables:
        if tables:
            raise LaunchError("unknown_schema")
        return ()
    revisions = tuple(
        row[0] for row in connection.execute("SELECT version_num FROM alembic_version")
    )
    if not revisions and tables != {"alembic_version"}:
        raise LaunchError("unknown_schema")
    return revisions


@dataclass(frozen=True)
class VerifiedCopy:
    revisions: tuple[str, ...]
    projects: int
    used_bytes: int
    has_work: bool = False


def _verify(path: Path, *, stopping: Callable[[], bool] | None = None) -> VerifiedCopy:
    with closing(_read_database(path, immutable=True)) as copy:
        if stopping is not None:
            copy.set_progress_handler(lambda: int(stopping()), 1000)
        if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("Backup integrity check failed")
        projects = 0
        has_work = False
        if "projects" in _tables(copy):
            projects = copy.execute(
                "SELECT count(*) FROM projects WHERE deleted_at IS NULL"
            ).fetchone()[0]
            has_work = bool(
                projects or copy.execute("SELECT 1 FROM projects LIMIT 1").fetchone()
            )
        pages = copy.execute("PRAGMA page_count").fetchone()[0]
        unused = copy.execute("PRAGMA freelist_count").fetchone()[0]
        page_size = copy.execute("PRAGMA page_size").fetchone()[0]
        return VerifiedCopy(
            _revisions(copy), int(projects), int((pages - unused) * page_size), has_work
        )


def snapshot_database(
    database: Path, destination: Path, *, recover: bool = False
) -> None:
    with (
        closing(_read_database(database, recover=recover)) as source,
        closing(sqlite3.connect(destination)) as copy,
    ):
        # Retain one consistent view even if another connection commits to WAL.
        source.execute("BEGIN")
        source.execute("SELECT name FROM sqlite_master").fetchone()
        deadline = time.monotonic() + 20

        def check_progress(status: int, _left: int, _total: int) -> None:
            if status != sqlite3.SQLITE_DONE and time.monotonic() >= deadline:
                raise sqlite3.OperationalError("Backup timed out")

        source.backup(copy, pages=128, progress=check_progress)
        copy.execute("PRAGMA journal_mode=DELETE")


def write_backup(
    database: Path, folder: Path, *, kind: Literal["auto", "manual", "upgrade"] = "auto"
) -> Path:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        prefix = ".inkstage-" if kind == "manual" else ".inkstage-auto-"
        with private_temp(folder, prefix=prefix) as (temporary, stream):
            stream.close()
            snapshot_database(database, temporary)
            revisions = _verify(temporary).revisions
            label = "_".join(sorted(revisions)) or "base"
            if not re.fullmatch(r"[a-zA-Z0-9_]{1,160}", label):
                raise ValueError
            with temporary.open("rb+") as written:
                os.fsync(written.fileno())
            timestamp = datetime.now(UTC).strftime(_DATE)
            prefix = "inkstage" if kind == "manual" else f"inkstage-{kind}"
            destination = folder / f"{prefix}-{timestamp}-{label}-{uuid4().hex}.db"
            if os.name == "nt":
                os.rename(temporary, destination)
            else:
                os.link(temporary, destination)
            sync_directory(folder)
    except (OSError, sqlite3.Error, LaunchError, ValueError):
        raise LaunchError("backup_failed", path=folder) from None
    say("backup_ok", path=destination)
    return destination


@dataclass(frozen=True)
class Backup:
    path: Path
    date: datetime
    kind: str | None


def copies(folder: Path) -> list[Backup]:
    entries: list[Backup] = []
    if folder.is_dir():
        for path in folder.glob("*.db"):
            if path.is_symlink() or not path.is_file():
                continue
            match = _COPY.fullmatch(path.name)
            if match is not None:
                try:
                    date = datetime.strptime(match["time"], _DATE).replace(tzinfo=UTC)
                except ValueError:
                    continue
                entries.append(Backup(path, date, match["kind"]))
            else:
                entries.append(
                    Backup(
                        path, datetime.fromtimestamp(path.stat().st_mtime, UTC), None
                    )
                )
    return sorted(entries, key=lambda entry: (entry.date, entry.path), reverse=True)


def _is_good(path: Path) -> bool:
    try:
        _verify(path)
    except (OSError, sqlite3.Error, LaunchError):
        return False
    return True


def report_backups(folder: Path) -> None:
    entries = copies(folder)
    for entry in entries:
        say("backup_date", date=entry.date.isoformat(timespec="seconds"))
    newest = next((entry for entry in entries if _is_good(entry.path)), None)
    if newest:
        say("recovery_copy", path=newest.path)
    else:
        say("no_recovery_copy", path=folder)


def _pin_backup(folder: Path) -> None:
    newest: Backup | None = None
    for entry in copies(folder):
        if entry.kind not in {"-auto", "-upgrade", "-kept"}:
            continue
        try:
            snapshot = _verify(entry.path)
        except (OSError, sqlite3.Error, LaunchError):
            continue
        if newest is None or snapshot.has_work:
            newest = entry
        if snapshot.has_work:
            break
    if newest:
        path = newest.path
        if newest.kind != "-kept":
            path.rename(
                path.with_name(
                    path.name.replace(f"inkstage{newest.kind}-", "inkstage-kept-", 1)
                )
            )
            sync_directory(folder)


def prune(folder: Path, *, stopping: Callable[[], bool] | None = None) -> None:
    try:
        retained: list[tuple[int, int]] = []
        upgrades = 0
        retained_work = False
        for entry in copies(folder):
            if stopping is not None and stopping():
                return
            if entry.kind not in {"-auto", "-upgrade"} or entry.date > datetime.now(
                UTC
            ):
                continue
            try:
                snapshot = _verify(entry.path, stopping=stopping)
            except (OSError, sqlite3.Error, LaunchError):
                continue
            protect = snapshot.has_work and not retained_work
            if entry.kind == "-upgrade":
                upgrades += 1
                if upgrades > 3 and not protect:
                    entry.path.unlink()
                else:
                    retained_work |= snapshot.has_work
                continue
            if (
                sum(
                    projects >= snapshot.projects and size >= snapshot.used_bytes
                    for projects, size in retained
                )
                >= 7
                and not protect
            ):
                entry.path.unlink()
            else:
                retained.append((snapshot.projects, snapshot.used_bytes))
                retained_work |= snapshot.has_work
    except OSError:
        say("prune", path=folder)


def _clean_auto_temps(folder: Path) -> None:
    if folder.is_dir():
        for path in folder.glob(".inkstage-auto-*"):
            if (
                not _AUTO_TEMP.fullmatch(path.name)
                or not path.is_dir()
                or path.is_symlink()
                or path.is_junction()
            ):
                continue
            files = list(path.iterdir())
            if all(
                child.name in {"copy", "copy-wal", "copy-shm", "copy-journal"}
                and child.is_file()
                and not child.is_symlink()
                for child in files
            ):
                for child in files:
                    child.unlink()
                path.rmdir()


def _sqlite_problem(exc: sqlite3.Error) -> str:
    code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
    if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
        return "db_locked"
    if code in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
        return "db_damaged"
    return "db_access"


def _inspect_current(
    database: Path, plan: tuple[Migration, ...], *, retry_first_start: bool
) -> tuple[dict[str, tuple[str, ...]], bool]:
    # A write reservation detects external writers even when WAL permits reads.
    uri = f"{database.as_uri()}?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
        connection.execute("BEGIN EXCLUSIVE")
        if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise LaunchError("db_damaged", path=database)
        try:
            core = _revisions(connection)
        except LaunchError:
            tables = _tables(connection)
            known = set(Base.metadata.tables) | {"alembic_version"}
            # Only discard an unfinished Inkstage schema with no stored rows.
            if (
                not retry_first_start
                or "alembic_version" not in tables
                or tables - known
            ):
                raise
            for table in tables:
                quoted = table.replace('"', '""')
                if connection.execute(f'SELECT 1 FROM "{quoted}" LIMIT 1').fetchone():
                    raise
            return {}, True
        return sqlite_revisions(connection, plan, core), False


def sqlite_revisions(
    connection: sqlite3.Connection, plan: tuple[Migration, ...], core: tuple[str, ...]
) -> dict[str, tuple[str, ...]]:
    revisions = {"alembic_version": core}
    tables = _tables(connection)
    for item in plan[1:]:
        table = item.version_table
        if table in tables:
            # Extension names are validated before building the version table name.
            revisions[table] = tuple(
                row[0]
                for row in connection.execute(f'SELECT version_num FROM "{table}"')
            )
    return revisions


def launcher_migrations(
    settings: Settings,
) -> tuple[tuple[LoadedExtension, ...], tuple[Migration, ...]]:
    try:
        extensions = discover_extensions()
        return extensions, migration_plan(settings, extensions)
    except (ExtensionLoadError, MigrationError) as exc:
        raise LaunchError("migration_configuration", detail=str(exc)) from None


def launcher_pending(
    plan: tuple[Migration, ...], current: dict[str, tuple[str, ...]], path: Path | None
) -> tuple[Migration, ...]:
    try:
        return pending_migrations(plan, current)
    except UnknownRevision as exc:
        if exc.name:
            raise LaunchError("extension_newer", name=exc.name, path=path) from None
        raise LaunchError("newer", path=path) from None


def prepare_database(
    settings: Settings,
    database: Path | None,
    *,
    initialize: Callable[[], None] | None = None,
    archive_empty: Callable[[], None] | None = None,
    confirm_empty: Callable[[], bool] | None = None,
    has_safety_copy: Callable[[], bool] | None = None,
    setup_completed: bool = False,
    start_empty: bool = False,
) -> tuple[LoadedExtension, ...]:
    extensions, plan = launcher_migrations(settings)
    existing = database is not None and database.exists()
    revisions: dict[str, tuple[str, ...]] = {}
    folder = settings.data_dir / "backups"
    earlier_copies = (
        bool(copies(folder)) if database is not None and archive_empty else False
    )
    side_files = database is not None and any(
        (path := database.with_name(database.name + suffix)).exists()
        or path.is_symlink()
        for suffix in ("-wal", "-shm", "-journal")
    )
    partial_first_start = False
    if database is None:
        try:
            revisions = asyncio.run(current_revisions(settings, plan))
        except MigrationConnectionError:
            raise LaunchError("startup", path=settings.data_dir) from None
        except MigrationError as exc:
            raise LaunchError("migration_configuration", detail=str(exc)) from None
    elif existing and (database.stat().st_size or side_files):
        try:
            revisions, partial_first_start = _inspect_current(
                database,
                plan,
                retry_first_start=(
                    archive_empty is not None
                    and not (earlier_copies or setup_completed)
                ),
            )
        except (sqlite3.Error, LaunchError) as exc:
            reason = exc.key if isinstance(exc, LaunchError) else _sqlite_problem(exc)
            if reason == "db_damaged":
                say("db_damaged", path=database)
                report_backups(folder)
                raise LaunchError("recover_damaged") from None
            raise LaunchError(reason, path=database) from None
    pending = launcher_pending(plan, revisions, database)
    current = revisions.get("alembic_version", ())
    if start_empty and (database is None or current):
        raise LaunchError("empty_refused")
    archive = partial_first_start
    deliberate = False
    if database is not None and not current and archive_empty is not None:
        earlier_safety = has_safety_copy is not None and has_safety_copy()
        if (
            setup_completed
            or earlier_copies
            or earlier_safety
            or (not existing and side_files)
            or start_empty
        ):
            say("empty_database" if existing else "missing_database", path=database)
            if setup_completed and not existing:
                say("missing_location")
            report_backups(folder)
            if earlier_safety:
                say("safety_available")
            if not start_empty:
                say("choose_empty")
                if confirm_empty is None or not confirm_empty():
                    raise LaunchError("empty_cancelled")
            deliberate = archive = True
    try:
        settings.prepare_data_dir()
    except OSError:
        raise LaunchError("data", path=settings.data_dir) from None
    if archive and archive_empty is not None:
        if deliberate:
            _pin_backup(folder)
        archive_empty()
        if deliberate:
            say("empty_confirmed")
    if initialize is not None:
        initialize()
    copy = None
    if existing and current:
        assert database is not None
        if pending:
            copy = write_backup(database, folder, kind="upgrade")
        else:
            try:
                _clean_auto_temps(folder)
                now = datetime.now(UTC)
                fresh = any(
                    _is_good(entry.path)
                    for entry in copies(folder)
                    if entry.kind == "-auto"
                    and now - timedelta(days=1) <= entry.date <= now
                )
                if not fresh:
                    copy = write_backup(database, folder)
            except (LaunchError, OSError):
                say("daily_failed", path=folder)
    if pending:
        if database is None:
            if pending[0].name:
                raise LaunchError("postgres_extension_migration", name=pending[0].name)
            raise LaunchError("postgres_migration")
        for item in pending:
            try:
                item.upgrade()
            except MigrationError:
                if item.name:
                    raise LaunchError(
                        "extension_migration_copy" if copy else "extension_migration",
                        name=item.name,
                        path=copy or database,
                    ) from None
                if copy is not None:
                    raise LaunchError("migration_copy", path=copy) from None
                raise LaunchError("migration", path=database) from None
    return extensions
