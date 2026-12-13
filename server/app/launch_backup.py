import asyncio
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.db.session import make_engine
from app.launch_files import private_temp, sync_directory
from app.launch_messages import LaunchError, say

_COPY = re.compile(
    r"inkstage-auto-(?P<time>\d{8}T\d{12}Z)-[a-zA-Z0-9_]+-[0-9a-f]{32}\.db"
)
_DATE = "%Y%m%dT%H%M%S%fZ"


def sqlite_path(settings: Settings) -> Path | None:
    assert settings.database_url is not None
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite":
        return None
    if not url.database or url.database == ":memory:" or url.query:
        raise LaunchError("sqlite")
    return Path(url.database).resolve()


def _read_database(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)


def _revisions(connection: sqlite3.Connection) -> tuple[str, ...]:
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    if "alembic_version" not in tables:
        if tables:
            raise LaunchError("newer")
        return ()
    revisions = tuple(
        row[0] for row in connection.execute("SELECT version_num FROM alembic_version")
    )
    if not revisions and tables != {"alembic_version"}:
        raise LaunchError("newer")
    return revisions


def _verify(path: Path) -> tuple[str, ...]:
    with closing(_read_database(path)) as copy:
        if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("Backup integrity check failed")
        return _revisions(copy)


def write_backup(database: Path, folder: Path, *, automatic: bool = True) -> Path:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with private_temp(folder) as (temporary, stream):
            stream.close()
            with (
                closing(_read_database(database)) as source,
                closing(sqlite3.connect(temporary)) as copy,
            ):
                deadline = time.monotonic() + 5

                def check_progress(status: int, _left: int, _total: int) -> None:
                    if status in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED} and (
                        time.monotonic() >= deadline
                    ):
                        raise sqlite3.OperationalError("Backup timed out")

                source.backup(copy, pages=128, progress=check_progress)
                copy.execute("PRAGMA journal_mode=DELETE")
            revisions = _verify(temporary)
            label = "_".join(sorted(revisions)) or "base"
            if not re.fullmatch(r"[a-zA-Z0-9_]{1,160}", label):
                raise LaunchError("backup_failed")
            with temporary.open("rb+") as written:
                os.fsync(written.fileno())
            timestamp = datetime.now(UTC).strftime(_DATE)
            prefix = "inkstage-auto" if automatic else "inkstage"
            destination = folder / f"{prefix}-{timestamp}-{label}-{uuid4().hex}.db"
            if os.name == "nt":
                os.rename(temporary, destination)
            else:
                os.link(temporary, destination)
            sync_directory(folder)
    except (OSError, sqlite3.Error, LaunchError):
        raise LaunchError("backup_failed") from None
    say("backup_ok", path=destination)
    return destination


def _copies(folder: Path) -> list[tuple[datetime, Path]]:
    entries = []
    if folder.is_dir():
        for path in folder.iterdir():
            match = _COPY.fullmatch(path.name)
            if match is not None and path.is_file() and not path.is_symlink():
                try:
                    date = datetime.strptime(match["time"], _DATE).replace(tzinfo=UTC)
                except ValueError:
                    continue
                entries.append((date, path))
    return sorted(entries, reverse=True)


def _is_good(path: Path) -> bool:
    try:
        _verify(path)
    except (OSError, sqlite3.Error, LaunchError):
        return False
    return True


def prune(folder: Path) -> None:
    try:
        retained = 0
        for _, path in _copies(folder):
            if retained == 7:
                path.unlink()
            elif _is_good(path):
                retained += 1
    except OSError:
        say("prune")


async def _postgres_heads(settings: Settings) -> tuple[str, ...]:
    assert settings.database_url is not None
    engine = make_engine(settings.database_url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(
                lambda connection: MigrationContext.configure(
                    connection
                ).get_current_heads()
            )
    finally:
        await engine.dispose()


def prepare_database(settings: Settings, database: Path | None) -> None:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).parent / "db/migrations").replace("%", "%%"),
    )
    config.attributes["settings"] = settings
    scripts = ScriptDirectory.from_config(config)
    existing = database is not None and database.exists()
    current: tuple[str, ...] = ()
    try:
        if database is None:
            current = asyncio.run(_postgres_heads(settings))
        elif existing:
            with closing(_read_database(database)) as connection:
                current = _revisions(connection)
    except sqlite3.Error:
        raise LaunchError("newer") from None
    known = {revision.revision for revision in scripts.walk_revisions()}
    if not set(current) <= known:
        raise LaunchError("newer")
    pending = set(current) != set(scripts.get_heads())
    copy = None
    if existing:
        assert database is not None
        folder = settings.data_dir / "backups"
        fresh = any(
            _is_good(path)
            for date, path in _copies(folder)
            if date >= datetime.now(UTC) - timedelta(days=1)
        )
        if pending or not fresh:
            copy = write_backup(database, folder)
    if pending:
        if database is None:
            raise LaunchError("postgres_migration")
        try:
            command.upgrade(config, "head")
        except Exception:
            if copy is not None:
                raise LaunchError("migration_copy", path=copy) from None
            raise LaunchError("migration") from None
