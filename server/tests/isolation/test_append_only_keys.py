import re
from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, Connection, Table, UniqueConstraint, inspect, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.append_only import AppendOnlyMixin
from app.db.base import Base


def assert_unique_keys_covered(table: Table, sql: str) -> None:
    # The shared helper emits one OR branch per key and joins its columns with AND.
    match = re.search(r"\bWHERE (.+)\) BEGIN\b", " ".join(sql.split()))
    assert match is not None, f"{table.name}: missing REPLACE trigger predicate"
    branches = {
        frozenset(branch.strip("()").split(" AND "))
        for branch in match[1].split(" OR ")
    }
    keys = [
        tuple(constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    ]
    keys.extend(tuple(index.expressions) for index in table.indexes if index.unique)
    for key in keys:
        if any(isinstance(col, Column) and col.name == "id" for col in key):
            continue
        assert all(isinstance(col, Column) for col in key), (
            f"{table.name}: unique expression index needs REPLACE guard coverage"
        )
        names = tuple(col.name for col in key)
        comparisons = frozenset(f"{name} = NEW.{name}" for name in names)
        assert comparisons in branches, (
            f"{table.name}: missing REPLACE guard for {names}"
        )


async def assert_all_replace_guards_cover_unique_keys(
    connection: AsyncConnection,
) -> None:
    for mapper in Base.registry.mappers:
        if issubclass(mapper.class_, AppendOnlyMixin):
            table = mapper.local_table
            assert isinstance(table, Table)
            sql = await connection.scalar(
                text(
                    "SELECT sql FROM sqlite_master "
                    "WHERE type = 'trigger' AND name = :name AND tbl_name = :table"
                ),
                {"name": f"{table.name}_no_replace", "table": table.name},
            )
            assert sql, f"{table.name}: missing REPLACE trigger"
            assert_unique_keys_covered(table, sql)


async def test_sqlite_replace_guards_cover_all_unique_keys(engine: AsyncEngine) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite REPLACE trigger coverage")
    async with engine.connect() as connection:
        await assert_all_replace_guards_cover_unique_keys(connection)


@pytest.mark.usefixtures("core_migration_db")
async def test_sqlite_replace_guard_check_detects_missing_key(
    engine: AsyncEngine,
) -> None:
    if engine.dialect.name != "sqlite":
        pytest.skip("SQLite REPLACE trigger coverage")
    migration = import_module(
        "app.db.migrations.versions.0007_usage_events_replace_guard"
    )
    async with engine.connect() as connection:

        def apply_migration(sync_connection: Connection, *, upgrade: bool) -> None:
            with Operations.context(MigrationContext.configure(sync_connection)):
                if upgrade:
                    migration.upgrade()
                else:
                    migration.downgrade()

        await connection.run_sync(apply_migration, upgrade=False)
        with pytest.raises(AssertionError, match=r"usage_events:.*call_id.*unit"):
            await assert_all_replace_guards_cover_unique_keys(connection)
        await connection.run_sync(apply_migration, upgrade=True)
        await assert_all_replace_guards_cover_unique_keys(connection)


@pytest.mark.usefixtures("core_migration_db")
async def test_metering_indexes_are_reversible(engine: AsyncEngine) -> None:
    migration = import_module("app.db.migrations.versions.0019_usage_indexes")

    def check_migration(connection: Connection) -> None:
        def indexes(table: str) -> dict[str, tuple[tuple[str | None, ...], bool]]:
            return {
                item["name"]: (tuple(item["column_names"]), bool(item["unique"]))
                for item in inspect(connection).get_indexes(table)
            }

        tables = {
            "model_calls": ("ix_model_calls_owner_id_action_id", "action_id"),
            "usage_events": ("ix_usage_events_owner_id_call_id", "call_id"),
        }
        before = {table: indexes(table) for table in tables}
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
            for table, (name, column) in tables.items():
                assert before[table].pop(name) == (("owner_id", column), False)
                assert indexes(table) == before[table]
            migration.upgrade()
            for table, (name, column) in tables.items():
                assert indexes(table) == before[table] | {
                    name: (("owner_id", column), False)
                }

    async with engine.begin() as connection:
        await connection.run_sync(check_migration)
