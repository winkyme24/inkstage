from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.core.config import Settings
from app.db.session import make_engine

if TYPE_CHECKING:
    from app.extensions.loader import LoadedExtension


class MigrationError(RuntimeError):
    def __init__(self, name: str | None, detail: str) -> None:
        self.name = name
        subject = f"Extension {name}" if name else "Core"
        super().__init__(f"{subject} migrations {detail}")


class UnknownRevision(MigrationError):
    pass


class MigrationConnectionError(MigrationError):
    pass


@dataclass(frozen=True)
class Migration:
    name: str | None
    config: Config
    heads: frozenset[str]
    revisions: frozenset[str]

    @property
    def version_table(self) -> str:
        return f"alembic_version_x_{self.name}" if self.name else "alembic_version"

    def pending(self, current: tuple[str, ...]) -> bool:
        revisions = set(current)
        if not revisions <= self.revisions:
            raise UnknownRevision(self.name, "have an unknown database revision")
        return revisions != self.heads

    def current(self, connection: Connection) -> tuple[str, ...]:
        try:
            return MigrationContext.configure(
                connection, opts={"version_table": self.version_table}
            ).get_current_heads()
        except Exception as exc:
            error_type = MigrationError
            if isinstance(exc, (OSError, PoolTimeout)) or (
                isinstance(exc, DBAPIError) and exc.connection_invalidated
            ):
                error_type = MigrationConnectionError
            raise error_type(
                self.name, f"could not be read ({type(exc).__name__})"
            ) from None

    def upgrade(self) -> None:
        try:
            command.upgrade(self.config, "head")
        except Exception as exc:
            raise MigrationError(self.name, f"failed ({type(exc).__name__})") from None


def migration_plan(
    settings: Settings, extensions: tuple[LoadedExtension, ...]
) -> tuple[Migration, ...]:
    sources = [(None, None)] + [
        (item.name, item.migrations)
        for item in extensions
        if item.migrations is not None
    ]
    plan = []
    for name, directory in sources:
        config = Config()
        config.set_main_option(
            "script_location", str(Path(__file__).parent).replace("%", "%%")
        )
        if directory is not None:
            # Extensions supply revisions. Use the core environment for every
            # stream so connection handling and the version table cannot drift.
            config.set_main_option("path_separator", "newline")
            config.set_main_option(
                "version_locations", str(directory / "versions").replace("%", "%%")
            )
            config.attributes["extension_name"] = name
        config.attributes["settings"] = settings
        try:
            scripts = ScriptDirectory.from_config(config)
            heads = frozenset(scripts.get_heads())
            revisions = frozenset(
                revision.revision for revision in scripts.walk_revisions()
            )
        except Exception as exc:
            raise MigrationError(
                name, f"could not be loaded ({type(exc).__name__})"
            ) from None
        if len(heads) != 1:
            raise MigrationError(name, "must have one Alembic head")
        plan.append(Migration(name, config, heads, revisions))
    return tuple(plan)


def pending_migrations(
    plan: tuple[Migration, ...], current: Mapping[str, tuple[str, ...]]
) -> tuple[Migration, ...]:
    return tuple(
        item for item in plan if item.pending(current.get(item.version_table, ()))
    )


async def current_revisions(
    settings: Settings, plan: tuple[Migration, ...]
) -> dict[str, tuple[str, ...]]:
    assert settings.database_url is not None
    engine = make_engine(settings.database_url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(
                lambda conn: {item.version_table: item.current(conn) for item in plan}
            )
    finally:
        await engine.dispose()
